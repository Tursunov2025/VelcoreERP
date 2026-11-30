import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, getApiBase } from "../../api/client";
import BackButton from "../../components/ui/BackButton";
import MesBomEditor from "../../components/mes/MesBomEditor";
import MesRouteDesigner from "../../components/mes/MesRouteDesigner";
import MesDrawingsGallery from "../../components/mes/MesDrawingsGallery";
import ErrorAlert from "../../components/ui/ErrorAlert";
import LoadingSpinner from "../../components/ui/LoadingSpinner";
import PageHeader from "../../components/ui/PageHeader";
import Toast from "../../components/ui/Toast";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";

function resolveImageUrl(url) {
  if (!url) return null;
  if (url.startsWith("http")) return url;
  return `${getApiBase()}${url}`;
}

function formatQty(value) {
  const n = Number(value);
  if (Number.isNaN(n)) return "0";
  return Number.isInteger(n) ? String(n) : n.toFixed(2);
}

function StatCard({ label, value, hint }) {
  return (
    <div className="rounded-2xl border bg-[var(--brand-card)] p-4">
      <p className="text-sm text-[var(--brand-muted)]">{label}</p>
      <p className="mt-1 text-3xl font-black">{value}</p>
      {hint && <p className="mt-1 text-xs text-[var(--brand-muted)]">{hint}</p>}
    </div>
  );
}

export default function MesTemplateDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const fileRef = useRef(null);
  const { hasPermission, isAdmin } = useAuth();
  const { t } = useLocale();
  const canView = isAdmin || hasPermission("mes_view");
  const canEdit = isAdmin || hasPermission("mes_edit");
  const canDelete = isAdmin || hasPermission("mes_delete");
  const canDesignRoutes = isAdmin || hasPermission("mes_edit") || hasPermission("mes_routes_design");
  const canUploadDrawings = isAdmin || hasPermission("mes_edit") || hasPermission("mes_drawings_upload");
  const bomReadOnly = !canEdit;
  const routeReadOnly = !canDesignRoutes;
  const drawingsReadOnly = !canUploadDrawings;

  const [template, setTemplate] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [dupCode, setDupCode] = useState("");
  const [showDup, setShowDup] = useState(false);
  const [bomSummary, setBomSummary] = useState(null);
  const [routeSummary, setRouteSummary] = useState(null);
  const [drawingCount, setDrawingCount] = useState(0);
  const [templateLinks, setTemplateLinks] = useState([]);
  const [availableTemplates, setAvailableTemplates] = useState([]);
  const [childTemplateId, setChildTemplateId] = useState("");
  const [linkQuantity, setLinkQuantity] = useState("1");
  const [linkSearch, setLinkSearch] = useState("");
  const [linksLoading, setLinksLoading] = useState(false);
  const [linkSaving, setLinkSaving] = useState(false);


  const handleRouteChange = useCallback(
    (route) => {
      if (!route) return;
      setRouteSummary((prev) => ({
        ...(prev || {}),
        route_count: prev?.route_count ?? template?.route_count,
        default_route_id: route.is_default ? route.id : prev?.default_route_id,
        default_route_name: route.is_default ? route.name : prev?.default_route_name,
        default_route_version: route.is_default ? route.version : prev?.default_route_version,
        estimated_total_minutes: route.is_default
          ? route.estimated_total_minutes
          : prev?.estimated_total_minutes,
      }));
    },
    [template?.route_count]
  );

  const load = useCallback(async () => {
    if (!canView) return;
    setError("");
    try {
      const tpl = await api.mesGetTemplate(id);
      setTemplate(tpl);
      setBomSummary(tpl.bom_summary || null);
      setRouteSummary(tpl.route_summary || null);
      setDrawingCount(tpl.drawing_count ?? 0);
      setDupCode(`${tpl.code}-COPY`);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [canView, id]);

  useEffect(() => {
    load();
  }, [load]);

  const loadTemplateLinks = useCallback(async () => {
    if (!canView) return;
    setLinksLoading(true);
    try {
      const [result, templatesResult] = await Promise.all([
        api.mesGetTemplateLinks(id, true),
        api.mesGetTemplates(),
      ]);
      setTemplateLinks(result.links || []);
      setAvailableTemplates(
        (templatesResult.templates || []).filter(
          (item) => String(item.id) !== String(id)
        )
      );
    } catch (err) {
      setToast(err.message);
    } finally {
      setLinksLoading(false);
    }
  }, [canView, id]);

  useEffect(() => {
    loadTemplateLinks();
  }, [loadTemplateLinks]);

  const addTemplateLink = async () => {
    if (!childTemplateId || Number(linkQuantity) <= 0) {
      setToast("Shablon va miqdor koeffitsiyentini to‘g‘ri kiriting");
      return;
    }
    setLinkSaving(true);
    try {
      await api.mesAddTemplateLink(id, {
        child_template_id: Number(childTemplateId),
        required_quantity: Number(linkQuantity),
      });
      setChildTemplateId("");
      setLinkQuantity("1");
      await loadTemplateLinks();
      setToast("Bog‘langan shablon qo‘shildi");
    } catch (err) {
      setToast(err.message);
    } finally {
      setLinkSaving(false);
    }
  };

  const toggleTemplateLink = async (link) => {
    try {
      await api.mesUpdateTemplateLink(id, link.id, {
        is_active: !link.is_active,
      });
      await loadTemplateLinks();
      setToast(link.is_active ? "Bog‘lanish o‘chirildi" : "Bog‘lanish yoqildi");
    } catch (err) {
      setToast(err.message);
    }
  };

  const removeTemplateLink = async (link) => {
    const name = link.child_template_name || link.child_template_code || "shablon";
    if (!window.confirm(`${name} — bog‘lanishni olib tashlaysizmi?`)) return;
    try {
      await api.mesDeleteTemplateLink(id, link.id);
      await loadTemplateLinks();
      setToast("Bog‘lanish olib tashlandi");
    } catch (err) {
      setToast(err.message);
    }
  };

  const uploadImage = async (e) => {
    const file = e.target.files?.[0];
    if (!file || !canEdit) return;
    try {
      const updated = await api.mesUploadTemplateImage(id, file);
      setTemplate(updated);
      setToast(t("mes.uploadImage"));
    } catch (err) {
      setToast(err.message);
    }
  };

  const duplicate = async () => {
    if (!dupCode.trim()) return;
    try {
      const copy = await api.mesDuplicateTemplate(id, dupCode.trim());
      setToast(t("mes.duplicate"));
      navigate(`/mes/templates/${copy.id}`);
    } catch (err) {
      setToast(err.message);
    }
  };

  const remove = async () => {
    if (!window.confirm(`${template.code} — ${t("mes.confirmDelete")}?`)) return;
    try {
      await api.mesDeleteTemplate(id);
      navigate("/mes/templates");
    } catch (err) {
      setToast(err.message);
    }
  };

  if (!canView) {
    return <p className="py-12 text-center text-red-500">{t("mes.noAccess")}</p>;
  }

  if (loading) return <LoadingSpinner />;
  if (!template) return <ErrorAlert message={error || "Not found"} />;

  const img = resolveImageUrl(template.image_url);

  useEffect(() => {
    if (window.location.hash !== "#template-links") return undefined;
    const timer = window.setTimeout(() => {
      document.getElementById("template-links")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 50);
    return () => window.clearTimeout(timer);
  }, [template]);
  const summary = bomSummary || template.bom_summary || {};
  const routes = routeSummary || template.route_summary || {};

  return (
    <div
      className="space-y-6 rounded-2xl bg-slate-50 p-2 text-slate-900 sm:p-4"
      style={{
        backgroundColor: "#f8fafc",
        color: "#0f172a",
        "--brand-background": "#f8fafc",
        "--brand-card": "#ffffff",
        "--brand-text": "#0f172a",
        "--brand-heading": "#0f172a",
        "--brand-muted": "#64748b",
        "--brand-border": "#e2e8f0",
        "--brand-primary": "#2563eb",
        "--brand-link": "#2563eb",
        "--brand-secondary": "#eff6ff",
        "--brand-button": "#2563eb",
        "--brand-button-text": "#ffffff",
        "--brand-input-background": "#ffffff",
        "--brand-input-text": "#0f172a",
        "--brand-input-border": "#cbd5e1",
        "--brand-table-header": "#f1f5f9",
        "--brand-table-header-text": "#475569",
        "--brand-table-row": "#ffffff"
      }}
    >
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <BackButton fallback="/mes/templates" label={t("mes.templatesTitle")} />
        <div className="flex flex-wrap gap-2">
          {canEdit && (
            <Link
              to={`/mes/templates/${id}/edit`}
              className="rounded-xl border px-4 py-2 text-sm font-semibold"
            >
              {t("mes.editTemplate")}
            </Link>
          )}
          {canEdit && (
            <button
              type="button"
              onClick={() => setShowDup((v) => !v)}
              className="rounded-xl border px-4 py-2 text-sm font-semibold"
            >
              {t("mes.duplicate")}
            </button>
          )}
          {canDelete && (
            <button
              type="button"
              onClick={remove}
              className="rounded-xl border border-red-200 px-4 py-2 text-sm font-semibold text-red-600"
            >
              {t("mes.delete")}
            </button>
          )}
        </div>
      </div>

      <PageHeader
        title={template.name}
        subtitle={`${template.code}${template.category_name ? ` · ${template.category_name}` : ""}`}
      />

      {showDup && canEdit && (
        <div className="mb-4 flex flex-wrap gap-2 rounded-xl border bg-amber-50 p-4">
          <input
            value={dupCode}
            onChange={(e) => setDupCode(e.target.value.toUpperCase())}
            placeholder={t("mes.duplicateCode")}
            className="rounded-xl border px-4 py-2 font-mono uppercase"
          />
          <button
            type="button"
            onClick={duplicate}
            className="rounded-xl px-4 py-2 font-bold text-white"
            style={{ backgroundColor: "var(--brand-button)" }}
          >
            {t("mes.duplicate")}
          </button>
        </div>
      )}

      <div className="mb-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <StatCard label={t("mes.bomPartsCount")} value={summary.parts_count ?? template.bom_count ?? 0} />
        <StatCard
          label={t("mes.totalRequired")}
          value={formatQty(summary.total_required_quantity ?? 0)}
        />
        <StatCard
          label={t("mes.totalProduced")}
          value={formatQty(summary.total_produced_quantity ?? 0)}
        />
        <StatCard
          label={t("mes.totalAccepted")}
          value={formatQty(summary.total_accepted_quantity ?? 0)}
        />
        <StatCard
          label={t("mes.totalRejected")}
          value={formatQty(summary.total_rejected_quantity ?? 0)}
        />
      </div>

      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label={t("mes.routeCount")} value={routes.route_count ?? template.route_count ?? 0} />
        <StatCard
          label={t("mes.defaultRoute")}
          value={
            routes.default_route_name
              ? `${routes.default_route_name}${routes.default_route_version ? ` v${routes.default_route_version}` : ""}`
              : "—"
          }
        />
        <StatCard
          label={t("mes.estimatedTotal")}
          value={`${routes.estimated_total_minutes ?? template.estimated_total_minutes ?? 0} min`}
        />
        <StatCard label={t("mes.drawingCount")} value={drawingCount} />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
        <aside className="overflow-hidden rounded-2xl border border-blue-900 bg-gradient-to-b from-[#082b5c] via-[#061f46] to-[#031633] p-4 text-white shadow-xl">
          <div className="mb-5">
            <p className="text-xl font-black tracking-tight">{template.name}</p>
            <p className="mt-1 text-sm text-blue-200">
              {template.code}{template.category_name ? ` · ${template.category_name}` : ""}
            </p>
            <span className={`mt-3 inline-flex rounded-full px-3 py-1 text-xs font-bold ${
              template.is_active ? "bg-emerald-500/20 text-emerald-300" : "bg-white/10 text-slate-300"
            }`}>
              {template.is_active ? "● Faol" : "● Faol emas"}
            </span>
          </div>

          <div className="flex aspect-square items-center justify-center overflow-hidden rounded-xl border border-white/20 bg-white p-3">
            {img ? (
              <img src={img} alt={template.name} className="h-full w-full object-contain" />
            ) : (
              <span className="text-5xl text-slate-300">📦</span>
            )}
          </div>

          {canEdit && (
            <div className="mt-3">
              <input
                ref={fileRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={uploadImage}
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="w-full rounded-xl border border-blue-300/40 bg-white/10 py-2 text-sm font-semibold text-white transition hover:bg-white/20"
              >
                {img ? t("mes.changeImage") : t("mes.uploadImage")}
              </button>
            </div>
          )}

          <div className="mt-5 border-t border-white/15 pt-4">
            <h3 className="mb-3 font-bold">Asosiy o‘lchamlar</h3>
            {[
              [t("mes.lengthMm"), template.length_mm, "mm"],
              [t("mes.heightMm"), template.height_mm, "mm"],
              [t("mes.widthMm"), template.width_mm, "mm"],
              [t("mes.weightKg"), template.weight_kg, "kg"],
            ].map(([label, value, unit]) => (
              <div key={label} className="flex justify-between gap-2 border-b border-white/10 py-2 text-sm">
                <span className="text-blue-200">{label}</span>
                <strong>{value ?? "—"}{value != null ? ` ${unit}` : ""}</strong>
              </div>
            ))}
          </div>
        </aside>

        <div className="rounded-2xl border bg-[var(--brand-card)] p-6">
          <h3 className="mb-4 text-lg font-bold">{t("mes.basicInfo")}</h3>
          <dl className="grid gap-3 sm:grid-cols-2">
            <div>
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.templateCode")}</dt>
              <dd className="font-mono font-semibold">{template.code}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.category")}</dt>
              <dd>{template.category_name || t("mes.noCategory")}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.qrPrefix")}</dt>
              <dd className="font-mono">{template.qr_prefix || "—"}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.active")}</dt>
              <dd>{template.is_active ? "✓" : "—"}</dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.description")}</dt>
              <dd>{template.description || "—"}</dd>
            </div>
          </dl>

          <h3 className="mb-3 mt-6 text-lg font-bold">{t("mes.dimensions")}</h3>
          <dl className="grid gap-3 sm:grid-cols-2">
            <div>
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.lengthMm")}</dt>
              <dd>{template.length_mm ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.widthMm")}</dt>
              <dd>{template.width_mm ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.heightMm")}</dt>
              <dd>{template.height_mm ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-xs text-[var(--brand-muted)]">{t("mes.weightKg")}</dt>
              <dd>{template.weight_kg ?? "—"}</dd>
            </div>
          </dl>
        </div>
      </div>


      <section id="template-links" className="mt-6 rounded-2xl border bg-[var(--brand-card)] p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-lg font-bold">Bog‘langan shablonlar</h3>
            <p className="mt-1 text-sm text-[var(--brand-muted)]">
              Ushbu shablon BOM tarkibiga qo‘shimcha shablonlar avtomatik qo‘shiladi.
              Miqdor koeffitsiyenti ichma-ich bog‘lanishlarda ko‘paytiriladi.
            </p>
          </div>
          <span className="rounded-lg bg-gray-100 px-3 py-1 text-sm font-semibold">
            {templateLinks.filter((item) => item.is_active).length} ta faol
          </span>
        </div>

        {canEdit && (
          <div className="mb-5 grid gap-3 rounded-xl border p-3 sm:grid-cols-[1fr_150px_auto]">
            <div>
              <label className="mb-1 block text-xs font-semibold text-[var(--brand-muted)]">
                Qo‘shiladigan shablon
              </label>
              <input
                value={linkSearch}
                onChange={(e) => setLinkSearch(e.target.value)}
                placeholder="Kod yoki nom bo‘yicha qidirish..."
                className="mb-2 w-full rounded-xl border px-3 py-2 text-sm"
              />
              <select
                value={childTemplateId}
                onChange={(e) => setChildTemplateId(e.target.value)}
                className="w-full rounded-xl border px-3 py-2 text-sm"
              >
                <option value="">Shablonni tanlang</option>
                {availableTemplates
                  .filter((item) =>
                    `${item.code || ""} ${item.name || ""}`
                      .toLowerCase()
                      .includes(linkSearch.toLowerCase())
                  )
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.code} — {item.name}
                    </option>
                  ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-[var(--brand-muted)]">
                Miqdor koeffitsiyenti
              </label>
              <input
                type="number"
                min="0.0001"
                step="0.01"
                value={linkQuantity}
                onChange={(e) => setLinkQuantity(e.target.value)}
                className="w-full rounded-xl border px-3 py-2 text-sm"
              />
            </div>
            <div className="flex items-end">
              <button
                type="button"
                disabled={linkSaving || !childTemplateId}
                onClick={addTemplateLink}
                className="w-full rounded-xl px-4 py-2 text-sm font-bold text-white disabled:opacity-50"
                style={{ backgroundColor: "var(--brand-button)" }}
              >
                {linkSaving ? "Saqlanmoqda..." : "＋ Qo‘shish"}
              </button>
            </div>
          </div>
        )}

        {linksLoading ? (
          <p className="py-4 text-sm text-[var(--brand-muted)]">Yuklanmoqda...</p>
        ) : templateLinks.length === 0 ? (
          <p className="rounded-xl border border-dashed p-5 text-center text-sm text-[var(--brand-muted)]">
            Hozircha bog‘langan shablonlar mavjud emas.
          </p>
        ) : (
          <div className="space-y-2">
            {templateLinks.map((link) => (
              <div
                key={link.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-bold">
                      {link.child_template_code || `#${link.child_template_id}`}
                    </span>
                    <span className="font-semibold">
                      {link.child_template_name || "Nomsiz shablon"}
                    </span>
                    <span className={`rounded-full px-2 py-0.5 text-xs ${
                      link.is_active
                        ? "bg-green-100 text-green-700"
                        : "bg-gray-100 text-gray-500"
                    }`}>
                      {link.is_active ? "Faol" : "O‘chirilgan"}
                    </span>
                  </div>
                  <p className="mt-1 text-sm text-[var(--brand-muted)]">
                    Koeffitsiyent: <strong>{formatQty(link.required_quantity)}</strong>
                    {link.sort_order ? ` · Tartib: ${link.sort_order}` : ""}
                  </p>
                </div>
                {canEdit && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => toggleTemplateLink(link)}
                      className="rounded-lg border px-3 py-2 text-xs font-semibold"
                    >
                      {link.is_active ? "O‘chirish" : "Yoqish"}
                    </button>
                    <button
                      type="button"
                      onClick={() => removeTemplateLink(link)}
                      className="rounded-lg border border-red-200 px-3 py-2 text-xs font-semibold text-red-600"
                    >
                      Olib tashlash
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <div className="mt-6">
        <MesBomEditor
          templateId={id}
          readOnly={bomReadOnly}
          onSummaryChange={setBomSummary}
        />
      </div>

      <div className="mt-6">
        <MesRouteDesigner
          templateId={id}
          readOnly={routeReadOnly}
          onRouteChange={handleRouteChange}
        />
      </div>

      <div className="mt-6">
        <MesDrawingsGallery
          templateId={id}
          readOnly={drawingsReadOnly}
          onCountChange={setDrawingCount}
        />
      </div>

      {error && <ErrorAlert message={error} />}
      <Toast message={toast} onClose={() => setToast("")} />
    </div>
  );
}
