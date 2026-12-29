import { api } from "../api";
import type { Ctx } from "../ui";
import { Empty, PageHead, fmtTime, useAction, useLoad } from "../ui";

type Run = { action: string; at: string | null; object_id: string | null; detail: any };

const LABEL: Record<string, string> = {
  AUTOFETCH_TRIGGERED: "Dijalankan manual",
  AUTOFETCH_RUN: "Job selesai",
  AUTOFETCH_INGESTED: "Dokumen masuk",
  AUTOFETCH_REJECTED: "Perlu diperiksa manual",
};

function info(r: Run): string {
  const d = r.detail || {};
  if (r.action === "AUTOFETCH_RUN") {
    const summary = Object.entries(d.summary || {}).map(([k, v]) => `${k}: ${v}`).join(" · ") || "Daftar pantau kosong";
    const failures = (d.failures || []).map((f: any) => `Gagal: ${f.url} (${f.reason})`);
    return [summary, ...failures].join(" · ");
  }
  const parts = [d.metadata?.canonical_number, d.issues?.join("; "), d.origin_url];
  return parts.filter(Boolean).join(" · ") || "—";
}

export function Monitoring({ ctx }: { ctx: Ctx }) {
  const [rows, reload] = useLoad<Run[]>(() => api("/corpus/autofetch/runs"), [], ctx.notify);
  const { run, busy } = useAction(ctx.notify, reload);
  return <>
    <PageHead crumbs="Pusat Regulasi" title="Monitoring pengambilan" intro="Riwayat 30 kejadian terakhir job pengambilan dokumen otomatis.">
      <button className="btn" disabled={busy} onClick={reload}>Muat ulang</button>
      <button className="btn primary" disabled={busy} onClick={() => run(() => api("/corpus/autofetch/run", { method: "POST" }), "Job selesai dijalankan. Periksa ringkasannya.")}>{busy ? "Memproses…" : "Jalankan sekarang"}</button>
    </PageHead>
    <section className="panel">
      {rows === null ? <div>Memuat…</div> : rows.length ? <div className="tablewrap"><table className="data">
        <thead><tr><th>Waktu</th><th>Kejadian</th><th>Rincian</th></tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}><td className="small">{fmtTime(r.at)}</td><td><b>{LABEL[r.action] || r.action}</b></td><td className="small">{info(r)}</td></tr>)}</tbody>
      </table></div> : <Empty>Belum ada riwayat job.</Empty>}
    </section>
  </>;
}