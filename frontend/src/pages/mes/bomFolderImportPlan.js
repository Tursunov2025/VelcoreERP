export function importPlan(rows) {
  const assigned = (rows || []).filter((row) => row.templateId);
  const ready = assigned.filter((row) => !row.blockedReason && row.quantity != null);
  const skipped = assigned.filter((row) => row.blockedReason || row.quantity == null);
  const products = new Set(ready.map((row) => String(row.templateId)));
  const sameName = new Map();
  for (const row of ready) {
    const bucket = sameName.get(row.detailName) || new Set();
    bucket.add(String(row.templateId));
    sameName.set(row.detailName, bucket);
  }
  return {
    selected: assigned.length,
    products: products.size,
    ready: ready.length,
    skipped: skipped.length,
    separateSameName: [...sameName.values()].some((bucket) => bucket.size > 1),
    canImport: ready.length > 0,
  };
}
