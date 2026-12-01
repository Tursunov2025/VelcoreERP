import { useEffect, useState } from "react";
import { api } from "../../api/client";

export default function BomLineRouteDialog({ templateId, target, onClose, onSaved }) {
  const [stages, setStages] = useState([]);
  const [catalog, setCatalog] = useState([]);
  const [name, setName] = useState(target?.route?.name || "");
  const [steps, setSteps] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.mesGetStages(), api.mesGetRouteLibrary()])
      .then(([stageData, libraryData]) => {
        if (cancelled) return;
        setStages(stageData.stages || stageData.items || stageData || []);
        setCatalog(libraryData.items || []);
      })
      .catch((e) => {
        if (!cancelled) setError(e.status === 403 ? "Bu amal uchun ruxsat yetarli emas" : e.message);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const move = (index, direction) => {
    const next = [...steps];
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= next.length) return;
    const [item] = next.splice(index, 1);
    next.splice(targetIndex, 0, item);
    setSteps(next);
  };

  const save = async () => {
    setBusy(true);
    setError("");
    const usable = steps.filter((step) => step.stage_id);
    if (!usable.length) {
      setError("Bitta marshrutga kamida bitta operatsiya qo‘shing: svarka, lazer, temir tozalash va boshqalar.");
      setBusy(false);
      return;
    }
    try {
      const body = {
        name: name.trim(),
        steps: usable.map((step) => ({
          stage_id: Number(step.stage_id),
          is_required: Boolean(step.is_required),
          estimated_minutes: step.estimated_minutes === "" || step.estimated_minutes == null
            ? null
            : Number(step.estimated_minutes),
        })),
      };
      const saved = target.kind === "yigish"
        ? await api.mesSaveYigishLineRoute(templateId, target.line.id, body)
        : await api.mesSaveBomLineRoute(templateId, target.line.id, body);
      onSaved(saved);
      onClose();
    } catch (e) {
      setError(e.status === 403 ? "Bu amal uchun ruxsat yetarli emas" : e.message);
    } finally {
      setBusy(false);
    }
  };

  const applyCatalog = (libraryId) => {
    if (!libraryId) return;
    const item = catalog.find((row) => String(row.id) === String(libraryId));
    const nextSteps = (item?.steps || [])
      .slice()
      .sort((left, right) => (left.step_order || 0) - (right.step_order || 0))
      .filter((step) => step.stage_id)
      .map((step) => ({
        stage_id: String(step.stage_id),
        is_required: step.is_required !== false,
        estimated_minutes: step.estimated_minutes ?? "",
      }));
    if (!nextSteps.length) {
      setError("Tanlangan marshrutda operatsiya yo‘q");
      return;
    }
    setError("");
    setSteps(nextSteps);
    if (!name.trim()) setName(item.description || item.name || "");
  };

  const stageList = Array.isArray(stages) ? stages : [];

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-3 sm:items-center">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-[var(--brand-card)] p-4 shadow-xl">
        <div className="mb-3 flex items-start justify-between gap-3">
          <div>
            <h3 className="text-lg font-black">Marshrutni sozlash</h3>
            <p className="text-sm text-[var(--brand-muted)]">
              {target.line.part_number || target.line.part_name} uchun bitta marshrut. Operatsiyalar ketma-ket: svarka, lazer, temir tozalash va boshqalar.
            </p>
          </div>
          <button type="button" className="rounded-lg border px-3 py-1" onClick={onClose}>Yopish</button>
        </div>
        {error ? <p className="mb-3 text-sm font-semibold text-red-600">{error}</p> : null}
        <label className="mb-3 block text-sm font-semibold">
          Mavjud marshrutdan nusxa
          <select className="mt-1 w-full rounded-xl border px-3 py-2" defaultValue="" onChange={(event) => applyCatalog(event.target.value)} disabled={busy}>
            <option value="">Tanlang</option>
            {catalog.filter((item) => !String(item.name || "").includes("-line-")).map((item) => (
              <option key={item.id} value={item.id}>{item.description || item.name}</option>
            ))}
          </select>
        </label>
        <label className="mb-3 block text-sm font-semibold">
          Marshrut nomi
          <input className="mt-1 w-full rounded-xl border px-3 py-2" value={name} onChange={(event) => setName(event.target.value)} />
        </label>
        <div className="space-y-2">
          {steps.map((step, index) => (
            <div key={`${step.stage_id}-${index}`} className="grid grid-cols-1 gap-2 rounded-xl border p-2 sm:grid-cols-[1fr_120px_110px_auto]">
              <select
                className="rounded-lg border px-2 py-2"
                value={step.stage_id}
                onChange={(event) => setSteps(steps.map((item, itemIndex) => itemIndex === index ? { ...item, stage_id: event.target.value } : item))}
              >
                <option value="">Terminal</option>
                {stageList.map((stage) => (
                  <option key={stage.id} value={stage.id}>{stage.name}</option>
                ))}
              </select>
              <input
                type="number"
                min="0"
                placeholder="Daqiqa"
                className="rounded-lg border px-2 py-2"
                value={step.estimated_minutes ?? ""}
                onChange={(event) => setSteps(steps.map((item, itemIndex) => itemIndex === index ? { ...item, estimated_minutes: event.target.value } : item))}
              />
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={step.is_required !== false}
                  onChange={(event) => setSteps(steps.map((item, itemIndex) => itemIndex === index ? { ...item, is_required: event.target.checked } : item))}
                />
                Majburiy
              </label>
              <div className="flex gap-1">
                <button type="button" className="rounded border px-2" onClick={() => move(index, -1)}>↑</button>
                <button type="button" className="rounded border px-2" onClick={() => move(index, 1)}>↓</button>
                <button type="button" className="rounded border px-2 text-red-600" onClick={() => setSteps(steps.filter((_, itemIndex) => itemIndex !== index))}>×</button>
              </div>
            </div>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className="rounded-xl border px-3 py-2"
            onClick={() => setSteps([...steps, { stage_id: "", is_required: true, estimated_minutes: "" }])}
          >
            Operatsiya qo‘shish
          </button>
          <button type="button" className="min-h-12 rounded-xl px-4 py-2 font-bold text-white" style={{ background: "var(--brand-button)" }} disabled={busy} onClick={save}>
            Saqlash
          </button>
        </div>
      </div>
    </div>
  );
}
