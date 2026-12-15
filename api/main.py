"""Academic Advisor REST API (FastAPI) for the Next.js frontend.

    uvicorn api.main:app --reload --port 8000

Route groups
  /api/v1/auth, /api/v1/me             login (student number or admin username) and the current account
  /api/v1/students/me, /chat           student dashboard data and the multi-agent chat
  /api/v1/registration*                the same rule-checked registration the Streamlit page offers
  /api/v1/exceptions                   the student's exception requests (created in chat)
  /api/v1/seat-alerts                  e-mail alert requests for full courses (sent by the seat_monitor worker)
  /api/v1/admin/*                      advisor desk (role=admin): decide exception requests
"""
from __future__ import annotations

import logging
import re
import sys
import time
from functools import lru_cache
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:  # the Streamlit app always loaded .env; the API must do the same BEFORE advisor.config is imported
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

import jwt  # noqa: E402
from fastapi import Depends, FastAPI, HTTPException, Request, status  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from advisor import auth, config, db, terms  # noqa: E402
from advisor.services import exception_requests as X  # noqa: E402
from advisor.services import planning, registration, roadmap, schedule, student  # noqa: E402

LOGGER = logging.getLogger("academic_advisor.api")

app = FastAPI(
    title="Academic Advisor API",
    version="2.1.0",
    description="Arabic-first API for the Academic Advisor and its Next.js frontend.",
)


# Unhandled errors must still return JSON *inside* the CORS middleware; otherwise the browser only sees
# "Failed to fetch" and the frontend cannot show a useful message. Registered before CORS => CORS wraps it.
@app.middleware("http")
async def json_errors(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception:  # noqa: BLE001
        LOGGER.exception("Unhandled API error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "حدث خطأ داخلي في الخادم. راجع سجل الـ API."})


app.add_middleware(
    CORSMiddleware,
    allow_origins=config.API_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Internal-Key"],
)

_bearer = HTTPBearer(auto_error=False)


# ---------------------------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------------------------
class LoginRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=120)


class SectionsPayload(BaseModel):
    sections: dict[str, int] = Field(default_factory=dict)


class SeatAlertRequest(BaseModel):
    term: str = Field(min_length=1, max_length=20)
    course_code: str = Field(min_length=1, max_length=20)


class DecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    note: str | None = Field(default=None, max_length=1000)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


# ---------------------------------------------------------------------------------------------
# auth helpers
# ---------------------------------------------------------------------------------------------
class _OfflineLLM:
    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        raise RuntimeError("No LLM configured")


def _jwt_secret() -> str:
    if not config.API_JWT_SECRET:
        raise HTTPException(status_code=503, detail="API_JWT_SECRET is not configured (add it to .env)")
    return config.API_JWT_SECRET


def _make_token(user: dict) -> str:
    now = int(time.time())
    payload = {"sub": str(user["user_id"]), "student_id": user.get("student_id"), "role": user.get("role"),
               "iat": now, "exp": now + config.API_ACCESS_TOKEN_TTL_SECONDS}
    return jwt.encode(payload, _jwt_secret(), algorithm="HS256")


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = jwt.decode(credentials.credentials, _jwt_secret(), algorithms=["HS256"])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from exc
    row = db.fetch_one(
        """SELECT u.id AS user_id, u.username, u.role, u.student_id,
                  s.student_number, s.full_name, s.status, p.code AS program
           FROM users u LEFT JOIN students s ON s.id = u.student_id
           LEFT JOIN programs p ON p.id = s.program_id
           WHERE u.id = %(user_id)s""",
        {"user_id": user_id},
    )
    if row is None:
        raise HTTPException(status_code=401, detail="User account no longer exists")
    return auth._safe_user(row)


def student_user(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "student" or not user.get("student_id"):
        raise HTTPException(status_code=403, detail="Student account required")
    if user.get("status") != "ACTIVE":
        raise HTTPException(status_code=403, detail="This student account is not active")
    return user


def admin_user(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Advisor/admin account required")
    return user


def _check_term(term: str) -> str:
    term = term.upper()
    if term not in registration.registration_terms():
        raise HTTPException(status_code=400, detail="Invalid or closed academic term")
    return term


def _errors(result: dict) -> list:
    return result.get("errors") or [{"message": result.get("error", "Request failed")}]


# ---------------------------------------------------------------------------------------------
# agent graph
# ---------------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _graph_bundle():
    from advisor.agent import build_graph
    from advisor.llm import get_llm

    try:
        llm, ok = get_llm(), True
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("LLM unavailable (%s); deterministic answers only", exc)
        llm, ok = _OfflineLLM(), False
    return build_graph(llm=llm), ok


def _content_text(content) -> str:
    if isinstance(content, list):
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content or "")


# ---------------------------------------------------------------------------------------------
# public / account
# ---------------------------------------------------------------------------------------------
@app.get("/health")
def health() -> dict:
    db.fetch_one("SELECT 1 AS ok")
    _, llm_ok = _graph_bundle()
    return {"status": "ok", "service": "academic-advisor-api", "llm_available": llm_ok,
            "llm_provider": config.LLM_PROVIDER, "llm_model": config.LLM_MODEL}


@app.post("/api/v1/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest) -> TokenResponse:
    user = auth.authenticate(payload.identifier, payload.password)
    if user is None:
        raise HTTPException(status_code=401, detail="بيانات الدخول غير صحيحة")
    if user["role"] == "student" and user.get("status") != "ACTIVE":
        raise HTTPException(status_code=403, detail=f"حالة الحساب {user.get('status')}؛ لا يمكن استخدام خدمات الطالب.")
    return TokenResponse(access_token=_make_token(user), user=user)


@app.get("/api/v1/me")
def me_account(user: dict = Depends(current_user)) -> dict:
    return user


@app.get("/api/v1/students/me")
def me(user: dict = Depends(student_user)) -> dict:
    sid = int(user["student_id"])
    profile = student.get_student_profile(sid)
    if "error" in profile:
        raise HTTPException(status_code=404, detail=profile["error"])
    contact = db.fetch_one("SELECT email FROM students WHERE id = %(sid)s", {"sid": sid}) or {}
    return {**profile, "email": contact.get("email"),
            "registration_terms": [{"code": t, "label": terms.term_label(t)} for t in registration.registration_terms()]}


@app.get("/api/v1/students/me/roadmap")
def my_roadmap(target_terms: int | None = None, user: dict = Depends(student_user)) -> dict:
    return roadmap.compare_roadmaps(int(user["student_id"]), target_terms)


@app.post("/api/v1/chat")
def chat(payload: ChatRequest, user: dict = Depends(student_user)) -> dict:
    sid = int(user["student_id"])
    # The thread id is always bound to the logged-in student so one student can never resume another's thread.
    client_thread = re.sub(r"[^A-Za-z0-9_-]", "", payload.thread_id or "")[:60] or "default"
    thread_id = f"api-{sid}-{client_thread}"
    graph, _ = _graph_bundle()
    cfg = {"configurable": {"student_id": sid, "thread_id": thread_id}, "recursion_limit": 40}
    try:
        result = graph.invoke({"messages": [("user", payload.message)]}, cfg)
    except Exception:  # noqa: BLE001
        LOGGER.exception("Chat failed for student_id=%s", sid)
        ar = bool(re.search(r"[؀-ۿ]", payload.message))
        return {"answer": ("تعذر إكمال الطلب بسبب مشكلة داخلية. لم يتم تنفيذ أي تسجيل. أعد المحاولة." if ar else
                           "I could not complete that request because of an internal error. Nothing was registered."),
                "thread_id": client_thread, "intent": None, "trace": [], "awaiting_confirmation": False}
    answer = result.get("response") or (_content_text(result["messages"][-1].content) if result.get("messages") else "")
    return {"answer": answer.strip(), "thread_id": client_thread, "intent": result.get("intent"),
            "trace": result.get("tool_trace", []),
            "awaiting_confirmation": result.get("approval_status") == "AWAITING_CONFIRMATION"}


# ---------------------------------------------------------------------------------------------
# registration (mirrors the Streamlit Registration page)
# ---------------------------------------------------------------------------------------------
@app.get("/api/v1/registrations")
def registrations(user: dict = Depends(student_user)) -> dict:
    sid = int(user["student_id"])
    regs = [registration.get_registration(sid, term) for term in registration.registration_terms()]
    return {"registrations": [r for r in regs if r]}


@app.get("/api/v1/registration-options/{term}")
def registration_options(term: str, user: dict = Depends(student_user)) -> dict:
    """Eligible courses + open sections + the current registration for the term."""
    term = _check_term(term)
    sid = int(user["student_id"])
    result = registration.get_registration_options(sid, term)
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    result["term_label"] = terms.term_label(term)
    result["current_registration"] = registration.get_registration(sid, term)
    return result


@app.post("/api/v1/registrations/{term}/validate")
def validate_registration(term: str, payload: SectionsPayload, user: dict = Depends(student_user)) -> dict:
    term = _check_term(term)
    if not payload.sections:
        return {"valid": False, "errors": [], "warnings": [], "total_hours": 0, "course_count": 0, "courses": []}
    return registration.validate_registration(int(user["student_id"]), term, payload.sections)


@app.post("/api/v1/registrations/{term}/recommend")
def recommend_schedule(term: str, user: dict = Depends(student_user)) -> dict:
    """Recommended, bylaw-compliant, conflict-free DRAFT (never saved)."""
    term = _check_term(term)
    sid = int(user["student_id"])
    out = schedule.recommend_conflict_free(sid, term)
    if not out.get("success"):
        raise HTTPException(status_code=409, detail=out.get("error") or "No conflict-free combination")
    return {"sections": out["sections"], "plan": out["plan"], "excluded_for_timetable": out["excluded_for_timetable"],
            "validation": registration.validate_registration(sid, term, out["sections"])}


@app.post("/api/v1/registrations/{term}/repair")
def repair_schedule(term: str, payload: SectionsPayload, user: dict = Depends(student_user)) -> dict:
    """Same courses, conflict-free open sections (draft only)."""
    term = _check_term(term)
    built = schedule.build_schedule(int(user["student_id"]), term, list(payload.sections))
    if not built.get("success"):
        raise HTTPException(status_code=409, detail=built.get("error") or " ".join(built.get("reasons", [])) or
                            "No conflict-free section combination was found.")
    return {"sections": {x["course_code"]: int(x["section_id"]) for x in built["assigned_sections"]}}


@app.post("/api/v1/registrations/{term}")
def create_registration(term: str, payload: SectionsPayload, user: dict = Depends(student_user)) -> dict:
    result = registration.create_registration(int(user["student_id"]), _check_term(term), payload.sections)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=_errors(result))
    return result


@app.put("/api/v1/registrations/{term}")
def update_registration(term: str, payload: SectionsPayload, user: dict = Depends(student_user)) -> dict:
    result = registration.update_registration(int(user["student_id"]), _check_term(term), payload.sections)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=_errors(result))
    return result


@app.delete("/api/v1/registrations/{term}")
def remove_registration(term: str, user: dict = Depends(student_user)) -> dict:
    result = registration.remove_registration(int(user["student_id"]), term.upper())
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=_errors(result))
    return result


# ---------------------------------------------------------------------------------------------
# seat alerts (the e-mail itself is sent by the separate worker: python -m advisor.services.seat_monitor)
# ---------------------------------------------------------------------------------------------
def _seat_monitor():
    from advisor.services import seat_monitor

    if db.fetch_one("SELECT to_regclass('public.seat_watch_requests') AS t")["t"] is None:
        raise HTTPException(status_code=503, detail="خدمة التنبيهات غير مفعلة: شغّل seat_monitor --init أولًا.")
    return seat_monitor


@app.get("/api/v1/seat-alerts")
def my_seat_alerts(user: dict = Depends(student_user)) -> dict:
    return {"alerts": _seat_monitor().list_watches(int(user["student_id"]))}


@app.post("/api/v1/seat-alerts")
def request_seat_alert(payload: SeatAlertRequest, user: dict = Depends(student_user)) -> dict:
    monitor = _seat_monitor()
    try:
        return monitor.request_watch(int(user["student_id"]), payload.term, payload.course_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/seat-alerts/{alert_id}/cancel")
def cancel_seat_alert(alert_id: int, user: dict = Depends(student_user)) -> dict:
    if not _seat_monitor().cancel_watch(int(user["student_id"]), alert_id):
        raise HTTPException(status_code=404, detail="لا يوجد طلب تنبيه قيد الانتظار بهذا الرقم.")
    return {"ok": True}


# ---------------------------------------------------------------------------------------------
# exception requests (created in chat; listed / cancelled here)
# ---------------------------------------------------------------------------------------------
@app.get("/api/v1/exceptions")
def my_exceptions(user: dict = Depends(student_user)) -> dict:
    return {"requests": X.get_status(int(user["student_id"]))["requests"]}


@app.post("/api/v1/exceptions/{request_no}/cancel")
def cancel_exception(request_no: str, user: dict = Depends(student_user)) -> dict:
    out = X.cancel_request(int(user["student_id"]), request_no)
    if not out.get("ok"):
        raise HTTPException(status_code=400, detail=out.get("error", "Could not cancel"))
    return out


# ---------------------------------------------------------------------------------------------
# admin (advisor desk)
# ---------------------------------------------------------------------------------------------
@app.get("/api/v1/admin/exceptions/pending")
def admin_pending(user: dict = Depends(admin_user)) -> dict:
    return {"requests": X.pending_requests()}


@app.post("/api/v1/admin/exceptions/{request_no}/decision")
def admin_decide(request_no: str, payload: DecisionRequest, user: dict = Depends(admin_user)) -> dict:
    try:
        out = X.decide_request(request_no, payload.decision, user["username"], payload.note)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not out.get("ok"):
        raise HTTPException(status_code=400, detail=out.get("error"))
    return out

