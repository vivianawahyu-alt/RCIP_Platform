import { useState } from "react";
import { api } from "../api";
import type { Ctx } from "../ui";
import { useAction, useLoad } from "../ui";

const TYPES = ["AMENDS", "REVOKES", "SUPERSEDES", "REFERS_TO", "IMPLEMENTS"];
const STATE: Record<string, string> = { PROPOSED: "Menunggu Manajer", REVISION_REQUESTED: "Perlu revisi", APPROVED: "Disetujui", REJECTED: "Ditolak", CANCELLED: "Dibatalkan" };
const BASE = "/corpus/relationship-change-requests";

// Koreksi atau pencabutan relasi yang sudah disetujui: Analis mengajukan, Peninjau Hukum mengulas, Manajer memutuskan.
export function RelasiPerubahan({ r, ctx, onDone }: { r: any; ctx: Ctx; onDone: () => void }) {
  const [rows, reload] = useLoad<any[]>(() => api(`${BASE}?relationship_id=${r.id}`), [r.id], ctx.notify);
  const { run, busy } = useAction(ctx.notify, () => { reload(); onDone(); });
  const [f, setF] = useState({ request_type: "RETRACTION", relation_type: "", reason: "" });
  const [text, setText] = useState("");
  const role = ctx.me.role;
  const open = rows?.find(x => x.state === "PROPOSED" || x.state === "REVISION_REQUESTED");
  const correction = f.request_type === "CORRECTION";

  const create = () => run(async () => {
    await api(`/corpus/relationships/${r.id}/change-requests`, {
      headers: { "Idempotency-Key": crypto.randomUUID() },
      body: { request_type: f.request_type, reason: f.reason, proposed_values: correction ? { relation_type: f.relation_type } : null },
    });
    setF({ request_type: "RETRACTION", relation_type: "", reason: "" });
  }, "Permintaan diajukan.");
  const act = (path: string, body: unknown, ok: string) => run(async () => {
    await api(`${BASE}/${open.id}/${path}`, { method: "POST", body });
    setText("");
  }, ok);

  return <div style={{ marginTop: 6 }}>
    {rows?.map(x => <p key={x.id} className="small muted" style={{ margin: "2px 0" }}>
      {x.request_type === "RETRACTION" ? "Pencabutan" : `Koreksi ke ${x.proposed_values?.relation_type || "nilai baru"}`} · {STATE[x.state] || x.state} · {x.reason}
      {x.legal_note ? ` · Catatan hukum: ${x.legal_note}` : ""}
    </p>)}

    {role === "REGULATORY_ANALYST" && rows && !open && r.state === "CONFIRMED" && <div className="form">
      <div className="form-2">
        <label className="field">Permintaan<select value={f.request_type} onChange={e => setF({ ...f, request_type: e.target.value })}><option value="RETRACTION">Cabut relasi</option><option value="CORRECTION">Koreksi jenis relasi</option></select></label>
        {correction && <label className="field">Jenis yang benar<select value={f.relation_type} onChange={e => setF({ ...f, relation_type: e.target.value })}><option value="">Pilih jenis</option>{TYPES.filter(t => t !== r.relation_type).map(t => <option key={t}>{t}</option>)}</select></label>}
      </div>
      <label className="field">Alasan<input value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></label>
      <div><button className="btn sm" disabled={busy || !f.reason.trim() || (correction && !f.relation_type)} onClick={create}>Ajukan</button></div>
    </div>}

    {open && <div className="form">
      <label className="field">Catatan / alasan<input value={text} onChange={e => setText(e.target.value)} /></label>
      <div className="row">
        {role === "LEGAL_REVIEWER" && open.state === "PROPOSED" && <>
          <button className="btn sm" disabled={busy || !text.trim()} onClick={() => act("legal-note", { note: text }, "Catatan hukum disimpan.")}>Simpan catatan</button>
          <button className="btn sm" disabled={busy || !text.trim()} onClick={() => act("request-revision", { note: text }, "Revisi diminta.")}>Minta revisi</button></>}
        {role === "REGULATORY_ANALYST" && open.maker_id === ctx.me.user_id && <>
          {open.state === "REVISION_REQUESTED" && <button className="btn sm primary" disabled={busy || !text.trim()} onClick={() => act("resubmit", { reason: text }, "Diajukan ulang.")}>Ajukan ulang</button>}
          <button className="btn sm" disabled={busy || !text.trim()} onClick={() => act("cancel", { reason: text }, "Permintaan dibatalkan.")}>Batalkan permintaan</button></>}
        {role === "COMPLIANCE_MANAGER" && open.state === "PROPOSED" && <>
          <button className="btn sm primary" disabled={busy} onClick={() => act("approve", undefined, "Permintaan disetujui.")}>Setujui</button>
          <button className="btn sm" disabled={busy || !text.trim()} onClick={() => act("reject", { reason: text }, "Permintaan ditolak.")}>Tolak</button></>}
      </div>
    </div>}
  </div>;
}