import { useCallback, useEffect, useRef, useState } from "react";
import { api, getApiBase } from "../../api/client";
import BomLineRouteDialog from "./BomLineRouteDialog";
import { useLocale } from "../../context/LocaleContext";

function resolveUploadUrl(url) {
  if (!url) return null;
  if (url.startsWith("http")) return url;
  return `${getApiBase()}${url}`;
}

function formatQty(value) {
  const n = Number(value);
  if (Number.isNaN(n)) return "0";
  return Number.isInteger(n) ? String(n) : n.toFixed(2);
}


function YigishAccessoriesEditor({ templateId, line, materials, readOnly, onChanged }) {
  const [opened, setOpened] = useState(false);
  const [materialId, setMaterialId] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const accessories = (line.accessories || []).filter((item) => item.is_active !== false);

  const addAccessory = async () => {
    const id = Number(materialId);
    const qty = Number(quantity);
    if (!id || !Number.isFinite(qty) || qty <= 0) {
      setMessage("Material va miqdorni to‘g‘ri tanlang.");
      return;
    }

    setBusy(true);
    setMessage("");
    try {
      const material = materials.find((item) => Number(item.id) === id);
      await api.mesAddYigishAccessory(templateId, line.id, {
        material_id: id,
        quantity_per_detail: qty,
        unit: material?.unit || "dona",
      });
      setMaterialId("");
      setQuantity("1");
      await onChanged();
    } catch (error) {
      setMessage(error.message || "Furnitura qo‘shilmadi.");
    } finally {
      setBusy(false);
    }
  };

  const updateAccessory = async (item, value) => {
    const qty = Number(value);
    if (!Number.isFinite(qty) || qty <= 0 || qty === Number(item.quantity_per_detail)) return;

    setBusy(true);
    setMessage("");
    try {
      await api.mesUpdateYigishAccessory(templateId, line.id, item.id, {
        quantity_per_detail: qty,
      });
      await onChanged();
    } catch (error) {
      setMessage(error.message || "Miqdor saqlanmadi.");
    } finally {
      setBusy(false);
    }
  };

  const deleteAccessory = async (item) => {
    if (!window.confirm(`${item.material_name || "Furnitura"} ro‘yxatdan chiqarilsinmi?`)) return;

    setBusy(true);
    setMessage("");
    try {
      await api.mesDeleteYigishAccessory(templateId, line.id, item.id);
      await onChanged();
    } catch (error) {
      setMessage(error.message || "Furnitura o‘chirilmadi.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50/60 p-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-bold text-amber-800">🔩 Furnitura</span>
        <span className="text-xs text-slate-500">{accessories.length} ta biriktirilgan</span>
        {!readOnly && (
          <button
            type="button"
            onClick={() => setOpened((value) => !value)}
            className="rounded-md border border-amber-300 bg-white px-2 py-1 text-xs font-semibold text-amber-800 hover:bg-amber-100"
          >
            {opened ? "Yopish" : "+ Furnitura qo‘shish"}
          </button>
        )}
      </div>

      {accessories.length > 0 && (
        <div className="mt-2 space-y-1">
          {accessories.map((item) => (
            <div key={item.id} className="flex flex-wrap items-center gap-2 text-xs">
              <span className="min-w-0 flex-1 font-medium text-slate-700">
                {item.material_code ? `${item.material_code} — ` : ""}
                {item.material_name}
              </span>
              {readOnly ? (
                <span className="font-bold text-slate-800">
                  {formatQty(item.quantity_per_detail)} {item.unit || item.material_unit || "dona"}
                </span>
              ) : (
                <>
                  <input
                    type="number"
                    min="0.001"
                    step="any"
                    defaultValue={item.quantity_per_detail}
                    disabled={busy}
                    onBlur={(event) => updateAccessory(item, event.target.value)}
                    className="w-20 rounded-md border border-amber-200 bg-white px-2 py-1 text-right"
                    aria-label="Bitta detal uchun furnitura miqdori"
                  />
                  <span className="text-slate-500">{item.unit || item.material_unit || "dona"}</span>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => deleteAccessory(item)}
                    className="rounded-md border border-red-200 px-2 py-1 text-red-600 hover:bg-red-50 disabled:opacity-40"
                  >
                    O‘chirish
                  </button>
                </>
              )}
            </div>
          ))}
        </div>
      )}

      {!readOnly && opened && (
        <div className="mt-2 flex flex-wrap items-end gap-2 border-t border-amber-200 pt-2">
          <label className="min-w-[200px] flex-1 text-xs font-semibold text-slate-600">
            Ombor materiali
            <select
              value={materialId}
              onChange={(event) => setMaterialId(event.target.value)}
              disabled={busy}
              className="mt-1 w-full rounded-md border border-slate-200 bg-white px-2 py-2 text-sm font-normal"
            >
              <option value="">Materialni tanlang</option>
              {materials.map((material) => (
                <option key={material.id} value={material.id}>
                  {material.code ? `${material.code} — ` : ""}
                  {material.name} ({material.unit || "dona"})
                </option>
              ))}
            </select>
          </label>
          <label className="w-28 text-xs font-semibold text-slate-600">
            Bitta detalga
            <input
              type="number"
              min="0.001"
              step="any"
              value={quantity}
              onChange={(event) => setQuantity(event.target.value)}
              disabled={busy}
              className="mt-1 w-full rounded-md border border-slate-200 bg-white px-2 py-2 text-sm"
            />
          </label>
          <button
            type="button"
            onClick={addAccessory}
            disabled={busy || !materialId || !quantity || Number(quantity) <= 0}
            className="rounded-md bg-amber-600 px-3 py-2 text-xs font-bold text-white hover:bg-amber-700 disabled:opacity-40"
          >
            {busy ? "Saqlanmoqda..." : "Biriktirish"}
          </button>
        </div>
      )}

      {message && <p className="mt-2 text-xs font-medium text-red-600">{message}</p>}
    </div>
  );
}

function RouteCell({ route, onConfigure, readOnly }) {
  return (
    <div className="min-w-0 text-xs sm:min-w-[180px]">
      {route ? (
        <>
          <div className="font-bold">{route.name}</div>
          <div>{route.sequence}</div>
          <div className="text-[var(--brand-muted)]">{route.operation_count} operatsiya · {route.status}</div>
        </>
      ) : (
        <div className="font-semibold text-amber-700">Marshrut belgilanmagan</div>
      )}
      {!readOnly ? (
        <button type="button" className="mt-2 min-h-11 rounded-lg border px-3 py-2 text-sm font-semibold" onClick={onConfigure}>
          Marshrutni sozlash
        </button>
      ) : null}
    </div>
  );
}

export default function MesBomEditor({ templateId, readOnly = false, onSummaryChange }) {
  const { t } = useLocale();
  const [lines, setLines] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [viewMode, setViewMode] = useState("grid");
  const [partSearch, setPartSearch] = useState("");
  const [debouncedPartSearch, setDebouncedPartSearch] = useState("");
  const [parts, setParts] = useState([]);
  const [partsLoading, setPartsLoading] = useState(false);
  const [selectedPartId, setSelectedPartId] = useState("");
  const [addQty, setAddQty] = useState("1");
  const [savingId, setSavingId] = useState(null);
  const [yigishLines, setYigishLines] = useState([]);
  const [yigishSummary, setYigishSummary] = useState(null);
  const [yigishLoading, setYigishLoading] = useState(true);
  const [yigishMaterialSearch, setYigishMaterialSearch] = useState("");
  const [yigishDebouncedMaterialSearch, setYigishDebouncedMaterialSearch] = useState("");
  const [yigishMaterials, setYigishMaterials] = useState([]);
  const [yigishMaterialsLoading, setYigishMaterialsLoading] = useState(false);
  const [selectedYigishMaterialId, setSelectedYigishMaterialId] = useState("");
  const [yigishAddQty, setYigishAddQty] = useState("1");
  const [yigishSavingId, setYigishSavingId] = useState(null);

  // Yig‘ish tarkibi: detal, ombor materiali yoki qo‘lda kiritiladigan aksessuar.
  const [yigishItemType, setYigishItemType] = useState("part");
  const [yigishUsageType, setYigishUsageType] = useState("standard");
  const [yigishPartSearch, setYigishPartSearch] = useState("");
  const [yigishDebouncedPartSearch, setYigishDebouncedPartSearch] = useState("");
  const [yigishParts, setYigishParts] = useState([]);
  const [yigishPartsLoading, setYigishPartsLoading] = useState(false);
  const [selectedYigishPartId, setSelectedYigishPartId] = useState("");

  // Laminat detallari uchun mustaqil qidiruv va forma.
  const [routeTarget, setRouteTarget] = useState(null);
  const [laminateSearch, setLaminateSearch] = useState("");
  const [laminateDebouncedSearch, setLaminateDebouncedSearch] = useState("");
  const [laminateParts, setLaminateParts] = useState([]);
  const [laminatePartsLoading, setLaminatePartsLoading] = useState(false);
  const [selectedLaminatePartId, setSelectedLaminatePartId] = useState("");
  const [laminateLength, setLaminateLength] = useState("");
  const [laminateWidth, setLaminateWidth] = useState("");
  const [laminateThickness, setLaminateThickness] = useState("");
  const [laminateQuantity, setLaminateQuantity] = useState("1");

  const [yigishAccessoryCode, setYigishAccessoryCode] = useState("");
  const [yigishAccessoryName, setYigishAccessoryName] = useState("");
  const [yigishAccessoryUnit, setYigishAccessoryUnit] = useState("dona");

  // Jo‘natish tarkibi — Yig‘ish materiallaridan mustaqil.
  const [dispatchLines, setDispatchLines] = useState([]);
  const [dispatchSummary, setDispatchSummary] = useState(null);
  const [dispatchLoading, setDispatchLoading] = useState(true);
  const [dispatchSourceType, setDispatchSourceType] = useState("material");
  const [selectedDispatchSourceId, setSelectedDispatchSourceId] = useState("");
  const [dispatchAddQty, setDispatchAddQty] = useState("1");
  const [dispatchAddNotes, setDispatchAddNotes] = useState("");
  const [dispatchSavingId, setDispatchSavingId] = useState(null);

  const drawingRefs = useRef({});

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedPartSearch(partSearch), 300);
    return () => window.clearTimeout(timer);
  }, [partSearch]);

  useEffect(() => {
    const timer = window.setTimeout(
      () => setYigishDebouncedMaterialSearch(yigishMaterialSearch),
      300
    );
    return () => window.clearTimeout(timer);
  }, [yigishMaterialSearch]);

  useEffect(() => {
    const timer = window.setTimeout(
      () => setYigishDebouncedPartSearch(yigishPartSearch),
      300
    );
    return () => window.clearTimeout(timer);
  }, [yigishPartSearch]);

  useEffect(() => {
    const timer = window.setTimeout(
      () => setLaminateDebouncedSearch(laminateSearch),
      300
    );
    return () => window.clearTimeout(timer);
  }, [laminateSearch]);

  const onSummaryChangeRef = useRef(onSummaryChange);
  useEffect(() => {
    onSummaryChangeRef.current = onSummaryChange;
  }, [onSummaryChange]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    (async () => {
      try {
        const data = await api.mesGetTemplateBom(templateId);
        if (cancelled) return;
        setLines(data.lines || []);
        setSummary(data.summary || null);
        onSummaryChangeRef.current?.(data.summary || null);
      } catch (e) {
        if (cancelled) return;
        setError(e.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [templateId]);

  const loadBom = useCallback(async () => {
    setError("");
    try {
      const data = await api.mesGetTemplateBom(templateId);
      setLines(data.lines || []);
      setSummary(data.summary || null);
      onSummaryChangeRef.current?.(data.summary || null);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [templateId]);

  const loadYigish = useCallback(async () => {
    setYigishLoading(true);
    try {
      const data = await api.mesGetTemplateYigish(templateId);
      setYigishLines(data.lines || []);
      setYigishSummary(data.summary || null);
    } catch (e) {
      setYigishLines([]);
      setYigishSummary(null);
      setError(e.message);
    } finally {
      setYigishLoading(false);
    }
  }, [templateId]);

  useEffect(() => {
    if (readOnly) return;
    let cancelled = false;
    const loadParts = async () => {
      setPartsLoading(true);
      try {
        const data = await api.mesGetParts({ q: debouncedPartSearch });
        if (!cancelled) setParts(data.parts || []);
      } catch {
        if (!cancelled) setParts([]);
      } finally {
        if (!cancelled) setPartsLoading(false);
      }
    };
    loadParts();
    return () => {
      cancelled = true;
    };
  }, [debouncedPartSearch, readOnly]);

  useEffect(() => {
    let cancelled = false;

    const loadYigishParts = async () => {
      if (readOnly) return;
      setYigishPartsLoading(true);
      try {
        const data = await api.mesGetParts({ q: yigishDebouncedPartSearch });
        if (!cancelled) {
          setYigishParts((data.parts || []).filter((item) => item.is_active !== false));
        }
      } catch {
        if (!cancelled) setYigishParts([]);
      } finally {
        if (!cancelled) setYigishPartsLoading(false);
      }
    };

    loadYigishParts();
    return () => {
      cancelled = true;
    };
  }, [yigishDebouncedPartSearch, readOnly]);

  useEffect(() => {
    let cancelled = false;

    const loadLaminateParts = async () => {
      if (readOnly) return;
      setLaminatePartsLoading(true);
      try {
        const data = await api.mesGetParts({ q: laminateDebouncedSearch });
        if (!cancelled) {
          setLaminateParts((data.parts || []).filter((item) => item.is_active !== false));
        }
      } catch {
        if (!cancelled) setLaminateParts([]);
      } finally {
        if (!cancelled) setLaminatePartsLoading(false);
      }
    };

    loadLaminateParts();
    return () => {
      cancelled = true;
    };
  }, [laminateDebouncedSearch, readOnly]);

  useEffect(() => {
    let cancelled = false;

    const loadYigishMaterials = async () => {
      if (readOnly) return;

      setYigishMaterialsLoading(true);
      try {
        const data = await api.materialsItems();
        if (!cancelled) {
          const query = String(yigishDebouncedMaterialSearch || "").trim().toLowerCase();
          const materials = (data.materials || [])
            .filter((item) => item.is_active !== false)
            .filter((item) => {
              if (!query) return true;
              return JSON.stringify(item).toLowerCase().includes(query);
            });
          setYigishMaterials(materials);
        }
      } catch {
        if (!cancelled) setYigishMaterials([]);
      } finally {
        if (!cancelled) setYigishMaterialsLoading(false);
      }
    };

    loadYigishMaterials();

    return () => {
      cancelled = true;
    };
  }, [yigishDebouncedMaterialSearch, readOnly]);

  useEffect(() => {
    loadYigish();
  }, [loadYigish]);

  const loadDispatch = useCallback(async () => {
    setDispatchLoading(true);
    try {
      const data = await api.mesGetTemplateDispatch(templateId);
      setDispatchLines(data.lines || []);
      setDispatchSummary(data.summary || null);
    } catch (e) {
      setDispatchLines([]);
      setDispatchSummary(null);
      setError(e.message);
    } finally {
      setDispatchLoading(false);
    }
  }, [templateId]);

  useEffect(() => {
    loadDispatch();
  }, [loadDispatch]);

  const existingPartIds = new Set(lines.map((l) => l.part_id));
  const laminateLines = yigishLines.filter((line) => line.usage_type === "laminate_cut");
  const regularYigishLines = yigishLines.filter((line) => line.usage_type !== "laminate_cut");
  const existingYigishMaterialIds = new Set(
    yigishLines.filter((l) => l.material_id).map((l) => l.material_id)
  );

  const addLine = async () => {
    const partId = Number(selectedPartId);
    const qty = Number(addQty);
    if (!partId || !qty || qty <= 0) return;
    try {
      await api.mesAddBomLine(templateId, {
        part_id: partId,
        required_quantity: qty,
      });
      setSelectedPartId("");
      setAddQty("1");
      setPartSearch("");
      await loadBom();
    } catch (e) {
      setError(e.message);
    }
  };

  const addYigishLine = async () => {
    const qty = Number(yigishAddQty);
    if (!qty || qty <= 0) return;

    let payload = {
      item_type: yigishItemType,
      usage_type: yigishUsageType,
      required_quantity: qty,
    };

    if (yigishItemType === "part") {
      const partId = Number(selectedYigishPartId);
      if (!partId) return;
      payload.part_id = partId;
    } else if (yigishItemType === "material") {
      const materialId = Number(selectedYigishMaterialId);
      if (!materialId) return;
      payload.material_id = materialId;
    } else if (yigishItemType === "accessory") {
      const name = yigishAccessoryName.trim();
      if (!name) return;
      payload.custom_code = yigishAccessoryCode.trim() || null;
      payload.custom_name = name;
      payload.unit = yigishAccessoryUnit.trim() || "dona";
      payload.usage_type = "standard";
    } else {
      return;
    }

    try {
      await api.mesAddYigishLine(templateId, payload);
      setSelectedYigishPartId("");
      setSelectedYigishMaterialId("");
      setYigishAddQty("1");
      setYigishPartSearch("");
      setYigishMaterialSearch("");
      setYigishAccessoryCode("");
      setYigishAccessoryName("");
      setYigishAccessoryUnit("dona");
      setYigishUsageType("standard");
      await loadYigish();
    } catch (e) {
      setError(e.message);
    }
  };

  const addLaminateLine = async () => {
    const partId = Number(selectedLaminatePartId);
    const length = Number(laminateLength);
    const width = Number(laminateWidth);
    const thickness = Number(laminateThickness);
    const quantity = Number(laminateQuantity);

    if (
      !partId ||
      !Number.isFinite(length) || length <= 0 ||
      !Number.isFinite(width) || width <= 0 ||
      !Number.isFinite(thickness) || thickness <= 0 ||
      !Number.isFinite(quantity) || quantity <= 0
    ) {
      setError("Laminat detali uchun barcha o‘lchamlar va miqdorni musbat kiriting.");
      return;
    }

    try {
      await api.mesAddYigishLine(templateId, {
        item_type: "part",
        usage_type: "laminate_cut",
        part_id: partId,
        length_mm: length,
        width_mm: width,
        thickness_mm: thickness,
        required_quantity: quantity,
      });

      setSelectedLaminatePartId("");
      setLaminateLength("");
      setLaminateWidth("");
      setLaminateThickness("");
      setLaminateQuantity("1");
      setLaminateSearch("");
      setError("");
      await loadYigish();
    } catch (e) {
      setError(e.message);
    }
  };

  const removeYigishLine = async (line) => {
    if (!window.confirm(`${line.part_number} — ${t("mes.confirmDelete")}?`)) return;

    try {
      await api.mesDeleteYigishLine(templateId, line.id);
      await loadYigish();
    } catch (e) {
      setError(e.message);
    }
  };

  const updateYigishLine = async (line, patch) => {
    setYigishSavingId(line.id);

    try {
      await api.mesUpdateYigishLine(templateId, line.id, patch);
      await loadYigish();
    } catch (e) {
      setError(e.message);
    } finally {
      setYigishSavingId(null);
    }
  };

  const moveYigishLine = async (index, direction) => {
    const target = index + direction;

    if (target < 0 || target >= yigishLines.length) return;

    const reordered = [...yigishLines];
    const [item] = reordered.splice(index, 1);
    reordered.splice(target, 0, item);

    const payload = reordered.map((line, idx) => ({
      id: line.id,
      sort_order: idx,
    }));

    try {
      const data = await api.mesReorderYigishLines(templateId, payload);
      setYigishLines(data.lines || []);
      setYigishSummary(data.summary || null);
    } catch (e) {
      setError(e.message);
    }
  };

  const addDispatchLine = async () => {
    const sourceId = Number(selectedDispatchSourceId);
    const qty = Number(dispatchAddQty);
    if (!sourceId || !Number.isFinite(qty) || qty <= 0) return;

    const body = {
      part_id: dispatchSourceType === "part" ? sourceId : null,
      material_id: dispatchSourceType === "material" ? sourceId : null,
      required_quantity: qty,
      notes: dispatchAddNotes.trim(),
    };

    try {
      await api.mesAddDispatchLine(templateId, body);
      setSelectedDispatchSourceId("");
      setDispatchAddQty("1");
      setDispatchAddNotes("");
      await loadDispatch();
    } catch (e) {
      setError(e.message);
    }
  };

  const updateDispatchLine = async (line, patch) => {
    setDispatchSavingId(line.id);
    try {
      await api.mesUpdateDispatchLine(templateId, line.id, patch);
      await loadDispatch();
    } catch (e) {
      setError(e.message);
    } finally {
      setDispatchSavingId(null);
    }
  };

  const removeDispatchLine = async (line) => {
    const name = line.part_name || line.material_name || "Tarkib elementi";
    if (!window.confirm(`${name} — ${t("mes.confirmDelete")}?`)) return;

    setDispatchSavingId(line.id);
    try {
      await api.mesDeleteDispatchLine(templateId, line.id);
      await loadDispatch();
    } catch (e) {
      setError(e.message);
    } finally {
      setDispatchSavingId(null);
    }
  };

  const moveDispatchLine = async (index, direction) => {
    const target = index + direction;
    if (target < 0 || target >= dispatchLines.length) return;

    const reordered = [...dispatchLines];
    const [item] = reordered.splice(index, 1);
    reordered.splice(target, 0, item);

    const payload = reordered.map((line, idx) => ({
      id: line.id,
      sort_order: idx,
    }));

    try {
      const data = await api.mesReorderDispatchLines(templateId, payload);
      setDispatchLines(data.lines || []);
      setDispatchSummary(data.summary || null);
    } catch (e) {
      setError(e.message);
    }
  };

  const dispatchSourceItems = dispatchSourceType === "part"
    ? parts
    : yigishMaterials;

  const existingDispatchSourceIds = new Set(
    dispatchLines.map((line) =>
      line.part_id ? `part:${line.part_id}` : `material:${line.material_id}`
    )
  );

  const removeLine = async (line) => {
    if (!window.confirm(`${line.part_number} — ${t("mes.confirmDelete")}?`)) return;
    try {
      await api.mesDeleteBomLine(templateId, line.id);
      await loadBom();
    } catch (e) {
      setError(e.message);
    }
  };

  const updateLine = async (line, patch) => {
    setSavingId(line.id);
    try {
      await api.mesUpdateBomLine(templateId, line.id, patch);
      await loadBom();
    } catch (e) {
      setError(e.message);
    } finally {
      setSavingId(null);
    }
  };

  const moveLine = async (index, direction) => {
    const target = index + direction;
    if (target < 0 || target >= lines.length) return;
    const reordered = [...lines];
    const [item] = reordered.splice(index, 1);
    reordered.splice(target, 0, item);
    const payload = reordered.map((line, idx) => ({ id: line.id, sort_order: idx }));
    try {
      const data = await api.mesReorderBomLines(templateId, payload);
      setLines(data.lines || []);
      setSummary(data.summary || null);
      onSummaryChange?.(data.summary || null);
    } catch (e) {
      setError(e.message);
    }
  };

  const uploadDrawing = async (line, file) => {
    if (!file) return;
    setSavingId(line.id);
    try {
      await api.mesUploadBomDrawing(templateId, line.id, file);
      await loadBom();
    } catch (e) {
      setError(e.message);
    } finally {
      setSavingId(null);
    }
  };

  if (loading) {
    return <p className="py-6 text-center text-sm text-[var(--brand-muted)]">{t("common.loading")}</p>;
  }

  return (
    <div className="rounded-2xl border bg-[var(--brand-card)] p-4 sm:p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-lg font-bold">{t("mes.bomEditor")}</h3>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setViewMode("grid")}
            className={`rounded-lg border px-3 py-1.5 text-sm font-semibold ${
              viewMode === "grid" ? "bg-gray-100" : ""
            }`}
          >
            {t("mes.bomGridView")}
          </button>
          <button
            type="button"
            onClick={() => setViewMode("tree")}
            className={`rounded-lg border px-3 py-1.5 text-sm font-semibold ${
              viewMode === "tree" ? "bg-gray-100" : ""
            }`}
          >
            {t("mes.bomTreeView")}
          </button>
        </div>
      </div>

      {readOnly && (
        <p className="mb-4 rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-800">
          {t("mes.bomReadOnly")}
        </p>
      )}

      {!readOnly && (
        <div className="mb-6 rounded-xl border bg-gray-50 p-4">
          <p className="mb-2 text-sm font-semibold">{t("mes.addBomPart")}</p>
          <input
            value={partSearch}
            onChange={(e) => setPartSearch(e.target.value)}
            placeholder={t("mes.searchParts")}
            className="mb-2 w-full rounded-xl border px-4 py-2 text-sm"
          />
          <div className="flex flex-wrap gap-2">
            <select
              value={selectedPartId}
              onChange={(e) => setSelectedPartId(e.target.value)}
              className="min-h-11 w-full min-w-0 flex-1 rounded-xl border px-3 py-2 text-sm sm:min-w-[200px]"
            >
              <option value="">{partsLoading ? t("common.loading") : t("mes.selectPart")}</option>
              {parts
                .filter((p) => !existingPartIds.has(p.id))
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.part_number} — {p.name}
                  </option>
                ))}
            </select>
            <input
              type="number"
              min="0.01"
              step="any"
              value={addQty}
              onChange={(e) => setAddQty(e.target.value)}
              className="w-24 rounded-xl border px-3 py-2 text-sm"
              title={t("mes.requiredQty")}
            />
            <button
              type="button"
              onClick={addLine}
              disabled={!selectedPartId || Number(addQty) <= 0}
              className="rounded-xl px-4 py-2 text-sm font-bold text-white disabled:opacity-50"
              style={{ backgroundColor: "var(--brand-button)" }}
            >
              {t("mes.addPart")}
            </button>
          </div>
        </div>
      )}

      {lines.length === 0 ? (
        <p className="py-8 text-center text-[var(--brand-muted)]">{t("mes.emptyBom")}</p>
      ) : viewMode === "grid" ? (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-sm">
            <thead>
              <tr className="border-b text-[var(--brand-muted)]">
                <th className="px-2 py-2">#</th>
                <th className="px-2 py-2">{t("mes.partNumber")}</th>
                <th className="px-2 py-2">{t("mes.name")}</th>
                <th className="px-2 py-2">{t("mes.requiredQty")}</th>
                <th className="px-2 py-2">{t("mes.producedQty")}</th>
                <th className="px-2 py-2">{t("mes.acceptedQty")}</th>
                <th className="px-2 py-2">{t("mes.rejectedQty")}</th>
                <th className="px-2 py-2">{t("mes.notes")}</th>
                <th className="px-2 py-2">Marshrut</th>
                <th className="px-2 py-2">{t("mes.drawing")}</th>
                {!readOnly && <th className="px-2 py-2" />}
              </tr>
            </thead>
            <tbody>
              {lines.map((line, index) => (
                <tr key={line.id} className="border-b align-top">
                  <td className="px-2 py-2 font-mono text-xs">{index + 1}</td>
                  <td className="px-2 py-2 font-mono font-semibold">
                    {line.material_code || line.part_number || `MAT-${line.material_id || ""}`}
                    {(line.part_deleted || !line.part_is_active) && (
                      <span className="ml-1 rounded bg-red-100 px-1 text-xs text-red-700">
                        {t("mes.partInactive")}
                      </span>
                    )}
                  </td>
                  <td className="px-2 py-2">
                    {line.part_name}
                    <div className="mt-2 md:hidden">
                      <RouteCell route={line.route} readOnly={readOnly} onConfigure={() => setRouteTarget({ kind: "bom", line })} />
                    </div>
                  </td>
                  <td className="px-2 py-2">
                    {readOnly ? (
                      formatQty(line.required_quantity)
                    ) : (
                      <input
                        type="number"
                        min="0.01"
                        step="any"
                        defaultValue={line.required_quantity}
                        disabled={savingId === line.id}
                        onBlur={(e) => {
                          const val = Number(e.target.value);
                          if (val > 0 && val !== line.required_quantity) {
                            updateLine(line, { required_quantity: val });
                          } else if (val <= 0) {
                            e.target.value = line.required_quantity;
                          }
                        }}
                        className="w-20 rounded border px-2 py-1"
                      />
                    )}
                  </td>
                  <td className="px-2 py-2">
                    {readOnly ? (
                      formatQty(line.produced_quantity)
                    ) : (
                      <input
                        type="number"
                        min="0"
                        step="any"
                        defaultValue={line.produced_quantity}
                        disabled={savingId === line.id}
                        onBlur={(e) => {
                          const val = Number(e.target.value);
                          if (!Number.isNaN(val) && val !== line.produced_quantity) {
                            updateLine(line, { produced_quantity: val });
                          }
                        }}
                        className="w-20 rounded border px-2 py-1"
                      />
                    )}
                  </td>
                  <td className="px-2 py-2">
                    {readOnly ? (
                      formatQty(line.accepted_quantity)
                    ) : (
                      <input
                        type="number"
                        min="0"
                        step="any"
                        defaultValue={line.accepted_quantity}
                        disabled={savingId === line.id}
                        onBlur={(e) => {
                          const val = Number(e.target.value);
                          if (!Number.isNaN(val) && val !== line.accepted_quantity) {
                            updateLine(line, { accepted_quantity: val });
                          }
                        }}
                        className="w-20 rounded border px-2 py-1"
                      />
                    )}
                  </td>
                  <td className="px-2 py-2">
                    {readOnly ? (
                      formatQty(line.rejected_quantity)
                    ) : (
                      <input
                        type="number"
                        min="0"
                        step="any"
                        defaultValue={line.rejected_quantity}
                        disabled={savingId === line.id}
                        onBlur={(e) => {
                          const val = Number(e.target.value);
                          if (!Number.isNaN(val) && val !== line.rejected_quantity) {
                            updateLine(line, { rejected_quantity: val });
                          }
                        }}
                        className="w-20 rounded border px-2 py-1"
                      />
                    )}
                  </td>
                  <td className="px-2 py-2">
                    {readOnly ? (
                      line.notes || "—"
                    ) : (
                      <input
                        type="text"
                        defaultValue={line.notes}
                        disabled={savingId === line.id}
                        onBlur={(e) => {
                          if (e.target.value !== (line.notes || "")) {
                            updateLine(line, { notes: e.target.value });
                          }
                        }}
                        className="min-w-[120px] rounded border px-2 py-1"
                      />
                    )}
                  </td>
                  <td className="px-2 py-2">
                    <RouteCell route={line.route} readOnly={readOnly} onConfigure={() => setRouteTarget({ kind: "bom", line })} />
                  </td>
                  <td className="px-2 py-2">
                    {line.drawing_url ? (
                      <a
                        href={resolveUploadUrl(line.drawing_url)}
                        target="_blank"
                        rel="noreferrer"
                        className="text-[var(--brand-primary)] hover:underline"
                      >
                        {t("mes.viewDrawing")}
                      </a>
                    ) : (
                      "—"
                    )}
                    {!readOnly && (
                      <>
                        <input
                          ref={(el) => {
                            drawingRefs.current[line.id] = el;
                          }}
                          type="file"
                          accept="image/*,.pdf"
                          className="hidden"
                          onChange={(e) => uploadDrawing(line, e.target.files?.[0])}
                        />
                        <button
                          type="button"
                          onClick={() => drawingRefs.current[line.id]?.click()}
                          className="ml-2 text-xs text-[var(--brand-primary)]"
                        >
                          {t("mes.uploadDrawing")}
                        </button>
                      </>
                    )}
                  </td>
                  {!readOnly && (
                    <td className="px-2 py-2 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => moveLine(index, -1)}
                        disabled={index === 0}
                        className="rounded border px-2 py-0.5 text-xs disabled:opacity-30"
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        onClick={() => moveLine(index, 1)}
                        disabled={index === lines.length - 1}
                        className="ml-1 rounded border px-2 py-0.5 text-xs disabled:opacity-30"
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        onClick={() => removeLine(line)}
                        className="ml-2 text-xs text-red-600"
                      >
                        {t("mes.delete")}
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <ul className="space-y-3">
          {lines.map((line, index) => (
            <li key={line.id} className="relative rounded-xl border p-4 pl-8">
              <span className="absolute left-3 top-4 font-mono text-xs text-[var(--brand-muted)]">
                {index + 1}
              </span>
              {index < lines.length - 1 && (
                <span className="absolute bottom-0 left-4 top-8 w-px bg-gray-200" aria-hidden />
              )}
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="font-mono font-bold">
                    {line.part_number}
                    {(line.part_deleted || !line.part_is_active) && (
                      <span className="ml-2 rounded bg-red-100 px-1 text-xs text-red-700">
                        {t("mes.partInactive")}
                      </span>
                    )}
                  </p>
                  <p className="text-sm text-[var(--brand-muted)]">{line.part_name}</p>
                  {line.notes && (
                    <p className="mt-1 text-sm italic text-[var(--brand-muted)]">{line.notes}</p>
                  )}
                </div>
                {!readOnly && (
                  <div className="flex gap-1">
                    <button
                      type="button"
                      onClick={() => moveLine(index, -1)}
                      disabled={index === 0}
                      className="rounded border px-2 py-0.5 text-xs disabled:opacity-30"
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      onClick={() => moveLine(index, 1)}
                      disabled={index === lines.length - 1}
                      className="rounded border px-2 py-0.5 text-xs disabled:opacity-30"
                    >
                      ↓
                    </button>
                    <button
                      type="button"
                      onClick={() => removeLine(line)}
                      className="rounded border border-red-200 px-2 py-0.5 text-xs text-red-600"
                    >
                      {t("mes.delete")}
                    </button>
                  </div>
                )}
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
                <div>
                  <dt className="text-xs text-[var(--brand-muted)]">{t("mes.requiredQty")}</dt>
                  <dd className="font-semibold">{formatQty(line.required_quantity)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-[var(--brand-muted)]">{t("mes.producedQty")}</dt>
                  <dd>{formatQty(line.produced_quantity)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-[var(--brand-muted)]">{t("mes.acceptedQty")}</dt>
                  <dd>{formatQty(line.accepted_quantity)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-[var(--brand-muted)]">{t("mes.rejectedQty")}</dt>
                  <dd>{formatQty(line.rejected_quantity)}</dd>
                </div>
              </dl>
              {line.drawing_url && (
                <a
                  href={resolveUploadUrl(line.drawing_url)}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-2 inline-block text-sm text-[var(--brand-primary)] hover:underline"
                >
                  {t("mes.viewDrawing")}
                </a>
              )}
            </li>
          ))}
        </ul>
      )}

      {summary && (
        <div className="mt-4 grid grid-cols-2 gap-2 border-t pt-4 text-sm sm:grid-cols-5">
          <div>
            <span className="text-[var(--brand-muted)]">{t("mes.bomPartsCount")}: </span>
            <strong>{summary.parts_count}</strong>
          </div>
          <div>
            <span className="text-[var(--brand-muted)]">{t("mes.totalRequired")}: </span>
            <strong>{formatQty(summary.total_required_quantity)}</strong>
          </div>
          <div>
            <span className="text-[var(--brand-muted)]">{t("mes.totalProduced")}: </span>
            <strong>{formatQty(summary.total_produced_quantity)}</strong>
          </div>
          <div>
            <span className="text-[var(--brand-muted)]">{t("mes.totalAccepted")}: </span>
            <strong>{formatQty(summary.total_accepted_quantity)}</strong>
          </div>
          <div>
            <span className="text-[var(--brand-muted)]">{t("mes.totalRejected")}: </span>
            <strong>{formatQty(summary.total_rejected_quantity)}</strong>
          </div>
        </div>
      )}

      {/* LAMINAT DETALLARI — Yig‘ish tarkibidan alohida ko‘rsatiladi. */}
      <section className="mt-6 overflow-hidden rounded-2xl border border-emerald-200 bg-gradient-to-br from-emerald-50/80 via-white to-slate-50">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-emerald-100 px-4 py-4 sm:px-5">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-100 text-xl">📐</div>
            <div>
              <h4 className="text-base font-bold text-slate-900">Laminat detallari</h4>
              <p className="mt-0.5 text-xs text-slate-500">Bichiladigan detallar va ularning yuzasi alohida hisoblanadi</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <span className="rounded-full bg-emerald-100 px-3 py-1 text-xs font-bold text-emerald-800">
              {laminateLines.length} ta detal
            </span>
            <span className="rounded-full bg-white px-3 py-1 text-xs font-semibold text-slate-600 ring-1 ring-slate-200">
              Jami: {laminateLines.reduce((sum, line) =>
                sum + (Number(line.length_mm || 0) * Number(line.width_mm || 0) *
                  Number(line.required_quantity || 0) / 1000000), 0).toFixed(3)} m²
            </span>
          </div>
        </div>

        {!readOnly && (
          <div className="border-b border-emerald-100 bg-white/70 px-4 py-4 sm:px-5">
            <p className="mb-3 text-sm font-semibold text-slate-800">+ Laminat detalini qo‘shish</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <label className="text-xs font-semibold text-slate-600 sm:col-span-2">
                Detalni qidirish
                <input
                  value={laminateSearch}
                  onChange={(e) => setLaminateSearch(e.target.value)}
                  placeholder="Detal kodi yoki nomi..."
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                />
                <select
                  value={selectedLaminatePartId}
                  onChange={(e) => setSelectedLaminatePartId(e.target.value)}
                  className="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                >
                  <option value="">
                    {laminatePartsLoading ? "Detallar yuklanmoqda..." : "Laminat detalini tanlang"}
                  </option>
                  {laminateParts.map((part) => (
                    <option key={part.id} value={part.id}>
                      {part.part_number} — {part.name}
                    </option>
                  ))}
                </select>
              </label>

              <label className="text-xs font-semibold text-slate-600">
                Uzunlik (mm)
                <input type="number" min="0.01" step="any" value={laminateLength}
                  onChange={(e) => setLaminateLength(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm font-normal" />
              </label>
              <label className="text-xs font-semibold text-slate-600">
                Eni (mm)
                <input type="number" min="0.01" step="any" value={laminateWidth}
                  onChange={(e) => setLaminateWidth(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm font-normal" />
              </label>
              <label className="text-xs font-semibold text-slate-600">
                Qalinligi (mm)
                <input type="number" min="0.01" step="any" value={laminateThickness}
                  onChange={(e) => setLaminateThickness(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm font-normal" />
              </label>
              <label className="text-xs font-semibold text-slate-600">
                Miqdor (dona)
                <input type="number" min="0.01" step="any" value={laminateQuantity}
                  onChange={(e) => setLaminateQuantity(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm font-normal" />
              </label>
              <div className="rounded-xl bg-emerald-50 p-3 text-sm sm:col-span-2 lg:col-span-2">
                <div className="flex flex-wrap justify-between gap-2">
                  <span className="text-slate-600">Bir dona yuzasi:</span>
                  <strong>{((Number(laminateLength) * Number(laminateWidth)) / 1000000 || 0).toFixed(4)} m²</strong>
                </div>
                <div className="mt-1 flex flex-wrap justify-between gap-2">
                  <span className="text-slate-600">Jami yuza:</span>
                  <strong className="text-emerald-800">
                    {((Number(laminateLength) * Number(laminateWidth) * Number(laminateQuantity)) / 1000000 || 0).toFixed(4)} m²
                  </strong>
                </div>
              </div>
            </div>
            <div className="mt-3 flex justify-end">
              <button type="button" onClick={addLaminateLine}
                disabled={!selectedLaminatePartId || Number(laminateLength) <= 0 ||
                  Number(laminateWidth) <= 0 || Number(laminateThickness) <= 0 ||
                  Number(laminateQuantity) <= 0}
                className="rounded-xl bg-emerald-600 px-5 py-2.5 text-sm font-bold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-40">
                + Laminat detalini qo‘shish
              </button>
            </div>
          </div>
        )}

        <div className="p-4 sm:p-5">
          {yigishLoading ? (
            <div className="py-6 text-center text-sm text-slate-500">Laminat detallari yuklanmoqda...</div>
          ) : laminateLines.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 bg-white px-4 py-7 text-center text-sm text-slate-500">
              Hozircha laminat detallari kiritilmagan
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
              <table className="w-full min-w-[900px] text-left text-sm">
                <thead className="bg-emerald-50 text-xs text-slate-600">
                  <tr>
                    <th className="px-3 py-3">Detal</th>
                    <th className="px-3 py-3">Uzunlik</th>
                    <th className="px-3 py-3">Eni</th>
                    <th className="px-3 py-3">Qalinlik</th>
                    <th className="px-3 py-3">Miqdor</th>
                    <th className="px-3 py-3">Bir dona m²</th>
                    <th className="px-3 py-3">Jami m²</th>
                    <th className="px-3 py-3">Marshrut</th>
                    {!readOnly && <th className="px-3 py-3 text-right">Amallar</th>}
                  </tr>
                </thead>
                <tbody>
                  {laminateLines.map((line) => {
                    const length = Number(line.length_mm || 0);
                    const width = Number(line.width_mm || 0);
                    const qty = Number(line.required_quantity || 0);
                    const area = length * width / 1000000;
                    const saving = yigishSavingId === line.id;
                    const editNumber = (field, value, current) => {
                      const n = Number(value);
                      if (n > 0 && n !== Number(current)) updateYigishLine(line, { [field]: n });
                    };
                    return (
                      <tr key={line.id} className="border-t border-slate-100">
                        <td className="px-3 py-3">
                          <div className="font-mono font-bold">{line.part_number || `DET-${line.part_id}`}</div>
                          <div className="text-xs text-slate-500">{line.part_name || "Detal"}</div>
                          <div className="mt-2 md:hidden">
                            <RouteCell route={line.route} readOnly={readOnly} onConfigure={() => setRouteTarget({ kind: "yigish", line })} />
                          </div>
                          <YigishAccessoriesEditor
                            templateId={templateId}
                            line={line}
                            materials={yigishMaterials}
                            readOnly={readOnly}
                            onChanged={loadYigish}
                          />
                        </td>
                        {[
                          ["length_mm", length],
                          ["width_mm", width],
                          ["thickness_mm", Number(line.thickness_mm || 0)],
                          ["required_quantity", qty],
                        ].map(([field, value]) => (
                          <td key={field} className="px-3 py-3">
                            {readOnly ? formatQty(value) : (
                              <input type="number" min="0.01" step="any" defaultValue={value}
                                disabled={saving}
                                onBlur={(e) => {
                                  const n = Number(e.target.value);
                                  if (n > 0) editNumber(field, n, value);
                                  else e.target.value = value;
                                }}
                                className="w-24 rounded-lg border border-slate-200 px-2 py-1.5" />
                            )}
                          </td>
                        ))}
                        <td className="px-3 py-3 font-semibold">{area.toFixed(4)}</td>
                        <td className="px-3 py-3 font-bold text-emerald-700">{(area * qty).toFixed(4)}</td>
                        <td className="px-3 py-3">
                          <RouteCell route={line.route} readOnly={readOnly} onConfigure={() => setRouteTarget({ kind: "yigish", line })} />
                        </td>
                        {!readOnly && (
                          <td className="px-3 py-3 text-right">
                            <button type="button" onClick={() => removeYigishLine(line)}
                              disabled={saving}
                              className="rounded-lg border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-40">
                              O‘chirish
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      {/* =========================================================
          YIG'ISH DETALLARI
          Faqat shablonda alohida Yig'ish bo'limiga qo'shilgan
          detallar shu yerda ko'rsatiladi.
      ========================================================== */}
      <section className="mt-6 overflow-hidden rounded-2xl border border-sky-200 bg-gradient-to-br from-sky-50/80 via-white to-slate-50">
        <div className="border-b border-sky-100 px-4 py-4 sm:px-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-100 text-xl">
                🔧
              </div>
              <div>
                <h4 className="text-base font-bold text-slate-900">
                  Yig‘ish tarkibi
                </h4>
                <p className="mt-0.5 text-xs text-slate-500">
                  Detallar, ishlab chiqarish materiallari va qo‘shimcha aksessuarlar
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <span className="rounded-full bg-sky-100 px-3 py-1 text-xs font-bold text-sky-700">
                {yigishSummary?.components_count ?? yigishLines.length} ta pozitsiya
              </span>
              {yigishSummary && (
                <span className="rounded-full bg-white px-3 py-1 text-xs font-semibold text-slate-600 ring-1 ring-slate-200">
                  Jami: {formatQty(yigishSummary.total_required_quantity)}
                </span>
              )}
            </div>
          </div>
        </div>

        {!readOnly && (
          <div className="border-b border-sky-100 bg-white/70 px-4 py-4 sm:px-5">
            <div className="mb-3">
              <p className="text-sm font-semibold text-slate-800">
                + Yig‘ish tarkibiga yangi pozitsiya qo‘shish
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Detal, ombor materiali yoki qo‘lda kiritiladigan aksessuarni tanlang.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <label className="text-xs font-semibold text-slate-600">
                Pozitsiya turi
                <select
                  value={yigishItemType}
                  onChange={(e) => {
                    setYigishItemType(e.target.value);
                    setYigishUsageType("standard");
                    setSelectedYigishPartId("");
                    setSelectedYigishMaterialId("");
                  }}
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                >
                  <option value="part">Detal</option>
                  <option value="material">Ombor materiali</option>
                  <option value="accessory">Aksessuar (qo‘lda)</option>
                </select>
              </label>

              {yigishItemType !== "accessory" && (
                <label className="text-xs font-semibold text-slate-600">
                  Foydalanish usuli
                  <select
                    value={yigishUsageType}
                    onChange={(e) => setYigishUsageType(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                  >
                    <option value="standard">Oddiy</option>
                    {yigishItemType === "part" ? (
                      <>
                        <option value="plywood_cut">Fanera — bichilgan detal</option>
                      </>
                    ) : (
                      <>
                        <option value="laminate_list">Laminat — material ro‘yxati</option>
                        <option value="plywood_list">Fanera — material ro‘yxati</option>
                        <option value="metal">Metall</option>
                        <option value="other">Boshqa material</option>
                      </>
                    )}
                  </select>
                </label>
              )}

              {yigishItemType === "part" && (
                <div className="sm:col-span-2">
                  <label className="text-xs font-semibold text-slate-600">
                    Detalni qidirish
                    <input
                      value={yigishPartSearch}
                      onChange={(e) => setYigishPartSearch(e.target.value)}
                      placeholder="Detal kodi yoki nomi..."
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                    />
                  </label>
                  <select
                    value={selectedYigishPartId}
                    onChange={(e) => setSelectedYigishPartId(e.target.value)}
                    className="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm"
                  >
                    <option value="">
                      {yigishPartsLoading ? "Detallar yuklanmoqda..." : "Detal tanlang"}
                    </option>
                    {yigishParts.map((part) => (
                      <option key={part.id} value={part.id}>
                        {part.part_number} — {part.name} ({part.unit || "dona"})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {yigishItemType === "material" && (
                <div className="sm:col-span-2">
                  <label className="text-xs font-semibold text-slate-600">
                    Materialni qidirish
                    <input
                      value={yigishMaterialSearch}
                      onChange={(e) => setYigishMaterialSearch(e.target.value)}
                      placeholder="Material kodi yoki nomi..."
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                    />
                  </label>
                  <select
                    value={selectedYigishMaterialId}
                    onChange={(e) => setSelectedYigishMaterialId(e.target.value)}
                    className="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm"
                  >
                    <option value="">
                      {yigishMaterialsLoading ? "Materiallar yuklanmoqda..." : "Ombor materialini tanlang"}
                    </option>
                    {yigishMaterials.map((material) => (
                      <option key={material.id} value={material.id}>
                        {material.code || `MAT-${material.id}`} — {material.name}
                        {material.unit ? ` (${material.unit})` : ""}
                        {` | Qoldiq: ${formatQty(material.current_stock || 0)}`}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {yigishItemType === "accessory" && (
                <>
                  <label className="text-xs font-semibold text-slate-600">
                    Aksessuar kodi
                    <input
                      value={yigishAccessoryCode}
                      onChange={(e) => setYigishAccessoryCode(e.target.value)}
                      placeholder="Masalan: AKS-001"
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                    />
                  </label>
                  <label className="text-xs font-semibold text-slate-600">
                    Aksessuar nomi *
                    <input
                      value={yigishAccessoryName}
                      onChange={(e) => setYigishAccessoryName(e.target.value)}
                      placeholder="Masalan: Plastik zaglushka"
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                    />
                  </label>
                  <label className="text-xs font-semibold text-slate-600">
                    O‘lchov birligi
                    <input
                      value={yigishAccessoryUnit}
                      onChange={(e) => setYigishAccessoryUnit(e.target.value)}
                      placeholder="dona"
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal"
                    />
                  </label>
                </>
              )}

              <label className="text-xs font-semibold text-slate-600">
                Bir dona mahsulot uchun miqdor
                <input
                  type="number"
                  min="0.01"
                  step="any"
                  value={yigishAddQty}
                  onChange={(e) => setYigishAddQty(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm"
                  placeholder="Miqdor"
                />
              </label>
            </div>

            <div className="mt-3 flex justify-end">
              <button
                type="button"
                onClick={addYigishLine}
                disabled={
                  Number(yigishAddQty) <= 0 ||
                  (yigishItemType === "part" && !selectedYigishPartId) ||
                  (yigishItemType === "material" && !selectedYigishMaterialId) ||
                  (yigishItemType === "accessory" && !yigishAccessoryName.trim())
                }
                className="rounded-xl bg-sky-600 px-5 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-sky-700 disabled:cursor-not-allowed disabled:opacity-40"
              >
                + Tarkibga qo‘shish
              </button>
            </div>
          </div>
        )}

        <div className="p-4 sm:p-5">
          {yigishLoading ? (
            <div className="flex items-center justify-center py-8 text-sm text-slate-500">
              Yig‘ish materiallari yuklanmoqda...
            </div>
          ) : regularYigishLines.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 bg-white px-4 py-8 text-center">
              <div className="mb-2 text-3xl">🔩</div>
              <p className="text-sm font-semibold text-slate-700">
                Yig‘ish uchun qo‘shimcha detal kiritilmagan
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Bu shablon uchun alohida yig‘ish detali talab qilinmaydi.
              </p>
            </div>
          ) : (
            <>
              <div className="mb-3 flex items-center justify-between">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                  Yig‘ish tarkibi
                </p>
                <span className="text-xs text-slate-500">
                  {regularYigishLines.length} ta pozitsiya
                </span>
              </div>

              <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
                <table className="w-full min-w-[700px] text-left text-sm">
                  <thead className="bg-slate-50 text-xs text-slate-500">
                    <tr>
                      <th className="px-3 py-3 font-semibold">#</th>
                      <th className="px-3 py-3 font-semibold">Turi</th>
                      <th className="px-3 py-3 font-semibold">Kod</th>
                      <th className="px-3 py-3 font-semibold">Nomi</th>
                      <th className="px-3 py-3 font-semibold">Miqdor</th>
                      <th className="px-3 py-3 font-semibold">Birlik</th>
                      <th className="px-3 py-3 font-semibold">Izoh</th>
                      <th className="px-3 py-3 font-semibold">Marshrut</th>
                      {!readOnly && (
                        <th className="px-3 py-3 text-right font-semibold">
                          Amallar
                        </th>
                      )}
                    </tr>
                  </thead>

                  <tbody>
                    {regularYigishLines.map((line, index) => (
                      <tr
                        key={line.id}
                        className="border-t border-slate-100 align-middle hover:bg-sky-50/40"
                      >
                        <td className="px-3 py-3">
                          <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-slate-100 text-xs font-bold text-slate-500">
                            {index + 1}
                          </span>
                        </td>

                        <td className="px-3 py-3">
                          {(() => {
                            const type = line.item_type ||
                              (line.part_id != null ? "part" :
                               line.material_id != null ? "material" : "accessory");
                            const styles = {
                              part: "bg-blue-100 text-blue-700",
                              material: "bg-emerald-100 text-emerald-700",
                              accessory: "bg-amber-100 text-amber-700",
                            };
                            const labels = {
                              part: "Detal",
                              material: "Material",
                              accessory: "Aksessuar",
                            };
                            return (
                              <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-bold ${styles[type] || "bg-slate-100 text-slate-600"}`}>
                                {labels[type] || "Boshqa"}
                              </span>
                            );
                          })()}
                        </td>

                        <td className="px-3 py-3">
                          <span className="font-mono font-bold text-slate-800">
                            {line.material_code || line.part_number || line.custom_code ||
                              (line.item_type === "accessory" ? `ACC-${line.id}` :
                               line.material_id ? `MAT-${line.material_id}` : `DET-${line.part_id || ""}`)}
                          </span>
                        </td>

                        <td className="px-3 py-3 font-medium text-slate-700">
                          <div>{line.material_name || line.part_name || line.custom_name || "Nomsiz pozitsiya"}</div>
                          <div className="mt-2 md:hidden">
                            <RouteCell route={line.route} readOnly={readOnly} onConfigure={() => setRouteTarget({ kind: "yigish", line })} />
                          </div>
                          {(line.item_type === "part" || (!line.item_type && line.part_id != null)) && (
                            <YigishAccessoriesEditor
                              templateId={templateId}
                              line={line}
                              materials={yigishMaterials}
                              readOnly={readOnly}
                              onChanged={loadYigish}
                            />
                          )}
                        </td>

                        <td className="px-3 py-3">
                          {readOnly ? (
                            <span className="font-bold">
                              {formatQty(line.required_quantity)}
                            </span>
                          ) : (
                            <input
                              type="number"
                              min="0.01"
                              step="any"
                              defaultValue={line.required_quantity}
                              disabled={yigishSavingId === line.id}
                              onBlur={(e) => {
                                const value = Number(e.target.value);

                                if (
                                  value > 0 &&
                                  value !== line.required_quantity
                                ) {
                                  updateYigishLine(line, {
                                    required_quantity: value,
                                  });
                                } else if (value <= 0) {
                                  e.target.value = line.required_quantity;
                                }
                              }}
                              className="w-24 rounded-lg border border-slate-200 px-2.5 py-1.5 font-semibold"
                            />
                          )}
                        </td>

                        <td className="px-3 py-3 text-slate-500">
                          {line.unit || "dona"}
                        </td>

                        <td className="px-3 py-3">
                          {readOnly ? (
                            line.notes || "—"
                          ) : (
                            <input
                              type="text"
                              defaultValue={line.notes || ""}
                              disabled={yigishSavingId === line.id}
                              onBlur={(e) => {
                                const value = e.target.value;
                                if (value !== (line.notes || "")) {
                                  updateYigishLine(line, { notes: value });
                                }
                              }}
                              placeholder="Izoh..."
                              className="min-w-[140px] rounded-lg border border-slate-200 px-2.5 py-1.5 text-sm"
                            />
                          )}
                        </td>
                        <td className="px-3 py-3">
                          <RouteCell route={line.route} readOnly={readOnly} onConfigure={() => setRouteTarget({ kind: "yigish", line })} />
                        </td>

                        {!readOnly && (
                          <td className="px-3 py-3">
                            <div className="flex justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={() => moveYigishLine(yigishLines.findIndex((item) => item.id === line.id), -1)}
                                disabled={
                                  yigishLines.findIndex((item) => item.id === line.id) === 0 ||
                                  yigishLines[yigishLines.findIndex((item) => item.id === line.id) - 1]?.usage_type === "laminate_cut"
                                }
                                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-bold hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-30"
                                title="Yuqoriga"
                              >
                                ↑
                              </button>

                              <button
                                type="button"
                                onClick={() => moveYigishLine(yigishLines.findIndex((item) => item.id === line.id), 1)}
                                disabled={
                                  yigishLines.findIndex((item) => item.id === line.id) === yigishLines.length - 1 ||
                                  yigishLines[yigishLines.findIndex((item) => item.id === line.id) + 1]?.usage_type === "laminate_cut"
                                }
                                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-bold hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-30"
                                title="Pastga"
                              >
                                ↓
                              </button>

                              <button
                                type="button"
                                onClick={() => removeYigishLine(line)}
                                disabled={yigishSavingId === line.id}
                                className="rounded-lg border border-red-200 px-2.5 py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-40"
                              >
                                O‘chirish
                              </button>
                            </div>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {yigishSummary && (
                <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                  <div className="rounded-xl bg-white p-3 ring-1 ring-slate-200">
                    <p className="text-xs text-slate-400">Pozitsiyalar</p>
                    <p className="mt-1 text-lg font-bold text-slate-800">
                      {yigishSummary.components_count ?? yigishLines.length}
                    </p>
                  </div>

                  <div className="rounded-xl bg-white p-3 ring-1 ring-slate-200">
                    <p className="text-xs text-slate-400">Detallar</p>
                    <p className="mt-1 text-lg font-bold text-blue-700">
                      {yigishSummary.parts_count ?? 0}
                    </p>
                  </div>

                  <div className="rounded-xl bg-white p-3 ring-1 ring-slate-200">
                    <p className="text-xs text-slate-400">Materiallar</p>
                    <p className="mt-1 text-lg font-bold text-emerald-700">
                      {yigishSummary.materials_count ?? 0}
                    </p>
                  </div>

                  <div className="rounded-xl bg-white p-3 ring-1 ring-slate-200">
                    <p className="text-xs text-slate-400">Aksessuarlar</p>
                    <p className="mt-1 text-lg font-bold text-amber-700">
                      {yigishSummary.accessories_count ?? 0}
                    </p>
                  </div>

                  <div className="rounded-xl bg-white p-3 ring-1 ring-slate-200">
                    <p className="text-xs text-slate-400">Jami miqdor</p>
                    <p className="mt-1 text-lg font-bold text-slate-800">
                      {formatQty(yigishSummary.total_required_quantity)}
                    </p>
                  </div>

                  <div className="rounded-xl bg-white p-3 ring-1 ring-slate-200">
                    <p className="text-xs text-slate-400">Holat</p>
                    <p className="mt-1 text-sm font-bold text-emerald-600">
                      Yig‘ish tarkibi tayyor
                    </p>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </section>

      {/* Jo‘natish tarkibi Yig‘ish materiallaridan mustaqil saqlanadi. */}
      <section className="mt-6 overflow-hidden rounded-2xl border border-amber-200 bg-gradient-to-br from-amber-50/80 via-white to-slate-50">
        <div className="border-b border-amber-100 px-4 py-4 sm:px-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-100 text-xl">
                📦
              </div>
              <div>
                <h4 className="text-base font-bold text-slate-900">
                  Jo‘natish tarkibi
                </h4>
                <p className="mt-0.5 text-xs text-slate-500">
                  Tayyor mahsulot bilan birga jo‘natiladigan detallar va materiallar
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-800">
                {dispatchSummary?.items_count ?? dispatchLines.length} ta pozitsiya
              </span>
              <span className="rounded-full bg-white px-3 py-1 text-xs font-semibold text-slate-600 ring-1 ring-slate-200">
                Alohida hisob
              </span>
            </div>
          </div>
        </div>

        {!readOnly && (
          <div className="border-b border-amber-100 bg-white/70 px-4 py-4 sm:px-5">
            <p className="mb-3 text-sm font-semibold text-slate-800">
              + Jo‘natish tarkibiga element qo‘shish
            </p>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <select
                value={dispatchSourceType}
                onChange={(e) => {
                  setDispatchSourceType(e.target.value);
                  setSelectedDispatchSourceId("");
                }}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm"
              >
                <option value="material">Material</option>
                <option value="part">Detal</option>
              </select>

              <select
                value={selectedDispatchSourceId}
                onChange={(e) => setSelectedDispatchSourceId(e.target.value)}
                className="min-w-0 rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm"
              >
                <option value="">
                  {dispatchSourceType === "part"
                    ? (partsLoading ? "Detallar yuklanmoqda..." : "Detal tanlang")
                    : (yigishMaterialsLoading ? "Materiallar yuklanmoqda..." : "Material tanlang")}
                </option>
                {dispatchSourceItems
                  .filter((item) => !existingDispatchSourceIds.has(
                    `${dispatchSourceType}:${item.id}`
                  ))
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {dispatchSourceType === "part"
                        ? `${item.part_number || item.code || `DET-${item.id}`} — ${item.name}`
                        : `${item.code || `MAT-${item.id}`} — ${item.name}`}
                      {(item.unit || item.measurement_unit)
                        ? ` (${item.unit || item.measurement_unit})`
                        : ""}
                    </option>
                  ))}
              </select>

              <input
                type="number"
                min="0.01"
                step="any"
                value={dispatchAddQty}
                onChange={(e) => setDispatchAddQty(e.target.value)}
                placeholder="Har bir mahsulot uchun miqdor"
                className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm"
              />

              <input
                type="text"
                value={dispatchAddNotes}
                onChange={(e) => setDispatchAddNotes(e.target.value)}
                placeholder="Izoh (ixtiyoriy)"
                className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm"
              />
            </div>

            <div className="mt-3 flex justify-end">
              <button
                type="button"
                onClick={addDispatchLine}
                disabled={!selectedDispatchSourceId || !Number.isFinite(Number(dispatchAddQty)) || Number(dispatchAddQty) <= 0}
                className="rounded-xl bg-amber-600 px-5 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-40"
              >
                + Jo‘natish tarkibiga qo‘shish
              </button>
            </div>
          </div>
        )}

        <div className="p-4 sm:p-5">
          {dispatchLoading ? (
            <div className="py-8 text-center text-sm text-slate-500">
              Jo‘natish tarkibi yuklanmoqda...
            </div>
          ) : dispatchLines.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 bg-white px-4 py-8 text-center">
              <div className="mb-2 text-3xl">📦</div>
              <p className="text-sm font-semibold text-slate-700">
                Jo‘natish tarkibiga element kiritilmagan
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Bu shablon uchun alohida jo‘natiladigan detal yoki material belgilanmagan.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
              <table className="w-full min-w-[760px] text-left text-sm">
                <thead className="bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-3 py-3">#</th>
                    <th className="px-3 py-3">Turi</th>
                    <th className="px-3 py-3">Kodi</th>
                    <th className="px-3 py-3">Nomi</th>
                    <th className="px-3 py-3">Miqdor</th>
                    <th className="px-3 py-3">Birlik</th>
                    <th className="px-3 py-3">Izoh</th>
                    {!readOnly && <th className="px-3 py-3 text-right">Amallar</th>}
                  </tr>
                </thead>
                <tbody>
                  {dispatchLines.map((line, index) => {
                    const isPart = Boolean(line.part_id);
                    const code = isPart
                      ? (line.part_number || `DET-${line.part_id}`)
                      : (line.material_code || `MAT-${line.material_id}`);
                    const name = line.part_name || line.material_name || "—";

                    return (
                      <tr key={line.id} className="border-t border-slate-100 align-middle hover:bg-amber-50/40">
                        <td className="px-3 py-3">{index + 1}</td>
                        <td className="px-3 py-3">
                          <span className={`rounded-full px-2 py-1 text-xs font-semibold ${isPart ? "bg-violet-50 text-violet-700" : "bg-amber-50 text-amber-700"}`}>
                            {isPart ? "Detal" : "Material"}
                          </span>
                        </td>
                        <td className="px-3 py-3 font-mono font-semibold">{code}</td>
                        <td className="px-3 py-3 font-medium text-slate-700">{name}</td>
                        <td className="px-3 py-3">
                          {readOnly ? (
                            <span className="font-bold">{formatQty(line.required_quantity)}</span>
                          ) : (
                            <input
                              type="number"
                              min="0.01"
                              step="any"
                              defaultValue={line.required_quantity}
                              disabled={dispatchSavingId === line.id}
                              onBlur={(e) => {
                                const value = Number(e.target.value);
                                if (value > 0 && value !== Number(line.required_quantity)) {
                                  updateDispatchLine(line, { required_quantity: value });
                                } else if (value <= 0) {
                                  e.target.value = line.required_quantity;
                                }
                              }}
                              className="w-24 rounded-lg border border-slate-200 px-2.5 py-1.5 font-semibold"
                            />
                          )}
                        </td>
                        <td className="px-3 py-3 text-slate-500">{line.unit || line.part_unit || "dona"}</td>
                        <td className="px-3 py-3">
                          {readOnly ? (
                            line.notes || "—"
                          ) : (
                            <input
                              type="text"
                              defaultValue={line.notes || ""}
                              disabled={dispatchSavingId === line.id}
                              onBlur={(e) => {
                                if (e.target.value !== (line.notes || "")) {
                                  updateDispatchLine(line, { notes: e.target.value });
                                }
                              }}
                              placeholder="Izoh..."
                              className="min-w-[130px] rounded-lg border border-slate-200 px-2.5 py-1.5"
                            />
                          )}
                        </td>
                        {!readOnly && (
                          <td className="px-3 py-3">
                            <div className="flex justify-end gap-1">
                              <button
                                type="button"
                                onClick={() => moveDispatchLine(index, -1)}
                                disabled={index === 0 || dispatchSavingId === line.id}
                                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs disabled:opacity-30"
                                title="Yuqoriga"
                              >↑</button>
                              <button
                                type="button"
                                onClick={() => moveDispatchLine(index, 1)}
                                disabled={index === dispatchLines.length - 1 || dispatchSavingId === line.id}
                                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs disabled:opacity-30"
                                title="Pastga"
                              >↓</button>
                              <button
                                type="button"
                                onClick={() => removeDispatchLine(line)}
                                disabled={dispatchSavingId === line.id}
                                className="rounded-lg border border-red-200 px-2.5 py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-40"
                              >O‘chirish</button>
                            </div>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      {error && <p className="mt-3 text-sm text-red-600">{error}</p>}
      {routeTarget ? (
        <BomLineRouteDialog
          templateId={templateId}
          target={routeTarget}
          onClose={() => setRouteTarget(null)}
          onSaved={() => {
            loadBom();
            loadYigish();
          }}
        />
      ) : null}
    </div>
  );
}
