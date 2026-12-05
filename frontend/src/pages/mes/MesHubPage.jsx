import { Link } from "react-router-dom";
import PageHeader from "../../components/ui/PageHeader";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";
import { useFeatureFlags } from "../../hooks/useFeatureFlags";

export default function MesHubPage() {
  const { hasPermission, isAdmin } = useAuth();
  const { t } = useLocale();
  const { traceabilityEnabled } = useFeatureFlags();
  const canView = hasPermission("mes_view");
  const canLazer = isAdmin || hasPermission("mes_terminal_lazer");
  const canProbivka = isAdmin || hasPermission("mes_terminal_probivka");
  const canSimKesish = isAdmin || hasPermission("mes_terminal_sim_kesish");
  const canKantofka = isAdmin || hasPermission("mes_terminal_kantofka");
  const canSvarshik = isAdmin || hasPermission("mes_terminal_svarshik");
  const canYigish = isAdmin || hasPermission("mes_terminal_yigish");
  const canLaminat = canView || isAdmin || hasPermission("mes_terminal_laminat");
  const canKraska = isAdmin || hasPermission("mes_terminal_kraska");
  const canTemirTozalash = isAdmin || hasPermission("mes_terminal_temir_tozalash");
  const canQc = isAdmin || hasPermission("mes_terminal_qc");
  const canPackaging = isAdmin || hasPermission("mes_terminal_packaging");
  const canWarehouse = isAdmin || hasPermission("mes_terminal_warehouse");
  const canDispatch = isAdmin || hasPermission("mes_terminal_dispatch");
  const canLlp = isAdmin || hasPermission("llp_view");

  if (!canView && !canLazer && !canProbivka && !canSimKesish && !canKantofka && !canSvarshik && !canYigish && !canLaminat && !canKraska && !canTemirTozalash && !canQc && !canPackaging && !canWarehouse && !canDispatch && !canLlp) {
    return (
      <p className="py-12 text-center text-red-500">{t("mes.noAccess")}</p>
    );
  }

  const cards = [
    ...(canLazer
      ? [
          {
            to: "/mes/terminal/lazer",
            title: t("mes.hubLazerTerminal"),
            desc: t("mes.hubLazerTerminalDesc"),
            emoji: "⚡",
          },
        ]
      : []),
    ...(canProbivka
      ? [
          {
            to: "/mes/terminal/probivka",
            title: t("mes.hubProbivkaTerminal"),
            desc: t("mes.hubProbivkaTerminalDesc"),
            emoji: "🔨",
          },
        ]
      : []),
    ...(canSimKesish
      ? [
          {
            to: "/mes/terminal/sim-kesish",
            title: t("mes.sim_kesishTerminal"),
            desc: t("mes.sim_kesishQueueSubtitle"),
            emoji: "✂️",
          },
        ]
      : []),
    ...(canKantofka
      ? [
          {
            to: "/mes/terminal/kantofka",
            title: t("mes.kantofkaTerminal"),
            desc: t("mes.kantofkaQueueSubtitle"),
            emoji: "🧷",
          },
        ]
      : []),
    ...(canSvarshik
      ? [
          {
            to: "/mes/terminal/svarshik",
            title: t("mes.hubSvarshikTerminal"),
            desc: t("mes.hubSvarshikTerminalDesc"),
            emoji: "🔥",
          },
        ]
      : []),
    ...(canKraska
      ? [
          {
            to: "/mes/terminal/kraska",
            title: t("mes.hubKraskaTerminal"),
            desc: t("mes.hubKraskaTerminalDesc"),
            emoji: "🎨",
          },
        ]
      : []),
    ...(canTemirTozalash
      ? [
          {
            to: "/mes/terminal/temir-tozalash",
            title: "Temir tozalash",
            desc: "Detallarni tozalash va brakni belgilash",
            emoji: "🧹",
          },
        ]
      : []),
    ...(canYigish
      ? [
          {
            to: "/mes/terminal/yigish",
            title: t("mes.hubYigishTerminal"),
            desc: t("mes.hubYigishTerminalDesc"),
            emoji: "🔧",
          },
        ]
      : []),
    ...(canLaminat
      ? [
          {
            to: "/mes/terminal/laminat",
            title: "Laminat terminali",
            desc: "Laminat detallarini bichish va bajarilishini hisobga olish",
            emoji: "🪵",
          },
        ]
      : []),
    ...(canQc
      ? [
          {
            to: "/mes/terminal/qc",
            title: t("mes.hubQcTerminal"),
            desc: t("mes.hubQcTerminalDesc"),
            emoji: "🔍",
          },
        ]
      : []),
    ...(canPackaging
      ? [
          {
            to: "/mes/terminal/packaging",
            title: t("mes.hubPackagingTerminal"),
            desc: t("mes.hubPackagingTerminalDesc"),
            emoji: "📦",
          },
        ]
      : []),
    ...(canWarehouse
      ? [
          {
            to: "/mes/terminal/warehouse",
            title: t("mes.hubWarehouseTerminal"),
            desc: t("mes.hubWarehouseTerminalDesc"),
            emoji: "🏢",
          },
        ]
      : []),
    ...(canDispatch
      ? [
          {
            to: "/mes/terminal/dispatch",
            title: t("mes.hubDispatchTerminal"),
            desc: t("mes.hubDispatchTerminalDesc"),
            emoji: "🚚",
          },
        ]
      : []),
    ...(canLlp
      ? [
          {
            to: "/mes/llp",
            title: "LLP hujjatlar markazi",
            desc: "Excel va PDF hujjatlarini yuklash, saqlash va ko‘rish",
            emoji: "📁",
          },
        ]
      : []),
    ...(canView
      ? [
          {
            to: "/mes/route-monitor",
            title: "Marshrut monitoringi",
            desc: "Loyiha detallarining terminal, oila va bosqich holati",
            emoji: "🧭",
          },
          {
            to: "/mes/monitor",
            title: t("mes.hubProductionMonitor"),
            desc: t("mes.hubProductionMonitorDesc"),
            emoji: "📊",
          },
          {
            to: "/mes/jobs",
            title: t("mes.hubJobs"),
            desc: t("mes.hubJobsDesc"),
            emoji: "🏭",
          },
          {
            to: "/mes/templates",
            title: t("mes.hubTemplates"),
            desc: t("mes.hubTemplatesDesc"),
            emoji: "📦",
          },
          {
            to: "/mes/brigades",
            title: "Brigadalar",
            desc: "Ishlab chiqarish bosqichlari bo‘yicha brigadir va ishchilarni boshqarish",
            emoji: "👷",
          },
          {
            to: "/mes/categories",
            title: t("mes.hubCategories"),
            desc: t("mes.hubCategoriesDesc"),
            emoji: "🗂️",
          },
          {
            to: "/mes/parts",
            title: t("mes.hubParts"),
            desc: t("mes.hubPartsDesc"),
            emoji: "🔩",
          },
          ...(traceabilityEnabled
            ? [
                {
                  to: "/scanner",
                  title: t("traceability.scannerTitle"),
                  desc: t("traceability.scannerSubtitle"),
                  emoji: "📷",
                },
              ]
            : []),
        ]
      : []),
    ...(hasPermission("bom_folder_import")
      ? [
          {
            to: "/mes/bom-folder-import",
            title: "Papkadan BOM import",
            desc: "Konstruktor papkasini oching, detallarni belgilang va bitta tugma bilan BOM'ga yozing",
            emoji: "📂",
          },
        ]
      : []),
  ];

  return (
    <div>
      <PageHeader title={t("mes.title")} subtitle={t("mes.subtitle")} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {cards.map((card) => (
          <Link
            key={card.to}
            to={card.to}
            className="rounded-2xl border bg-[var(--brand-card)] p-6 shadow-sm transition hover:border-[var(--brand-primary)]"
          >
            <span className="text-3xl">{card.emoji}</span>
            <h3 className="mt-3 text-lg font-bold">{card.title}</h3>
            <p className="mt-1 text-sm text-[var(--brand-muted)]">{card.desc}</p>
          </Link>
        ))}
      </div>
    </div>
  );
}
