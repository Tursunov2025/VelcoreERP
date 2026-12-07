import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { isTraceabilityEnabledForRoutes } from "./constants/featureFlags";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { BrandingProvider, useBranding } from "./context/BrandingContext";
import { LocaleProvider } from "./context/LocaleContext";
import ProtectedRoute from "./components/layout/ProtectedRoute";
import AdminRoute from "./components/layout/AdminRoute";
import ThemeApplicator from "./components/layout/ThemeApplicator";
import LoginPage from "./pages/LoginPage";
import DashboardPage from "./pages/DashboardPage";
import WarehousePage from "./pages/WarehousePage";
import OperatorsPage from "./pages/OperatorsPage";
import AnalyticsPage from "./pages/AnalyticsPage";
import FinancePage from "./pages/FinancePage";
import InvoicesPage from "./pages/InvoicesPage";
import OrdersControlCenterPage from "./pages/OrdersControlCenterPage";
import ChatPage from "./pages/ChatPage";
import TasksPage from "./pages/TasksPage";
import LlpPage from "./pages/LlpPage";
import CrmPage from "./pages/CrmPage";
import CurrenciesPage from "./pages/CurrenciesPage";
import LiveMapPage from "./pages/LiveMapPage";
import DriverTrackingPage from "./pages/DriverTrackingPage";
import VehiclesPage from "./pages/VehiclesPage";
import DriversPage from "./pages/DriversPage";
import GpsMonitoringHubPage from "./pages/gps/GpsMonitoringHubPage";
import TransportTasksPage from "./pages/gps/TransportTasksPage";
import DriverMobilePage from "./pages/driver/DriverMobilePage";
import WarehouseForecastPage from "./pages/WarehouseForecastPage";
import MesHubPage from "./pages/mes/MesHubPage";
import MesBrigadesPage from "./pages/mes/MesBrigadesPage";
import MesCategoriesPage from "./pages/mes/MesCategoriesPage";
import MesPartsPage from "./pages/mes/MesPartsPage";
import MesTemplatesPage from "./pages/mes/MesTemplatesPage";
import BomFolderImportPage from "./pages/mes/BomFolderImportPage";
import MesTemplateFormPage from "./pages/mes/MesTemplateFormPage";
import MesTemplateDetailPage from "./pages/mes/MesTemplateDetailPage";
import MesJobsPage from "./pages/mes/MesJobsPage";
import MesJobFormPage from "./pages/mes/MesJobFormPage";
import MesJobDetailPage from "./pages/mes/MesJobDetailPage";
import LazerTerminalQueuePage from "./pages/mes/LazerTerminalQueuePage";
import LazerTerminalJobPage from "./pages/mes/LazerTerminalJobPage";
import ProbivkaTerminalQueuePage from "./pages/mes/ProbivkaTerminalQueuePage";
import ProbivkaTerminalJobPage from "./pages/mes/ProbivkaTerminalJobPage";
import SimKesishTerminalQueuePage from "./pages/mes/SimKesishTerminalQueuePage";
import SimKesishTerminalJobPage from "./pages/mes/SimKesishTerminalJobPage";
import KantofkaTerminalQueuePage from "./pages/mes/KantofkaTerminalQueuePage";
import KantofkaTerminalJobPage from "./pages/mes/KantofkaTerminalJobPage";
import SvarshikTerminalQueuePage from "./pages/mes/SvarshikTerminalQueuePage";
import YigishTerminalQueuePage from "./pages/mes/YigishTerminalQueuePage";
import LaminatTerminalQueuePage from "./pages/mes/LaminatTerminalQueuePage";
import LaminatTerminalJobPage from "./pages/mes/LaminatTerminalJobPage";
import YigishTerminalJobPage from "./pages/mes/YigishTerminalJobPage";
import SvarshikTerminalJobPage from "./pages/mes/SvarshikTerminalJobPage";
import SvarshikStockPage from "./pages/mes/SvarshikStockPage";
import MesProductionMonitorPage from "./pages/mes/MesProductionMonitorPage";
import RouteMonitorPage from "./pages/mes/RouteMonitorPage";
import KraskaTerminalQueuePage from "./pages/mes/KraskaTerminalQueuePage";
import TemirTozalashTerminalQueuePage from "./pages/mes/TemirTozalashTerminalQueuePage";
import KraskaTerminalJobPage from "./pages/mes/KraskaTerminalJobPage";
import TemirTozalashTerminalJobPage from "./pages/mes/TemirTozalashTerminalJobPage";
import QcTerminalQueuePage from "./pages/mes/QcTerminalQueuePage";
import QcTerminalJobPage from "./pages/mes/QcTerminalJobPage";
import MesQcRejectionReasonsPage from "./pages/mes/MesQcRejectionReasonsPage";
import PackagingTerminalQueuePage from "./pages/mes/PackagingTerminalQueuePage";
import PackagingTerminalJobPage from "./pages/mes/PackagingTerminalJobPage";
import WarehouseTerminalQueuePage from "./pages/mes/WarehouseTerminalQueuePage";
import WarehouseTerminalJobPage from "./pages/mes/WarehouseTerminalJobPage";
import MesWarehouseLocationsPage from "./pages/mes/MesWarehouseLocationsPage";
import DispatchTerminalQueuePage from "./pages/mes/DispatchTerminalQueuePage";
import DispatchTerminalJobPage from "./pages/mes/DispatchTerminalJobPage";
import MaterialsHubPage from "./pages/materials/MaterialsHubPage";
import MaterialsCategoriesPage from "./pages/materials/MaterialsCategoriesPage";
import MaterialsItemsPage from "./pages/materials/MaterialsItemsPage";
import MaterialsReceiptsPage from "./pages/materials/MaterialsReceiptsPage";
import MaterialsIssuesPage from "./pages/materials/MaterialsIssuesPage";
import MaterialsAdjustmentsPage from "./pages/materials/MaterialsAdjustmentsPage";
import MaterialsInventoryPage from "./pages/materials/MaterialsInventoryPage";
import MaterialsInventoryDetailPage from "./pages/materials/MaterialsInventoryDetailPage";
import MaterialsMovementsPage from "./pages/materials/MaterialsMovementsPage";
import MaterialPartBomPage from "./pages/materials/MaterialPartBomPage";
import AttendancePage from "./pages/attendance/AttendancePage";
import HrPage from "./pages/hr/HrPage";
import MaterialsShortagesPage from "./pages/materials/MaterialsShortagesPage";
import MaterialsConsumptionRulesPage from "./pages/materials/MaterialsConsumptionRulesPage";
import MaterialsConsumptionsPage from "./pages/materials/MaterialsConsumptionsPage";
import LoadingSpinner from "./components/ui/LoadingSpinner";
import MobileUpdateGate from "./components/mobile/MobileUpdateGate";
import PackagePassportPage from "./pages/traceability/PackagePassportPage";
import PublicPackageTrackPage from "./pages/traceability/PublicPackageTrackPage";
import PackageScannerPage from "./pages/traceability/PackageScannerPage";
import ProductTraceabilityPage from "./pages/traceability/ProductTraceabilityPage";
import PublicProductPassportPage from "./pages/traceability/PublicProductPassportPage";
import PublicDetailTrackPage from "./pages/traceability/PublicDetailTrackPage";
import PublicProjectPassportPage from "./pages/traceability/PublicProjectPassportPage";
import ProductionProjectsPage from "./pages/productionProjects/ProductionProjectsPage";
import ProductionProjectEditorPage from "./pages/productionProjects/ProductionProjectEditorPage";
import ProductionProjectDetailPage from "./pages/productionProjects/ProductionProjectDetailPage";
import ProfessionalFinishedWarehousePage from "./pages/finishedLogistics/FinishedWarehousePage";
import TripsPage from "./pages/finishedLogistics/TripsPage";
const LogisticsDashboardPage = lazy(() => import("./pages/logistics/LogisticsDashboardPage"));
const TripDetailPage = lazy(() => import("./pages/finishedLogistics/TripDetailPage"));
const CanonicalShipmentsPage = lazy(() => import("./pages/logistics/CanonicalShipmentsPage"));
const CanonicalTransportPage = lazy(() => import("./pages/logistics/CanonicalTransportPage"));
const CanonicalDriversPage = lazy(() => import("./pages/logistics/CanonicalDriversPage"));
const CanonicalGpsPage = lazy(() => import("./pages/logistics/CanonicalGpsPage"));
const CanonicalDeliveryHistoryPage = lazy(() => import("./pages/logistics/CanonicalDeliveryHistoryPage"));
const DisplayCenterPage = lazy(() => import("./pages/DisplayCenterPage"));
const DisplayRuntimePage = lazy(() => import("./pages/DisplayRuntimePage"));
const DisplayDesignerPage = lazy(() => import("./pages/DisplayDesignerPage"));

const PlatformAdministrationPage = lazy(() => import("./pages/PlatformAdministrationPage"));

function LoginRoute() {
  const { isLoggedIn, loading } = useAuth();
  if (loading) {
    return (
      <div
        className="flex min-h-screen items-center justify-center"
        style={{ backgroundColor: "var(--brand-background)" }}
      >
        <LoadingSpinner />
      </div>
    );
  }
  if (isLoggedIn) return <Navigate to="/" replace />;
  return <LoginPage />;
}

function CatchAllRoute() {
  const { isLoggedIn, loading } = useAuth();
  if (loading) {
    return (
      <div
        className="flex min-h-screen items-center justify-center"
        style={{ backgroundColor: "var(--brand-background)" }}
      >
        <LoadingSpinner />
      </div>
    );
  }
  return <Navigate to={isLoggedIn ? "/" : "/login"} replace />;
}

const LEGACY_ADMIN_SECTIONS = {
  company:"organization", users:"users", permissions:"roles", appearance:"appearance",
  menuVisibility:"navigation", dashboardWidgets:"dashboard", production:"production",
  productionStages:"production", warehouse:"warehouse-materials", materials:"warehouse-materials",
  costing:"costing", telegram:"integrations", backupSettings:"backup", backup:"backup",
  notifications:"integrations", chat:"integrations", labelPrinters:"integrations",
  migration:"backup", audit:"audit", mobileApp:"mobile", systemLogs:"system",
  orders:"system", shipments:"system", search:"system", online:"system", superAdmin:"system",
};

function LegacyAdminRedirect({ fallback = "organization" }) {
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const legacy = params.get("tab") || location.pathname.split("/").filter(Boolean).at(-1);
  params.delete("tab");
  params.set("section", LEGACY_ADMIN_SECTIONS[legacy] || fallback);
  return <Navigate replace to={`/admin?${params.toString()}`} />;
}

function LegacyLogisticsRedirect({ to }) {
  const location = useLocation();
  const [path, query=""] = to.split("?");
  const params = new URLSearchParams(query);
  new URLSearchParams(location.search).forEach((value,key)=>params.set(key,value));
  const suffix=params.toString();
  return <Navigate replace to={`${path}${suffix?`?${suffix}`:""}`} />;
}

function AppRoutes() {
  const traceabilityEnabled = isTraceabilityEnabledForRoutes();

  return (
    <Routes>
          <Route path="/login" element={<LoginRoute />} />
          <Route path="/driver" element={<DriverMobilePage />} />
          <Route path="/display/:displayCode" element={<Suspense fallback={<LoadingSpinner />}><DisplayRuntimePage /></Suspense>} />
          <Route path="/track/detail/:token" element={<PublicDetailTrackPage />} />
          {traceabilityEnabled ? (
            <Route path="/track/package/:labelCode" element={<PublicPackageTrackPage />} />
          ) : null}
          {traceabilityEnabled ? (
            <>
              <Route path="/track/product/:token" element={<PublicProductPassportPage />} />
              <Route path="/track/project/:token" element={<PublicProjectPassportPage />} />
            </>
          ) : null}
          <Route element={<ProtectedRoute />}>
            {traceabilityEnabled ? (
              <>
                <Route path="packages/:labelCode" element={<PackagePassportPage />} />
                <Route path="scanner" element={<PackageScannerPage />} />
                <Route path="traceability" element={<ProductTraceabilityPage />} />
                <Route path="traceability/products/:serial" element={<ProductTraceabilityPage />} />
              </>
            ) : null}
            <Route index element={<DashboardPage />} />
            <Route path="orders" element={<LegacyLogisticsRedirect to="/crm" />} />
            <Route path="production" element={<LegacyLogisticsRedirect to="/production-projects" />} />
            <Route path="production-projects" element={<ProductionProjectsPage />} />
            <Route path="production-projects/new" element={<ProductionProjectEditorPage />} />
            <Route path="production-projects/:id/edit" element={<ProductionProjectEditorPage />} />
            <Route path="production-projects/:id" element={<ProductionProjectDetailPage />} />
            <Route path="warehouse" element={<WarehousePage />} />
            <Route path="chat" element={<ChatPage />} />
            <Route path="tasks" element={<TasksPage />} />
            <Route path="crm" element={<CrmPage />} />
            <Route path="currencies" element={<CurrenciesPage />} />
            <Route path="logistics" element={<LogisticsDashboardPage />} />
            <Route path="logistics/shipments" element={<CanonicalShipmentsPage />} />
            <Route path="logistics/shipments/:id" element={<TripDetailPage />} />
            <Route path="logistics/loading" element={<CanonicalShipmentsPage loadingOnly />} />
            <Route path="logistics/transport" element={<CanonicalTransportPage />} />
            <Route path="logistics/drivers" element={<CanonicalDriversPage />} />
            <Route path="logistics/gps" element={<GpsMonitoringHubPage />} />
            <Route path="logistics/gps/tasks" element={<TransportTasksPage />} />
            <Route path="logistics/delivery-history" element={<CanonicalDeliveryHistoryPage />} />
            <Route path="logistics/finished-warehouse" element={<LegacyLogisticsRedirect to="/mes/finished-warehouse" />} />
            <Route path="logistics/loading-plans" element={<LegacyLogisticsRedirect to="/logistics/loading" />} />
            <Route path="logistics/loading-control" element={<LegacyLogisticsRedirect to="/logistics/loading" />} />
            <Route path="logistics/transports" element={<LegacyLogisticsRedirect to="/logistics/transport" />} />
            <Route path="logistics/live-map" element={<LegacyLogisticsRedirect to="/logistics/gps" />} />
            <Route path="logistics/in-transit" element={<LegacyLogisticsRedirect to="/logistics/shipments?status=in_transit" />} />
            <Route path="logistics/delivered" element={<LegacyLogisticsRedirect to="/logistics/delivery-history" />} />
            <Route path="logistics/llp" element={<LlpPage />} />
            <Route path="driver-tracking" element={<DriverTrackingPage />} />
            <Route path="materials/forecast" element={<WarehouseForecastPage />} />
            <Route path="mes" element={<MesHubPage />} />
            <Route path="mes/llp" element={<LlpPage />} />
            <Route path="mes/brigades" element={<MesBrigadesPage />} />
            <Route path="mes/categories" element={<MesCategoriesPage />} />
            <Route path="mes/parts" element={<MesPartsPage />} />
            <Route path="mes/templates" element={<MesTemplatesPage />} />
            <Route path="mes/bom-folder-import" element={<BomFolderImportPage />} />
            <Route path="mes/templates/new" element={<MesTemplateFormPage />} />
            <Route path="mes/templates/:id/edit" element={<MesTemplateFormPage />} />
            <Route path="mes/templates/:id" element={<MesTemplateDetailPage />} />
            <Route path="mes/jobs" element={<MesJobsPage />} />
            <Route path="mes/jobs/new" element={<MesJobFormPage />} />
            <Route path="mes/jobs/:id/edit" element={<MesJobFormPage />} />
            <Route path="mes/jobs/:id" element={<MesJobDetailPage />} />
            <Route path="mes/monitor" element={<MesProductionMonitorPage />} />
            <Route path="mes/route-monitor" element={<RouteMonitorPage />} />
            <Route path="mes/terminal/lazer" element={<LazerTerminalQueuePage />} />
            <Route path="mes/terminal/lazer/jobs/:id" element={<LazerTerminalJobPage />} />
            <Route path="mes/terminal/probivka" element={<ProbivkaTerminalQueuePage />} />
            <Route path="mes/terminal/probivka/jobs/:id" element={<ProbivkaTerminalJobPage />} />
            <Route path="mes/terminal/sim-kesish" element={<SimKesishTerminalQueuePage />} />
            <Route path="mes/terminal/sim-kesish/jobs/:id" element={<SimKesishTerminalJobPage />} />
            <Route path="mes/terminal/kantofka" element={<KantofkaTerminalQueuePage />} />
            <Route path="mes/terminal/kantofka/jobs/:id" element={<KantofkaTerminalJobPage />} />
            <Route path="mes/terminal/lazer/stock" element={<SvarshikStockPage mode="lazer" />} />
            <Route path="mes/terminal/probivka/stock" element={<SvarshikStockPage mode="probivka" />} />
            <Route path="mes/terminal/svarshik" element={<SvarshikTerminalQueuePage />} />
            <Route path="mes/terminal/yigish" element={<YigishTerminalQueuePage />} />
            <Route path="mes/terminal/laminat" element={<LaminatTerminalQueuePage />} />
            <Route path="mes/terminal/laminat/jobs/:id" element={<LaminatTerminalJobPage />} />
            <Route path="mes/terminal/yigish/jobs/:id" element={<YigishTerminalJobPage />} />
            <Route path="mes/terminal/svarshik/jobs/:id" element={<SvarshikTerminalJobPage />} />
            <Route path="mes/terminal/svarshik/stock" element={<SvarshikStockPage />} />
            <Route path="mes/terminal/kraska" element={<KraskaTerminalQueuePage />} />
            <Route path="mes/terminal/kraska/jobs/:id" element={<KraskaTerminalJobPage />} />
            <Route path="mes/terminal/temir-tozalash" element={<TemirTozalashTerminalQueuePage />} />
            <Route path="mes/terminal/temir-tozalash/jobs/:id" element={<TemirTozalashTerminalJobPage />} />
            <Route path="mes/terminal/qc" element={<QcTerminalQueuePage />} />
            <Route path="mes/terminal/qc/jobs/:id" element={<QcTerminalJobPage />} />
            <Route path="mes/qc/rejection-reasons" element={<MesQcRejectionReasonsPage />} />
            <Route path="mes/terminal/packaging" element={<PackagingTerminalQueuePage />} />
            <Route path="mes/terminal/packaging/jobs/:id" element={<PackagingTerminalJobPage />} />
            <Route path="mes/terminal/warehouse" element={<WarehouseTerminalQueuePage />} />
            <Route path="mes/terminal/warehouse/jobs/:id" element={<WarehouseTerminalJobPage />} />
            <Route path="mes/warehouse/locations" element={<MesWarehouseLocationsPage />} />
            <Route path="mes/finished-warehouse" element={<ProfessionalFinishedWarehousePage />} />
            <Route path="mes/finished-logistics/trips" element={<LegacyLogisticsRedirect to="/logistics/shipments" />} />
            <Route path="mes/finished-logistics/trips/:id" element={<TripDetailPage />} />
            <Route path="mes/finished-logistics/fleet" element={<LegacyLogisticsRedirect to="/logistics/gps" />} />
            <Route path="mes/finished-logistics/deliveries" element={<LegacyLogisticsRedirect to="/logistics/delivery-history" />} />
            <Route path="mes/terminal/dispatch" element={<LegacyLogisticsRedirect to="/logistics/loading" />} />
            <Route path="mes/terminal/dispatch/jobs/:id" element={<LegacyLogisticsRedirect to="/logistics/loading" />} />
            <Route path="materials" element={<MaterialsHubPage />} />
            <Route path="materials/categories" element={<MaterialsCategoriesPage />} />
            <Route path="materials/items" element={<MaterialsItemsPage />} />
            <Route path="materials/receipts" element={<MaterialsReceiptsPage />} />
            <Route path="materials/issues" element={<MaterialsIssuesPage />} />
            <Route path="materials/adjustments" element={<MaterialsAdjustmentsPage />} />
            <Route path="materials/inventories" element={<MaterialsInventoryPage />} />
            <Route path="materials/inventories/:inventoryId" element={<MaterialsInventoryDetailPage />} />
            <Route path="materials/movements" element={<MaterialsMovementsPage />} />
            <Route path="materials/shortages" element={<MaterialsShortagesPage />} />
            <Route path="materials/part-bom" element={<MaterialPartBomPage />} />
            <Route path="attendance" element={<AdminRoute permission="attendance_view"><AttendancePage /></AdminRoute>} />
            <Route path="hr/*" element={<HrPage />} />
            <Route path="materials/consumption-rules" element={<MaterialsConsumptionRulesPage />} />
            <Route path="materials/consumed-today" element={<MaterialsConsumptionsPage />} />
            <Route path="operators" element={<OperatorsPage />} />
            <Route path="analytics" element={<AnalyticsPage />} />
            <Route path="finance" element={<FinancePage />} />
            <Route path="invoices" element={<InvoicesPage />} />
            <Route path="control-center" element={<OrdersControlCenterPage />} />
            <Route
              path="admin"
              element={
                <Suspense fallback={<LoadingSpinner />}>
                  <AdminRoute permission="platform_admin_view"><PlatformAdministrationPage /></AdminRoute>
                </Suspense>
              }
            />
            <Route path="display-center/*" element={<Suspense fallback={<LoadingSpinner />}><DisplayCenterPage /></Suspense>} />
            <Route path="display-center/designer/:templateId" element={<Suspense fallback={<LoadingSpinner />}><DisplayDesignerPage /></Suspense>} />
            <Route path="settings/*" element={<LegacyAdminRedirect />} />
            <Route path="super-admin/*" element={<LegacyAdminRedirect fallback="system" />} />
          </Route>
          <Route path="*" element={<CatchAllRoute />} />
    </Routes>
  );
}

function AppProviders() {
  const { branding } = useBranding();

  return (
    <AuthProvider>
      <LocaleProvider brandingDefaults={branding}>
        <MobileUpdateGate>
          <ThemeApplicator>
            <AppRoutes />
          </ThemeApplicator>
        </MobileUpdateGate>
      </LocaleProvider>
    </AuthProvider>
  );
}

export default function AppRouter() {
  return (
    <BrowserRouter>
      <BrandingProvider>
        <AppProviders />
      </BrandingProvider>
    </BrowserRouter>
  );
}
