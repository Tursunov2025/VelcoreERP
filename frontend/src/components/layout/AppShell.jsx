import { useLocation } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { useBranding } from "../../context/BrandingContext";
import LogoutButton from "./LogoutButton";
import MobileNav from "./MobileNav";
import Sidebar from "./Sidebar";
import UiQuickControls from "./UiQuickControls";
import ModuleStateGate from "./ModuleStateGate";

export default function AppShell({ children }) {
  const { username, role, department } = useAuth();
  const { branding } = useBranding();
  const { pathname } = useLocation();
  const isGpsTvMonitor =
    pathname === "/logistics/gps/monitor" ||
    pathname.startsWith("/logistics/gps/monitor/");

  if (isGpsTvMonitor) {
    return (
      <div className="min-h-screen overflow-hidden bg-[#070b14]">
        <ModuleStateGate>{children}</ModuleStateGate>
      </div>
    );
  }

  return (
    <div
      className="brand-page-enter flex min-h-screen"
      style={{
      backgroundColor: "var(--brand-background)"
      }}
    >
      <Sidebar username={username} role={department || role} />
      <div className="flex min-w-0 flex-1 flex-col pb-[calc(5.5rem+env(safe-area-inset-bottom))] md:pb-0">
        <header
  className="sticky top-0 z-30 flex items-center justify-between border-b border-gray-200 px-4 py-3 backdrop-blur md:hidden"
  style={{
      backgroundColor: "var(--brand-header)"
      }}
>
          <div>
            <p className="text-xs text-[var(--brand-muted)]">{branding.app_name}</p>
            <p className="font-bold text-[var(--brand-text)]">{username}</p>
          </div>
          <div className="flex items-center gap-2">
            <UiQuickControls compact variant="light" />
            <LogoutButton compact className="brand-btn bg-red-500 px-3 py-2 text-xs text-white" />
          </div>
        </header>
        <main
    className="flex-1 p-4 md:p-8"
    style={{
        color: "var(--brand-text)",
        backgroundColor: "rgb(255, 255, 255)"
    }}
>
    <ModuleStateGate>{children}</ModuleStateGate>
</main>
      </div>
      <MobileNav />
    </div>
  );
}
