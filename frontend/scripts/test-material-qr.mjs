import QRCode from "qrcode";
import { labelSheetHtml, materialQrValue, qrConflictIds } from "../src/pages/materials/materialQr.js";

const options = { type: "svg", errorCorrectionLevel: "M", margin: 2, color: { dark: "#000000", light: "#ffffff" } };
const first = await QRCode.toString("MAT-100", options);
const second = await QRCode.toString("MAT-100", options);
if (first !== second) throw new Error("The same material must always produce the same QR");
if (!first.includes("<svg")) throw new Error("QR SVG was not created locally");
const png = await QRCode.toDataURL("MAT-100", { errorCorrectionLevel: "M", margin: 2, width: 256, color: { dark: "#000000", light: "#ffffff" } });
if (!png.startsWith("data:image/png")) throw new Error("QR PNG was not created locally");

if (materialQrValue({ barcode: "BC-1", code: "CODE-1" }) !== "BC-1") throw new Error("Existing barcode must be the QR value");
if (materialQrValue({ barcode: "  ", code: "CODE-1" }) !== "CODE-1") throw new Error("Empty barcode must fall back to the material code");
if (materialQrValue({ code: "CODE-1", quantity: 25, unit_cost: 10 }) !== "CODE-1") throw new Error("Stock and price must not enter the QR");

const conflicts = qrConflictIds([
  { id: 1, code: "A", barcode: "SHARED" },
  { id: 2, code: "B", barcode: "shared" },
  { id: 3, code: "SHARED", barcode: "" },
  { id: 4, code: "OK", barcode: "UNIQUE" },
]);
if (![1, 2, 3].every((id) => conflicts.has(id)) || conflicts.has(4)) throw new Error("Duplicate QR values were not detected");

const svg = "<svg xmlns=\"http://www.w3.org/2000/svg\"></svg>";
const a4 = labelSheetHtml([{ code: "CODE-1", name: "Profil 6m", unit: "m", typeLabel: "Profil", svg }], { mode: "a4" });
if (!a4.includes("size: A4") || !a4.includes("VELCORE") || !a4.includes("CODE-1") || !a4.includes("Profil 6m")) {
  throw new Error("A4 label is missing required fields");
}
if (a4.includes("25") || a4.includes("unit_cost")) throw new Error("Label leaked stock data");
const thermal = labelSheetHtml([{ code: "CODE-1", name: "Profil", unit: "m", typeLabel: "Profil", svg }], { mode: "thermal", widthMm: 50, heightMm: 30 });
if (!thermal.includes("size: 50mm 30mm")) throw new Error("Thermal label size is not 50 by 30 mm");
const many = labelSheetHtml(Array.from({ length: 30 }, (_, index) => ({ code: `M-${index}`, name: "Material", unit: "dona", typeLabel: "Oddiy", svg })), { mode: "a4" });
if ((many.match(/class="label"/g) || []).length !== 30) throw new Error("Batch labels were not all rendered");

console.log("material QR tests passed");
