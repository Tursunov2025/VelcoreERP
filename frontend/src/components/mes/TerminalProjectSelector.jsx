import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useLocale } from "../../context/LocaleContext";

export default function TerminalProjectSelector({ stageId, onSelected }) {
  const { t } = useLocale();
  const [projects, setProjects] = useState([]);
  const [selected, setSelected] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!stageId) return;

    let cancelled = false;

    const load = async () => {
      setLoading(true);
      setError("");
      try {
        const data = await api.mesTerminalProjectContext(stageId);
        if (cancelled) return;
        setProjects(data.projects || []);
        setSelected(data.selected_project_id ? String(data.selected_project_id) : "");
      } catch (e) {
        if (!cancelled) setError(e.message || t("mes.terminalProjectLoadError"));
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    load();
    return () => {
      cancelled = true;
    };
  }, [stageId, t]);

  const handleChange = async (event) => {
    const projectId = event.target.value;
    setSelected(projectId);
    setError("");

    if (!projectId) {
      try {
        await api.mesTerminalProjectContextClear(stageId);
        onSelected?.(null);
      } catch (e) {
        setError(e.message || t("mes.terminalProjectClearError"));
      }
      return;
    }

    try {
      const data = await api.mesTerminalProjectContextSelect(
        stageId,
        Number(projectId),
      );
      const selectedId = data.selected_project_id || data.project?.id || projectId;
      setSelected(String(selectedId));
      onSelected?.(Number(selectedId));
    } catch (e) {
      setError(e.message || t("mes.terminalProjectSelectError"));
    }
  };

  return (
    <div className="mb-4 rounded-2xl border bg-[var(--brand-card)] p-4 shadow-sm">
      <div className="mb-2 flex items-center justify-between gap-3">
        <div>
          <p className="text-sm font-black">{t("mes.terminalProjectTitle")}</p>
          <p className="text-xs text-[var(--brand-muted)]">
            {selected ? t("mes.terminalProjectHint") : t("mes.terminalProjectIndependent")}
          </p>
        </div>
        {loading ? (
          <span className="text-xs text-[var(--brand-muted)]">{t("mes.terminalProjectLoading")}</span>
        ) : null}
      </div>

      <select
        value={selected}
        onChange={handleChange}
        disabled={loading || !projects.length}
        className="min-h-[46px] w-full rounded-xl border bg-[var(--brand-card)] px-3 text-sm font-semibold"
      >
        <option value="">{t("mes.terminalProjectPlaceholder")}</option>
        {projects.map((project) => (
          <option key={project.id} value={project.id}>
            {project.code} · {project.name}
            {Number(project.active_detail_count) > 0
              ? ` · ${project.active_detail_count} detal · ${project.ready_quantity} · ${project.waiting_operation_count} operatsiya`
              : ""}
          </option>
        ))}
      </select>

      {error ? (
        <p className="mt-2 text-xs font-semibold text-red-600">{error}</p>
      ) : null}
    </div>
  );
}
