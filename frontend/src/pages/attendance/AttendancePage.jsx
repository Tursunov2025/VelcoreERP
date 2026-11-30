import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";

const sections = ["devices", "employees", "today", "events", "exceptions", "timesheet", "agent", "reviews"];

function Card({ title, children }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="text-base font-bold">{title}</h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Empty({ text }) {
  return <p className="text-sm text-slate-500">{text}</p>;
}

function directionLabel(value, t) {
  if (value === "in") return t("attendance.entry");
  if (value === "out") return t("attendance.exit");
  return value || "—";
}

export default function AttendancePage() {
  const { t } = useLocale();
  const { isAdmin, hasPermission } = useAuth();
  const canManage = isAdmin || hasPermission("attendance_manage");
  const [section, setSection] = useState("devices");
  const [data, setData] = useState({});
  const [users, setUsers] = useState([]);
  const [error, setError] = useState("");
  const [link, setLink] = useState({ user_id: "", hikvision_employee_no: "" });
  const month = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Tashkent", year: "numeric", month: "2-digit" }).format(new Date());

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      api.attendanceStatus(),
      api.attendanceEmployees(),
      api.attendanceToday(),
      api.attendanceEvents(),
      api.attendanceExceptions(),
      api.attendanceTimesheet(month),
      api.attendanceAgent(),
      api.attendanceReviews(),
    ])
      .then(([status, employees, today, events, exceptions, timesheet, agent, reviews]) => {
        if (!cancelled) {
          setData({ status, employees, today, events, exceptions, timesheet, agent, reviews });
          setError("");
        }
      })
      .catch(() => {
        if (!cancelled) setError(t("attendance.empty"));
      });
    return () => {
      cancelled = true;
    };
  }, [month, t]);

  useEffect(() => {
    if (!canManage) return;
    api.attendanceErpUsers().then((payload) => setUsers(payload.users || [])).catch(() => setUsers([]));
  }, [canManage]);

  async function saveLink(event) {
    event.preventDefault();
    await api.attendanceLink({ user_id: Number(link.user_id), hikvision_employee_no: link.hikvision_employee_no });
    const employees = await api.attendanceEmployees();
    setData((current) => ({ ...current, employees }));
  }

  const devices = data.status?.devices || [];
  const employees = data.employees?.employees || [];
  const punches = data.today?.people || [];
  const events = data.events?.events || [];
  const late = data.exceptions?.late || [];
  const absent = data.exceptions?.absent || [];
  const sheet = data.timesheet?.employees || [];
  const reports = data.agent?.reports || [];
  const reviews = data.reviews?.reviews || [];

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4 md:p-6">
      <header>
        <h1 className="text-2xl font-bold">{t("attendance.title")}</h1>
        <p className="mt-1 text-sm text-slate-600">{t("attendance.subtitle")}</p>
      </header>
      <div className="flex gap-2 overflow-x-auto pb-1">
        {sections.map((item) => (
          <button
            key={item}
            type="button"
            onClick={() => setSection(item)}
            className={`min-h-11 shrink-0 rounded-full px-4 text-sm font-semibold ${section === item ? "bg-slate-900 text-white" : "bg-white text-slate-700"}`}
          >
            {t(`attendance.${item}`)}
          </button>
        ))}
      </div>
      {error ? <p className="text-sm text-red-700">{error}</p> : null}

      {section === "devices" ? (
        <div className="grid gap-3 md:grid-cols-2">
          {devices.length === 0 ? <Empty text={t("attendance.empty")} /> : devices.map((device) => (
            <Card key={device.device_key} title={`${device.role === "entry" ? t("attendance.entry") : t("attendance.exit")} · ${device.ip}`}>
              <dl className="grid grid-cols-2 gap-2 text-sm">
                <dt>ID</dt><dd>{device.device_key}</dd>
                <dt>Auth</dt><dd>{device.auth_state}</dd>
                <dt>Sync</dt><dd>{device.last_status}</dd>
                <dt>Error</dt><dd className="break-all">{device.last_error || "—"}</dd>
              </dl>
            </Card>
          ))}
        </div>
      ) : null}

      {section === "employees" ? (
        <Card title={t("attendance.employees")}>
          {employees.length === 0 ? <Empty text={t("attendance.empty")} /> : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-left text-sm">
                <tbody>
                  {employees.map((person) => (
                    <tr key={person.hikvision_employee_no} className="border-t">
                      <td className="py-3 pr-3 font-semibold">{person.name || person.hikvision_employee_no}</td>
                      <td className="pr-3">{person.hikvision_employee_no}</td>
                      <td className="pr-3">{person.link_status === "linked" ? person.user_id : t("attendance.needsReview")}</td>
                      <td>{person.profile_photo_stored ? person.profile_photo_sha : t("attendance.photoOff")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {canManage ? (
            <form onSubmit={saveLink} className="mt-4 grid gap-2 md:grid-cols-[1fr_1fr_auto]">
              <select className="min-h-11 rounded-xl border px-3" value={link.user_id} onChange={(event) => setLink({ ...link, user_id: event.target.value })}>
                <option value="">{t("attendance.link")}</option>
                {users.map((user) => <option key={user.id} value={user.id}>{user.full_name || user.username} · {user.employee_id}</option>)}
              </select>
              <input className="min-h-11 rounded-xl border px-3" value={link.hikvision_employee_no} onChange={(event) => setLink({ ...link, hikvision_employee_no: event.target.value })} placeholder="Hikvision ID" />
              <button className="min-h-11 rounded-xl bg-slate-900 px-4 text-white" type="submit">{t("attendance.link")}</button>
            </form>
          ) : null}
        </Card>
      ) : null}

      {section === "today" ? (
        <Card title={t("attendance.today")}>
          {punches.length === 0 ? <Empty text={t("attendance.empty")} /> : punches.map((person) => (
            <div key={person.hikvision_employee_no} className="border-t py-3 text-sm">
              <div className="font-semibold">{person.hikvision_employee_no}</div>
              {(person.punches || []).map((punch) => (
                <div key={punch.id} className="mt-1">{punch.time} · {directionLabel(punch.direction, t)} · {punch.device_ip} · {punch.serial_no}</div>
              ))}
            </div>
          ))}
        </Card>
      ) : null}

      {section === "events" ? (
        <Card title={t("attendance.events")}>
          {events.length === 0 ? <Empty text={t("attendance.empty")} /> : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-left text-sm">
                <tbody>
                  {events.map((row) => (
                    <tr key={row.id} className="border-t">
                      <td className="py-2 pr-3">{row.time}</td>
                      <td className="pr-3">{row.hikvision_employee_no}</td>
                      <td className="pr-3">{directionLabel(row.direction, t)}</td>
                      <td className="pr-3">{row.device_ip}</td>
                      <td className="pr-3">{row.serial_no}</td>
                      <td className="pr-3">{row.verification_kind}</td>
                      <td>{row.review_flag || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      ) : null}

      {section === "exceptions" ? (
        <div className="grid gap-3 md:grid-cols-2">
          <Card title={t("attendance.exceptions")}>
            {late.length === 0 ? <Empty text={t("attendance.empty")} /> : late.map((row) => (
              <p key={row.hikvision_employee_no} className="text-sm">{row.hikvision_employee_no} · {row.late_minutes} min</p>
            ))}
          </Card>
          <Card title={t("attendance.exceptions")}>
            {absent.length === 0 ? <Empty text={t("attendance.empty")} /> : absent.map((row) => (
              <p key={row.hikvision_employee_no} className="text-sm">{row.hikvision_employee_no}</p>
            ))}
          </Card>
        </div>
      ) : null}

      {section === "timesheet" ? (
        <Card title={t("attendance.timesheet")}>
          {sheet.length === 0 ? <Empty text={t("attendance.empty")} /> : sheet.map((person) => (
            <div key={person.hikvision_employee_no} className="border-t py-3 text-sm">
              <div className="font-semibold">{person.hikvision_employee_no}</div>
              {Object.entries(person.days).map(([day, rows]) => (
                <div key={day} className="mt-1">{day}: {rows.map((row) => `${row.time.slice(11, 16)} ${directionLabel(row.direction, t)}`).join(", ")}</div>
              ))}
            </div>
          ))}
        </Card>
      ) : null}

      {section === "agent" ? (
        <Card title={t("attendance.agent")}>
          {reports.length === 0 ? <Empty text={t("attendance.empty")} /> : reports.map((row) => (
            <p key={row.device_key} className="text-sm">{row.device_key} · {row.host} · {row.status} · {row.last_error || "—"} · {row.reported_at || "—"}</p>
          ))}
        </Card>
      ) : null}

      {section === "reviews" ? (
        <Card title={t("attendance.reviews")}>
          {reviews.length === 0 ? <Empty text={t("attendance.empty")} /> : reviews.map((row) => (
            <p key={row.id} className="border-t py-2 text-sm">{row.created_at} · {row.actor} · {row.action} · {row.details}</p>
          ))}
        </Card>
      ) : null}
    </div>
  );
}
