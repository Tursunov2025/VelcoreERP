import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";
import ErrorAlert from "../../components/ui/ErrorAlert";
import ConfirmDialog from "../../components/ui/ConfirmDialog";
import { Skeleton } from "../../components/ui/Skeleton";
import { apiMessage, date, field, number, panel, projectStatuses } from "./projectUi";

export default function ProductionProjectsPage() {
  const { t, locale } = useLocale(); const { hasPermission, user } = useAuth(); const navigate = useNavigate();
  const [filters, setFilters] = useState({ q: "", status: "", priority: "", destination: "", page: 1, page_size: 20 });
  const [state, setState] = useState({ loading: true, error: "", data: { items: [], total: 0 } });
  const [actionError, setActionError] = useState("");
  const [pendingArchive, setPendingArchive] = useState(null);
  const [showArchived, setShowArchived] = useState(false);
  const [cloneProject, setCloneProject] = useState(null);
  const [cloneCode, setCloneCode] = useState("");
  const [renameProject, setRenameProject] = useState(null);
  const [renameValue, setRenameValue] = useState("");
  const [actionBusy, setActionBusy] = useState(false);
  const load = useCallback(async () => { setState(s => ({ ...s, loading: true, error: "" })); try { const data = await api.productionProjects({ ...filters, archived: showArchived }); setState({ loading: false, error: "", data }); } catch (e) { setState(s => ({ ...s, loading: false, error: apiMessage(e, t) })); } }, [filters, showArchived, t]);
  useEffect(() => { const timer = setTimeout(load, 200); return () => clearTimeout(timer); }, [load]);
  const pages = Math.max(1, Math.ceil(state.data.total / filters.page_size));
  const archiveProject = async () => {
    if (!pendingArchive || actionBusy) return;
    setActionBusy(true);
    setActionError("");
    try {
      await api.productionProjectArchive(pendingArchive.id);
      setPendingArchive(null);
      await load();
    } catch (e) {
      setActionError(apiMessage(e, t));
    } finally {
      setActionBusy(false);
    }
  };

  const restoreProject = async (project) => {
    if (actionBusy) return;
    setActionBusy(true);
    setActionError("");
    try {
      await api.productionProjectRestore(project.id);
      await load();
    } catch (e) {
      setActionError(apiMessage(e, t));
    } finally {
      setActionBusy(false);
    }
  };

  const rename = async () => {
    if (!renameProject || !renameValue.trim() || actionBusy) return;
    setActionBusy(true);
    setActionError("");
    try {
      const current = await api.productionProject(renameProject.id);
      await api.productionProjectRename(renameProject.id, {
        project_name: renameValue.trim(),
        expected_version: current.version,
      });
      setRenameProject(null);
      setRenameValue("");
      await load();
    } catch (e) {
      setActionError(apiMessage(e, t));
    } finally {
      setActionBusy(false);
    }
  };

  const clone = async () => {
    if (!cloneProject || !cloneCode.trim() || actionBusy) return;
    setActionBusy(true); setActionError("");
    try {
      const result = await api.productionProjectClone(cloneProject.id, cloneCode.trim());
      setCloneProject(null); setCloneCode("");
      navigate(`/production-projects/${result.id}/edit`);
    } catch (e) {
      setActionError(apiMessage(e, t));
    } finally { setActionBusy(false); }
  };
  const rows = useMemo(() => state.data.items.map(p => ({ ...p, total: Number(p.total_ordered_quantity || 0), count: Number(p.line_count || 0) })), [state.data.items]);
  return <section className="min-w-0 space-y-4">
    <header className="flex flex-wrap items-end justify-between gap-3"><div><h1 className="text-2xl font-black">{t("checkpointD.projects.title")}</h1><p className="text-sm text-[var(--brand-muted)]">{t("checkpointD.projects.subtitle")}</p></div>{!showArchived && hasPermission("production_projects_edit") && <Link to="/production-projects/new" className="brand-btn rounded-xl px-4 py-2 font-bold text-white">{t("checkpointD.actions.create")}</Link>}</header>
    <div className="flex flex-wrap gap-2" role="tablist" aria-label="Loyihalar bo‘limi">
      <button
        type="button"
        role="tab"
        aria-selected={!showArchived}
        className={`rounded-xl px-4 py-2 font-semibold ${!showArchived ? "brand-btn text-white" : "border"}`}
        onClick={() => { setShowArchived(false); setFilters(f => ({ ...f, page: 1 })); }}
      >Faol loyihalar</button>
      <button
        type="button"
        role="tab"
        aria-selected={showArchived}
        className={`rounded-xl px-4 py-2 font-semibold ${showArchived ? "brand-btn text-white" : "border"}`}
        onClick={() => { setShowArchived(true); setFilters(f => ({ ...f, page: 1 })); }}
      >Arxiv ({showArchived ? state.data.total : "—"})</button>
    </div>
    <div className={`${panel} grid gap-3 md:grid-cols-4`} role="search"><input className={field} aria-label={t("checkpointD.actions.search")} placeholder={t("checkpointD.projects.search")} value={filters.q} onChange={e => setFilters({ ...filters, q: e.target.value, page: 1 })}/><select className={field} aria-label={t("checkpointD.fields.status")} value={filters.status} onChange={e => setFilters({ ...filters, status: e.target.value, page: 1 })}><option value="">{t("checkpointD.filters.allStatuses")}</option>{projectStatuses.map(x => <option key={x} value={x}>{t(`checkpointD.status.${x}`)}</option>)}</select><input className={field} aria-label={t("checkpointD.fields.destination")} placeholder={t("checkpointD.fields.destination")} value={filters.destination} onChange={e => setFilters({ ...filters, destination: e.target.value, page: 1 })}/><select className={field} aria-label={t("checkpointD.fields.priority")} value={filters.priority} onChange={e => setFilters({ ...filters, priority: e.target.value, page: 1 })}><option value="">{t("checkpointD.filters.allPriorities")}</option>{["low","normal","high","urgent"].map(x => <option key={x} value={x}>{t(`checkpointD.priority.${x}`)}</option>)}</select></div>
    {state.error && <ErrorAlert message={state.error} onRetry={load}/>} {state.error ? null : state.loading ? <div className="space-y-3"><Skeleton className="h-20"/><Skeleton className="h-20"/></div> : rows.length === 0 ? <div className={`${panel} text-center text-[var(--brand-muted)]`}>{t("checkpointD.projects.empty")}</div> : <><div className="hidden overflow-x-auto rounded-2xl border md:block"><table className="w-full min-w-[960px] text-sm"><thead><tr className="bg-[var(--brand-background)] text-left">{["project","customer","destination","deadline","priority","quantity","production","logistics","updated"].map(k => <th key={k} className="p-3">{t(`checkpointD.fields.${k}`)}</th>)}</tr></thead><tbody>{rows.map(p => <tr key={p.id} className="border-t hover:bg-black/5" onDoubleClick={() => navigate(`/production-projects/${p.id}`)}><td className="p-3"><Link className="font-bold text-[var(--brand-primary)]" to={`/production-projects/${p.id}`}>{p.project_code}</Link><div>{p.project_name}</div></td><td className="p-3">{p.customer_name_snapshot}</td><td className="p-3">{p.destination_city || "—"}<div className="text-xs text-[var(--brand-muted)]">{p.site_name}</div></td><td className="p-3">{date(p.required_delivery_date, locale)}</td><td className="p-3">{t(`checkpointD.priority.${p.priority}`)}</td><td className="p-3">{number(p.total, locale)} · {p.count}</td><td className="p-3">{t(`checkpointD.status.${p.status}`)}</td><td className="p-3">{p.status === "completed" ? t("checkpointD.status.accepted") : p.status === "shipped" ? t("checkpointD.status.dispatched") : "—"}</td><td className="p-3">{date(p.updated_at, locale)}</td><td className="p-3"><div className="flex flex-wrap gap-2">
      <Link className="rounded-lg border px-2 py-1" to={`/production-projects/${p.id}`}>Ko‘rish</Link>
      {!showArchived && hasPermission("production_projects_edit") && ["draft","planned"].includes(p.status) && <Link className="rounded-lg border px-2 py-1" to={`/production-projects/${p.id}/edit`}>Tahrirlash</Link>}
      {!showArchived && hasPermission("production_projects_edit") && <button className="rounded-lg border px-2 py-1" onClick={() => { setRenameProject(p); setRenameValue(p.project_name || ""); }}>Nomini o‘zgartirish</button>}
      {!showArchived && hasPermission("production_projects_edit") && <button className="rounded-lg border px-2 py-1" onClick={() => { setCloneProject(p); setCloneCode(`${p.project_code}-COPY`); }}>Nusxa olish</button>}
      {hasPermission("production_projects_edit") && (
        showArchived
          ? <button className="rounded-lg border border-green-300 px-2 py-1 text-green-700" disabled={actionBusy} onClick={() => restoreProject(p)}>Arxivdan qaytarish</button>
          : <button className="rounded-lg border border-amber-300 px-2 py-1 text-amber-700" onClick={() => setPendingArchive(p)}>Arxivlash</button>
      )}
    </div></td></tr>)}</tbody></table></div><div className="grid gap-3 md:hidden">{rows.map(p => <div key={p.id} className={panel}><Link to={`/production-projects/${p.id}`} className="block"><div className="flex justify-between gap-2"><strong>{p.project_code} · {p.project_name}</strong><span>{t(`checkpointD.priority.${p.priority}`)}</span></div><p>{p.customer_name_snapshot} · {p.destination_city || "—"}</p><p className="text-sm text-[var(--brand-muted)]">{number(p.total, locale)} · {t(`checkpointD.status.${p.status}`)}</p></Link>{!showArchived && hasPermission("production_projects_edit") && <button className="mt-3 rounded-lg border px-3 py-2 text-sm" onClick={() => { setRenameProject(p); setRenameValue(p.project_name || ""); }}>Nomini o‘zgartirish</button>}
        {hasPermission("production_projects_edit") && (showArchived
          ? <button className="mt-3 ml-2 rounded-lg border border-green-300 px-3 py-2 text-sm text-green-700" disabled={actionBusy} onClick={() => restoreProject(p)}>Arxivdan qaytarish</button>
          : <button className="mt-3 ml-2 rounded-lg border border-amber-300 px-3 py-2 text-sm text-amber-700" onClick={() => setPendingArchive(p)}>Arxivlash</button>)}</div>)}</div></>}
    {renameProject && <div className={`${panel} flex flex-wrap items-end gap-3`}>
      <div className="min-w-[220px] flex-1">
        <label className="mb-1 block text-sm font-semibold">Yangi loyiha nomi</label>
        <input className={field} maxLength={250} value={renameValue} onChange={e => setRenameValue(e.target.value)} />
      </div>
      <button className="brand-btn rounded-xl px-4 py-2 font-bold text-white" disabled={actionBusy || !renameValue.trim()} onClick={rename}>Saqlash</button>
      <button className="rounded-xl border px-4 py-2" disabled={actionBusy} onClick={() => setRenameProject(null)}>Bekor qilish</button>
    </div>}
    {actionError && <ErrorAlert message={actionError} onRetry={() => setActionError("")}/>}
    {cloneProject && <div className={`${panel} flex flex-wrap items-end gap-3`}>
      <div className="min-w-[220px] flex-1"><label className="mb-1 block text-sm font-semibold">Yangi loyiha kodi</label>
      <input className={field} value={cloneCode} onChange={e => setCloneCode(e.target.value)} /></div>
      <button className="brand-btn rounded-xl px-4 py-2 font-bold text-white" disabled={actionBusy || !cloneCode.trim()} onClick={clone}>Nusxa yaratish</button>
      <button className="rounded-xl border px-4 py-2" disabled={actionBusy} onClick={() => setCloneProject(null)}>Bekor qilish</button>
    </div>}
    <ConfirmDialog open={Boolean(pendingArchive)} title="Loyihani arxivlash" message={pendingArchive ? `${pendingArchive.project_code} — ${pendingArchive.project_name}. Loyiha faol ro‘yxatdan olinib, Arxiv bo‘limiga o‘tkaziladi. Barcha ishlab chiqarish va tarix ma’lumotlari saqlanadi.` : ""} confirmLabel={actionBusy ? "Bajarilmoqda…" : "Arxivlash"} cancelLabel="Bekor qilish" onCancel={() => !actionBusy && setPendingArchive(null)} onConfirm={archiveProject}/>
    {!state.error && <nav className="flex items-center justify-center gap-3" aria-label={t("checkpointD.pagination.label")}><button className="rounded-lg border px-3 py-2" disabled={filters.page <= 1} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>{t("checkpointD.pagination.previous")}</button><span>{filters.page} / {pages}</span><button className="rounded-lg border px-3 py-2" disabled={filters.page >= pages} onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>{t("checkpointD.pagination.next")}</button></nav>}
  </section>;
}
