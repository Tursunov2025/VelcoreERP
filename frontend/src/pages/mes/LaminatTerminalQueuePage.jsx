import React, { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import PageHeader from "../../components/ui/PageHeader";
import TerminalProjectSelector from "../../components/mes/TerminalProjectSelector";
import DetailRouteQueuePanel from "../../components/mes/DetailRouteQueuePanel";

const labels = {
  pending: "Kutilmoqda",
  accepted: "Qabul qilingan",
  in_progress: "Jarayonda",
};

function area(job) {
  return (job.lines || []).reduce(
    (sum, line) => sum + Number(line.total_area_m2 || 0), 0
  );
}

export default function LaminatTerminalQueuePage() {
  const navigate = useNavigate();
  const [jobs, setJobs] = useState([]);
  const [details, setDetails] = useState([]);
  const [stage, setStage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (silent = false) => {
    try {
      if (silent) setRefreshing(true);
      else setLoading(true);
      setError("");
      const data = await api.mesLaminatQueue();
      setStage(data?.stage || null);
      setJobs(Array.isArray(data) ? data : data?.jobs || []);
      setDetails(Array.isArray(data?.details) ? data.details : []);
    } catch (e) {
      setError(e?.message || "Laminat navbatini yuklashda xatolik");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(() => load(true), 30000);
    return () => clearInterval(timer);
  }, [load]);

  return (
    <div className="space-y-5 pb-8">
      <PageHeader title="Laminat terminali" />
      {stage?.id ? (
        <TerminalProjectSelector
          stageId={stage.id}
          onSelected={() => load(true)}
        />
      ) : null}
      <DetailRouteQueuePanel terminal="laminat" details={details} onChanged={() => load(true)} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-black">Ishlab chiqarish navbati</h2>
          <p className="text-sm text-[var(--brand-muted)]">
            Laminat bichish uchun ajratilgan detallar
          </p>
        </div>
        <button
          onClick={() => load(true)}
          disabled={refreshing}
          className="min-h-11 rounded-xl border px-4 font-semibold"
        >
          {refreshing ? "Yangilanmoqda..." : "Yangilash"}
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-red-700">
          {error}
        </div>
      )}

      {loading ? (
        <div className="py-16 text-center">Yuklanmoqda...</div>
      ) : jobs.length === 0 ? (
        <div className="rounded-2xl border bg-[var(--brand-card)] p-10 text-center">
          <div className="text-4xl">🪵</div>
          <h3 className="mt-3 font-bold">Navbatda topshiriq yo‘q</h3>
          <p className="mt-1 text-sm text-[var(--brand-muted)]">
            Yangi ishlab chiqarish topshirig‘i chiqarilganda laminat detallari shu yerda ko‘rinadi.
          </p>
        </div>
      ) : (
        <div className="grid gap-3">
          {jobs.map((job) => (
            <button
              key={job.job_id}
              onClick={() => navigate(`/mes/terminal/laminat/jobs/${job.job_id}`)}
              className="w-full rounded-2xl border bg-[var(--brand-card)] p-4 text-left shadow-sm transition hover:border-[var(--brand-button)]"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="text-xs text-[var(--brand-muted)]">
                    Ishlab chiqarish topshirig‘i
                  </div>
                  <div className="mt-1 text-lg font-black">
                    {job.job_number || `№ ${job.job_id}`}
                  </div>
                  {job.project ? (
                    <div className="mt-1 text-xs font-bold text-[var(--brand-button)]">
                      {job.project.code} · {job.project.name}
                    </div>
                  ) : null}
                  <div className="mt-1 font-semibold">
                    {job.template_name || "Laminat detallari"}
                  </div>
                </div>
                <span className="rounded-full bg-blue-50 px-3 py-1.5 text-xs font-bold text-blue-700">
                  {labels[job.status] || job.status}
                </span>
              </div>
              <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
                <div className="rounded-xl bg-[var(--brand-bg)] p-3">
                  <div className="text-xs text-[var(--brand-muted)]">Detallar</div>
                  <div className="mt-1 text-xl font-black">{job.lines?.length || 0}</div>
                </div>
                <div className="rounded-xl bg-[var(--brand-bg)] p-3">
                  <div className="text-xs text-[var(--brand-muted)]">Umumiy maydon</div>
                  <div className="mt-1 text-xl font-black">{area(job).toFixed(3)} m²</div>
                </div>
                <div className="col-span-2 rounded-xl bg-[var(--brand-bg)] p-3 sm:col-span-1">
                  <div className="text-xs text-[var(--brand-muted)]">Brigada</div>
                  <div className="mt-1 font-bold">{job.brigade_name || "Hali biriktirilmagan"}</div>
                </div>
              </div>
              <div className="mt-3 text-right text-sm font-bold text-[var(--brand-button)]">
                Topshiriqni ochish →
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
