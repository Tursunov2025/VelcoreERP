import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { api } from "../../api/client";
import PageHeader from "../../components/ui/PageHeader";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";

const LINKS = [
  ["", "hrDashboard"],
  ["employees", "hrEmployees"],
  ["pending", "hrPending"],
  ["departments", "hrDepartments"],
  ["positions", "hrPositions"],
  ["brigades", "hrBrigades"],
  ["shifts", "hrShifts"],
  ["attendance", "hrAttendance"],
  ["corrections", "hrCorrections"],
  ["kpi", "hrKpi"],
  ["reports", "hrReports"],
  ["import", "hrImport"],
  ["settings", "hrSettings"],
];

function sectionOf(pathname) {
  const parts = pathname.split("/").filter(Boolean);
  return parts[1] || "dashboard";
}

function Card({ title, children }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      {title ? <h2 className="mb-3 text-base font-bold">{title}</h2> : null}
      {children}
    </section>
  );
}

function Table({ columns, rows }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-sm">
        <thead className="text-xs uppercase text-slate-500">
          <tr>{columns.map((column) => <th key={column} className="px-2 py-2">{column}</th>)}</tr>
        </thead>
        <tbody>
          {rows}
        </tbody>
      </table>
    </div>
  );
}

export default function HrPage() {
  const { pathname } = useLocation();
  const section = sectionOf(pathname);
  const { t } = useLocale();
  const { isAdmin, hasPermission } = useAuth();
  const canManage = isAdmin || hasPermission("hr_manage");
  const canApprove = isAdmin || hasPermission("hr_approve");
  const [error, setError] = useState("");
  const [data, setData] = useState(null);
  const [selected, setSelected] = useState(null);
  const [day, setDay] = useState("");
  const [picked, setPicked] = useState({});

  useEffect(() => {
    let cancelled = false;
    setError("");
    setData(null);
    const load = async () => {
      if (section === "dashboard" || section === "reports") return api.hrDashboard(day);
      if (section === "employees") return api.hrEmployees();
      if (section === "brigades" || section === "departments") return api.hrDepartments();
      if (section === "pending") return api.hrPending();
      if (section === "positions") return api.hrPositions();
      if (section === "kpi") return api.hrKpiDefinitions();
      if (section === "attendance") return api.hrAttendance(day ? { work_date: day } : {});
      if (section === "corrections") return api.hrCorrections();
      if (section === "import") return canManage ? api.hrRosterPreview() : null;
      return null;
    };
    load()
      .then((result) => { if (!cancelled) setData(result); })
      .catch((reason) => { if (!cancelled) setError(reason?.message || t("hr.loadError")); });
    return () => { cancelled = true; };
  }, [section, day, t, canManage]);

  async function openEmployee(id) {
    setError("");
    try {
      setSelected(await api.hrEmployee(id));
    } catch (reason) {
      setError(reason?.message || t("hr.loadError"));
    }
  }

  async function applyImport() {
    const decisions = Object.entries(picked).filter(([, action]) => action).map(([employee_code, action]) => ({ employee_code, action }));
    try {
      const result = await api.hrRosterApply({ decisions });
      setData(await api.hrRosterPreview());
      setPicked({});
      setError(t("hr.created", { count: result.created }));
    } catch (reason) {
      setError(reason?.message || t("hr.loadError"));
    }
  }

  const status = (code) => t(`hr.status.${code}`) || code;
  const rows = data?.rows || data?.attendance?.rows || [];

  return (
    <div className="space-y-4">
      <PageHeader title={t("hr.title")} subtitle={t("hr.subtitle")} />
      <nav className="flex gap-2 overflow-x-auto pb-1">
        {LINKS.filter(([path]) => path !== "import" || canManage).map(([path, key]) => (
          <NavLink
            key={key}
            to={path ? `/hr/${path}` : "/hr"}
            end={path === ""}
            className={({ isActive }) => `shrink-0 rounded-full px-3 py-2 text-sm ${isActive ? "bg-slate-900 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"}`}
          >
            {t(`nav.${key}`)}
          </NavLink>
        ))}
      </nav>
      {error ? <p className="rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-800">{error}</p> : null}

      {section === "dashboard" || section === "reports" ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {[
            ["employees", data?.employees],
            ["active", data?.active],
            ["pending", data?.pending],
            ["expected", data?.attendance?.expected],
            ["present", data?.attendance?.present],
            ["late", data?.attendance?.late],
            ["absent", data?.attendance?.absent],
            ["percent", data?.attendance?.attendance_percent],
          ].map(([key, value]) => (
            <Card key={key} title={t(`hr.metric.${key}`)}><p className="text-3xl font-black">{value ?? "—"}</p></Card>
          ))}
        </div>
      ) : null}
      {section === "dashboard" && data?.attendance ? (
        <Card title={t("hr.metric.percent")}>
          {["present", "late", "absent", "excused"].map((key) => {
            const value = Number(data.attendance[key] || 0);
            const total = Math.max(1, Number(data.attendance.expected || 0) + Number(data.attendance.excused || 0));
            return (
              <div key={key} className="mb-2">
                <div className="mb-1 flex justify-between text-xs text-slate-500"><span>{t(`hr.metric.${key}`)}</span><span>{value}</span></div>
                <div className="h-2 rounded-full bg-slate-100"><div className="h-2 rounded-full bg-slate-900" style={{ width: `${Math.min(100, Math.round(100 * value / total))}%` }} /></div>
              </div>
            );
          })}
        </Card>
      ) : null}

      {section === "employees" ? (
        <Card title={t("nav.hrEmployees")}>
          <Table
            columns={[t("hr.col.code"), t("hr.col.name"), t("hr.col.department"), t("hr.col.position"), t("hr.col.shift"), t("hr.col.face"), t("hr.col.status")]}
            rows={(data?.rows || []).map((row) => (
              <tr key={row.id} className="cursor-pointer border-t border-slate-100" onClick={() => openEmployee(row.id)}>
                <td className="px-2 py-2">{row.employee_code}</td>
                <td className="px-2 py-2">{row.full_name}</td>
                <td className="px-2 py-2">{row.department}</td>
                <td className="px-2 py-2">{row.position}</td>
                <td className="px-2 py-2">{row.shift}</td>
                <td className="px-2 py-2">{row.face_linked ? t("hr.yes") : t("hr.no")}</td>
                <td className="px-2 py-2">{status(row.status)}</td>
              </tr>
            ))}
          />
        </Card>
      ) : null}

      {selected ? (
        <Card title={selected.full_name}>
          <p className="text-sm text-slate-600">{t("hr.cardHint")}</p>
          <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
            <div><dt className="text-slate-500">{t("hr.col.code")}</dt><dd>{selected.employee_code}</dd></div>
            <div><dt className="text-slate-500">{t("hr.jobTitle")}</dt><dd>{selected.job_title || "—"}</dd></div>
            <div><dt className="text-slate-500">{t("hr.loginRole")}</dt><dd>{selected.login_role || t("hr.noLogin")}</dd></div>
            <div><dt className="text-slate-500">{t("hr.col.position")}</dt><dd>{selected.position || "—"}</dd></div>
          </dl>
          <h3 className="mt-4 font-bold">{t("hr.history")}</h3>
          <ul className="mt-2 space-y-1 text-sm">
            {(selected.assignments || []).map((item) => (
              <li key={item.id}>{item.valid_from} — {item.valid_to || t("hr.open")} · {item.job_title || "—"} · {item.changed_by}</li>
            ))}
          </ul>
          <h3 className="mt-4 font-bold">{t("hr.audit")}</h3>
          <ul className="mt-2 space-y-1 text-sm">
            {(selected.audits || []).map((item, index) => (
              <li key={`${item.action}-${index}`}>{item.action} · {item.username}</li>
            ))}
          </ul>
        </Card>
      ) : null}

      {section === "pending" ? (
        <Card title={t("nav.hrPending")}>
          <Table
            columns={[t("hr.col.person"), t("hr.col.device"), t("hr.col.name"), t("hr.col.events"), t("hr.col.status")]}
            rows={rows.map((row) => (
              <tr key={row.id} className="border-t border-slate-100">
                <td className="px-2 py-2">{row.hikvision_employee_no}</td>
                <td className="px-2 py-2">{row.device_name || row.device_key}</td>
                <td className="px-2 py-2">{row.seen_name}</td>
                <td className="px-2 py-2">{row.event_count}</td>
                <td className="px-2 py-2">{status(row.status)}</td>
              </tr>
            ))}
          />
          {canManage ? <PendingForm t={t} onDone={() => api.hrPending().then(setData)} onError={setError} /> : null}
        </Card>
      ) : null}

      {section === "departments" ? (
        <Card title={t("nav.hrDepartments")}>
          <ul className="space-y-2 text-sm">
            {(data?.rows || []).map((row) => <li key={row.id}>{row.name} · {row.kind}</li>)}
          </ul>
        </Card>
      ) : null}

      {section === "positions" ? (
        <Card title={t("nav.hrPositions")}>
          <ul className="space-y-1 text-sm">
            {(data?.rows || []).map((row) => <li key={row.id}>{row.name} · {row.profession_key}</li>)}
          </ul>
        </Card>
      ) : null}

      {section === "kpi" ? (
        <Card title={t("nav.hrKpi")}>
          <p className="mb-3 text-sm text-slate-600">{t("hr.kpiHint")}</p>
          <ul className="space-y-1 text-sm">
            {(data?.rows || []).map((row, index) => (
              <li key={`${row.profession_key}-${row.name}-${index}`}>{row.profession_key} · {row.name} · {row.weight}% · {row.formula}</li>
            ))}
          </ul>
        </Card>
      ) : null}

      {section === "brigades" ? (
        <Card title={t("nav.hrBrigades")}>
          <ul className="space-y-2 text-sm">
            {(data?.rows || []).filter((row) => row.kind === "BRIGADE").map((row) => (
              <li key={row.id}>{row.name}</li>
            ))}
          </ul>
          <p className="mt-3 text-sm text-slate-600">{t("hr.brigadeHint")}</p>
        </Card>
      ) : null}

      {section === "attendance" ? (
        <Card title={t("nav.hrAttendance")}>
          <input className="mb-3 rounded-xl border border-slate-200 px-3 py-2" type="date" value={day} onChange={(event) => setDay(event.target.value)} />
          <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Metric label={t("hr.metric.percent")} value={data?.attendance_percent} />
            <Metric label={t("hr.metric.present")} value={data?.present} />
            <Metric label={t("hr.metric.late")} value={data?.late} />
            <Metric label={t("hr.metric.absent")} value={data?.absent} />
          </div>
          <Table
            columns={[t("hr.col.name"), t("hr.col.department"), t("hr.col.shift"), t("hr.col.status")]}
            rows={(data?.rows || []).map((row) => (
              <tr key={row.employee_id} className="border-t border-slate-100">
                <td className="px-2 py-2">{row.full_name}</td>
                <td className="px-2 py-2">{row.department}</td>
                <td className="px-2 py-2">{row.shift}</td>
                <td className="px-2 py-2">{status(row.status)}</td>
              </tr>
            ))}
          />
        </Card>
      ) : null}

      {section === "corrections" ? (
        <Card title={t("nav.hrCorrections")}>
          <ul className="space-y-2 text-sm">
            {(data?.rows || []).map((row) => (
              <li key={row.id} className="flex flex-wrap items-center gap-2">
                <span>#{row.id} · {row.work_date} · {row.reason} · {status(row.status)}</span>
                {canApprove && row.status === "PENDING" ? (
                  <>
                    <button className="rounded-full bg-slate-900 px-3 py-1 text-white" type="button" onClick={() => api.hrReviewCorrection(row.id, true).then(() => api.hrCorrections().then(setData))}>{t("hr.approve")}</button>
                    <button className="rounded-full bg-white px-3 py-1 ring-1 ring-slate-200" type="button" onClick={() => api.hrReviewCorrection(row.id, false).then(() => api.hrCorrections().then(setData))}>{t("hr.reject")}</button>
                  </>
                ) : null}
              </li>
            ))}
          </ul>
        </Card>
      ) : null}

      {section === "import" && canManage ? (
        <Card title={t("hr.import")}>
          <p className="mb-3 text-sm">{t("hr.importHint")} {data?.total ?? "—"}</p>
          <button className="rounded-full bg-slate-900 px-4 py-2 text-sm text-white" type="button" onClick={applyImport}>{t("hr.apply")}</button>
          <ul className="mt-3 space-y-2 text-sm">
            {(data?.rows || []).map((row, index) => (
              <li key={`${row.employee_code}-${index}`} className="flex flex-wrap items-center gap-2">
                <span>{row.employee_code} · {row.full_name} · {row.department_name} · {status(row.status)}</span>
                {row.status === "NEW" ? (
                  <input type="checkbox" checked={picked[row.employee_code] === "create"} onChange={(event) => setPicked((current) => ({ ...current, [row.employee_code]: event.target.checked ? "create" : "" }))} />
                ) : null}
              </li>
            ))}
          </ul>
        </Card>
      ) : null}

      {section === "shifts" && canManage ? <ShiftForm t={t} onError={setError} /> : null}
      {section === "settings" ? <Card title={t("nav.hrSettings")}><p className="text-sm text-slate-600">{t("hr.settingsText")}</p></Card> : null}
    </div>
  );
}

function Metric({ label, value }) {
  return <div className="rounded-xl bg-slate-50 p-3"><p className="text-xs text-slate-500">{label}</p><p className="text-xl font-black">{value ?? "—"}</p></div>;
}

function PendingForm({ t, onDone, onError }) {
  const [form, setForm] = useState({ id: "", full_name: "", phone: "", job_title: "" });
  return (
    <form
      className="mt-4 grid gap-2 sm:grid-cols-2"
      onSubmit={(event) => {
        event.preventDefault();
        api.hrPendingUpdate(form.id, { status: "ACTIVE", full_name: form.full_name, phone: form.phone, job_title: form.job_title })
          .then(onDone)
          .catch((reason) => onError(reason?.message || t("hr.loadError")));
      }}
    >
      <input className="rounded-xl border px-3 py-2" placeholder={t("hr.pendingId")} value={form.id} onChange={(event) => setForm({ ...form, id: event.target.value })} />
      <input className="rounded-xl border px-3 py-2" placeholder={t("hr.col.name")} value={form.full_name} onChange={(event) => setForm({ ...form, full_name: event.target.value })} />
      <input className="rounded-xl border px-3 py-2" placeholder={t("hr.phone")} value={form.phone} onChange={(event) => setForm({ ...form, phone: event.target.value })} />
      <input className="rounded-xl border px-3 py-2" placeholder={t("hr.jobTitle")} value={form.job_title} onChange={(event) => setForm({ ...form, job_title: event.target.value })} />
      <button className="rounded-full bg-slate-900 px-4 py-2 text-white" type="submit">{t("hr.activate")}</button>
    </form>
  );
}

function ShiftForm({ t, onError }) {
  const [form, setForm] = useState({ name: "", start_hhmm: "08:00", end_hhmm: "17:00", night_shift: false, grace_minutes: 0 });
  return (
    <Card title={t("nav.hrShifts")}>
      <form
        className="grid gap-2 sm:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault();
          api.hrSaveShift({ ...form, grace_minutes: Number(form.grace_minutes) || 0 }).catch((reason) => onError(reason?.message || t("hr.loadError")));
        }}
      >
        <input className="rounded-xl border px-3 py-2" placeholder={t("hr.shiftName")} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} />
        <input className="rounded-xl border px-3 py-2" value={form.start_hhmm} onChange={(event) => setForm({ ...form, start_hhmm: event.target.value })} />
        <input className="rounded-xl border px-3 py-2" value={form.end_hhmm} onChange={(event) => setForm({ ...form, end_hhmm: event.target.value })} />
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.night_shift} onChange={(event) => setForm({ ...form, night_shift: event.target.checked })} />{t("hr.night")}</label>
        <button className="rounded-full bg-slate-900 px-4 py-2 text-white" type="submit">{t("common.save")}</button>
      </form>
    </Card>
  );
}
