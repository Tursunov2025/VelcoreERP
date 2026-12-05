import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, getApiBase, getStoredTokens } from "../../api/client";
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
  pieceTotal,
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

function emptyPieceRow() {
  return { piece_id: "", length_m: "", found: true, status: "AVAILABLE", location_code: "", lot_number: "" };
}

function draftFromLine(line) {
  const shared = {
    reason_code: line.reason_code || "",
    notes: line.notes || "",
    damaged: Boolean(line.damaged),
    version: line.version,
  };
  if ((line.material_type || "").toUpperCase() === "PROFILE") {
    const saved = line.counted_profile_lots || [];
    const pieces = line.counted_profile_pieces || [];
    return {
      ...shared,
      mode: pieces.length ? "pieces" : "lots",
      zeroStock: line.counted_quantity === 0 && saved.length === 0 && pieces.length === 0,
      rows: saved.length ? saved.map((row) => ({ ...row })) : [emptyProfileRow()],
      pieces: pieces.length ? pieces.map((row) => ({ ...row })) : [emptyPieceRow()],
    };
  }
  return {
    ...shared,
    counted_quantity: line.counted_quantity == null ? "" : String(line.counted_quantity),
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
  const canApprove = isAdmin || hasPermission("materials_inventory_approve");
  const [doc, setDoc] = useState(null);
  const [drafts, setDrafts] = useState({});
  const [query, setQuery] = useState("");
  const [variance, setVariance] = useState("");
  const [sort, setSort] = useState("code");
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState(null);
  const [scanCode, setScanCode] = useState("");
  const [recountReason, setRecountReason] = useState("");
  const scanLock = useRef("");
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
    const filtered = (doc?.lines || []).filter((line) => {
      const text = `${line.material_code} ${line.material_name} ${line.location_code || ""}`.toLocaleLowerCase();
      if (needle && !text.includes(needle)) return false;
      if (!variance) return true;
      if (line.system_hidden) return variance === "pending" ? line.counted_quantity == null : false;
      return lineVariance(line.system_quantity, line.counted_quantity, line.unit_cost).kind === variance;
    });
    filtered.sort((left, right) => {
      if (sort === "name") return String(left.material_name || "").localeCompare(String(right.material_name || ""));
      if (sort === "difference") return Number(left.difference || 0) - Number(right.difference || 0);
      return String(left.material_code || "").localeCompare(String(right.material_code || ""));
    });
    return filtered;
  }, [doc, query, sort, variance]);
  const pageSize = 25;
  const pageCount = Math.max(1, Math.ceil(lines.length / pageSize));
  const pageLines = lines.slice((page - 1) * pageSize, page * pageSize);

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
    body.damaged = Boolean(draft.damaged);
    if (isProfile) {
      if (draft.zeroStock) {
        body.counted_profile_lots = [];
        body.counted_quantity = 0;
      } else if (draft.mode === "pieces") {
        const pieces = (draft.pieces || []).map((row) => ({
          piece_id: row.piece_id ? Number(row.piece_id) : null,
          length_m: Number(row.length_m),
          found: row.found !== false,
          status: row.status || "",
          location_code: row.location_code || "",
          lot_number: row.lot_number || "",
        }));
        if (pieceTotal(pieces) == null) {
          setLineErrors((current) => ({ ...current, [line.id]: t("materials.inventory.profileInvalid") }));
          return;
        }
        body.counted_profile_pieces = pieces;
        body.counted_quantity = pieceTotal(pieces);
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
      let next;
      if (action === "start") next = await api.materialInventoryStart(doc.id);
      else if (action === "submit") next = await api.materialInventorySubmit(doc.id);
      else if (action === "approve") next = await api.materialInventoryApprove(doc.id);
      else if (action === "recount") {
        next = await api.materialInventoryRecount(doc.id, {
          line_ids: lines.filter((line) => line.difference && Math.abs(line.difference) > 0.000001).map((line) => line.id),
          reason: recountReason.trim(),
        });
      } else next = await api.materialInventoryCancel(doc.id);
      applyDocument(next);
      setConfirm("");
      notify(t(`materials.inventory.actionDone.${action}`));
    } catch (e) {
      notify(inventoryErrorMessage(e, t), "error");
    } finally {
      setBusyAction("");
    }
  };

  const linesRef = useRef([]);
  linesRef.current = lines;
  const findByScan = useCallback(async (code) => {
    const needle = String(code || "").trim();
    if (!needle || scanLock.current === needle) return;
    scanLock.current = needle;
    try {
      const found = await api.materialInventoryScan(doc.id, needle);
      setSelectedId(found.line_id);
      setPage(Math.max(1, Math.ceil((linesRef.current.findIndex((line) => line.id === found.line_id) + 1) / pageSize)));
      notify(found.already_counted ? t("materials.inventory.scanAlready") : t("materials.inventory.scanFound"), found.already_counted ? "error" : "success");
    } catch (e) {
      notify(inventoryErrorMessage(e, t), "error");
    } finally {
      setScanCode("");
      setTimeout(() => { scanLock.current = ""; }, 800);
    }
  }, [doc, pageSize, t]);

  const downloadReport = async (format) => {
    const tokens = getStoredTokens();
    const response = await fetch(`${getApiBase()}/materials/inventories/${doc.id}/export?format=${format}`, {
      headers: { Authorization: `Bearer ${tokens?.access_token || ""}` },
    });
    if (!response.ok) {
      notify(t("materials.inventory.errors.generic"), "error");
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = format === "pdf" ? `${doc.document_number}.pdf` : `${doc.document_number}.xlsx`;
    link.click();
    URL.revokeObjectURL(url);
  };

  if (!canView) return <p className="py-12 text-center text-red-500">{t("materials.noAccess")}</p>;

  const editable = canEdit && (doc?.status === "COUNTING" || doc?.status === "RECOUNT");
  const summary = doc?.summary || {};
  const hidden = Boolean(summary.system_hidden);
  const moneyText = (value) => (value == null || hidden ? "—" : formatNumber(value));
  const selected = (doc?.lines || []).find((line) => line.id === selectedId) || pageLines[0] || null;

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
            <Meta label={t("materials.inventory.owner")} value={`${doc.responsible_username || doc.created_by} · ${doc.created_at ? formatDateTime(doc.created_at) : ""}`} />
            <Meta label={t("materials.inventory.started")} value={doc.started_by ? `${doc.started_by} · ${formatDateTime(doc.started_at)}` : "—"} />
            <Meta label={t("materials.inventory.ended")} value={doc.ended_at ? formatDateTime(doc.ended_at) : "—"} />
            <Meta label={t("materials.inventory.approvedBy")} value={doc.approved_by ? `${doc.approved_by} · ${formatDateTime(doc.approved_at)}` : "—"} />
          </div>
          {doc.notes ? <p className="mb-4 rounded-2xl border bg-[var(--brand-card)] p-4 text-sm">{doc.notes}</p> : null}
          {(doc.zones || []).length || (doc.assignments || []).length ? (
            <div className="mb-4 rounded-2xl border bg-[var(--brand-card)] p-4 text-sm">
              <p className="font-bold">{t("materials.inventory.team")}</p>
              <p className="mt-1">{(doc.assignments || []).map((item) => `${item.username} (${item.role})`).join(", ") || "—"}</p>
              <p className="mt-1">{(doc.zones || []).map((item) => `${item.zone_code || item.zone_name}: ${item.assigned_username || "—"}`).join(" · ") || "—"}</p>
            </div>
          ) : null}
          <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat label={t("materials.inventory.materials")} value={formatNumber(summary.material_count || 0)} />
            <Stat label={t("materials.inventory.counted")} value={formatNumber(summary.counted_count || 0)} />
            <Stat label={t("materials.inventory.remaining")} value={formatNumber(summary.remaining_count || 0)} />
            <Stat label={t("materials.inventory.balanced")} value={moneyText(summary.balanced_items)} />
            <Stat label={t("materials.inventory.progress")} value={`${formatNumber(summary.progress_percent || 0)}%`} />
            <Stat label={t("materials.inventory.shortageItems")} value={moneyText(summary.shortage_items)} />
            <Stat label={t("materials.inventory.surplusItems")} value={moneyText(summary.surplus_items)} />
            <Stat label={t("materials.inventory.shortageValue")} value={moneyText(summary.shortage_value)} />
            <Stat label={t("materials.inventory.surplusValue")} value={moneyText(summary.surplus_value)} />
          </div>
          <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
            {canEdit && doc.status === "DRAFT" ? <button type="button" onClick={() => setConfirm("start")} className="min-h-[48px] rounded-xl px-4 font-bold text-white" style={{ backgroundColor: "var(--brand-button)" }}>{t("materials.inventory.start")}</button> : null}
            {canEdit && (doc.status === "COUNTING" || doc.status === "RECOUNT") ? <button type="button" onClick={() => setConfirm("submit")} disabled={summary.remaining_count > 0} className="min-h-[48px] rounded-xl px-4 font-bold text-white disabled:opacity-50" style={{ backgroundColor: "var(--brand-button)" }}>{t("materials.inventory.submit")}</button> : null}
            {canApprove && doc.status === "REVIEW" ? <button type="button" onClick={() => setConfirm("approve")} className="min-h-[48px] rounded-xl px-4 font-bold text-white" style={{ backgroundColor: "var(--brand-button)" }}>{t("materials.inventory.approve")}</button> : null}
            {canApprove && doc.status === "REVIEW" ? <button type="button" onClick={() => setConfirm("recount")} className="min-h-[48px] rounded-xl border px-4 font-bold">{t("materials.inventory.recount")}</button> : null}
            {canEdit && ["DRAFT", "COUNTING", "RECOUNT"].includes(doc.status) ? <button type="button" onClick={() => setConfirm("cancel")} className="min-h-[48px] rounded-xl border px-4 font-bold text-rose-700">{t("materials.inventory.cancelDocument")}</button> : null}
            {canApprove ? <button type="button" onClick={() => downloadReport("xlsx")} className="min-h-[48px] rounded-xl border px-4 font-bold">{t("materials.inventory.exportExcel")}</button> : null}
            {canApprove ? <button type="button" onClick={() => downloadReport("pdf")} className="min-h-[48px] rounded-xl border px-4 font-bold">{t("materials.inventory.exportPdf")}</button> : null}
          </div>
          {(doc.status === "COUNTING" || doc.status === "RECOUNT") && summary.remaining_count > 0 ? (
            <p className="mb-4 text-sm text-amber-800">{t("materials.inventory.submitBlocked")}</p>
          ) : null}
          <form className="mb-4 flex flex-col gap-2 sm:flex-row" onSubmit={(event) => { event.preventDefault(); findByScan(scanCode); }}>
            <input value={scanCode} onChange={(event) => setScanCode(event.target.value)} placeholder={t("materials.inventory.scanPlaceholder")} className="min-h-[48px] flex-1 rounded-xl border px-3" />
            <button type="submit" className="min-h-[48px] rounded-xl px-4 font-bold text-white" style={{ backgroundColor: "var(--brand-button)" }}>{t("materials.inventory.scan")}</button>
            <CameraScan t={t} onCode={findByScan} />
          </form>
          <div className="mb-4 grid gap-2 sm:grid-cols-3">
            <input value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); }} placeholder={t("materials.inventory.searchLines")} className="min-h-[48px] rounded-xl border px-3" />
            <select value={variance} onChange={(event) => { setVariance(event.target.value); setPage(1); }} className="min-h-[48px] rounded-xl border px-3">
              <option value="">{t("materials.inventory.allVariances")}</option>
              {["pending", "shortage", "surplus", "balanced"].map((item) => <option key={item} value={item}>{t(`materials.inventory.lineStatus.${item}`)}</option>)}
            </select>
            <select value={sort} onChange={(event) => setSort(event.target.value)} className="min-h-[48px] rounded-xl border px-3">
              <option value="code">{t("materials.inventory.sortCode")}</option>
              <option value="name">{t("materials.inventory.sortName")}</option>
              <option value="difference">{t("materials.inventory.sortDifference")}</option>
            </select>
          </div>
          <div className="mb-4 overflow-x-auto rounded-2xl border bg-[var(--brand-card)]">
            <table className="min-w-[1100px] w-full text-left text-sm">
              <thead className="border-b text-xs uppercase text-[var(--brand-muted)]">
                <tr>
                  <th className="px-2 py-2">{t("materials.inventory.materialCode")}</th>
                  <th className="px-2 py-2">{t("materials.inventory.materialName")}</th>
                  <th className="px-2 py-2">{t("materials.inventory.unit")}</th>
                  <th className="px-2 py-2">{t("materials.inventory.location")}</th>
                  <th className="px-2 py-2">{t("materials.inventory.systemQuantity")}</th>
                  <th className="px-2 py-2">{t("materials.inventory.countedQuantity")}</th>
                  <th className="px-2 py-2">{t("materials.inventory.difference")}</th>
                  <th className="px-2 py-2">{t("materials.fieldReason")}</th>
                  <th className="px-2 py-2">{t("materials.inventory.countedBy")}</th>
                  <th className="px-2 py-2">{t("materials.inventory.state")}</th>
                </tr>
              </thead>
              <tbody>
                {pageLines.map((line) => {
                  const kind = line.system_hidden ? (line.counted_quantity == null ? "pending" : "balanced") : lineVariance(line.system_quantity, line.counted_quantity, line.unit_cost).kind;
                  return (
                    <tr key={line.id} className={`cursor-pointer border-b ${selected?.id === line.id ? "bg-amber-50" : ""}`} onClick={() => setSelectedId(line.id)}>
                      <td className="px-2 py-2 font-bold">{line.material_code || "—"}</td>
                      <td className="px-2 py-2">{line.material_name}</td>
                      <td className="px-2 py-2">{line.unit}</td>
                      <td className="px-2 py-2">{line.location_code || "—"}</td>
                      <td className="px-2 py-2">{line.system_hidden ? t("materials.inventory.hiddenQuantity") : formatNumber(line.system_quantity)}</td>
                      <td className="px-2 py-2">{line.counted_quantity == null ? "—" : formatNumber(line.counted_quantity)}</td>
                      <td className="px-2 py-2">{line.system_hidden || line.difference == null ? "—" : formatNumber(line.difference)}</td>
                      <td className="px-2 py-2">{line.reason_code ? t(`materials.inventory.reason.${line.reason_code}`) : "—"}</td>
                      <td className="px-2 py-2">{line.counted_by ? `${line.counted_by}${line.counted_at ? ` · ${formatDateTime(line.counted_at)}` : ""}` : "—"}</td>
                      <td className="px-2 py-2">{t(`materials.inventory.lineStatus.${kind}`)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="mb-4 flex items-center justify-between text-sm">
            <span>{t("materials.inventory.page")} {page} / {pageCount}</span>
            <div className="flex gap-2">
              <button type="button" disabled={page <= 1} onClick={() => setPage((current) => current - 1)} className="min-h-[44px] rounded-xl border px-3 font-bold disabled:opacity-40">←</button>
              <button type="button" disabled={page >= pageCount} onClick={() => setPage((current) => current + 1)} className="min-h-[44px] rounded-xl border px-3 font-bold disabled:opacity-40">→</button>
            </div>
          </div>
          {selected ? (
            <LineEditor
              line={selected}
              draft={drafts[selected.id] || draftFromLine(selected)}
              editable={editable}
              hidden={hidden || selected.system_hidden}
              t={t}
              formatNumber={formatNumber}
              formatDateTime={formatDateTime}
              saving={savingId === selected.id}
              error={lineErrors[selected.id]}
              onChange={(patch) => updateDraft(selected.id, patch)}
              onSave={() => saveLine(selected)}
              onEvidence={async (file) => {
                const draft = drafts[selected.id] || draftFromLine(selected);
                await api.materialInventoryEvidence(doc.id, selected.id, file, { damaged: draft.damaged, notes: draft.notes });
                notify(t("materials.inventory.evidenceAdded"));
                await load();
              }}
            />
          ) : null}
          {(doc.audits || []).length ? (
            <div className="mt-4 rounded-2xl border bg-[var(--brand-card)] p-4 text-sm">
              <p className="font-bold">{t("materials.inventory.audit")}</p>
              {(doc.audits || []).slice(0, 30).map((item) => (
                <p key={item.id} className="mt-1">{formatDateTime(item.created_at)} · {item.username} · {item.action}</p>
              ))}
            </div>
          ) : null}
        </>
      ) : null}
      {confirm ? (
        <div className="fixed inset-0 z-50 flex items-end bg-black/50 p-3 sm:items-center sm:justify-center">
          <div className="w-full max-w-md rounded-3xl bg-[var(--brand-card)] p-6">
            <h3 className="text-lg font-black">{t(`materials.inventory.confirm.${confirm}`)}</h3>
            <p className="mt-2 text-sm text-[var(--brand-muted)]">{t(`materials.inventory.confirmText.${confirm}`)}</p>
            {confirm === "recount" ? (
              <input value={recountReason} onChange={(event) => setRecountReason(event.target.value)} placeholder={t("materials.inventory.recountReason")} className="mt-3 min-h-[48px] w-full rounded-xl border px-3" />
            ) : null}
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

function LineEditor({ line, draft, editable, hidden, t, formatNumber, formatDateTime, saving, error, onChange, onSave, onEvidence }) {
  const isProfile = (line.material_type || "").toUpperCase() === "PROFILE";
  const previewQuantity = isProfile
    ? (draft.zeroStock ? 0 : draft.mode === "pieces" ? pieceTotal(draft.pieces || []) : profileTotal(draft.rows || []))
    : draft.counted_quantity;
  const shown = hidden
    ? { difference: null, differenceValue: null, kind: line.counted_quantity == null ? "pending" : "balanced" }
    : lineVariance(line.system_quantity, editable ? previewQuantity : line.counted_quantity, line.unit_cost);
  return (
    <article className="rounded-2xl border bg-[var(--brand-card)] p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-black">{line.material_code || "—"} · {line.material_name}</p>
          <p className="text-sm text-[var(--brand-muted)]">{materialTypeLabel(line.material_type, t)} · {line.unit} · {line.location_code || "—"}</p>
        </div>
        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-bold">{t(`materials.inventory.lineStatus.${shown.kind}`)}</span>
      </div>
      <div className="mt-3 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-5">
        <Field label={t("materials.inventory.systemQuantity")} value={hidden ? t("materials.inventory.hiddenQuantity") : `${formatNumber(line.system_quantity)} ${line.unit}`} />
        <Field label={t("materials.inventory.countedQuantity")} value={line.counted_quantity == null && !editable ? "—" : `${formatNumber(editable ? previewQuantity : line.counted_quantity) ?? "—"} ${line.unit}`} />
        <Field label={t("materials.inventory.difference")} value={shown.difference == null ? "—" : formatNumber(shown.difference)} />
        <Field label={t("materials.inventory.differenceValue")} value={<Money value={hidden ? null : shown.differenceValue} formatNumber={formatNumber} />} />
        <Field label={t("materials.inventory.countedBy")} value={line.counted_by ? `${line.counted_by}${line.counted_at ? ` · ${formatDateTime(line.counted_at)}` : ""}` : "—"} />
      </div>
      {editable ? (
        <div className="mt-4 space-y-3">
          {isProfile ? <ProfileEditor t={t} formatNumber={formatNumber} line={line} draft={draft} onChange={onChange} /> : (
            <label className="block text-sm font-semibold">
              {t("materials.inventory.countedQuantity")}
              <input type="number" min="0" step="any" value={draft.counted_quantity} onChange={(event) => onChange({ counted_quantity: event.target.value })} className="mt-1 min-h-[48px] w-full rounded-xl border px-3" />
            </label>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm font-semibold">
              {t("materials.fieldReason")}
              <select value={draft.reason_code} onChange={(event) => onChange({ reason_code: event.target.value })} className="mt-1 min-h-[48px] w-full rounded-xl border px-3">
                <option value="">{t("materials.inventory.noReason")}</option>
                {INVENTORY_REASONS.map((reason) => <option key={reason} value={reason}>{t(`materials.inventory.reason.${reason}`)}</option>)}
              </select>
            </label>
            <label className="block text-sm font-semibold">
              {t("common.notes")}
              <input value={draft.notes} onChange={(event) => onChange({ notes: event.target.value })} className="mt-1 min-h-[48px] w-full rounded-xl border px-3" />
            </label>
          </div>
          <label className="flex min-h-[44px] items-center gap-2 text-sm font-semibold">
            <input type="checkbox" checked={Boolean(draft.damaged)} onChange={(event) => onChange({ damaged: event.target.checked })} />
            {t("materials.inventory.damaged")}
          </label>
          <label className="block text-sm font-semibold">
            {t("materials.inventory.evidence")}
            <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" className="mt-1 block w-full text-sm" onChange={(event) => event.target.files?.[0] && onEvidence(event.target.files[0])} />
          </label>
          {(line.evidence || []).map((item) => <a key={item.id} href={item.file_url} className="block text-sm font-semibold text-[var(--brand-primary)]">{item.original_name || item.file_url}</a>)}
          {error ? <p className="text-sm font-semibold text-red-600">{error}</p> : null}
          <button type="button" disabled={saving} onClick={onSave} className="min-h-[48px] rounded-xl px-4 font-bold text-white disabled:opacity-60" style={{ backgroundColor: "var(--brand-button)" }}>{saving ? t("common.saving") : t("materials.inventory.saveLine")}</button>
        </div>
      ) : (
        <p className="mt-3 text-sm text-[var(--brand-muted)]">{t("materials.fieldReason")}: {line.reason_code ? t(`materials.inventory.reason.${line.reason_code}`) : "—"} · {t("common.notes")}: {line.notes || "—"}</p>
      )}
      {isProfile && !hidden ? <ProfileSnapshot t={t} formatNumber={formatNumber} line={line} /> : null}
    </article>
  );
}

function CameraScan({ t, onCode }) {
  const videoRef = useRef(null);
  const [active, setActive] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => {
    if (!active) return undefined;
    let stream;
    let timer;
    let stopped = false;
    const start = async () => {
      if (!("BarcodeDetector" in window) || !navigator.mediaDevices?.getUserMedia) {
        setNote(t("materials.inventory.scanNoCamera"));
        setActive(false);
        return;
      }
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      if (stopped || !videoRef.current) return;
      videoRef.current.srcObject = stream;
      await videoRef.current.play();
      const detector = new window.BarcodeDetector({ formats: ["qr_code", "code_128", "ean_13", "code_39", "data_matrix"] });
      timer = setInterval(async () => {
        if (!videoRef.current) return;
        const codes = await detector.detect(videoRef.current);
        if (codes[0]?.rawValue) onCode(codes[0].rawValue);
      }, 800);
    };
    start().catch(() => setNote(t("materials.inventory.scanNoCamera")));
    return () => {
      stopped = true;
      clearInterval(timer);
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, [active, onCode, t]);
  return (
    <div>
      <button type="button" onClick={() => setActive((current) => !current)} className="min-h-[48px] rounded-xl border px-4 font-bold">{active ? t("materials.inventory.scanStop") : t("materials.inventory.scanCamera")}</button>
      {active ? <video ref={videoRef} className="mt-2 h-40 w-full rounded-xl bg-black object-cover" muted playsInline /> : null}
      {note ? <p className="mt-1 text-xs text-[var(--brand-muted)]">{note}</p> : null}
    </div>
  );
}

function ProfileEditor({ t, formatNumber, line, draft, onChange }) {
  const total = draft.zeroStock ? 0 : draft.mode === "pieces" ? pieceTotal(draft.pieces || []) : profileTotal(draft.rows || []);
  const updateRow = (index, patch) => {
    const rows = draft.rows.map((row, rowIndex) => (rowIndex === index ? { ...row, ...patch } : row));
    onChange({ rows, zeroStock: false });
  };
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <button type="button" onClick={() => onChange({ mode: "lots" })} className={`min-h-[40px] rounded-xl border px-3 text-sm font-bold ${draft.mode !== "pieces" ? "bg-slate-900 text-white" : ""}`}>{t("materials.inventory.lotMode")}</button>
        <button type="button" onClick={() => onChange({ mode: "pieces" })} className={`min-h-[40px] rounded-xl border px-3 text-sm font-bold ${draft.mode === "pieces" ? "bg-slate-900 text-white" : ""}`}>{t("materials.inventory.pieceMode")}</button>
      </div>
      <p className="text-sm text-[var(--brand-muted)]">{t("materials.inventory.profileHint")}</p>
      <label className="flex min-h-[44px] items-center gap-2 text-sm font-semibold">
        <input type="checkbox" checked={Boolean(draft.zeroStock)} onChange={(event) => onChange({ zeroStock: event.target.checked })} />
        {t("materials.inventory.zeroStock")}
      </label>
      {!draft.zeroStock && draft.mode === "pieces" ? (
        <div className="overflow-x-auto">
          <table className="min-w-[720px] w-full text-left text-sm">
            <thead className="text-xs uppercase text-[var(--brand-muted)]">
              <tr>
                <th className="px-2 py-2">{t("materials.inventory.pieceId")}</th>
                <th className="px-2 py-2">{t("materials.inventory.length")}</th>
                <th className="px-2 py-2">{t("materials.inventory.found")}</th>
                <th className="px-2 py-2">{t("materials.inventory.location")}</th>
                <th className="px-2 py-2">{t("materials.inventory.lot")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {(draft.pieces || []).map((row, index) => (
                <tr key={index}>
                  <td className="px-2 py-1"><input value={row.piece_id || ""} onChange={(event) => onChange({ pieces: draft.pieces.map((item, rowIndex) => rowIndex === index ? { ...item, piece_id: event.target.value } : item) })} className="min-h-[44px] w-24 rounded-xl border px-2" /></td>
                  <td className="px-2 py-1"><input type="number" min="0" step="any" value={row.length_m} onChange={(event) => onChange({ pieces: draft.pieces.map((item, rowIndex) => rowIndex === index ? { ...item, length_m: event.target.value } : item) })} className="min-h-[44px] w-24 rounded-xl border px-2" /></td>
                  <td className="px-2 py-1"><input type="checkbox" checked={row.found !== false} onChange={(event) => onChange({ pieces: draft.pieces.map((item, rowIndex) => rowIndex === index ? { ...item, found: event.target.checked } : item) })} /></td>
                  <td className="px-2 py-1"><input value={row.location_code || ""} onChange={(event) => onChange({ pieces: draft.pieces.map((item, rowIndex) => rowIndex === index ? { ...item, location_code: event.target.value } : item) })} className="min-h-[44px] w-28 rounded-xl border px-2" /></td>
                  <td className="px-2 py-1"><input value={row.lot_number || ""} onChange={(event) => onChange({ pieces: draft.pieces.map((item, rowIndex) => rowIndex === index ? { ...item, lot_number: event.target.value } : item) })} className="min-h-[44px] w-28 rounded-xl border px-2" /></td>
                  <td className="px-2 py-1"><button type="button" onClick={() => onChange({ pieces: draft.pieces.filter((_, rowIndex) => rowIndex !== index) })} className="min-h-[44px] text-sm font-bold text-rose-700">{t("common.delete")}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <button type="button" onClick={() => onChange({ pieces: [...(draft.pieces || []), emptyPieceRow()] })} className="mt-2 min-h-[44px] rounded-xl border px-3 text-sm font-bold">{t("materials.inventory.addPiece")}</button>
          <p className="mt-2 text-sm font-bold">{t("materials.inventory.profileTotal")}: {pieceTotal(draft.pieces || []) == null ? "—" : `${formatNumber(pieceTotal(draft.pieces || []))} ${line.unit}`}</p>
        </div>
      ) : null}
      {!draft.zeroStock && draft.mode !== "pieces" ? (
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
