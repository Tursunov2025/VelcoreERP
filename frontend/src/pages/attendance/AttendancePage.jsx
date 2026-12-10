import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";
import { loadAttendanceSections } from "./loadAttendance";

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
  const [loaded, setLoaded] = useState(false);
  const [timesheetError, setTimesheetError] = useState("");
  const [users, setUsers] = useState([]);
  const [error, setError] = useState("");
  const [link, setLink] = useState({ user_id: "", hikvision_employee_no: "" });
  const [tokenStatus, setTokenStatus] = useState(null);
  const [revealedToken, setRevealedToken] = useState("");
  const [tokenMessage, setTokenMessage] = useState("");
  const [deviceForms, setDeviceForms] = useState([]);
  const [deviceMessage, setDeviceMessage] = useState("");
  const month = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Tashkent", year: "numeric", month: "2-digit" }).format(new Date());

  useEffect(() => {
    let cancelled = false;
    setLoaded(false);
    loadAttendanceSections(api, month)
      .then((payload) => {
        if (!cancelled) {
          setData(payload.data);
          setTimesheetError(payload.timesheetError);
          setError("");
          setLoaded(true);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err?.message || t("attendance.loadError"));
          setLoaded(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [month, t]);

  useEffect(() => {
    if (!canManage) return;
    api.attendanceErpUsers().then((payload) => setUsers(payload.users || [])).catch(() => setUsers([]));
    api.attendanceAgentTokenStatus().then(setTokenStatus).catch(() => setTokenStatus(null));
    api.attendanceDeviceSettings().then((payload) => setDeviceForms(payload.devices || [])).catch(() => setDeviceForms([]));
  }, [canManage]);

  function patchDevice(deviceKey, field, value) {
    setDeviceForms((current) => current.map((item) => (item.device_key === deviceKey ? { ...item, [field]: value } : item)));
  }

  async function saveDevice(device) {
    setDeviceMessage("");
    try {
      const saved = await api.attendanceDeviceSave(device.device_key, {
        name: device.name || "",
        role: device.role,
        ip: device.ip,
        port: Number(device.port) || 80,
        protocol: device.protocol,
        username: device.username || "",
        password: device.password || "",
        probe_path: device.probe_path,
        enabled: Boolean(device.enabled),
        sync_interval_seconds: Number(device.sync_interval_seconds) || 60,
      });
      setDeviceForms((current) => current.map((item) => (item.device_key === device.device_key ? { ...item, ...saved, username: device.username || "", password: "" } : item)));
      const status = await api.attendanceStatus();
      setData((current) => ({ ...current, status }));
      setDeviceMessage(t("attendance.deviceSaved"));
    } catch (err) {
      setDeviceMessage(err.message || t("attendance.empty"));
    }
  }

  async function probeDevice(device) {
    setDeviceMessage("");
    try {
      const saved = await api.attendanceDeviceProbe(device.device_key);
      setDeviceForms((current) => current.map((item) => (item.device_key === device.device_key ? { ...item, ...saved, password: "" } : item)));
      const status = await api.attendanceStatus();
      setData((current) => ({ ...current, status }));
    } catch (err) {
      setDeviceMessage(err.message || t("attendance.empty"));
    }
  }

  async function changeToken(action) {
    setTokenMessage("");
    try {
      const payload = action === "rotate"
        ? await api.attendanceAgentTokenRotate()
        : action === "revoke"
          ? await api.attendanceAgentTokenDelete()
          : await api.attendanceAgentTokenCreate();
      setRevealedToken(payload.token || "");
      const status = { ...payload };
      delete status.token;
      setTokenStatus(status);
    } catch (err) {
      setTokenMessage(err.message || t("attendance.empty"));
    }
  }

  async function copyToken() {
    if (!revealedToken) return;
    await navigator.clipboard.writeText(revealedToken);
    setTokenMessage(t("attendance.tokenCopied"));
  }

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
        <div className="space-y-3">
          {deviceMessage ? <p className="text-sm">{deviceMessage}</p> : null}
          {canManage ? (
            <div className="grid gap-3 md:grid-cols-2">
              {deviceForms.map((device) => (
                <Card key={device.device_key} title={device.name || device.device_key}>
                  <div className="grid gap-2 text-sm">
                    <label>{t("attendance.deviceName")}<input className="mt-1 w-full rounded border px-2 py-1" value={device.name || ""} onChange={(event) => patchDevice(device.device_key, "name", event.target.value)} /></label>
                    <label>{t("attendance.deviceRole")}
                      <select className="mt-1 w-full rounded border px-2 py-1" value={device.role} onChange={(event) => patchDevice(device.device_key, "role", event.target.value)}>
                        <option value="entry">{t("attendance.entry")}</option>
                        <option value="exit">{t("attendance.exit")}</option>
                      </select>
                    </label>
                    <label>{t("attendance.deviceIp")}<input className="mt-1 w-full rounded border px-2 py-1" value={device.ip || ""} onChange={(event) => patchDevice(device.device_key, "ip", event.target.value)} /></label>
                    <label>{t("attendance.devicePort")}<input type="number" className="mt-1 w-full rounded border px-2 py-1" value={device.port || 80} onChange={(event) => patchDevice(device.device_key, "port", event.target.value)} /></label>
                    <label>{t("attendance.deviceProtocol")}
                      <select className="mt-1 w-full rounded border px-2 py-1" value={device.protocol || "http"} onChange={(event) => patchDevice(device.device_key, "protocol", event.target.value)}>
                        <option value="http">HTTP</option>
                        <option value="https">HTTPS</option>
                      </select>
                    </label>
                    <label>{t("attendance.deviceLogin")}<input className="mt-1 w-full rounded border px-2 py-1" value={device.username || ""} autoComplete="off" onChange={(event) => patchDevice(device.device_key, "username", event.target.value)} /></label>
                    <label>{t("attendance.devicePassword")}<input type="password" className="mt-1 w-full rounded border px-2 py-1" value={device.password || ""} autoComplete="new-password" placeholder={device.password_configured ? t("attendance.devicePasswordKeep") : ""} onChange={(event) => patchDevice(device.device_key, "password", event.target.value)} /></label>
                    <label>{t("attendance.deviceProbePath")}<input className="mt-1 w-full rounded border px-2 py-1" value={device.probe_path || ""} onChange={(event) => patchDevice(device.device_key, "probe_path", event.target.value)} /></label>
                    <label>{t("attendance.deviceInterval")}<input type="number" className="mt-1 w-full rounded border px-2 py-1" value={device.sync_interval_seconds || 60} onChange={(event) => patchDevice(device.device_key, "sync_interval_seconds", event.target.value)} /></label>
                    <label className="flex items-center gap-2"><input type="checkbox" checked={Boolean(device.enabled)} onChange={(event) => patchDevice(device.device_key, "enabled", event.target.checked)} />{t("attendance.deviceEnabled")}</label>
                    <div>{t("attendance.deviceModel")}: {device.model || "—"}</div>
                    <div>{t("attendance.deviceFirmware")}: {device.firmware || "—"}</div>
                    <div>{t("attendance.deviceContact")}: {device.last_contact_at || "—"}</div>
                    <div>{t("attendance.deviceConnection")}: {device.connection_status || "—"}</div>
                    <div>{t("attendance.deviceSync")}: {device.sync_status || "—"}</div>
                    <div>{t("attendance.deviceError")}: {device.last_error || "—"}</div>
                    <div className="flex gap-2">
                      <button type="button" className="rounded bg-slate-900 px-3 py-1 text-white" onClick={() => saveDevice(device)}>{t("attendance.deviceSave")}</button>
                      <button type="button" className="rounded border px-3 py-1" onClick={() => probeDevice(device)}>{t("attendance.deviceProbe")}</button>
                    </div>
                  </div>
                </Card>
              ))}
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {devices.length === 0 ? <Empty text={t("attendance.empty")} /> : devices.map((device) => (
                <Card key={device.device_key} title={`${device.name || device.device_key} · ${device.ip}`}>
                  <dl className="grid grid-cols-2 gap-2 text-sm">
                    <dt>{t("attendance.deviceRole")}</dt><dd>{device.role}</dd>
                    <dt>{t("attendance.devicePort")}</dt><dd>{device.port || 80}</dd>
                    <dt>{t("attendance.deviceProtocol")}</dt><dd>{device.protocol || "http"}</dd>
                    <dt>{t("attendance.deviceConnection")}</dt><dd>{device.connection_status || "—"}</dd>
                    <dt>{t("attendance.deviceSync")}</dt><dd>{device.sync_status || device.last_status || "—"}</dd>
                    <dt>{t("attendance.deviceError")}</dt><dd className="break-all">{device.last_error || "—"}</dd>
                  </dl>
                </Card>
              ))}
            </div>
          )}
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
          {!loaded ? <Empty text={t("attendance.loading")} /> : error ? <p className="text-sm text-red-700">{error}</p> : punches.length === 0 ? <Empty text={t("attendance.empty")} /> : punches.map((person) => (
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
          {!loaded ? <Empty text={t("attendance.loading")} /> : error ? <p className="text-sm text-red-700">{error}</p> : events.length === 0 ? <Empty text={t("attendance.empty")} /> : (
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
          {timesheetError ? <p className="text-sm text-red-700">{t("attendance.timesheetError")}</p> : !loaded ? <Empty text={t("attendance.loading")} /> : sheet.length === 0 ? <Empty text={t("attendance.empty")} /> : sheet.map((person) => (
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
          <div className="mb-4 border-b pb-4 text-sm">
            <div className="font-semibold">{t("attendance.tokenTitle")}</div>
            {canManage ? (
              <div className="mt-2 space-y-2">
                <div>{tokenStatus?.configured ? t("attendance.tokenConfigured") : t("attendance.tokenMissing")}</div>
                <div>{t("attendance.tokenPrefix")}: {tokenStatus?.token_prefix || "—"}</div>
                <div>{t("attendance.tokenCreatedBy")}: {tokenStatus?.created_by || "—"}</div>
                <div>{t("attendance.tokenCreatedAt")}: {tokenStatus?.created_at || "—"}</div>
                <div>{t("attendance.tokenLastUsed")}: {tokenStatus?.last_used_at || "—"}</div>
                <div>{t("attendance.tokenRevokedAt")}: {tokenStatus?.revoked_at || "—"}</div>
                {tokenStatus?.legacy_env_configured ? <div>{t("attendance.tokenLegacy")}</div> : null}
                {revealedToken ? (
                  <div className="rounded-xl border border-amber-300 bg-amber-50 p-3">
                    <p>{t("attendance.tokenOnce")}</p>
                    <input readOnly value={revealedToken} className="mt-2 w-full rounded border px-2 py-1 font-mono" onFocus={(event) => event.target.select()} />
                    <button type="button" className="mt-2 rounded bg-slate-900 px-3 py-1 text-white" onClick={copyToken}>{t("attendance.tokenCopy")}</button>
                  </div>
                ) : null}
                {tokenMessage ? <div>{tokenMessage}</div> : null}
                <div className="flex flex-wrap gap-2">
                  {!(tokenStatus?.token_prefix && !tokenStatus?.revoked_at) ? (
                    <button type="button" className="rounded bg-slate-900 px-3 py-1 text-white" onClick={() => changeToken("create")}>{t("attendance.tokenCreate")}</button>
                  ) : null}
                  <button type="button" className="rounded border px-3 py-1" onClick={() => changeToken("rotate")}>{t("attendance.tokenRotate")}</button>
                  {tokenStatus?.token_prefix && !tokenStatus?.revoked_at ? (
                    <button type="button" className="rounded border px-3 py-1" onClick={() => changeToken("revoke")}>{t("attendance.tokenRevoke")}</button>
                  ) : null}
                </div>
              </div>
            ) : (
              <p className="mt-2 text-slate-500">{t("attendance.tokenForbidden")}</p>
            )}
          </div>
          {reports.length === 0 ? <Empty text={t("attendance.empty")} /> : reports.map((row) => {
            const details = row.details || {};
            const online = ["online", "running", "ok", "sync_disabled"].includes(row.status);
            return (
              <div key={row.device_key} className="border-t py-3 text-sm">
                <div className="font-semibold">{row.device_key} · {online ? "ONLINE" : "OFFLINE"} · {row.status}</div>
                <div>{row.role || "—"} · {row.host || "—"} · {row.reported_at || "—"}</div>
                <div>Navbat: {details.queue_events ?? "—"} · Serial: {details.last_serial ?? "—"} · Xato: {row.last_error || "—"}</div>
              </div>
            );
          })}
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
