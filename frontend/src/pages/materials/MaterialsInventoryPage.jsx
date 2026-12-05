import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import ErrorAlert from "../../components/ui/ErrorAlert";
import LoadingSpinner from "../../components/ui/LoadingSpinner";
import PageHeader from "../../components/ui/PageHeader";
import Toast from "../../components/ui/Toast";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";
import { inventoryErrorMessage } from "./inventoryCount";

const STATUSES = ["", "DRAFT", "COUNTING", "REVIEW", "CANCELLED"];

function StatusBadge({ status, t }) {
  const tone = {
    DRAFT: "bg-slate-100 text-slate-700",
    COUNTING: "bg-amber-100 text-amber-800",
    REVIEW: "bg-sky-100 text-sky-800",
    CANCELLED: "bg-rose-100 text-rose-700",
  }[status] || "bg-slate-100 text-slate-700";
  return (
    <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-bold ${tone}`}>
      {t(`materials.inventory.status.${status}`)}
    </span>
  );
}

export default function MaterialsInventoryPage() {
  const { hasPermission, isAdmin } = useAuth();
  const { t, formatDateTime, formatNumber } = useLocale();
  const canView = isAdmin || hasPermission("materials_view");
  const canEdit = isAdmin || hasPermission("materials_edit");
  const [rows, setRows] = useState([]);
  const [status, setStatus] = useState("");
  const [query, setQuery] = useState("");
  const [warehouseName, setWarehouseName] = useState("Xom ashyo ombori");
  const [notes, setNotes] = useState("");
  const [formError, setFormError] = useState("");
  const [confirmCreate, setConfirmCreate] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  const load = useCallback(async () => {
    if (!canView) return;
    setError("");
    try {
      const data = await api.materialInventories({ status, q: query.trim(), limit: 200 });
      setRows(data.inventories || []);
    } catch (e) {
      setError(inventoryErrorMessage(e, t));
    } finally {
      setLoading(false);
    }
  }, [canView, query, status, t]);

  useEffect(() => {
    const timer = setTimeout(load, 250);
    return () => clearTimeout(timer);
  }, [load]);

  const createDocument = async () => {
    const warehouse = warehouseName.trim();
    if (!warehouse) {
      setFormError(t("materials.inventory.warehouseRequired"));
      setConfirmCreate(false);
      return;
    }
    setBusy(true);
    setFormError("");
    try {
      await api.materialInventoryCreate({ warehouse_name: warehouse, notes: notes.trim() });
      setNotes("");
      setConfirmCreate(false);
      setToast(t("materials.inventory.created"));
      await load();
    } catch (e) {
      setToast(inventoryErrorMessage(e, t));
    } finally {
      setBusy(false);
    }
  };

  if (!canView) {
    return <p className="py-12 text-center text-red-500">{t("materials.noAccess")}</p>;
  }

  return (
    <div className="pb-24">
      <Link to="/materials" className="mb-4 inline-block min-h-[44px] text-sm font-semibold text-[var(--brand-primary)]">
        ← {t("materials.title")}
      </Link>
      <PageHeader title={t("materials.inventory.title")} subtitle={t("materials.inventory.subtitle")} />
      {loading ? <LoadingSpinner /> : null}
      <ErrorAlert message={error} onRetry={load} />

      {canEdit ? (
        <form
          className="mb-6 space-y-3 rounded-2xl border bg-[var(--brand-card)] p-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (!warehouseName.trim()) {
              setFormError(t("materials.inventory.warehouseRequired"));
              return;
            }
            setFormError("");
            setConfirmCreate(true);
          }}
        >
          <h2 className="text-base font-black">{t("materials.inventory.createTitle")}</h2>
          <p className="text-sm text-[var(--brand-muted)]">{t("materials.inventory.createHint")}</p>
          <label className="block text-sm font-semibold">
            {t("materials.inventory.warehouse")}
            <input
              value={warehouseName}
              onChange={(event) => setWarehouseName(event.target.value)}
              className="mt-1 min-h-[48px] w-full rounded-xl border px-3"
              maxLength={120}
              disabled={busy}
            />
          </label>
          <label className="block text-sm font-semibold">
            {t("common.notes")}
            <textarea
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              rows={2}
              maxLength={4000}
              className="mt-1 w-full rounded-xl border px-3 py-2"
              disabled={busy}
            />
          </label>
          {formError ? <p className="text-sm font-semibold text-red-600">{formError}</p> : null}
          <button
            type="submit"
            disabled={busy}
            className="min-h-[48px] rounded-xl px-4 font-bold text-white disabled:opacity-60"
            style={{ backgroundColor: "var(--brand-button)" }}
          >
            {t("materials.inventory.create")}
          </button>
        </form>
      ) : null}

      <div className="mb-4 flex flex-col gap-3 sm:flex-row">
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t("materials.inventory.search")}
          className="min-h-[48px] flex-1 rounded-xl border px-3"
        />
        <select
          value={status}
          onChange={(event) => setStatus(event.target.value)}
          className="min-h-[48px] rounded-xl border px-3 sm:w-56"
        >
          {STATUSES.map((item) => (
            <option key={item || "all"} value={item}>
              {item ? t(`materials.inventory.status.${item}`) : t("materials.inventory.allStatuses")}
            </option>
          ))}
        </select>
      </div>

      {!loading && rows.length === 0 ? (
        <div className="rounded-2xl border border-dashed bg-[var(--brand-card)] px-4 py-12 text-center text-[var(--brand-muted)]">
          {t("materials.inventory.empty")}
        </div>
      ) : null}

      <div className="hidden overflow-x-auto rounded-2xl border bg-[var(--brand-card)] md:block">
        <table className="min-w-[960px] w-full text-left text-sm">
          <thead className="border-b text-xs uppercase text-[var(--brand-muted)]">
            <tr>
              <th className="px-3 py-3">{t("materials.inventory.document")}</th>
              <th className="px-3 py-3">{t("materials.inventory.warehouse")}</th>
              <th className="px-3 py-3">{t("materials.inventory.createdAt")}</th>
              <th className="px-3 py-3">{t("materials.inventory.owner")}</th>
              <th className="px-3 py-3">{t("materials.inventory.materials")}</th>
              <th className="px-3 py-3">{t("materials.inventory.counted")}</th>
              <th className="px-3 py-3">{t("materials.inventory.remaining")}</th>
              <th className="px-3 py-3">{t("materials.inventory.shortageValue")}</th>
              <th className="px-3 py-3">{t("materials.inventory.surplusValue")}</th>
              <th className="px-3 py-3">{t("materials.inventory.state")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className="border-b last:border-0">
                <td className="px-3 py-3 font-bold">
                  <Link className="text-[var(--brand-primary)]" to={`/materials/inventories/${row.id}`}>{row.document_number}</Link>
                </td>
                <td className="px-3 py-3">{row.warehouse_name}</td>
                <td className="px-3 py-3">{row.created_at ? formatDateTime(row.created_at) : ""}</td>
                <td className="px-3 py-3">{row.created_by}</td>
                <td className="px-3 py-3">{formatNumber(row.summary?.material_count || 0)}</td>
                <td className="px-3 py-3">{formatNumber(row.summary?.counted_count || 0)}</td>
                <td className="px-3 py-3">{formatNumber(row.summary?.remaining_count || 0)}</td>
                <td className="px-3 py-3 text-rose-700">{formatNumber(row.summary?.shortage_value || 0)}</td>
                <td className="px-3 py-3 text-emerald-700">{formatNumber(row.summary?.surplus_value || 0)}</td>
                <td className="px-3 py-3"><StatusBadge status={row.status} t={t} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid gap-3 md:hidden">
        {rows.map((row) => (
          <Link key={row.id} to={`/materials/inventories/${row.id}`} className="rounded-2xl border bg-[var(--brand-card)] p-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="font-black">{row.document_number}</p>
                <p className="text-sm text-[var(--brand-muted)]">{row.warehouse_name}</p>
              </div>
              <StatusBadge status={row.status} t={t} />
            </div>
            <p className="mt-2 text-sm">{row.created_by} · {row.created_at ? formatDateTime(row.created_at) : ""}</p>
            <p className="mt-2 text-sm">
              {t("materials.inventory.materials")} {formatNumber(row.summary?.material_count || 0)} · {t("materials.inventory.counted")} {formatNumber(row.summary?.counted_count || 0)} · {t("materials.inventory.remaining")} {formatNumber(row.summary?.remaining_count || 0)}
            </p>
          </Link>
        ))}
      </div>

      {confirmCreate ? (
        <div className="fixed inset-0 z-50 flex items-end bg-black/50 p-3 sm:items-center sm:justify-center">
          <div className="w-full max-w-md rounded-3xl bg-[var(--brand-card)] p-6">
            <h3 className="text-lg font-black">{t("materials.inventory.confirmCreateTitle")}</h3>
            <p className="mt-2 text-sm text-[var(--brand-muted)]">{t("materials.inventory.confirmCreateText")}</p>
            <div className="mt-4 flex gap-2">
              <button type="button" disabled={busy} onClick={createDocument} className="min-h-[48px] flex-1 rounded-xl font-bold text-white disabled:opacity-60" style={{ backgroundColor: "var(--brand-button)" }}>
                {busy ? t("common.saving") : t("materials.inventory.create")}
              </button>
              <button type="button" disabled={busy} onClick={() => setConfirmCreate(false)} className="min-h-[48px] flex-1 rounded-xl border font-bold">
                {t("common.cancel")}
              </button>
            </div>
          </div>
        </div>
      ) : null}
      <Toast message={toast} type={toast === t("materials.inventory.created") ? "success" : "error"} onClose={() => setToast("")} />
    </div>
  );
}

export { StatusBadge };
