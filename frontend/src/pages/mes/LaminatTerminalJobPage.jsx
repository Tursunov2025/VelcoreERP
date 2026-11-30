import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../../api/client";
import MesDrawingLink from "../../components/mes/MesDrawingLink";
import BackButton from "../../components/ui/BackButton";
import PageHeader from "../../components/ui/PageHeader";

const statusLabels = {
  pending: "Kutilmoqda",
  accepted: "Qabul qilingan",
  in_progress: "Jarayonda",
  completed: "Yakunlangan",
};

const number = (value) => {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
};

export default function LaminatTerminalJobPage() {
  const { id } = useParams();
  const [job, setJob] = useState(null);
  const [brigade, setBrigade] = useState(null);
  const [draft, setDraft] = useState({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    try {
      setError("");
      const [data, brigadeData] = await Promise.all([
        api.mesLaminatJob(id),
        api.mesLaminatBrigade(),
      ]);
      setJob(data);
      setBrigade(brigadeData);
      const next = {};
      (data.lines || []).forEach((line) => {
        next[line.id] = {
          completed_quantity: String(line.completed_quantity ?? 0),
          rejected_quantity: String(line.rejected_quantity ?? 0),
        };
      });
      setDraft(next);
    } catch (e) {
      setError(e?.message || "Topshiriqni yuklashda xatolik");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  const lines = job?.lines || [];
  const totalArea = useMemo(
    () => lines.reduce((sum, line) => sum + number(line.total_area_m2), 0),
    [lines]
  );
  const isCompleted = job?.status === "completed";
  const isInProgress = job?.status === "in_progress";

  const update = (lineId, field, value) => {
    setDraft((current) => ({
      ...current,
      [lineId]: { ...current[lineId], [field]: value },
    }));
  };

  const save = async () => {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const payload = lines.map((line) => ({
        line_id: line.id,
        completed_quantity: number(draft[line.id]?.completed_quantity),
        rejected_quantity: number(draft[line.id]?.rejected_quantity),
      }));
      const updated = await api.mesLaminatUpdateLines(id, payload);
      setJob(updated);
      const next = {};
      (updated.lines || []).forEach((line) => {
        next[line.id] = {
          completed_quantity: String(line.completed_quantity ?? 0),
          rejected_quantity: String(line.rejected_quantity ?? 0),
        };
      });
      setDraft(next);
      setMessage("Detallar miqdori saqlandi.");
    } catch (e) {
      setError(e?.message || "Miqdorlarni saqlashda xatolik");
    } finally {
      setBusy(false);
    }
  };

  const action = async (name) => {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      let updated;
      if (name === "accept") updated = await api.mesLaminatAcceptJob(id);
      if (name === "start") updated = await api.mesLaminatStartJob(id);
      if (name === "complete") updated = await api.mesLaminatCompleteJob(id);
      setJob(updated);
      setMessage(
        name === "accept" ? "Topshiriq qabul qilindi."
        : name === "start" ? "Laminat ishlari boshlandi."
        : "Laminat topshirig‘i yakunlandi."
      );
    } catch (e) {
      setError(e?.message || "Amalni bajarishda xatolik");
    } finally {
      setBusy(false);
    }
  };

  const allAccounted = lines.length > 0 && lines.every((line) => {
    const done = number(draft[line.id]?.completed_quantity);
    const rejected = number(draft[line.id]?.rejected_quantity);
    return done + rejected >= number(line.allocated_quantity);
  });

  if (loading) return <div className="py-16 text-center">Yuklanmoqda...</div>;

  if (error && !job) {
    return (
      <div className="space-y-4">
        <BackButton />
        <div className="rounded-xl bg-red-50 p-4 text-red-700">{error}</div>
      </div>
    );
  }

  if (!job) return null;

  return (
    <div className="space-y-4 pb-8">
      <BackButton />
      <PageHeader title={`Laminat — ${job.job_number || `№ ${job.job_id}`}`} />

      {error && <div className="rounded-xl bg-red-50 p-4 text-red-700">{error}</div>}
      {message && <div className="rounded-xl bg-green-50 p-4 text-green-700">{message}</div>}

      <section className="rounded-2xl border bg-[var(--brand-card)] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-sm text-[var(--brand-muted)]">Mahsulot</div>
            <div className="text-xl font-black">{job.template_name || "Laminat detallari"}</div>
          </div>
          <span className="rounded-full bg-blue-50 px-3 py-2 text-sm font-bold text-blue-700">
            {statusLabels[job.status] || job.status}
          </span>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
          <div className="rounded-xl bg-[var(--brand-bg)] p-3">
            <div className="text-xs text-[var(--brand-muted)]">Detallar soni</div>
            <div className="text-xl font-black">{lines.length}</div>
          </div>
          <div className="rounded-xl bg-[var(--brand-bg)] p-3">
            <div className="text-xs text-[var(--brand-muted)]">Umumiy maydon</div>
            <div className="text-xl font-black">{totalArea.toFixed(3)} m²</div>
          </div>
          <div className="col-span-2 rounded-xl bg-[var(--brand-bg)] p-3 sm:col-span-1">
            <div className="text-xs text-[var(--brand-muted)]">Brigada</div>
            <div className="font-bold">{job.brigade_name || "Biriktirilmagan"}</div>
          </div>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-black">Laminat detallari</h2>
        {lines.map((line) => {
          const completed = number(draft[line.id]?.completed_quantity);
          const rejected = number(draft[line.id]?.rejected_quantity);
          return (
            <article key={line.id} className="rounded-2xl border bg-[var(--brand-card)] p-4">
              <div className="flex flex-wrap justify-between gap-2">
                <div>
                  <div className="font-mono font-bold">{line.part_number || "—"}</div>
                  <div className="font-semibold">{line.part_name || "Detal"}</div>
                  <div className="mt-2"><MesDrawingLink url={line.drawing_url} /></div>
                  {line.notes && <p className="mt-1 text-sm text-[var(--brand-muted)]">{line.notes}</p>}
                </div>
                <div className="text-right">
                  <div className="text-xs text-[var(--brand-muted)]">Ajratilgan</div>
                  <div className="text-lg font-black">{line.allocated_quantity} dona</div>
                </div>
              </div>

              <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {[
                  ["Uzunligi", `${line.length_mm || 0} mm`],
                  ["Eni", `${line.width_mm || 0} mm`],
                  ["Qalinligi", `${line.thickness_mm || 0} mm`],
                  ["Umumiy maydon", `${number(line.total_area_m2).toFixed(4)} m²`],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-xl bg-[var(--brand-bg)] p-3">
                    <div className="text-xs text-[var(--brand-muted)]">{label}</div>
                    <div className="mt-1 font-bold">{value}</div>
                  </div>
                ))}
              </div>

              <div className="mt-4 grid grid-cols-2 gap-3">
                <label>
                  <span className="mb-1 block text-sm font-semibold">Bajarilgan (dona)</span>
                  <input
                    type="number" min="0" max={line.allocated_quantity} step="any"
                    disabled={!isInProgress || isCompleted || busy}
                    value={draft[line.id]?.completed_quantity ?? "0"}
                    onChange={(e) => update(line.id, "completed_quantity", e.target.value)}
                    className="min-h-12 w-full rounded-xl border bg-transparent px-3 text-lg font-bold"
                  />
                </label>
                <label>
                  <span className="mb-1 block text-sm font-semibold">Brak (dona)</span>
                  <input
                    type="number" min="0" max={line.allocated_quantity} step="any"
                    disabled={!isInProgress || isCompleted || busy}
                    value={draft[line.id]?.rejected_quantity ?? "0"}
                    onChange={(e) => update(line.id, "rejected_quantity", e.target.value)}
                    className="min-h-12 w-full rounded-xl border bg-transparent px-3 text-lg font-bold"
                  />
                </label>
              </div>
              <div className="mt-2 text-sm text-[var(--brand-muted)]">
                Qolgan: {Math.max(0, number(line.allocated_quantity) - completed - rejected)} dona
              </div>
            </article>
          );
        })}
      </section>

      {isInProgress && !isCompleted && (
        <button
          onClick={save}
          disabled={busy}
          className="min-h-12 w-full rounded-xl border-2 px-4 font-bold disabled:opacity-50"
        >
          {busy ? "Saqlanmoqda..." : "Miqdorlarni saqlash"}
        </button>
      )}

      {!isCompleted && (
        <div className="sticky bottom-2 rounded-2xl border bg-[var(--brand-card)] p-3 shadow-lg">
          {job.status === "pending" && (
            <button
              onClick={() => action("accept")}
              disabled={busy}
              className="min-h-13 w-full rounded-xl bg-[var(--brand-button)] px-4 py-3 font-bold text-white disabled:opacity-50"
            >
              {busy ? "Bajarilmoqda..." : "Topshiriqni qabul qilish"}
            </button>
          )}
          {job.status === "accepted" && (
            <button
              onClick={() => action("start")}
              disabled={busy}
              className="min-h-13 w-full rounded-xl bg-[var(--brand-button)] px-4 py-3 font-bold text-white disabled:opacity-50"
            >
              {busy ? "Bajarilmoqda..." : "Laminat ishini boshlash"}
            </button>
          )}
          {isInProgress && (
            <button
              onClick={() => action("complete")}
              disabled={busy || !allAccounted}
              className="min-h-13 w-full rounded-xl bg-green-600 px-4 py-3 font-bold text-white disabled:opacity-50"
            >
              {busy ? "Bajarilmoqda..." : "Topshiriqni yakunlash"}
            </button>
          )}
          {isInProgress && !allAccounted && (
            <p className="mt-2 text-center text-xs text-[var(--brand-muted)]">
              Yakunlash uchun har bir detal bo‘yicha bajarilgan va brak miqdorini to‘ldiring.
            </p>
          )}
          {brigade?.stage && (
            <p className="mt-2 text-center text-xs text-[var(--brand-muted)]">
              Bosqich: {brigade.stage.name}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
