import assert from "node:assert/strict";

import { importPlan } from "../src/pages/mes/bomFolderImportPlan.js";

const plan = importPlan([
  { detailName: "List", templateId: 10, quantity: 2, blockedReason: "" },
  { detailName: "List", templateId: 11, quantity: 2, blockedReason: "" },
  { detailName: "Plain", templateId: 10, quantity: null, blockedReason: "quantity_missing" },
  { detailName: "Plate", templateId: 10, quantity: 1, blockedReason: "content_conflict" },
  { detailName: "Loose", templateId: null, quantity: 1, blockedReason: "" },
]);

assert.equal(plan.selected, 4);
assert.equal(plan.products, 2);
assert.equal(plan.ready, 2);
assert.equal(plan.skipped, 2);
assert.equal(plan.separateSameName, true);
assert.equal(plan.canImport, true);
assert.equal(importPlan([]).canImport, false);
console.log("bom folder import plan tests passed");
