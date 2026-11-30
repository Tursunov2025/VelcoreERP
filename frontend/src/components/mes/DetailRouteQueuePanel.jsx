import { useState } from "react";
import { api } from "../../api/client";

const STATUS = {
  pending: "Kutilmoqda",
  in_progress: "Jarayonda",
  paused: "Pauza",
  completed: "Yakunlangan",
};

function minutes(seconds) {
  const value = Number(seconds) || 0;
  return `${Math.floor(value / 60)} daq ${value % 60} s`;
}

export default function DetailRouteQueuePanel({ terminal, details, onChanged }) {
  const [token, setToken] = useState("");
  const [history, setHistory] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function act(step, action, extra = {}) {
    setError("");
    setBusy(true);
    try {
      await api.mesDetailRouteAction(terminal, step.step_id, action, {
        project_id: step.project_id,
        expected_version: step.version,
        ...extra,
      });
      if (onChanged) await onChanged();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function scan(event) {
    event.preventDefault();
    setError("");
    setHistory(null);
    try {
      setHistory(await api.mesDetailRouteScan(terminal, token.trim()));
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <section className="mb-4 rounded-2xl border bg-[var(--brand-card)] p-4">
      <h2 className="text-base font-black">Detal marshruti</h2>
      <form onSubmit={scan} className="mt-3 flex gap-2">
        <input
          value={token}
          onChange={(event) => setToken(event.target.value)}
          placeholder="Detal QR kodi"
          className="min-h-[44px] min-w-0 flex-1 rounded-xl border bg-[var(--brand-bg)] px-3 text-sm"
        />
        <button type="submit" className="min-h-12 rounded-xl border px-4 text-sm font-semibold">
          Skaner
        </button>
      </form>
      {history ? (
        <div className="mt-3 text-sm">
          <p className="font-bold">{history.part_code} · {history.part_name}</p>
          <p>Loyiha: {history.project_id || "—"} · Mahsulot: {history.finished_product_hint || "—"}</p>
          <p>Hozir: {history.current_stage || "tugagan"} · Keyingi: {history.next_stage || "—"}</p>
          {history.can_operate === false ? (
            <p>Tarix ochiq. Bu operatsiyani faqat o‘z terminali bajaradi.</p>
          ) : null}
          <ul className="mt-2 space-y-1">
            {history.operations.map((item) => (
              <li key={item.operation_code}>
                {item.stage_name}: {item.completed_quantity}/{item.required_quantity} · {STATUS[item.run_status] || item.status}
                {item.operator ? ` · ${item.operator}` : ""}
                {item.defect_quantity ? ` · nuqson ${item.defect_quantity}` : ""}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {error ? <p className="mt-2 text-sm text-red-600">{error}</p> : null}
      {(details || []).length === 0 ? (
        <p className="mt-3 text-sm text-[var(--brand-muted)]">Tanlangan loyiha uchun bu terminalda detal navbati yo‘q.</p>
      ) : (
        <div className="mt-3 space-y-3">
          {details.map((step) => (
            <article key={step.step_id} className="rounded-xl border p-3 text-sm">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="font-bold">{step.part_code} · {step.part_name}</p>
                  <p className="text-xs text-[var(--brand-muted)]">{step.job_number} · {step.product_name}</p>
                </div>
                <span className="rounded-full bg-gray-100 px-2 py-1 text-xs font-bold">{STATUS[step.run_status] || step.run_status}</span>
              </div>
              <p className="mt-2">Operatsiya: {step.stage_name}</p>
              <p>Oldingi: {step.previous_operation || "—"} {step.previous_completed_quantity ?? ""}</p>
              <p>Keyingi: {step.next_operation || "—"}</p>
              <p>Tayyor: {step.completed_quantity} / {step.required_quantity} · navbat: {step.ready_quantity}</p>
              <p>Nuqson: {step.defect_quantity} · qayta ishlash: {step.rework_quantity}</p>
              <p>Vaqt: {minutes(step.elapsed_seconds)}{step.standard_minutes ? ` · standart ${step.standard_minutes} daq` : ""}</p>
              {step.detail_qrs?.length ? (
                <p className="mt-1 font-mono text-xs">{step.detail_qrs.map((qr) => qr.serial_number).join(", ")}</p>
              ) : null}
              <div className="mes-detail-actions mt-3 flex flex-wrap gap-2">
                <button type="button" disabled={busy} onClick={() => act(step, "start")} className="min-h-12 flex-1 basis-36 rounded-xl border px-3 py-2 text-sm font-semibold">Boshlash</button>
                <button type="button" disabled={busy} onClick={() => act(step, "pause")} className="min-h-12 flex-1 basis-36 rounded-xl border px-3 py-2 text-sm font-semibold">Pauza</button>
                <button type="button" disabled={busy} onClick={() => act(step, "resume")} className="min-h-12 flex-1 basis-36 rounded-xl border px-3 py-2 text-sm font-semibold">Davom ettirish</button>
                <button type="button" disabled={busy} onClick={() => act(step, "progress", { completed_quantity: step.required_quantity })} className="min-h-12 flex-1 basis-36 rounded-xl border px-3 py-2 text-sm font-semibold">Ishni bajardim</button>
                <button type="button" disabled={busy} onClick={() => act(step, "defect", { defect_quantity: Number(step.defect_quantity || 0) + 1 })} className="min-h-12 flex-1 basis-36 rounded-xl border px-3 py-2 text-sm font-semibold">Nuqson</button>
                <button type="button" disabled={busy} onClick={() => act(step, "rework", { quantity: 1, reason: "terminaldan qayta ishlash" })} className="min-h-12 flex-1 basis-36 rounded-xl border px-3 py-2 text-sm font-semibold">Qayta ishlash</button>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
