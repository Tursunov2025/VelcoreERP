import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { api, apiDownload } from "../../api/client";
import PageHeader from "../../components/ui/PageHeader";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";

const LINKS = [
  ["", "hrDashboard"],
  ["employees", "hrEmployees"],
  ["departments", "hrDepartments"],
  ["positions", "hrPositions"],
  ["brigades", "hrBrigades"],
  ["shifts", "hrShifts"],
  ["devices", "hrDevices"],
  ["pending", "hrPending"],
  ["history", "hrHistory"],
  ["settings", "hrSettings"],
];

function sectionOf(pathname) {
  const parts = pathname.split("/").filter(Boolean);
  return parts[1] || "dashboard";
}

function Card({ title, children }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      {title ? <h2 className="mb-3 text-base font-bold text-slate-800">{title}</h2> : null}
      {children}
    </section>
  );
}

function Table({ columns, rows, empty }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-sm">
        <thead className="bg-slate-50 text-xs uppercase text-slate-500">
          <tr>{columns.map((column) => <th key={column} className="px-3 py-2">{column}</th>)}</tr>
        </thead>
        <tbody>
          {rows.length ? rows.map((row, index) => (
            <tr key={index} className="border-t border-slate-100">{row.map((cell, cellIndex) => <td key={cellIndex} className="px-3 py-2 align-top">{cell}</td>)}</tr>
          )) : <tr><td className="px-3 py-6 text-slate-500" colSpan={columns.length}>{empty}</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function Field({ label, children }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-slate-500">{label}</span>
      {children}
    </label>
  );
}

const inputClass = "w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm";

function Modal({ title, onClose, children }) {
  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-slate-900/40 p-4 sm:items-center">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-4 shadow-xl">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-bold">{title}</h2>
          <button type="button" className="rounded-lg px-2 py-1 text-slate-500" onClick={onClose}>×</button>
        </div>
        {children}
      </div>
    </div>
  );
}

export default function HrPage() {
  const { pathname } = useLocation();
  const section = sectionOf(pathname);
  const { t } = useLocale();
  const { isAdmin, hasPermission } = useAuth();
  const canManage = isAdmin || hasPermission("hr_manage");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");
  const [filters, setFilters] = useState({ q: "", status: "", face: "", page: 1 });
  const [card, setCard] = useState(null);
  const [tab, setTab] = useState("general");
  const [form, setForm] = useState(null);
  const [catalogs, setCatalogs] = useState({ departments: [], positions: [], brigades: [], shifts: [] });

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    const load = async () => {
      if (section === "dashboard") return api.hrDashboard();
      if (section === "employees") return api.hrEmployees({ ...filters, page_size: 25 });
      if (section === "departments") return api.hrDepartments();
      if (section === "positions") return api.hrPositions();
      if (section === "brigades") return api.hrBrigades();
      if (section === "shifts") return api.hrShiftRules();
      if (section === "devices") return api.hrDevices();
      if (section === "pending") return api.hrDiscovered();
      if (section === "history") return api.hrHistory();
      return { settings: true };
    };
    const timer = setTimeout(() => {
      load()
        .then((result) => { if (active) setData(result); })
        .catch((err) => { if (active) setError(err?.message || t("hr.loadError")); })
        .finally(() => { if (active) setLoading(false); });
    }, section === "employees" ? 250 : 0);
    return () => { active = false; clearTimeout(timer); };
  }, [section, filters, t]);

  useEffect(() => {
    if (!["employees", "brigades", "shifts"].includes(section)) return undefined;
    let active = true;
    Promise.all([api.hrDepartments(), api.hrPositions(), api.hrBrigades(), api.hrShiftRules()])
      .then(([departments, positions, brigades, shifts]) => {
        if (active) setCatalogs({ departments: departments.rows || [], positions: positions.rows || [], brigades: brigades.rows || [], shifts: shifts.rows || [] });
      })
      .catch(() => {});
    return () => { active = false; };
  }, [section]);

  async function refresh() {
    setFilters((current) => ({ ...current }));
  }

  async function saveForm(event) {
    event.preventDefault();
    setError("");
    const body = Object.fromEntries(new FormData(event.currentTarget).entries());
    ["department_id", "position_id", "mes_brigade_id", "shift_rule_id", "user_id", "brigadier_user_id", "hr_department_id", "break_minutes", "id"].forEach((key) => {
      if (body[key] === "") delete body[key];
      else if (body[key] !== undefined) body[key] = Number(body[key]);
    });
    body.is_active = body.is_active === "on" || body.is_active === "true" || body.active === "on";
    body.night_shift = body.night_shift === "on" || body.night_shift === "true";
    if (form.kind === "shift") body.active = body.is_active;
    try {
      if (form.kind === "employee" && form.mode === "create") await api.hrCreateEmployee(body);
      if (form.kind === "employee" && form.mode === "edit") await api.hrUpdateEmployee(form.row.id, body);
      if (form.kind === "assign") await api.hrAssignEmployee(form.row.id, body);
      if (form.kind === "department") await api.hrSaveDepartment(body);
      if (form.kind === "position") await api.hrSavePosition({ ...body, profession_key: body.profession_key || "" });
      if (form.kind === "brigade") await api.hrSaveBrigade(body);
      if (form.kind === "shift") await api.hrSaveShift(body);
      if (form.kind === "face") await api.hrLinkFace(form.row.id, { ...body, confirm: true });
      setNotice(t("hr.saved"));
      setForm(null);
      if (card) setCard(await api.hrEmployee(card.id));
      await refresh();
    } catch (err) {
      setError(err?.message || t("hr.loadError"));
    }
  }

  const rows = data?.rows || [];
  const metrics = [
    ["employees", data?.employees], ["active", data?.active], ["inactive", data?.inactive], ["draft", data?.draft],
    ["departments", data?.departments], ["brigades", data?.brigades], ["faceLinked", data?.face_linked],
    ["faceMissing", data?.face_unlinked], ["pending", data?.pending], ["incomplete", data?.incomplete],
  ];

  return (
    <div className="min-h-full bg-slate-100 p-4 md:p-6">
      <PageHeader title={t("nav.hr")} subtitle={t("hr.subtitle")} />
      <nav className="mb-4 flex gap-2 overflow-x-auto">
        {LINKS.map(([path, key]) => (
          <NavLink key={key} to={path ? `/hr/${path}` : "/hr"} end={!path} className={({ isActive }) => `whitespace-nowrap rounded-full px-3 py-1.5 text-sm ${isActive ? "bg-slate-900 text-white" : "bg-white text-slate-700"}`}>
            {t(`nav.${key}`)}
          </NavLink>
        ))}
      </nav>
      {error ? <p className="mb-3 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p> : null}
      {notice ? <p className="mb-3 rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{notice}</p> : null}
      {loading ? <p className="text-sm text-slate-500">{t("common.loading")}</p> : null}

      {!loading && section === "dashboard" ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          {metrics.map(([key, value]) => (
            <Card key={key}><p className="text-xs text-slate-500">{t(`hr.metric.${key}`)}</p><p className="text-2xl font-black">{value ?? 0}</p></Card>
          ))}
        </div>
      ) : null}

      {!loading && section === "employees" ? (
        <Card>
          <div className="mb-3 flex flex-wrap gap-2">
            <input className={inputClass + " max-w-xs"} value={filters.q} placeholder={t("hr.search")} onChange={(event) => setFilters({ ...filters, q: event.target.value, page: 1 })} />
            <select className={inputClass + " max-w-[10rem]"} value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value, page: 1 })}>
              <option value="">{t("hr.col.status")}</option>
              {["DRAFT", "ACTIVE", "INACTIVE"].map((status) => <option key={status} value={status}>{t(`hr.status.${status}`)}</option>)}
            </select>
            <select className={inputClass + " max-w-[10rem]"} value={filters.face} onChange={(event) => setFilters({ ...filters, face: event.target.value, page: 1 })}>
              <option value="">{t("hr.col.face")}</option>
              <option value="linked">{t("hr.faceLinked")}</option>
              <option value="missing">{t("hr.faceMissing")}</option>
            </select>
            {canManage ? <button type="button" className="rounded-xl bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => setForm({ kind: "employee", mode: "create" })}>{t("hr.createEmployee")}</button> : null}
            <button type="button" className="rounded-xl border border-slate-200 px-3 py-2 text-sm" onClick={() => apiDownload(`/hr/employees/export?q=${encodeURIComponent(filters.q)}&status=${encodeURIComponent(filters.status)}`, "kadrlar.xlsx")}>{t("hr.export")}</button>
          </div>
          <Table
            empty={t("hr.noRows")}
            columns={[t("hr.photo"), t("hr.col.code"), t("hr.col.name"), t("hr.phone"), t("hr.col.department"), t("hr.col.position"), t("hr.brigade"), t("hr.col.shift"), t("hr.hired"), t("hr.col.status"), t("hr.col.face"), ""]}
            rows={rows.map((row) => [
              row.photo_url ? <img alt="" src={row.photo_url} className="h-10 w-10 rounded-full object-cover" /> : "—",
              row.employee_code, row.full_name, row.phone || "—", row.department || "—", row.position || row.job_title || "—", row.brigade || "—", row.shift || "—", row.hired_on || "—",
              t(`hr.status.${row.status}`) || row.status,
              row.face_linked ? t("hr.yes") : t("hr.no"),
              <button type="button" className="text-sky-700" onClick={async () => { setCard(await api.hrEmployee(row.id)); setTab("general"); }}>{t("hr.card")}</button>,
            ])}
          />
          <div className="mt-3 flex items-center gap-2 text-sm">
            <button type="button" disabled={filters.page <= 1} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>{t("hr.prev")}</button>
            <span>{filters.page} / {Math.max(1, Math.ceil((data?.total || 0) / 25))}</span>
            <button type="button" disabled={filters.page * 25 >= (data?.total || 0)} onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>{t("hr.next")}</button>
            <span>{t("hr.total")}: {data?.total || 0}</span>
          </div>
        </Card>
      ) : null}

      {!loading && section === "departments" ? (
        <Card title={t("hr.departments")}>
          {canManage ? <button type="button" className="mb-3 rounded-xl bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => setForm({ kind: "department", mode: "create" })}>{t("hr.add")}</button> : null}
          <Table empty={t("hr.noRows")} columns={[t("hr.code"), t("hr.col.name"), t("hr.kind"), t("hr.responsible"), t("hr.col.status"), ""]} rows={rows.map((row) => [row.code, row.name, row.kind, row.responsible_name || "—", row.is_active ? t("hr.activeFlag") : t("hr.status.INACTIVE"), canManage ? <button type="button" onClick={() => setForm({ kind: "department", mode: "edit", row })}>{t("hr.edit")}</button> : ""])} />
        </Card>
      ) : null}

      {!loading && section === "positions" ? (
        <Card title={t("nav.hrPositions")}>
          {canManage ? <button type="button" className="mb-3 rounded-xl bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => setForm({ kind: "position", mode: "create" })}>{t("hr.add")}</button> : null}
          <Table empty={t("hr.noRows")} columns={[t("hr.code"), t("hr.col.name"), t("hr.profession"), t("hr.description"), t("hr.col.status"), ""]} rows={rows.map((row) => [row.code, row.name, row.profession_key || "—", row.description || "—", row.is_active ? t("hr.activeFlag") : t("hr.status.INACTIVE"), canManage ? <button type="button" onClick={() => setForm({ kind: "position", mode: "edit", row })}>{t("hr.edit")}</button> : ""])} />
        </Card>
      ) : null}

      {!loading && section === "brigades" ? (
        <Card title={t("hr.brigades")}>
          {canManage ? <button type="button" className="mb-3 rounded-xl bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => setForm({ kind: "brigade", mode: "create" })}>{t("hr.add")}</button> : null}
          <Table empty={t("hr.noRows")} columns={[t("hr.col.name"), t("hr.brigadier"), t("hr.col.department"), t("hr.col.shift"), t("hr.workers"), t("hr.col.status"), ""]} rows={rows.map((row) => [row.name, row.brigadier || row.brigadier_user_id, row.department || "—", row.shift || "—", row.employees, row.is_active ? t("hr.activeFlag") : t("hr.status.INACTIVE"), canManage ? <button type="button" onClick={() => setForm({ kind: "brigade", mode: "edit", row })}>{t("hr.edit")}</button> : ""])} />
        </Card>
      ) : null}

      {!loading && section === "shifts" ? (
        <Card title={t("nav.hrShifts")}>
          {canManage ? <button type="button" className="mb-3 rounded-xl bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => setForm({ kind: "shift", mode: "create" })}>{t("hr.add")}</button> : null}
          <Table empty={t("hr.noRows")} columns={[t("hr.col.name"), t("hr.start"), t("hr.end"), t("hr.breakMinutes"), t("hr.weekdays"), t("hr.night"), t("hr.col.status")]} rows={rows.map((row) => [row.name, row.start_hhmm, row.end_hhmm, row.break_minutes, row.weekdays, row.night_shift ? t("hr.yes") : t("hr.no"), row.active ? t("hr.activeFlag") : t("hr.status.INACTIVE")])} />
        </Card>
      ) : null}

      {!loading && section === "devices" ? (
        <Card title={t("nav.hrDevices")}>
          <Table empty={t("hr.noRows")} columns={[t("hr.col.device"), t("hr.col.name"), "IP", t("hr.connection"), t("hr.lastContact"), t("hr.lastSync"), ""]} rows={rows.map((row) => [row.device_key, row.name, row.ip, row.connection_status || "—", row.last_contact_at || "—", row.last_sync_at || "—", <button type="button" className="text-sky-700" onClick={() => api.attendanceDeviceProbe(row.device_key).then(() => refresh()).catch((err) => setError(err?.message || t("hr.loadError")))}>{t("hr.probe")}</button>])} />
        </Card>
      ) : null}

      {!loading && section === "pending" ? (
        <Card title={t("nav.hrPending")}>
          <p className="mb-3 text-sm text-slate-500">{t("hr.notConfirmed")}</p>
          <Table empty={t("hr.noRows")} columns={[t("hr.col.person"), t("hr.col.name"), t("hr.col.device"), t("hr.col.status"), t("hr.suggestion")]} rows={rows.map((row) => [row.hikvision_employee_no, row.seen_name || "—", row.device_name || row.device_key || "—", row.status, row.suggested_name ? `${row.suggested_name} (${row.suggested_employee_id})` : "—"])} />
        </Card>
      ) : null}

      {!loading && section === "history" ? (
        <Card title={t("nav.hrHistory")}>
          <Table empty={t("hr.noRows")} columns={["ID", t("hr.col.name"), t("hr.col.status"), t("hr.userId")]} rows={rows.map((row) => [row.id, row.action, row.created_at, row.username])} />
        </Card>
      ) : null}

      {!loading && section === "settings" ? (
        <Card title={t("nav.hrSettings")}>
          <p className="text-sm text-slate-600">{t("hr.settingsText")}</p>
          {canManage ? <button type="button" className="mt-3 rounded-xl border border-slate-200 px-3 py-2 text-sm" onClick={() => api.hrRosterPreview().then((result) => setNotice(`${t("hr.total")}: ${result.total || result.counts_sum || 0}`)).catch((err) => setError(err?.message || t("hr.loadError")))}>{t("hr.preview")}</button> : null}
        </Card>
      ) : null}

      {card ? (
        <Modal title={`${t("hr.card")}: ${card.full_name}`} onClose={() => setCard(null)}>
          <div className="mb-3 flex flex-wrap gap-2">
            {["general", "workplace", "assignment", "shiftTab", "faceTab", "documents", "changes"].map((item) => (
              <button type="button" key={item} className={`rounded-full px-3 py-1 text-sm ${tab === item ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setTab(item)}>{t(`hr.${item}`)}</button>
            ))}
          </div>
          {tab === "general" ? <div className="space-y-1 text-sm"><p>{card.employee_code}</p><p>{card.phone || "—"}</p><p>{t("hr.hired")}: {card.hired_on || "—"}</p><p>{t("hr.col.status")}: {t(`hr.status.${card.status}`)}</p>{canManage ? <button type="button" className="text-sky-700" onClick={() => setForm({ kind: "employee", mode: "edit", row: card })}>{t("hr.edit")}</button> : null}{canManage && card.status !== "INACTIVE" ? <button type="button" className="ml-3 text-red-700" onClick={async () => { if (!window.confirm(t("hr.archiveConfirm"))) return; await api.hrArchiveEmployee(card.id); setCard(await api.hrEmployee(card.id)); refresh(); }}>{t("hr.archive")}</button> : null}</div> : null}
          {tab === "workplace" ? <p className="text-sm">{card.department || "—"} / {card.position || "—"} / {card.brigade || "—"} / {card.shift || "—"}</p> : null}
          {tab === "assignment" && canManage ? <button type="button" className="rounded-xl bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => setForm({ kind: "assign", row: card })}>{t("hr.edit")}</button> : null}
          {tab === "shiftTab" && canManage ? <button type="button" className="rounded-xl bg-slate-900 px-3 py-2 text-sm text-white" onClick={() => setForm({ kind: "assign", row: card })}>{t("hr.shiftTab")}</button> : null}
          {tab === "faceTab" ? (
            <div className="space-y-2 text-sm">
              {(card.devices || []).map((device) => <div key={device.id} className="flex justify-between gap-2"><span>{device.device_key} / {device.hikvision_employee_no} / {device.sync_status}</span>{canManage ? <button type="button" onClick={async () => { await api.hrUnlinkFace(device.id); setCard(await api.hrEmployee(card.id)); }}>{t("hr.unlink")}</button> : null}</div>)}
              {canManage ? <button type="button" className="rounded-xl bg-slate-900 px-3 py-2 text-white" onClick={() => setForm({ kind: "face", row: card })}>{t("hr.link")}</button> : null}
            </div>
          ) : null}
          {tab === "documents" ? <div className="text-sm"><p>{card.document_note || "—"}</p>{card.photo_url ? <img alt="" src={card.photo_url} className="mt-2 h-24 w-24 rounded-xl object-cover" /> : null}</div> : null}
          {tab === "changes" ? <Table empty={t("hr.noRows")} columns={[t("hr.hired"), t("hr.col.department"), t("hr.col.position"), t("hr.brigade"), t("hr.col.shift")]} rows={(card.assignments || []).map((item) => [item.valid_from + (item.valid_to ? `–${item.valid_to}` : ""), item.department_id || "—", item.position_id || "—", item.mes_brigade_id || "—", item.shift_rule_id || "—"])} /> : null}
        </Modal>
      ) : null}

      {form ? (
        <Modal title={t("hr.save")} onClose={() => setForm(null)}>
          <form className="grid gap-3" onSubmit={saveForm}>
            {form.row?.id && form.kind !== "employee" && form.kind !== "face" && form.kind !== "assign" ? <input type="hidden" name="id" value={form.row.id} /> : null}
            {form.kind === "employee" && form.mode === "create" ? <Field label={t("hr.col.code")}><input name="employee_code" required className={inputClass} /></Field> : null}
            {form.kind === "employee" ? <Field label={t("hr.col.name")}><input name="full_name" required={form.mode === "create"} defaultValue={form.row?.full_name || ""} className={inputClass} /></Field> : null}
            {form.kind === "employee" ? <><Field label={t("hr.phone")}><input name="phone" defaultValue={form.row?.phone || ""} className={inputClass} /></Field><Field label={t("hr.hired")}><input name="hired_on" defaultValue={form.row?.hired_on || ""} className={inputClass} /></Field><Field label={t("hr.photo")}><input name="photo_url" defaultValue={form.row?.photo_url || ""} className={inputClass} /></Field><Field label={t("hr.documents")}><input name="document_note" defaultValue={form.row?.document_note || ""} className={inputClass} /></Field><Field label={t("hr.userId")}><input name="user_id" defaultValue={form.row?.user_id || ""} className={inputClass} /></Field><Field label={t("hr.col.status")}><select name="status" defaultValue={form.row?.status || "DRAFT"} className={inputClass}>{["DRAFT", "ACTIVE", "INACTIVE"].map((status) => <option key={status}>{status}</option>)}</select></Field></> : null}
            {form.kind === "assign" ? <><input type="hidden" name="valid_from" value={new Date().toISOString().slice(0, 10)} /><Field label={t("hr.col.department")}><select name="department_id" defaultValue={form.row.department_id || ""} className={inputClass}><option value="" />{catalogs.departments.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field><Field label={t("hr.col.position")}><select name="position_id" defaultValue={form.row.position_id || ""} className={inputClass}><option value="" />{catalogs.positions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field><Field label={t("hr.brigade")}><select name="mes_brigade_id" defaultValue={form.row.mes_brigade_id || ""} className={inputClass}><option value="" />{catalogs.brigades.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field><Field label={t("hr.col.shift")}><select name="shift_rule_id" defaultValue={form.row.shift_rule_id || ""} className={inputClass}><option value="" />{catalogs.shifts.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field></> : null}
            {form.kind === "department" ? <><Field label={t("hr.code")}><input name="code" required={form.mode === "create"} defaultValue={form.row?.code || ""} className={inputClass} /></Field><Field label={t("hr.col.name")}><input name="name" required defaultValue={form.row?.name || ""} className={inputClass} /></Field><Field label={t("hr.kind")}><select name="kind" defaultValue={form.row?.kind || "DEPARTMENT"} className={inputClass}><option>DEPARTMENT</option><option>BRIGADE</option></select></Field><Field label={t("hr.responsible")}><input name="responsible_name" defaultValue={form.row?.responsible_name || ""} className={inputClass} /></Field><label className="text-sm"><input type="checkbox" name="is_active" defaultChecked={form.row?.is_active !== false} /> {t("hr.activeFlag")}</label></> : null}
            {form.kind === "position" ? <><Field label={t("hr.code")}><input name="code" required={form.mode === "create"} defaultValue={form.row?.code || ""} className={inputClass} /></Field><Field label={t("hr.col.name")}><input name="name" required defaultValue={form.row?.name || ""} className={inputClass} /></Field><Field label={t("hr.profession")}><input name="profession_key" defaultValue={form.row?.profession_key || ""} className={inputClass} /></Field><Field label={t("hr.description")}><input name="description" defaultValue={form.row?.description || ""} className={inputClass} /></Field><label className="text-sm"><input type="checkbox" name="is_active" defaultChecked={form.row?.is_active !== false} /> {t("hr.activeFlag")}</label></> : null}
            {form.kind === "brigade" ? <><Field label={t("hr.col.name")}><input name="name" required defaultValue={form.row?.name || ""} className={inputClass} /></Field><Field label={t("hr.brigadier")}><input name="brigadier_user_id" required defaultValue={form.row?.brigadier_user_id || ""} className={inputClass} /></Field><Field label={t("hr.col.department")}><select name="hr_department_id" defaultValue={form.row?.hr_department_id || ""} className={inputClass}><option value="" />{catalogs.departments.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field><Field label={t("hr.col.shift")}><select name="shift_rule_id" defaultValue={form.row?.shift_rule_id || ""} className={inputClass}><option value="" />{catalogs.shifts.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field></> : null}
            {form.kind === "shift" ? <><Field label={t("hr.col.name")}><input name="name" required className={inputClass} /></Field><Field label={t("hr.start")}><input name="start_hhmm" required placeholder="08:00" className={inputClass} /></Field><Field label={t("hr.end")}><input name="end_hhmm" required placeholder="17:00" className={inputClass} /></Field><Field label={t("hr.breakMinutes")}><input name="break_minutes" defaultValue="60" className={inputClass} /></Field><Field label={t("hr.weekdays")}><input name="weekdays" defaultValue="1,2,3,4,5" className={inputClass} /></Field><label className="text-sm"><input type="checkbox" name="night_shift" /> {t("hr.night")}</label></> : null}
            {form.kind === "face" ? <><Field label={t("hr.col.device")}><input name="device_key" required className={inputClass} /></Field><Field label={t("hr.col.person")}><input name="hikvision_employee_no" required className={inputClass} /></Field><p className="text-sm text-slate-500">{t("hr.confirmLink")}</p></> : null}
            <div className="flex gap-2"><button className="rounded-xl bg-slate-900 px-3 py-2 text-sm text-white" type="submit">{t("hr.save")}</button><button type="button" className="rounded-xl border px-3 py-2 text-sm" onClick={() => setForm(null)}>{t("hr.cancel")}</button></div>
          </form>
        </Modal>
      ) : null}
    </div>
  );
}
