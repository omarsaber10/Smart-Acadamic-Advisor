<p align="center">
  <img src="docs/images/banner.svg" alt="Smart Academic Advisor" width="100%">
</p>

<p align="center">
  <a href="https://github.com/YOUR_GITHUB_USERNAME/smart-academic-advisor/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/YOUR_GITHUB_USERNAME/smart-academic-advisor/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white">
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-multi--agent-1C3C3C">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white">
  <img alt="Next.js" src="https://img.shields.io/badge/Next.js-14-000000?logo=nextdotjs&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-142%20passing-2EA043">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-F5C518">
</p>

<p align="center">
  <b>An Agentic AI academic advisor that plans and validates course registration<br>
  according to the 2021 bylaws of the Electrical Engineering Department, in Arabic and English.</b>
</p>

<p align="center">
  <a href="#-overview">Overview</a> ·
  <a href="#-features">Features</a> ·
  <a href="#-screenshots">Screenshots</a> ·
  <a href="#-architecture">Architecture</a> ·
  <a href="#-results">Results</a> ·
  <a href="#-getting-started">Getting started</a> ·
  <a href="#-team">Team</a>
</p>

---

## 📌 Overview

Every term, students make registration decisions alone: credit limits that depend on GPA, long prerequisite chains,
timetable clashes, full sections and unclear exception rules. Advisors answer the same questions hundreds of times
during registration week.

**Smart Academic Advisor** is a multi-agent system that takes this work over, on one principle:

> **The language model understands and explains; the bylaws are computed in code, never guessed.**

The LLM understands the student (Egyptian Arabic or English), routes the request to the right agent and answers
general questions. Every number and decision (GPA, credit limit, prerequisites, clashes, registration, exceptions)
comes from a tested **rule engine**. The model never writes to the database.

## ✨ Features

| | Feature | What it does |
|---|---|---|
| 💬 | **Bilingual advisor chat** | Answers in the student's language. Unmatched questions go to a **General Advisor** agent with 18 read-only tools instead of a canned reply. |
| 🗓️ | **Term planning & registration** | Retakes first, then required courses, then courses that unlock the longest prerequisite chains. Live checks for credit limit, course count, prerequisites, clashes and seats. |
| 🎓 | **Graduation roadmap** | All remaining courses spread over future terms: a fastest plan (with summer terms) and an alternative (summer only for field training, Art. 36), critical courses, and a target check such as *"Can I graduate in 3 terms?"* |
| 🧑‍⚖️ | **Exceptions, human in the loop** | Checks that the bylaws allow the exception, drafts it, waits for the student's **Confirm**, then the advisor approves or rejects from the advisor desk. |
| 📧 | **Gmail seat alerts** | When every open section of a course is full, the student can ask for an e-mail. A background worker checks seats and e-mails once when one frees up. It never reserves a seat or registers anyone. |
| 🛡️ | **Safety by design** | Read-only LLM tools, student identity from the JWT session, registration only by the student after server-side validation. |

## 🖼️ Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/images/home.png" alt="Student home"><br><sub><b>Student home</b>: live record, advisor chat and shortcuts.</sub></td>
    <td width="50%"><img src="docs/images/registration.png" alt="Registration"><br><sub><b>Registration</b>: load limit, sections and live validation.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/roadmap.png" alt="Graduation roadmap"><br><sub><b>Graduation roadmap</b>: one card per term, critical courses in red.</sub></td>
    <td><img src="docs/images/registration_saved.png" alt="Saved registration"><br><sub><b>Saved registration</b>: conflict-free weekly timetable.</sub></td>
  </tr>
</table>

<details>
<summary>📱 Mobile view and original UI mockup</summary>
<p align="center">
  <img src="docs/images/mobile.png" alt="Mobile view" width="280">
  &nbsp;&nbsp;
  <img src="docs/images/ui_mockup.jpg" alt="UI mockup" width="520">
</p>
</details>

## 🏗️ Architecture

```mermaid
flowchart TB
    U["Student / Advisor<br/>Next.js frontend (RTL Arabic)"] -->|JWT| API["FastAPI backend"]
    API --> SUP{{"Supervisor<br/>8 intents"}}

    subgraph AGENTS["LangGraph specialist agents"]
        PRO["Student Profile"]
        RUL["Academic Rules<br/>(bylaws RAG)"]
        PLN["Course Planning"]
        SCH["Schedule & Conflicts"]
        RDM["Graduation Roadmap"]
        EXC["Exceptions & Approval"]
        GEN["General Advisor<br/>LLM + 18 read-only tools"]
    end

    SUP --> PRO & RUL & PLN & SCH & RDM & EXC & GEN
    AGENTS --> RES["Response agent<br/>(student's language)"]
    RES --> API

    AGENTS <--> ENG[("Rule engine<br/>+ PostgreSQL 16")]
    LLM["Gemini 3.8 Flash<br/>fallback: Qwen 3.8"] -.understands / explains.-> SUP & GEN & RES
```

**Request flow, *"Can I graduate in 3 terms?"*:**
Supervisor detects a `ROADMAP` intent with target = 3 → Profile loads earned hours and current courses →
Rules computes the credit limit from GPA (Table 5, Art. 15) → Planning spreads the remaining courses without breaking
any prerequisite → Response answers *"possible"* with a per-term plan and the critical courses, clearly marked as an
**estimate**; nothing is registered automatically.

<details>
<summary><b>Agents and their responsibilities</b></summary>

| Agent | Responsibility | Main tools / services |
|---|---|---|
| Supervisor | Classifies the message into one of 8 intents (`PROFILE`, `POLICY`, `PREREQUISITE`, `PLANNING`, `SCHEDULE`, `WHAT_IF`, `ROADMAP`, `GENERAL`) and keeps the conversation state | LLM + rule-based parsing |
| Student Profile | GPA, earned / remaining hours, academic warnings | `get_student_profile`, `get_transcript`, `get_academic_status` |
| Academic Rules | Bylaw search (RAG), credit limits, prerequisites | `search_bylaws`, `get_credit_limit`, `check_prerequisites` |
| Course Planning | Next-term plan, degree audit, what-if delays | `recommend_courses`, `get_degree_audit`, `simulate_delay` |
| Schedule & Conflicts | Sections, clash detection, conflict-free drafts | `get_sections`, `detect_conflicts`, `optimize_schedule` |
| Graduation Roadmap | Multi-term plan, two alternatives, target check | `services/roadmap.py` |
| Exceptions & Approval | Bylaw check → draft → student confirm → advisor decision | `approval.py`, `services/exception_requests.py` |
| General Advisor | Any other question, using read-only tools only | 18 tools in `advisor/tools.py` |
</details>

### Tech stack

| Layer | Technology |
|---|---|
| Agent orchestration | **LangGraph**, LangChain Core |
| Language model | **Gemini 3.8 Flash** (free tier), automatic fallback to **Qwen 3.8 27B** via OpenRouter ([why](docs/LLM_RECOMMENDATION.md)) |
| Knowledge | Bylaws RAG over `data/bylaws.txt` (lexical, optional `bge-m3` embeddings) |
| Data | **PostgreSQL 16**: students, catalog, sections, registrations, exceptions |
| Backend | **FastAPI**, JWT authentication, JSON error middleware |
| Frontend | **Next.js 14** + TypeScript, Arabic RTL, responsive (the older Streamlit UI still works) |
| Deployment | Docker Compose (db, api, web, frontend) |

## 📊 Results

Everything above was tested against the running system.

<table>
  <tr>
    <td align="center"><h2>142</h2>automated tests passing</td>
    <td align="center"><h2>25</h2>UI interactions verified in real Chrome</td>
    <td align="center"><h2>0</h2>database writes by the LLM</td>
  </tr>
</table>

**Edge cases verified**

- ✅ Mail server down → delivery logged as `FAILED` (`ECONNREFUSED`) and retried with back-off; delivered once the server was back (74 s in the live test).
- ✅ Roadmap computed for every active student with no course placed before its prerequisite.
- ✅ A conflict-free suggested timetable for every active student (it failed for 2 of 17 students before the replanning fix).
- ✅ Wrong password, expired token and missing configuration return clear errors instead of crashes.

### Before → after (v5 → v10)

| Area | Before | After |
|---|---|---|
| General questions | Fixed "I can't help with that" message | **General Advisor**: LLM + 18 read-only tools |
| Graduation roadmap | Not available | Two plans, target check, critical courses |
| Next.js frontend | Login failed, saves were empty | Every Streamlit page + roadmap and advisor desk |
| Suggested timetable | Failed for some students | Bounded re-planning + greedy fallback |
| LLM | One model, no recovery | Gemini 3.8 Flash + automatic Qwen fallback |

> **Key insight:** the "LLM doesn't answer" problem was an architecture issue, not a model issue: the model was only
> used for routing. Adding an agent that can *use tools* fixed it.

Full review against the proposal and the bylaws: [`docs/CHANGES_v10.md`](docs/CHANGES_v10.md).

## 🚀 Getting started

### Option A: Docker (recommended)

```bash
git clone https://github.com/YOUR_GITHUB_USERNAME/smart-academic-advisor.git
cd smart-academic-advisor
cp .env.example .env          # set GOOGLE_API_KEY, API_JWT_SECRET, API_INTERNAL_KEY
docker compose up -d --build
```

| Service | URL |
|---|---|
| Web app (Next.js) | http://localhost:3000 |
| API docs (Swagger) | http://localhost:8000/docs |
| Streamlit UI (legacy) | http://localhost:8501 |

Gmail seat alerts run as an extra worker: see [GMAIL_MONITORING_README.md](GMAIL_MONITORING_README.md).


### Option B: Local

```bash
python -m pip install -r requirements.txt
cp .env.example .env                       # Windows: Copy-Item .env.example .env
python setup_db.py                         # schema + demo data + migrations v6–v7, v11, v12 + bylaws index
uvicorn api.main:app --reload --port 8000
cd frontend && npm install && npm run dev  # http://localhost:3000
```

### Demo accounts

| Role | Username | Password |
|---|---|---|
| Student | `20243002` | `20243002` (every student: student number = password) |
| Advisor | `advisor_admin` | `advisor123` |

> ⚠️ These are demo credentials for the synthetic dataset only. Change them before any real deployment.

### Run the tests

```bash
python -m unittest discover -s tests             # 142 tests (DB tests are skipped if PostgreSQL is unreachable)
```

## 📁 Project structure

```text
smart-academic-advisor/
├── advisor/                 # Agents, tools and the rule engine
│   ├── agent.py             #   LangGraph graph: supervisor + specialist agents
│   ├── tools.py             #   18 read-only tools for the General Advisor
│   ├── llm.py               #   Providers (Gemini, OpenRouter, Groq, …) + FallbackLLM
│   ├── rag/                 #   Bylaws chunking and index
│   └── services/            #   planning, schedule, roadmap, registration, rules …
├── api/main.py              # FastAPI: auth, students, registrations, roadmap, exceptions
├── frontend/                # Next.js 14 web app (Arabic RTL)
├── scripts/                 # DB setup helpers
├── tests/                   # 142 unit and integration tests
├── data/bylaws.txt          # Bylaws text used for RAG
├── schema.sql, seed_*.sql   # Database schema and synthetic demo data
├── migration_v*.sql         # Incremental migrations (v5 → v9)
├── app.py                   # Legacy Streamlit UI
├── docker-compose.yml
└── docs/                    # Docker, LLM choice, changelog, screenshots
```

## 📚 Documentation

| Document | Content |
|---|---|
| [Docker](docs/DOCKER.md) | Services, volumes, resetting the database |
| [LLM choice](docs/LLM_RECOMMENDATION.md) | Why Gemini 3.8 Flash + Qwen fallback for Arabic and English |
| [Registration demo](docs/REGISTRATION_DEMO.md) | Walkthrough of the registration flow |
| [Gmail seat alerts](GMAIL_MONITORING_README.md) | Setup, Docker commands, demo test, troubleshooting |
| [v12 changes](docs/CHANGES_v12.md) | Gmail seat alerts added |
| [v11 changes](docs/CHANGES_v11.md) | Old seat monitoring removed |
| [v10 changes](docs/CHANGES_v10.md) | Review against the proposal and bylaws, fixes and verification |
| [Audit & changelog](docs/AUDIT_AND_CHANGELOG.md) | Engineering history and known limitations |

## 🗺️ Roadmap

- [ ] Evaluation report (proposal §9): plan validity rate, conflict recall, baseline vs agentic comparison
- [ ] Richer timetable preferences (time-of-day windows, lighter vs faster alternatives)
- [ ] Official registration calendar per term (Art. 16)
- [ ] Persistent conversation memory and preferences in PostgreSQL

## 👥 Team

**Students**

| Name | Profiles |
|---|---|
| Omar Saber Ali | [LinkedIn](https://www.linkedin.com/in/omarsaberali/) |
| Youssef Gamal | [LinkedIn](https://www.linkedin.com/in/yousef-gamal-0374a8313) |
| Abdallah Abdelrahim | [GitHub](https://github.com/Abdullah-Moon) · [LinkedIn](https://www.linkedin.com/in/abdullah-abdulrahem-abdulaty/) |
| Omar Ahmed Elsayed | [LinkedIn](https://www.linkedin.com/in/omar-ahmed-shoman) |

**Instructors:** Mostafa Atlam · Baraa Abu Sallout

## 📄 License

Released under the [MIT License](LICENSE). All student data in this repository is synthetic.

