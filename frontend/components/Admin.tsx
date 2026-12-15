"use client";
import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { api, PendingRequest } from "../lib/api";
import { Card, Empty } from "./Shell";

export function AdminDesk({ token, notify }: { token: string; notify: (k: "ok" | "error", t: string) => void }) {
  const [pending, setPending] = useState<PendingRequest[] | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const load = () => api.pending(token).then((r) => setPending(r.requests)).catch((e) => notify("error", e.message));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function decide(no: string, decision: "APPROVED" | "REJECTED") {
    try { await api.decide(token, no, decision, notes[no] || ""); notify("ok", `${no}: ${decision === "APPROVED" ? "تمت الموافقة" : "تم الرفض"}.`); load(); }
    catch (e) { notify("error", e instanceof Error ? e.message : "تعذر تسجيل القرار"); }
  }
  return (
    <Card title="طلبات بانتظار القرار" icon={<ShieldCheck size={19} />}>
      <p className="muted">هذه الصفحة تمثل المرشد/مجلس الكلية. وكلاء المحادثة لا يمكنهم الموافقة على أي طلب.</p>
      {pending === null ? <p className="muted">جاري التحميل...</p> : pending.length === 0 ? <Empty>لا توجد طلبات معلقة.</Empty> : pending.map((r) => (
        <div className="request open" key={r.request_no}>
          <div><b>{r.request_no}</b> · {r.title} · {r.student_number} {r.full_name}</div>
          <div className="muted">الفصل {r.term} · المقررات: {r.course_codes.join("، ") || "—"} · الجهة: {r.approver_role}</div>
          <div>السبب: {r.justification}</div>
          <input placeholder="ملاحظة القرار (اختياري)" value={notes[r.request_no] || ""} onChange={(e) => setNotes({ ...notes, [r.request_no]: e.target.value })} />
          <div className="button-row"><button className="primary" onClick={() => decide(r.request_no, "APPROVED")}>موافقة</button><button className="danger" onClick={() => decide(r.request_no, "REJECTED")}>رفض</button></div>
        </div>
      ))}
    </Card>
  );
}

