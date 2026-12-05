export const INVENTORY_REASONS = [
  "SHORTAGE",
  "SURPLUS",
  "WRONG_LOCATION",
  "DAMAGED",
  "MEASUREMENT_ERROR",
  "LOT_ERROR",
  "MISSING_ISSUE",
  "CUTTING_SCRAP",
  "LOSS",
  "RECEIPT_VARIANCE",
  "OTHER",
];

export function roundQuantity(value) {
  return Math.round((Number(value) + Number.EPSILON) * 1e6) / 1e6;
}

export function lineVariance(systemQuantity, countedQuantity, unitCost) {
  if (countedQuantity === "" || countedQuantity == null || Number.isNaN(Number(countedQuantity))) {
    return { difference: null, differenceValue: null, kind: "pending" };
  }
  const difference = roundQuantity(Number(countedQuantity) - Number(systemQuantity || 0));
  const differenceValue = Math.round(difference * Number(unitCost || 0) * 100) / 100;
  const kind = Math.abs(difference) < 0.000001 ? "balanced" : difference > 0 ? "surplus" : "shortage";
  return { difference, differenceValue, kind };
}

export function profileRowMeters(row) {
  const length = Number(row.length_m);
  const pieces = Number(row.piece_count);
  if (!(length > 0) || !Number.isInteger(pieces) || pieces < 1) return null;
  return roundQuantity(length * pieces);
}

export function pieceTotal(rows) {
  let total = 0;
  const seen = new Set();
  for (const row of rows || []) {
    const length = Number(row.length_m);
    if (!(length > 0)) return null;
    const pieceId = String(row.piece_id || "").trim();
    if (pieceId) {
      if (seen.has(pieceId)) return null;
      seen.add(pieceId);
    }
    if (row.found === false) continue;
    total += length;
  }
  return roundQuantity(total);
}

export function profileTotal(rows) {
  let total = 0;
  for (const row of rows || []) {
    const meters = profileRowMeters(row);
    if (meters == null) return null;
    total += meters;
  }
  return roundQuantity(total);
}

export function duplicateProfileRows(rows) {
  const seen = new Set();
  for (const row of rows || []) {
    const key = [
      roundQuantity(Number(row.length_m) || 0),
      String(row.warehouse_name || "").trim().toLocaleLowerCase(),
      String(row.location_code || "").trim().toLocaleLowerCase(),
      String(row.lot_number || "").trim().toLocaleLowerCase(),
    ].join("|");
    if (seen.has(key)) return true;
    seen.add(key);
  }
  return false;
}

export function inventoryErrorMessage(error, t) {
  if (error?.status === 403) return t("materials.inventory.errors.permission");
  const code = error?.code;
  if (code) {
    const key = `materials.inventory.errors.${code}`;
    const translated = t(key);
    if (translated !== key) return translated;
  }
  if (error?.message && !/^request failed$/i.test(error.message)) return error.message;
  return t("materials.inventory.errors.generic");
}
