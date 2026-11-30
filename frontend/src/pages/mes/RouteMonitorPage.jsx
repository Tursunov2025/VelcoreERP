import { useEffect, useState } from "react";
import { api } from "../../api/client";
import ErrorAlert from "../../components/ui/ErrorAlert";
import PageHeader from "../../components/ui/PageHeader";

export default function RouteMonitorPage() {
  const [projects, setProjects] = useState([]);
  const [projectId, setProjectId] = useState("");
  const [monitor, setMonitor] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    api.productionProjects({ page_size: 100 })
      .then((data) => {
        if (!cancelled) setProjects(data.items || []);
      })
      .catch((e) => {
        if (!cancelled) setError(e.status === 403 ? "Bu amal uchun ruxsat yetarli emas" : e.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!projectId) {
      setMonitor(null);
      return undefined;
    }
    let cancelled = false;
    setError("");
    api.productionProjectRouteMonitor(projectId)
      .then((data) => {
        if (!cancelled) setMonitor(data);
      })
      .catch((e) => {
        if (!cancelled) {
          setMonitor(null);
          setError(e.status === 403 ? "Bu amal uchun ruxsat yetarli emas" : e.message);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  return (
    <section className="space-y-4">
      <PageHeader
        title="Marshrut monitoringi"
        subtitle="Loyiha, detal oilasi va terminal bosqichlari"
      />
      {error ? <ErrorAlert message={error} /> : null}
      <label className="block max-w-xl text-sm font-semibold">
        Loyiha
        <select
          className="mt-1 min-h-[44px] w-full rounded-xl border px-3"
          value={projectId}
          onChange={(event) => setProjectId(event.target.value)}
          disabled={loading}
        >
          <option value="">Loyihani tanlang</option>
          {projects.map((project) => (
            <option key={project.id} value={project.id}>
              {project.project_code} · {project.project_name}
            </option>
          ))}
        </select>
      </label>
      {monitor ? (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-2">
            {(monitor.families || []).map((family) => (
              <article key={family.route_family} className="rounded-2xl border bg-[var(--brand-card)] p-4">
                <h2 className="font-black">{family.route_family}</h2>
                <p>Detallar: {family.details}</p>
                <p>Yig‘ishga tayyor: {family.ready_for_assembly}</p>
                <p>Ochiq miqdor: {family.open_quantity}</p>
                <p>Nuqson: {family.defect_quantity}</p>
                <p>Qayta ishlash: {family.rework_quantity}</p>
              </article>
            ))}
          </div>
          {(monitor.details || []).map((detail) => (
            <article key={detail.project_line_bom_snapshot_id} className="overflow-x-auto rounded-2xl border">
              <h3 className="px-4 py-3 font-bold">
                {detail.route_family} · snapshot {detail.project_line_bom_snapshot_id}
              </h3>
              <table className="w-full min-w-[720px] text-sm">
                <thead>
                  <tr className="bg-[var(--brand-background)] text-left">
                    <th className="p-2">Terminal</th>
                    <th className="p-2">Holat</th>
                    <th className="p-2">Kerak</th>
                    <th className="p-2">Bajarilgan</th>
                    <th className="p-2">Nuqson</th>
                    <th className="p-2">Qayta ishlash</th>
                  </tr>
                </thead>
                <tbody>
                  {(detail.steps || []).map((step) => (
                    <tr key={step.id} className="border-t">
                      <td className="p-2">{step.stage_name}</td>
                      <td className="p-2">{step.run_status}</td>
                      <td className="p-2">{step.required_quantity}</td>
                      <td className="p-2">{step.effective_completed_quantity}</td>
                      <td className="p-2">{step.defect_quantity}</td>
                      <td className="p-2">{step.rework_quantity}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </article>
          ))}
        </div>
      ) : null}
    </section>
  );
}
