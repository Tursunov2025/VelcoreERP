import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../../api/client";
import ErrorAlert from "../../components/ui/ErrorAlert";
import LoadingSpinner from "../../components/ui/LoadingSpinner";
import PageHeader from "../../components/ui/PageHeader";
import Toast from "../../components/ui/Toast";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";
import {
  INVENTORY_REASONS,
  duplicateProfileRows,
  inventoryErrorMessage,
  lineVariance,
  profileRowMeters,
  profileTotal,
} from "./inventoryCount";
import { StatusBadge } from "./MaterialsInventoryPage";

function materialTypeLabel(type, t) {
  const key = `materials.inventory.materialType.${type}`;
  const label = t(key);
  return label === key ? (type || "—") : label;
}

function emptyProfileRow() {
  return { length_m: "", piece_count: "", warehouse_name: "", location_code: "", lot_number: "", notes: "" };
}

function draftFromLine(line) {
  if ((line.material_type || "").toUpperCase() === "PROFILE") {
    const saved = line.counted_profile_lots || [];
    return {
      zeroStock: line.counted_quantity === 0 && saved.length === 0,
      rows: saved.length ? saved.map((row) => ({ ...row })) : [emptyProfileRow()],
      reason_code: line.reason_code || "",
      notes: line.notes || "",
      version: line.version,
    };
  }
  return {
    counted_quantity: line.counted_quantity == null ? "" : String(line.counted_quantity),
    reason_code: line.reason_code || "",
    notes: line.notes || "",
    version: line.version,
  };
}

function Money({ value, formatNumber }) {
  if (value == null) return "—";
  const tone = value < 0 ? "text-rose-700" : value > 0 ? "text-emerald-700" : "";
  return <span className={tone}>{formatNumber(value)}</span>;
}

export default function MaterialsInventoryDetailPage() {
  const { inventoryId } = useParams();
  const { hasPermission, isAdmin } = useAuth();
  const { t, formatDateTime, formatNumber } = useLocale();
  const canView = isAdmin || hasPermission("materials_view");
  const canEdit = isAdmin || hasPermission("materials_edit");
  const [doc, setDoc] = useState(null);
  const [drafts, setDrafts] = useState({});
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [toastType, setToastType] = useState("success");
  const [savingId, setSavingId] = useState(null);
  const [busyAction, setBusyAction] = useState("");
  const [confirm, setConfirm] = useState("");
  const [reloadWarning, setReloadWarning] = useState(false);
  const [lineErrors, setLineErrors] = useState({});

  const applyDocument = useCallback((next) => {
    setDoc(next);
    const mapped = {};
    for (const line of next.lines || []) mapped[line.id] = draftFromLine(line);
    setDrafts(mapped);
  }, []);

  const load = useCallback(async () => {
    if (!canView) return;
    setError("");
    try {
      applyDocument(await api.materialInventory(inventoryId));
      setReloadWarning(false);
    } catch (e) {
      setError(inventoryErrorMessage(e, t));
    } finally {
      setLoading(false);
    }
  }, [applyDocument, canView, inventoryId, t]);

  useEffect(() => {
    load();
  }, [load]);

  const lines = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase();
    return (doc?.lines || []).filter((line) => {
      if (!needle) return true;
      return `${line.material_code} ${line.material_name}`.toLocaleLowerCase().includes(needle);
    });
  }, [doc, query]);

  const updateDraft = (lineId, patch) => {
    setDrafts((current) => ({ ...current, [lineId]: { ...current[lineId], ...patch } }));
  };

  const notify = (message, type = "success") => {
    setToastType(type);
    setToast(message);
  };

  const saveLine = async (line) => {
    const draft = drafts[line.id];
    const isProfile = (line.material_type || "").toUpperCase() === "PROFILE";
    const body = {
      expected_version: draft.version,
      reason_code: draft.reason_code || "",
      notes: draft.notes || "",
    };
    if (isProfile) {
      if (draft.zeroStock) {
        body.counted_profile_lots = [];
        body.counted_quantity = 0;
      } else {
        const rows = (draft.rows || []).map((row) => ({
          length_m: Number(row.length_m),
          piece_count: Number(row.piece_count),
          warehouse_name: row.warehouse_name || "",
          location_code: row.location_code || "",
          lot_number: row.lot_number || "",
          notes: row.notes || "",
        }));
        if (!rows.length || rows.some((row) => !(row.length_m > 0) || !Number.isInteger(row.piece_count) || row.piece_count < 1)) {
          setLineErrors((current) => ({ ...current, [line.id]: t("materials.inventory.profileInvalid") }));
          return;
        }
        if (duplicateProfileRows(rows)) {
          setLineErrors((current) => ({ ...current, [line.id]: t("materials.inventory.profileDuplicate") }));
          return;
        }
        body.counted_profile_lots = rows;
        body.counted_quantity = profileTotal(rows);
      }
    } else {
      if (draft.counted_quantity === "" || Number.isNaN(Number(draft.counted_quantity))) {
        setLineErrors((current) => ({ ...current, [line.id]: t("materials.inventory.countRequired") }));
        return;
      }
      if (Number(draft.counted_quantity) < 0) {
        setLineErrors((current) => ({ ...current, [line.id]: t("materials.inventory.countNegative") }));
        return;
      }
      body.counted_quantity = Number(draft.counted_quantity);
    }
    setLineErrors((current) => ({ ...current, [line.id]: "" }));
    setSavingId(line.id);
    try {
      const saved = await api.materialInventoryCountLine(doc.id, line.id, body);
      const fresh = await api.materialInventory(doc.id);
      setDoc(fresh);
      setDrafts((current) => {
        const next = { ...current, [saved.id]: draftFromLine(fresh.lines.find((item) => item.id === saved.id) || { ...line, ...saved }) };
        for (const item of fresh.lines || []) {
          if (!next[item.id]) next[item.id] = draftFromLine(item);
        }
        return next;
      });
      notify(t("materials.inventory.lineSaved"));
    } catch (e) {
      if (e.code === "inventory_line_version_conflict") setReloadWarning(true);
      notify(inventoryErrorMessage(e, t), "error");
    } finally {
      setSavingId(null);
    }
  };

  const runAction = async (action) => {
    setBusyAction(action);
    try {
      const next = action === "start"
        ? await api.materialInventoryStart(doc.id)
        : action === "submit"
          ? await api.materialInventorySubmit(doc.id)
          : await api.materialInventoryCancel(doc.id);
      applyDocument(next);
      setConfirm("");
      notify(t(`materials.inventory.actionDone.${action}`));
    } catch (e) {
      notify(inventoryErrorMessage(e, t), "error");
    } finally {
      setBusyAction("");
    }
  };

  if (!canView) return <p className="py-12 text-center text-red-500">{t("materials.noAccess")}</p>;

  const editable = canEdit && doc?.status === "COUNTING";
  const summary = doc?.summary || {};

  return (
    <div className="pb-24">
      <Link to="/materials/inventories" className="mb-4 inline-block min-h-[44px] text-sm font-semibold text-[var(--brand-primary)]">
        ← {t("materials.inventory.title")}
      </Link>
      {loading ? <LoadingSpinner /> : null}
      <ErrorAlert message={error} onRetry={load} />
      {reloadWarning ? (
        <div className="mb-4 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p>{t("materials.inventory.reloadWarning")}</p>
          <button type="button" onClick={load} className="mt-2 font-bold underline">{t("materials.inventory.reload")}</button>
        </div>
      ) : null}
      {doc ? (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <PageHeader title={doc.document_number} subtitle={doc.warehouse_name} />
            <StatusBadge status={doc.status} t={t} />
          </div>
          <p className="mb-4 text-sm text-[var(--brand-muted)]">{t("materials.inventory.reviewOnly")}</p>
          <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Meta label={t("materials.inventory.owner")} value={`${doc.created_by} · ${doc.created_at ? formatDateTime(doc.created_at) : ""}`} />
            <Meta label={t("materials.inventory.started")} value={doc.started_by ? `${doc.started_by} · ${formatDateTime(doc.started_at)}` : "—"} />
            <Meta label={t("materials.inventory.submitted")} value={doc.submitted_by ? `${doc.submitted_by} · ${formatDateTime(doc.submitted_at)}` : "—"} />
            <Meta label={t("materials.inventory.cancelled")} value={doc.cancelled_by ? `${doc.cancelled_by} · ${formatDateTime(doc.cancelled_at)}` : "—"} />
          </div>
          {doc.notes ? <p className="mb-4 rounded-2xl border bg-[var(--brand-card)] p-4 text-sm">{doc.notes}</p> : null}
          <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label={t("materials.inventory.materials")} value={formatNumber(summary.material_count || 0)} />
            <Stat label={t("materials.inventory.counted")} value={formatNumber(summary.counted_count || 0)} />
            <Stat label={t("materials.inventory.remaining")} value={formatNumber(summary.remaining_count || 0)} />
            <Stat label={t("materials.inventory.varianceValue")} value={`${formatNumber(summary.shortage_value || 0)} / ${formatNumber(summary.surplus_value || 0)}`} />
          </div>
          {canEdit && (doc.status === "DRAFT" || doc.status === "COUNTING") ? (
            <div className="mb-4 flex flex-col gap-2 sm:flex-row">
              {doc.status === "DRAFT" ? (
                <button type="button" onClick={() => setConfirm("start")} className="min-h-[48px] rounded-xl px-4 font-bold text-white" style={{ backgroundColor: "var(--brand-button)" }}>{t("materials.inventory.start")}</button>
              ) : null}
              {doc.status === "COUNTING" ? (
                <button type="button" onClick={() => setConfirm("submit")} disabled={summary.remaining_count > 0} className="min-h-[48px] rounded-xl px-4 font-bold text-white disabled:opacity-50" style={{ backgroundColor: "var(--brand-button)" }}>{t("materials.inventory.submit")}</button>
              ) : null}
              <button type="button" onClick={() => setConfirm("cancel")} className="min-h-[48px] rounded-xl border px-4 font-bold text-rose-700">{t("materials.inventory.cancelDocument")}</button>
            </div>
          ) : null}
          {doc.status === "COUNTING" && summary.remaining_count > 0 ? (
            <p className="mb-4 text-sm text-amber-800">{t("materials.inventory.submitBlocked")}</p>
          ) : null}
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder={t("materials.inventory.searchLines")} className="mb-4 min-h-[48px] w-full rounded-xl border px-3" />
          <div className="space-y-3">
            {lines.map((line) => {
              const draft = drafts[line.id] || draftFromLine(line);
              const isProfile = (line.material_type || "").toUpperCase() === "PROFILE";
              const previewQuantity = isProfile
                ? (draft.zeroStock ? 0 : profileTotal(draft.rows || []))
                : draft.counted_quantity;
              const preview = lineVariance(line.system_quantity, previewQuantity, line.unit_cost);
              const shown = editable ? preview : lineVariance(line.system_quantity, line.counted_quantity, line.unit_cost);
              return (
                <article key={line.id} className="rounded-2xl border bg-[var(--brand-card)] p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <p className="font-black">{line.material_code || "—"} · {line.material_name}</p>
                      <p className="text-sm text-[var(--brand-muted)]">{materialTypeLabel(line.material_type, t)} · {line.unit}</p>
                    </div>
                    <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-bold">{t(`materials.inventory.lineStatus.${shown.kind}`)}</span>
                  </div>
                  <div className="mt-3 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-5">
                    <Field label={t("materials.inventory.systemQuantity")} value={`${formatNumber(line.system_quantity)} ${line.unit}`} />
                    <Field label={t("materials.inventory.countedQuantity")} value={shown.difference == null ? "—" : `${formatNumber(isProfile ? (editable ? previewQuantity : line.counted_quantity) : (editable && draft.counted_quantity !== "" ? Number(draft.counted_quantity) : line.counted_quantity ?? "—"))} ${line.unit}`} />
                    <Field label={t("materials.inventory.difference")} value={shown.difference == null ? "—" : formatNumber(shown.difference)} />
                    <Field label={t("materials.inventory.differenceValue")} value={<Money value={shown.differenceValue} formatNumber={formatNumber} />} />
                    <Field label={t("materials.inventory.countedBy")} value={line.counted_by ? `${line.counted_by}${line.counted_at ? ` · ${formatDateTime(line.counted_at)}` : ""}` : "—"} />
                  </div>
                  {editable ? (
                    <div className="mt-4 space-y-3">
                      {isProfile ? (
                        <ProfileEditor
                          t={t}
                          formatNumber={formatNumber}
                          line={line}
                          draft={draft}
                          onChange={(patch) => updateDraft(line.id, patch)}
                        />
                      ) : (
                        <label className="block text-sm font-semibold">
                          {t("materials.inventory.countedQuantity")}
                          <input type="number" min="0" step="any" value={draft.counted_quantity} onChange={(event) => updateDraft(line.id, { counted_quantity: event.target.value })} className="mt-1 min-h-[48px] w-full rounded-xl border px-3" />
                        </label>
                      )}
                      <div className="grid gap-3 sm:grid-cols-2">
                        <label className="block text-sm font-semibold">
                          {t("materials.fieldReason")}
                          <select value={draft.reason_code} onChange={(event) => updateDraft(line.id, { reason_code: event.target.value })} className="mt-1 min-h-[48px] w-full rounded-xl border px-3">
                            <option value="">{t("materials.inventory.noReason")}</option>
                            {INVENTORY_REASONS.map((reason) => <option key={reason} value={reason}>{t(`materials.inventory.reason.${reason}`)}</option>)}
                          </select>
                        </label>
                        <label className="block text-sm font-semibold">
                          {t("common.notes")}
                          <input value={draft.notes} onChange={(event) => updateDraft(line.id, { notes: event.target.value })} className="mt-1 min-h-[48px] w-full rounded-xl border px-3" />
                        </label>
                      </div>
                      {lineErrors[line.id] ? <p className="text-sm font-semibold text-red-600">{lineErrors[line.id]}</p> : null}
                      <button type="button" disabled={savingId === line.id} onClick={() => saveLine(line)} className="min-h-[48px] rounded-xl px-4 font-bold text-white disabled:opacity-60" style={{ backgroundColor: "var(--brand-button)" }}>
                        {savingId === line.id ? t("common.saving") : t("materials.inventory.saveLine")}
                      </button>
                    </div>
                  ) : (
                    <p className="mt-3 text-sm text-[var(--brand-muted)]">
                      {t("materials.fieldReason")}: {line.reason_code ? t(`materials.inventory.reason.${line.reason_code}`) : "—"} · {t("common.notes")}: {line.notes || "—"}
                    </p>
                  )}
                  {isProfile ? <ProfileSnapshot t={t} formatNumber={formatNumber} line={line} /> : null}
                </article>
              );
            })}
          </div>
        </>
      ) : null}
      {confirm ? (
        <div className="fixed inset-0 z-50 flex items-end bg-black/50 p-3 sm:items-center sm:justify-center">
          <div className="w-full max-w-md rounded-3xl bg-[var(--brand-card)] p-6">
            <h3 className="text-lg font-black">{t(`materials.inventory.confirm.${confirm}`)}</h3>
            <p className="mt-2 text-sm text-[var(--brand-muted)]">{t(`materials.inventory.confirmText.${confirm}`)}</p>
            <div className="mt-4 flex gap-2">
              <button type="button" disabled={Boolean(busyAction)} onClick={() => runAction(confirm)} className="min-h-[48px] flex-1 rounded-xl font-bold text-white disabled:opacity-60" style={{ backgroundColor: "var(--brand-button)" }}>
                {busyAction ? t("common.loading") : t("common.yes")}
              </button>
              <button type="button" disabled={Boolean(busyAction)} onClick={() => setConfirm("")} className="min-h-[48px] flex-1 rounded-xl border font-bold">{t("common.no")}</button>
            </div>
          </div>
        </div>
      ) : null}
      <Toast message={toast} type={toastType} onClose={() => setToast("")} />
    </div>
  );
}

function ProfileEditor({ t, formatNumber, line, draft, onChange }) {
  const total = draft.zeroStock ? 0 : profileTotal(draft.rows || []);
  const updateRow = (index, patch) => {
    const rows = draft.rows.map((row, rowIndex) => (rowIndex === index ? { ...row, ...patch } : row));
    onChange({ rows, zeroStock: false });
  };
  return (
    <div className="space-y-3">
      <p className="text-sm text-[var(--brand-muted)]">{t("materials.inventory.profileHint")}</p>
      <label className="flex min-h-[44px] items-center gap-2 text-sm font-semibold">
        <input type="checkbox" checked={Boolean(draft.zeroStock)} onChange={(event) => onChange({ zeroStock: event.target.checked })} />
        {t("materials.inventory.zeroStock")}
      </label>
      {!draft.zeroStock ? (
        <div className="overflow-x-auto">
          <table className="min-w-[760px] w-full text-left text-sm">
            <thead className="text-xs uppercase text-[var(--brand-muted)]">
              <tr>
                <th className="px-2 py-2">{t("materials.inventory.length")}</th>
                <th className="px-2 py-2">{t("materials.inventory.pieces")}</th>
                <th className="px-2 py-2">{t("materials.inventory.totalMeters")}</th>
                <th className="px-2 py-2">{t("materials.inventory.warehouse")}</th>
                <th className="px-2 py-2">{t("materials.inventory.location")}</th>
                <th className="px-2 py-2">{t("materials.inventory.lot")}</th>
                <th className="px-2 py-2">{t("common.notes")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(draft.rows || []).map((row, index) => {
                const meters = profileRowMeters({ length_m: Number(row.length_m), piece_count: Number(row.piece_count) });
                return (
                  <tr key={index}>
                    <td className="px-2 py-1"><input type="number" min="0" step="any" value={row.length_m} onChange={(event) => updateRow(index, { length_m: event.target.value })} className="min-h-[44px] w-24 rounded-xl border px-2" /></td>
                    <td className="px-2 py-1"><input type="number" min="1" step="1" value={row.piece_count} onChange={(event) => updateRow(index, { piece_count: event.target.value })} className="min-h-[44px] w-20 rounded-xl border px-2" /></td>
                    <td className="px-2 py-1 font-semibold">{meters == null ? "—" : formatNumber(meters)}</td>
                    <td className="px-2 py-1"><input value={row.warehouse_name || ""} onChange={(event) => updateRow(index, { warehouse_name: event.target.value })} className="min-h-[44px] w-36 rounded-xl border px-2" /></td>
                    <td className="px-2 py-1"><input value={row.location_code || ""} onChange={(event) => updateRow(index, { location_code: event.target.value })} className="min-h-[44px] w-28 rounded-xl border px-2" /></td>
                    <td className="px-2 py-1"><input value={row.lot_number || ""} onChange={(event) => updateRow(index, { lot_number: event.target.value })} className="min-h-[44px] w-28 rounded-xl border px-2" /></td>
                    <td className="px-2 py-1"><input value={row.notes || ""} onChange={(event) => updateRow(index, { notes: event.target.value })} className="min-h-[44px] w-36 rounded-xl border px-2" /></td>
                    <td className="px-2 py-1"><button type="button" onClick={() => onChange({ rows: draft.rows.filter((_, rowIndex) => rowIndex !== index) })} className="min-h-[44px] text-sm font-bold text-rose-700">{t("common.delete")}</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <button type="button" onClick={() => onChange({ rows: [...(draft.rows || []), emptyProfileRow()] })} className="mt-2 min-h-[44px] rounded-xl border px-3 text-sm font-bold">{t("materials.inventory.addLength")}</button>
        </div>
      ) : null}
      <p className="text-sm font-bold">{t("materials.inventory.profileTotal")}: {total == null ? "—" : `${formatNumber(total)} ${line.unit}`}</p>
    </div>
  );
}

function ProfileSnapshot({ t, formatNumber, line }) {
  const lots = line.profile_lot_snapshot || [];
  const pieces = line.profile_piece_snapshot || [];
  const counted = line.counted_profile_lots || [];
  return (
    <div className="mt-4 grid gap-3 lg:grid-cols-2">
      <div className="rounded-xl border p-3 text-sm">
        <p className="font-bold">{t("materials.inventory.systemLots")}</p>
        {lots.length === 0 ? <p className="mt-2 text-[var(--brand-muted)]">{t("materials.inventory.noSystemLots")}</p> : lots.map((row) => (
          <p key={row.id} className="mt-1">{formatNumber(row.length_m)} × {formatNumber(row.pieces_on_hand)} = {formatNumber(row.total_meters)} · {row.location_code || "—"} · {row.lot_number || "—"}</p>
        ))}
        {pieces.length ? <p className="mt-2 text-[var(--brand-muted)]">{t("materials.inventory.piecesSnapshot")}: {pieces.map((row) => `${row.status} ${formatNumber(row.current_length_m)}×${row.count}`).join(", ")}</p> : null}
      </div>
      <div className="rounded-xl border p-3 text-sm">
        <p className="font-bold">{t("materials.inventory.countedLots")}</p>
        {counted.length === 0 ? <p className="mt-2 text-[var(--brand-muted)]">{t("materials.inventory.noCountedLots")}</p> : counted.map((row, index) => (
          <p key={index} className="mt-1">{formatNumber(row.length_m)} × {formatNumber(row.piece_count)} = {formatNumber(row.total_meters)} · {row.location_code || "—"} · {row.lot_number || "—"}</p>
        ))}
      </div>
    </div>
  );
}

function Meta({ label, value }) {
  return <div className="rounded-2xl border bg-[var(--brand-card)] p-3"><p className="text-xs text-[var(--brand-muted)]">{label}</p><p className="mt-1 text-sm font-semibold">{value}</p></div>;
}
function Stat({ label, value }) {
  return <div className="rounded-2xl border bg-[var(--brand-card)] p-3 text-center"><p className="text-lg font-black">{value}</p><p className="text-xs text-[var(--brand-muted)]">{label}</p></div>;
}
function Field({ label, value }) {
  return <div><p className="text-xs text-[var(--brand-muted)]">{label}</p><p className="font-semibold">{value}</p></div>;
}
