import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api/client";
import DashboardClock from "../components/dashboard/DashboardClock";
import OnlineOperatorsTable from "../components/dashboard/OnlineOperatorsTable";
import Card from "../components/ui/Card";
import ErrorAlert from "../components/ui/ErrorAlert";
import PageHeader from "../components/ui/PageHeader";
import { CardSkeleton } from "../components/ui/Skeleton";
import { isWidgetEnabled } from "../constants/controlCenter";
import { useAuth } from "../context/AuthContext";
import { useLocale } from "../context/LocaleContext";
import { useUiConfig } from "../hooks/useUiConfig";
import { useFeatureFlags } from "../hooks/useFeatureFlags";

const KPI_CARDS = [
  { key: "orders", labelKey: "dashboard.orders", emoji: "📦", to: "/orders" },
  { key: "production_jobs", labelKey: "dashboard.productionJobs", emoji: "🏭", to: "/mes/jobs" },
  { key: "finished_products", labelKey: "dashboard.finishedProducts", emoji: "✅", to: "/mes/terminal/warehouse" },
  { key: "shipped_orders", labelKey: "dashboard.shippedOrders", emoji: "🚚", to: "/logistics/delivered" },
  { key: "customers", labelKey: "dashboard.customers", emoji: "👥", to: "/crm" },
  { key: "materials", labelKey: "dashboard.materials", emoji: "🧱", to: "/materials" },
  { key: "llp_documents", labelKey: "dashboard.llpDocuments", emoji: "📄", to: "/logistics/llp" },
  { key: "export_shipments", labelKey: "dashboard.loadingPlans", emoji: "🌍", to: "/logistics/loading-plans" },
];

const QUICK_ACTIONS = [
  { labelKey: "dashboard.newOrder", emoji: "➕", to: "/orders" },
  { labelKey: "dashboard.newJob", emoji: "🛠️", to: "/mes/jobs/new" },
  { labelKey: "dashboard.materialReceipt", emoji: "📥", to: "/materials/receipts" },
  { labelKey: "dashboard.loadingPlan", emoji: "🚚", to: "/logistics/loading-plans" },
  { labelKey: "dashboard.reports", emoji: "📊", to: "/analytics" },
];

function formatNumber(value) {
  const n = Number(value || 0);
  return Number.isInteger(n) ? n.toLocaleString() : n.toFixed(1);
}

export default function DashboardPage() {
  const { t, formatNumber: formatLocaleNumber } = useLocale();
  const { isAdmin, hasPermission } = useAuth();
  const { config } = useUiConfig();
  const { traceabilityEnabled } = useFeatureFlags();
  const widgets = config?.dashboard_widgets || [];
  const [kpis, setKpis] = useState(null);
  const [analytics, setAnalytics] = useState(null);
  const [operators, setOperators] = useState([]);
  const [delayedCount, setDelayedCount] = useState(0);
  const [traceStats, setTraceStats] = useState(null);
  const [exportStats, setExportStats] = useState(null);
  const [currencyStats, setCurrencyStats] = useState(null);
  const [topDebtors, setTopDebtors] = useState(null);
  const [forecastAlerts, setForecastAlerts] = useState(null);
  const [gpsStats, setGpsStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = async () => {
    setError("");
    try {
      const kpiData = await api.dashboardKpis().catch(() => null);
      setKpis(kpiData);
      setLoading(false);
      const [
        operatorData,
        analyticsData,
        currencyData,
        debtorData,
        forecastData,
        exportData,
        gpsData,
      ] = await Promise.all([
        api.getOnlineOperators().catch(() => null),
        hasPermission("finance") ? api.getDashboardAnalytics().catch(() => null) : Promise.resolve(null),
        hasPermission("finance") ? api.currencyDashboard().catch(() => null) : Promise.resolve(null),
        hasPermission("orders") ? api.crmTopDebtors(5).catch(() => null) : Promise.resolve(null),
        hasPermission("warehouse") || hasPermission("materials_view")
          ? api.warehouseForecastAlerts(6).catch(() => null)
          : Promise.resolve(null),
        hasPermission("export_view") && isWidgetEnabled(widgets, "export_shipments")
          ? api.logisticsDashboard().catch(() => null)
          : Promise.resolve(null),
        hasPermission("export_view") ? api.gpsDashboard().catch(() => null) : Promise.resolve(null),
      ]);
      setOperators(operatorData?.operators || []);
      setAnalytics(analyticsData);
      setCurrencyStats(currencyData);
      setTopDebtors(debtorData);
      setForecastAlerts(forecastData);
      setExportStats(exportData?.shipments ?? null);
      setGpsStats(gpsData);
      if (isAdmin && isWidgetEnabled(widgets, "delayed_summary")) {
        const delayed = await api
          .controlCenterOrders({ delayed_only: true, limit: 200 })
          .catch(() => ({ summary: {} }));
        setDelayedCount(delayed?.summary?.delayed ?? 0);
      }
      if (isAdmin && traceabilityEnabled) {
        setTraceStats(await api.traceabilityDashboard().catch(() => null));
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const id = setInterval(load, 30000);
    return () => clearInterval(id);
  }, [hasPermission, isAdmin, traceabilityEnabled, widgets.length]);

  useEffect(() => {
    if (!hasPermission("export_view")) return undefined;
    const refreshGps = async () => {
      try {
        const gpsData = await api.gpsDashboard();
        setGpsStats(gpsData);
      } catch {
        /* keep last stats */
      }
    };
    refreshGps();
    const id = setInterval(refreshGps, 30000);
    return () => clearInterval(id);
  }, [hasPermission]);

  return (
    <div
        style={{
            backgroundColor: "rgb(255, 255, 255)",
            minHeight: "100vh"
        }}
    >
      <PageHeader title={t("dashboard.title")} subtitle={t("dashboard.subtitle")} />

      {isAdmin && isWidgetEnabled(widgets, "delayed_summary") && delayedCount > 0 ? (
        <Link
          to="/control-center"
          className="mb-4 block rounded-2xl border border-red-300 bg-red-50 px-4 py-3 text-sm font-semibold text-red-800"
        >
          {t("controlCenter.delayedAlert")} ({delayedCount})
        </Link>
      ) : null}

      {/* Quick Actions */}
      <div className="mb-6 flex flex-wrap gap-2">
        {QUICK_ACTIONS.map((action) => (
          <Link
            key={action.labelKey}
            to={action.to}
            className="flex items-center gap-2 rounded-2xl px-4 py-2.5 text-sm font-bold text-white shadow-sm transition hover:opacity-90"
            style={{
            backgroundColor: "var(--brand-button)",
            color: "var(--brand-button-text)",
            borderRadius: "var(--brand-radius)"
            }}
          >
            <span>{action.emoji}</span>
            {t(action.labelKey)}
          </Link>
        ))}
      </div>

      {/* KPI cards */}
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {loading && !kpis
          ? [1, 2, 3, 4, 5, 6, 7, 8].map((i) => <CardSkeleton key={i} />)
          : KPI_CARDS.map((card) => (
              <Link
                key={card.key}
                to={card.to}
                className="rounded-3xl border bg-[var(--brand-card)] p-4 shadow-sm transition hover:shadow-md"
                style={{
                borderRadius: "var(--brand-radius)",
                boxShadow: "0 0 8px rgba(0,0,0,.18)",
                color: "var(--brand-text)"
              }}
              >
                <div className="flex items-center justify-between">
                  <p className="text-xs font-semibold uppercase tracking-wide text-[var(--brand-muted)]">
                    {t(card.labelKey)}
                  </p>
                  <span className="text-lg">{card.emoji}</span>
                </div>
                <p className="mt-2 text-3xl font-black text-[var(--brand-text)]">
                  {kpis ? formatLocaleNumber(kpis[card.key] || 0) : "—"}
                </p>
              </Link>
            ))}
      </div>

      {isAdmin && traceabilityEnabled && traceStats ? (
        <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Card>
            <p className="text-sm text-[var(--brand-muted)]">{t("traceability.packagesToday")}</p>
            <p className="mt-2 text-2xl font-black">{traceStats.packages_today ?? 0}</p>
          </Card>
          <Card>
            <p className="text-sm text-[var(--brand-muted)]">{t("traceability.printedToday")}</p>
            <p className="mt-2 text-2xl font-black">{traceStats.printed_labels_today ?? 0}</p>
          </Card>
          <Card>
            <p className="text-sm text-[var(--brand-muted)]">{t("traceability.inWarehouse")}</p>
            <p className="mt-2 text-2xl font-black">{traceStats.packages_in_warehouse ?? 0}</p>
          </Card>
          <Card>
            <p className="text-sm text-[var(--brand-muted)]">{t("traceability.dispatchedToday")}</p>
            <p className="mt-2 text-2xl font-black">{traceStats.packages_dispatched_today ?? 0}</p>
          </Card>
        </div>
      ) : null}

      {/* Currency / Debtors / Forecast widget row */}
      <div className="mb-6 grid gap-4 lg:grid-cols-3">
        {currencyStats?.rates?.length ? (
          <Link
            to="/currencies"
            className="rounded-3xl border bg-[var(--brand-card)] p-5 shadow-sm transition hover:shadow-md"
          >
            <div className="mb-3 flex items-center justify-between">
              <h2 className="font-bold text-[var(--brand-text)]">💱 {t("dashboard.exchangeRates")}</h2>
              <span className="text-xs text-[var(--brand-muted)]">{t("dashboard.oneUnitToUzs")}</span>
            </div>
            <div className="space-y-2">
              {currencyStats.rates.map((rate) => {
                const delta =
                  rate.rate_to_base != null && rate.previous_rate != null
                    ? rate.rate_to_base - rate.previous_rate
                    : null;
                return (
                  <div key={rate.code} className="flex items-center justify-between text-sm">
                    <span className="font-mono font-bold text-[var(--brand-text)]">
                      {rate.code} {rate.symbol}
                    </span>
                    <span className="flex items-center gap-2">
                      <span className="font-bold text-[var(--brand-text)]">
                        {rate.rate_to_base != null ? rate.rate_to_base.toLocaleString() : "—"}
                      </span>
                      {delta != null && delta !== 0 ? (
                        <span className={delta > 0 ? "text-green-600" : "text-red-500"}>
                          {delta > 0 ? "▲" : "▼"}
                        </span>
                      ) : null}
                    </span>
                  </div>
                );
              })}
            </div>
          </Link>
        ) : null}

        {topDebtors?.debtors ? (
          <Link
            to="/crm"
            className="rounded-3xl border bg-[var(--brand-card)] p-5 shadow-sm transition hover:shadow-md"
          >
            <div className="mb-3 flex items-center justify-between">
              <h2 className="font-bold text-[var(--brand-text)]">💸 {t("dashboard.topDebtors")}</h2>
              <span className="text-xs text-[var(--brand-muted)]">UZS</span>
            </div>
            {topDebtors.debtors.length === 0 ? (
              <p className="text-sm text-[var(--brand-muted)]">{t("dashboard.noOutstandingDebt")}</p>
            ) : (
              <div className="space-y-2">
                {topDebtors.debtors.map((debtor) => (
                  <div key={debtor.customer} className="flex items-center justify-between text-sm">
                    <span className="truncate font-semibold text-[var(--brand-text)]">
                      {debtor.customer}
                    </span>
                    <span className="font-bold text-red-500">
                      {debtor.outstanding_debt.toLocaleString()}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </Link>
        ) : null}

        {forecastAlerts ? (
          <Link
            to="/materials/forecast"
            className="rounded-3xl border bg-[var(--brand-card)] p-5 shadow-sm transition hover:shadow-md"
          >
            <div className="mb-3 flex items-center justify-between">
              <h2 className="font-bold text-[var(--brand-text)]">📉 {t("dashboard.lowStockAlerts")}</h2>
              <span className="rounded-full bg-red-100 px-2 py-0.5 text-xs font-bold text-red-600">
                {forecastAlerts.total_low_stock ?? 0}
              </span>
            </div>
            {!forecastAlerts.alerts?.length ? (
              <p className="text-sm text-[var(--brand-muted)]">{t("dashboard.noLowStock")}</p>
            ) : (
              <div className="space-y-2">
                {forecastAlerts.alerts.map((alert) => (
                  <div key={alert.material_id} className="flex items-center justify-between text-sm">
                    <span className="truncate font-semibold text-[var(--brand-text)]">
                      {alert.name}
                    </span>
                    <span className="text-xs font-bold text-amber-600">
                      {alert.days_remaining != null
                        ? t("dashboard.daysLeft", { count: alert.days_remaining })
                        : `${formatNumber(alert.quantity)} ${alert.unit}`}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </Link>
        ) : null}
      </div>

      {gpsStats ? (
        <div className="mb-6">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-lg font-bold text-[var(--brand-text)]">🛰️ {t("dashboard.gpsFleet")}</h2>
            <Link to="/logistics/live-map" className="text-sm font-semibold text-[var(--brand-primary)]">
              {t("dashboard.fullMap")} →
            </Link>
          </div>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          <Link
            to="/logistics/live-map"
            className="rounded-3xl border bg-[var(--brand-card)] p-4 shadow-sm transition hover:shadow-md"
          >
            <p className="text-xs uppercase text-[var(--brand-muted)]">🚚 {t("common.online")}</p>
            <p className="mt-1 text-2xl font-black text-green-600">
              {gpsStats.online_trucks ?? 0}
              <span className="text-sm font-normal text-[var(--brand-muted)]">
                {" "}
                / {gpsStats.total_vehicles ?? 0}
              </span>
            </p>
          </Link>
          <Link
            to="/logistics/live-map"
            className="rounded-3xl border bg-[var(--brand-card)] p-4 shadow-sm transition hover:shadow-md"
          >
            <p className="text-xs uppercase text-[var(--brand-muted)]">🟢 {t("dashboard.moving")}</p>
            <p className="mt-1 text-2xl font-black text-green-600">
              {gpsStats.moving_vehicles ?? 0}
            </p>
          </Link>
          <Link
            to="/logistics/live-map"
            className="rounded-3xl border bg-[var(--brand-card)] p-4 shadow-sm transition hover:shadow-md"
          >
            <p className="text-xs uppercase text-[var(--brand-muted)]">🅿️ {t("dashboard.stopped")}</p>
            <p className="mt-1 text-2xl font-black text-amber-600">
              {gpsStats.stopped_vehicles ?? 0}
            </p>
          </Link>
          <div className="rounded-3xl border bg-[var(--brand-card)] p-4">
            <p className="text-xs uppercase text-[var(--brand-muted)]">⚡ {t("dashboard.averageSpeed")}</p>
            <p className="mt-1 text-2xl font-black">{gpsStats.average_speed_kmh ?? 0} km/h</p>
          </div>
          <Link
            to="/logistics/gps"
            className="rounded-3xl border bg-[var(--brand-card)] p-4 shadow-sm transition hover:shadow-md"
          >
            <p className="text-xs uppercase text-[var(--brand-muted)]">🕒 {t("dashboard.etaArrivals")}</p>
            {!gpsStats.eta_arrivals?.length ? (
              <p className="mt-1 text-sm text-[var(--brand-muted)]">{t("dashboard.noActiveTrips")}</p>
            ) : (
              <div className="mt-1 space-y-1">
                {gpsStats.eta_arrivals.slice(0, 2).map((row) => (
                  <p key={row.trip_id} className="truncate text-xs font-semibold">
                    {row.plate_number} → {row.destination || "—"}
                    {row.eta_hours != null ? ` (~${row.eta_hours}h)` : ""}
                  </p>
                ))}
              </div>
            )}
          </Link>
          </div>
          {gpsStats.live_vehicles?.length ? (
            <div className="mt-3 flex flex-wrap gap-2">
              {gpsStats.live_vehicles.map((v) => (
                <Link
                  key={v.vehicle_id}
                  to="/logistics/live-map"
                  className={`rounded-full border px-3 py-1 text-xs font-bold ${
                    v.online
                      ? v.moving
                        ? "border-green-300 bg-green-50 text-green-700"
                        : "border-emerald-300 bg-emerald-50 text-emerald-700"
                      : "border-gray-200 bg-gray-50 text-gray-500"
                  }`}
                >
                  {v.plate_number || `#${v.vehicle_id}`}
                  {v.online ? " · online" : " · offline"}
                </Link>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {isWidgetEnabled(widgets, "export_shipments") && exportStats ? (
        <Link
          to="/logistics/loading-plans"
          className="mb-6 grid gap-4 rounded-3xl border bg-[var(--brand-card)] p-5 shadow-sm transition hover:shadow-md sm:grid-cols-4"
        >
          <div>
            <p className="text-sm text-[var(--brand-muted)]">{t("dashboard.loadingPlans")}</p>
            <p className="mt-2 text-2xl font-black">{exportStats.total ?? 0}</p>
          </div>
          <div>
            <p className="text-sm text-[var(--brand-muted)]">{t("dashboard.planned")}</p>
            <p className="mt-2 text-xl font-black text-blue-600">{exportStats.planned ?? 0}</p>
          </div>
          <div>
            <p className="text-sm text-[var(--brand-muted)]">{t("dashboard.inTransit")}</p>
            <p className="mt-2 text-xl font-black text-amber-600">{exportStats.in_transit ?? 0}</p>
          </div>
          <div>
            <p className="text-sm text-[var(--brand-muted)]">{t("dashboard.delivered")}</p>
            <p className="mt-2 text-xl font-black text-green-600">{exportStats.delivered ?? 0}</p>
          </div>
        </Link>
      ) : null}

      <div className="mb-6 grid gap-4 lg:grid-cols-3">
        {isWidgetEnabled(widgets, "clock") ? <DashboardClock /> : null}
      </div>

      {isWidgetEnabled(widgets, "online_operators") ? (
        <Card className="mb-6">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-lg font-bold">{t("dashboard.onlineOperators")}</h2>
            <Link to="/operators" className="text-sm text-blue-600 hover:underline">
              {t("dashboard.details")}
            </Link>
          </div>
          <ErrorAlert message={error} onRetry={load} />
          <OnlineOperatorsTable operators={operators} loading={loading} />
        </Card>
      ) : null}

      {isWidgetEnabled(widgets, "production_chart") ? (
        <Card>
          <h2 className="mb-4 text-lg font-bold">{t("dashboard.productionStats")}</h2>
          <div className="min-h-64 min-w-0">
            {loading ? (
              <div className="h-full animate-pulse rounded-2xl bg-gray-100" />
            ) : analytics?.production_stats?.length ? (
              <ResponsiveContainer width="100%" height={256} minWidth={1}>
                <BarChart data={analytics.production_stats}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="stage" tick={{ fontSize: 10 }} />
                  <YAxis />
                  <Tooltip />
                  <Bar dataKey="count" fill="var(--brand-primary)" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <p className="py-12 text-center text-sm text-[var(--brand-muted)]">
                {t("dashboard.noChartData")}
              </p>
            )}
          </div>
        </Card>
      ) : null}
    </div>
  );
}
