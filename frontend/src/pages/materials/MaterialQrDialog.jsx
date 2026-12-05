import { useEffect, useMemo, useState } from "react";
import QRCode from "qrcode";
import { labelSheetHtml, materialQrValue, qrConflictIds } from "./materialQr";

const QR_OPTIONS = {
  errorCorrectionLevel: "M",
  margin: 2,
  color: { dark: "#000000", light: "#ffffff" },
};

async function renderSvg(value) {
  const svg = await QRCode.toString(value, { ...QR_OPTIONS, type: "svg" });
  return svg.replace(/^<\?xml[^>]*>\s*/i, "");
}

export default function MaterialQrDialog({ materials, allMaterials, t, onClose }) {
  const [mode, setMode] = useState("a4");
  const [widthMm, setWidthMm] = useState(50);
  const [heightMm, setHeightMm] = useState(30);
  const [labels, setLabels] = useState([]);
  const [error, setError] = useState("");
  const conflicts = useMemo(() => qrConflictIds(allMaterials), [allMaterials]);
  const conflicted = materials.some((item) => conflicts.has(item.id));

  useEffect(() => {
    let active = true;
    setError("");
    Promise.all(materials.map(async (material) => {
      const value = materialQrValue(material);
      if (!value) return { ...material, svg: "", value: "" };
      return {
        code: material.code || "",
        name: material.name || "",
        unit: material.unitLabel || material.unit || "",
        typeLabel: material.typeLabel || material.material_type || "",
        value,
        svg: await renderSvg(value),
      };
    }))
      .then((rows) => { if (active) setLabels(rows.filter((row) => row.value)); })
      .catch(() => { if (active) setError(t("materials.qr.failed")); });
    return () => { active = false; };
  }, [materials, t]);

  const html = labelSheetHtml(labels, { mode, widthMm, heightMm });

  const download = async (format) => {
    const label = labels[0];
    if (!label) return;
    const filename = `${label.code || "material"}-qr.${format}`;
    if (format === "svg") {
      const blob = new Blob([label.svg], { type: "image/svg+xml" });
      saveBlob(blob, filename);
      return;
    }
    const dataUrl = await QRCode.toDataURL(label.value, { ...QR_OPTIONS, width: 1024 });
    const response = await fetch(dataUrl);
    saveBlob(await response.blob(), filename);
  };

  const printLabels = () => {
    const frame = document.createElement("iframe");
    frame.setAttribute("aria-hidden", "true");
    frame.style.position = "fixed";
    frame.style.right = "0";
    frame.style.bottom = "0";
    frame.style.width = "0";
    frame.style.height = "0";
    frame.style.border = "0";
    document.body.appendChild(frame);
    frame.onload = () => {
      frame.contentWindow?.focus();
      frame.contentWindow?.print();
      setTimeout(() => frame.remove(), 1000);
    };
    frame.srcdoc = html;
  };

  return (
    <div className="fixed inset-0 z-50 flex items-end bg-black/50 p-3 sm:items-center sm:justify-center">
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-3xl bg-[var(--brand-card)]">
        <div className="flex items-center justify-between gap-3 border-b px-4 py-3">
          <h2 className="text-lg font-black">{t("materials.qr.title")}</h2>
          <button type="button" onClick={onClose} className="min-h-[44px] rounded-xl border px-4 font-bold">{t("materials.qr.close")}</button>
        </div>
        <div className="grid gap-3 border-b p-4 sm:grid-cols-4">
          <label className="text-sm font-semibold">
            {t("materials.qr.format")}
            <select value={mode} onChange={(event) => setMode(event.target.value)} className="mt-1 min-h-[44px] w-full rounded-xl border px-3">
              <option value="a4">{t("materials.qr.a4")}</option>
              <option value="thermal">{t("materials.qr.thermal")}</option>
            </select>
          </label>
          <label className="text-sm font-semibold">
            {t("materials.qr.width")}
            <input type="number" min="20" max="150" value={widthMm} disabled={mode !== "thermal"} onChange={(event) => setWidthMm(event.target.value)} className="mt-1 min-h-[44px] w-full rounded-xl border px-3 disabled:opacity-50" />
          </label>
          <label className="text-sm font-semibold">
            {t("materials.qr.height")}
            <input type="number" min="20" max="150" value={heightMm} disabled={mode !== "thermal"} onChange={(event) => setHeightMm(event.target.value)} className="mt-1 min-h-[44px] w-full rounded-xl border px-3 disabled:opacity-50" />
          </label>
          <div className="flex flex-wrap items-end gap-2">
            {labels.length === 1 ? (
              <>
                <button type="button" onClick={() => download("png")} className="min-h-[44px] rounded-xl border px-3 text-sm font-bold">{t("materials.qr.downloadPng")}</button>
                <button type="button" onClick={() => download("svg")} className="min-h-[44px] rounded-xl border px-3 text-sm font-bold">{t("materials.qr.downloadSvg")}</button>
              </>
            ) : null}
            <button type="button" onClick={printLabels} disabled={!labels.length} className="min-h-[44px] rounded-xl px-4 text-sm font-bold text-white disabled:opacity-50" style={{ backgroundColor: "var(--brand-button)" }}>{t("materials.qr.print")}</button>
          </div>
        </div>
        {conflicted ? <p className="bg-amber-50 px-4 py-2 text-sm font-semibold text-amber-900">{t("materials.qr.duplicate")}</p> : null}
        {error ? <p className="px-4 py-2 text-sm font-semibold text-red-600">{error}</p> : null}
        <iframe title={t("materials.qr.preview")} className="min-h-[360px] w-full flex-1 bg-white" srcDoc={html} />
      </div>
    </div>
  );
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}
