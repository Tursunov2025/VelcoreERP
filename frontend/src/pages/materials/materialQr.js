/** Stable material identifier for a locally generated QR label. */

export function materialQrValue(material) {
  const barcode = String(material?.barcode || "").trim();
  if (barcode) return barcode;
  return String(material?.code || "").trim();
}

export function qrConflictIds(materials) {
  const owners = new Map();
  for (const material of materials || []) {
    const value = materialQrValue(material).toLocaleLowerCase();
    if (!value) continue;
    const ids = owners.get(value) || [];
    ids.push(material.id);
    owners.set(value, ids);
  }
  const conflicts = new Set();
  for (const ids of owners.values()) {
    if (ids.length > 1) ids.forEach((id) => conflicts.add(id));
  }
  return conflicts;
}

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[char]);
}

export function labelSheetHtml(labels, options = {}) {
  const mode = options.mode === "thermal" ? "thermal" : "a4";
  const width = clampMm(options.widthMm, 50);
  const height = clampMm(options.heightMm, 30);
  const cards = (labels || []).map((label) => `
    <article class="label">
      <div class="qr">${label.svg || ""}</div>
      <div class="text">
        <p class="code">${escapeHtml(label.code)}</p>
        <p class="name">${escapeHtml(label.name)}</p>
        <p class="meta">${escapeHtml(label.unit)} · ${escapeHtml(label.typeLabel)}</p>
        <p class="brand">VELCORE</p>
      </div>
    </article>`).join("");
  const page = mode === "thermal"
    ? `@page { size: ${width}mm ${height}mm; margin: 1.5mm; }`
    : "@page { size: A4; margin: 10mm; }";
  const layout = mode === "thermal"
    ? `.label { width: ${width - 3}mm; height: ${height - 3}mm; display: flex; gap: 1.5mm; align-items: center; overflow: hidden; break-after: page; }
       .qr, .qr svg { width: ${Math.max(12, Math.min(height - 6, Math.round(width * 0.42)))}mm; height: ${Math.max(12, Math.min(height - 6, Math.round(width * 0.42)))}mm; }
       .code { font-size: 8pt; } .name, .meta, .brand { font-size: 6.5pt; }`
    : `.sheet { display: grid; grid-template-columns: 1fr 1fr; gap: 8mm; }
       .label { min-height: 42mm; display: flex; gap: 4mm; align-items: center; padding: 4mm; border: 1px dashed #b8b8b8; break-inside: avoid; }
       .qr, .qr svg { width: 36mm; height: 36mm; }
       .code { font-size: 13pt; } .name { font-size: 11pt; }`;
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><title>VELCORE</title><style>
    ${page}
    * { box-sizing: border-box; }
    html, body { margin: 0; background: #fff; color: #000; }
    body, .label, .qr, svg { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    .label { background: #fff; color: #000; font-family: Arial, sans-serif; }
    .qr svg { display: block; }
    .text { min-width: 0; overflow: hidden; }
    .code, .name, .meta, .brand { margin: 0; overflow: hidden; }
    .code { font-weight: 800; }
    .name { margin-top: 1mm; line-height: 1.2; }
    .meta, .brand { margin-top: 0.8mm; }
    .brand { font-weight: 800; letter-spacing: 0.08em; }
    ${layout}
  </style></head><body><main class="sheet">${cards}</main></body></html>`;
}

function clampMm(value, fallback) {
  const number = Number(value);
  if (!Number.isFinite(number)) return fallback;
  return Math.min(150, Math.max(20, Math.round(number)));
}
