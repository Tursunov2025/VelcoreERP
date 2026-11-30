import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import Card from "../../components/ui/Card";
import ErrorAlert from "../../components/ui/ErrorAlert";
import LoadingSpinner from "../../components/ui/LoadingSpinner";
import { api } from "../../api/client";

function formatDate(value) {
  if (!value) return "Qayd etilmagan";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Qayd etilmagan";
  return date.toLocaleString("uz-UZ");
}

function formatDuration(value) {
  if (value == null) return "Vaqt qayd etilmagan";
  const seconds = Math.max(0, Number(value) || 0);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainder = seconds % 60;
  if (hours) return `${hours} soat ${minutes} daqiqa`;
  if (minutes) return `${minutes} daqiqa ${remainder} soniya`;
  return `${remainder} soniya`;
}

function roleName(role) {
  if (role === "brigadier") return "Brigadir";
  if (role === "worker") return "Ishchi";
  return role || "Ishtirokchi";
}

function Field({ label, value }) {
  return (
    <div className="min-w-0">
      <p className="text-xs text-[var(--brand-muted)]">{label}</p>
      <p className="break-words text-sm font-semibold">{value || "—"}</p>
    </div>
  );
}

export default function PublicDetailTrackPage() {
  const { token } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setData(null);
    setError("");
    api.publicDetailTrack(token)
      .then((result) => { if (active) setData(result); })
      .catch((err) => {
        if (active) setError(err?.message || "Pasport ma’lumotlarini yuklab bo‘lmadi");
      });
    return () => { active = false; };
  }, [token]);

  if (error) {
    return <div className="mx-auto max-w-3xl p-4"><ErrorAlert message={error} /></div>;
  }

  if (!data) {
    return <div className="flex min-h-[45vh] items-center justify-center">
      <LoadingSpinner label="Detal pasporti yuklanmoqda..." />
    </div>;
  }

  const project = data.project || {};
  const job = data.job || {};
  const detail = data.detail || {};
  const history = data.history || [];
  const jobRouteHistory = data.job_route_history || [];
  const participants = history.flatMap((stage) => stage.participants || []);
  const brigadiers = [...new Set(participants.filter((p) => p.role === "brigadier").map((p) => p.name).filter(Boolean))];
  const workers = [...new Set(participants.filter((p) => p.role === "worker").map((p) => p.name).filter(Boolean))];

  return (
    <main className="mx-auto max-w-4xl space-y-4 p-3 sm:p-5">
      <Card>
        <p className="text-xs font-semibold uppercase tracking-wider text-[var(--brand-muted)]">
          AZMUS FURNITURE · MAHSULOT PASPORTI
        </p>
        <h1 className="mt-2 break-words text-2xl font-bold">{data.serial_number}</h1>
        <p className="mt-1 text-lg font-semibold">{detail.code} — {detail.name}</p>
        <p className="mt-1 text-sm text-[var(--brand-muted)]">
          Birlik: {detail.unit || "—"} · Dona raqami: {data.unit_index ?? "—"}
        </p>
        <div className="mt-4 grid grid-cols-1 gap-4 border-t pt-4 sm:grid-cols-2">
          <Field label="Loyiha kodi" value={project.code} />
          <Field label="Loyiha nomi" value={project.name} />
          <Field label="Buyurtmachi" value={project.customer || job.customer} />
          <Field label="Ishlab chiqarish topshirig‘i" value={job.number} />
          <Field label="Buyurtma raqami" value={job.order_reference} />
          <Field label="Holati" value={job.status || data.status} />
          <Field label="Ish boshlanishi" value={formatDate(job.started_at)} />
          <Field label="Ish tugashi" value={formatDate(job.completed_at)} />
        </div>
      </Card>

      <Card>
        <h2 className="text-lg font-bold">Ishlab chiqarish ishtirokchilari</h2>
        <div className="mt-3 grid gap-4 sm:grid-cols-2">
          <div>
            <p className="text-sm font-semibold">Brigadirlar</p>
            {brigadiers.length
              ? brigadiers.map((name) => <p key={name} className="mt-1 text-sm">{name}</p>)
              : <p className="mt-1 text-sm text-[var(--brand-muted)]">Ma’lumot qayd etilmagan</p>}
          </div>
          <div>
            <p className="text-sm font-semibold">Ishchilar</p>
            {workers.length
              ? workers.map((name) => <p key={name} className="mt-1 text-sm">{name}</p>)
              : <p className="mt-1 text-sm text-[var(--brand-muted)]">Ma’lumot qayd etilmagan</p>}
          </div>
        </div>
      </Card>

      <Card>
        <h2 className="text-lg font-bold">Buyurtmaning ishlab chiqarish yo‘li</h2>
        <p className="mt-1 text-xs text-[var(--brand-muted)]">
          Bu vaqtlar butun buyurtma bosqichlariga tegishli, alohida dona uchun aniq vaqt emas.
        </p>
        {jobRouteHistory.length ? (
          <ol className="mt-4 space-y-3">
            {jobRouteHistory.map((stage, index) => (
              <li key={`${stage.order}-${stage.stage}-${index}`} className="rounded-xl border p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-semibold">{stage.stage || `Bosqich ${index + 1}`}</h3>
                  <span className="text-sm font-semibold">
                    {stage.status === "completed" ? "Yakunlangan" :
                      stage.status === "in_progress" ? "Jarayonda" : "Boshlanmagan"}
                  </span>
                </div>
                <div className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
                  <Field label="Qabul qilgan" value={stage.accepted_by} />
                  <Field label="Boshlagan" value={stage.started_by} />
                  <Field label="Boshlanish vaqti" value={formatDate(stage.started_at)} />
                  <Field label="Tugatgan" value={stage.completed_by} />
                  <Field label="Tugash vaqti" value={formatDate(stage.completed_at)} />
                  <Field label="Davomiyligi" value={formatDuration(stage.duration_seconds)} />
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="mt-3 text-sm text-[var(--brand-muted)]">
            Buyurtma bosqichlari tarixi qayd etilmagan.
          </p>
        )}
      </Card>

      <Card>
        <h2 className="text-lg font-bold">Detal bo‘yicha ishlab chiqarish amallari</h2>
        {history.length ? (
          <ol className="mt-4 space-y-3">
            {history.map((stage, index) => (
              <li key={`${stage.operation_type}-${stage.occurred_at}-${index}`} className="rounded-xl border p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-semibold">{stage.stage || stage.operation_type || `Bosqich ${index + 1}`}</h3>
                  <span className="text-sm font-semibold">{formatDuration(stage.duration_seconds)}</span>
                </div>
                <div className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
                  <Field label="Boshlanish" value={formatDate(stage.started_at)} />
                  <Field label="Tugash" value={formatDate(stage.completed_at)} />
                  <Field label="Amal natijasi" value={stage.result} />
                  <Field label="Qamrab olingan miqdor" value={stage.quantity} />
                </div>
                {stage.participants?.length > 0 && (
                  <div className="mt-3 border-t pt-2">
                    <p className="text-xs font-semibold text-[var(--brand-muted)]">Bosqich ishtirokchilari</p>
                    {stage.participants.map((person, personIndex) => (
                      <p key={`${person.role}-${person.name}-${personIndex}`} className="mt-1 text-sm">
                        {roleName(person.role)}: <strong>{person.name || "Ism qayd etilmagan"}</strong>
                      </p>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ol>
        ) : (
          <p className="mt-3 text-sm text-[var(--brand-muted)]">
            Ushbu detal bo‘yicha ishlab chiqarish amallari hali qayd etilmagan.
          </p>
        )}
      </Card>

      <Card>
        <h2 className="text-lg font-bold">Umumiy ishlab chiqarish vaqti</h2>
        <p className="mt-2 text-2xl font-bold">
          {formatDuration(data.total_recorded_stage_seconds)}
        </p>
        <p className="mt-2 text-xs text-[var(--brand-muted)]">{data.duration_note}</p>
        <p className="mt-2 text-xs text-[var(--brand-muted)]">
          Pasport yaratilgan vaqt: {formatDate(data.created_at)}
        </p>
      </Card>
    </main>
  );
}
