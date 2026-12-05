import {
  duplicateProfileRows,
  inventoryErrorMessage,
  lineVariance,
  pieceTotal,
  profileTotal,
} from "../src/pages/materials/inventoryCount.js";

const t = (key) => (key === "materials.inventory.errors.inventory_line_version_conflict"
  ? "Qayta yuklang"
  : key === "materials.inventory.errors.permission"
    ? "Ruxsat yo'q"
    : key === "materials.inventory.errors.generic"
      ? "Xatolik"
      : key);

const total = profileTotal([
  { length_m: 6, piece_count: 10 },
  { length_m: 3, piece_count: 4 },
]);
if (total !== 72) throw new Error(`expected 72 metres, got ${total}`);
const pieces = pieceTotal([{ piece_id: 1, length_m: 6, found: true }, { piece_id: 2, length_m: 3, found: true }]);
if (pieces !== 9) throw new Error(`expected 9 metres from pieces, got ${pieces}`);
if (pieceTotal([{ piece_id: 1, length_m: 6 }, { piece_id: 1, length_m: 6 }]) !== null) throw new Error("duplicate piece should not total");
if (profileTotal([{ length_m: 6, piece_count: 0 }]) !== null) throw new Error("invalid profile row should not total");
if (!duplicateProfileRows([
  { length_m: 6, piece_count: 1, location_code: "A", lot_number: "1" },
  { length_m: 6, piece_count: 2, location_code: "a", lot_number: "1" },
])) throw new Error("duplicate profile rows were missed");

const shortage = lineVariance(25, 20, 100);
if (shortage.difference !== -5 || shortage.differenceValue !== -500 || shortage.kind !== "shortage") {
  throw new Error(`unexpected shortage ${JSON.stringify(shortage)}`);
}
const surplus = lineVariance(60, 72, 5000);
if (surplus.difference !== 12 || surplus.differenceValue !== 60000 || surplus.kind !== "surplus") {
  throw new Error(`unexpected surplus ${JSON.stringify(surplus)}`);
}
if (lineVariance(10, "", 5).kind !== "pending") throw new Error("blank count should stay pending");

const conflict = inventoryErrorMessage({ status: 409, code: "inventory_line_version_conflict", message: "server" }, t);
if (conflict !== "Qayta yuklang") throw new Error(conflict);
const denied = inventoryErrorMessage({ status: 403, message: "Permission required: materials_edit" }, t);
if (denied !== "Ruxsat yo'q") throw new Error(denied);

console.log("material inventory count helper tests passed");
