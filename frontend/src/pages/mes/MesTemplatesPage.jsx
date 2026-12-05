import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import QRCode from "qrcode";
import { api, getApiBase } from "../../api/client";
import ErrorAlert from "../../components/ui/ErrorAlert";
import LoadingSpinner from "../../components/ui/LoadingSpinner";
import PageHeader from "../../components/ui/PageHeader";
import Toast from "../../components/ui/Toast";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";

function templateImageUrl(url) {
  if (!url) return null;
  if (url.startsWith("http")) return url;
  return `${getApiBase()}${url}`;
}

function relationLabel(tpl) {
  if (tpl.template_relation === "parent_and_linked") return "Asosiy + biriktirilgan";
  if (tpl.template_relation === "linked") return "Biriktirilgan";
  if (tpl.template_relation === "parent") return "Asosiy shablon";
  return "Mustaqil shablon";
}

function relationStyle(tpl) {
  if (tpl.template_relation === "linked") return "bg-blue-50 text-blue-700";
  if (tpl.template_relation === "parent_and_linked") return "bg-violet-50 text-violet-700";
  if (tpl.template_relation === "parent") return "bg-emerald-50 text-emerald-700";
  return "bg-gray-100 text-gray-600";
}

function QrDialog({ template, onClose }) {
  const [qr, setQr] = useState("");
  const [qrError, setQrError] = useState("");
  const [company, setCompany] = useState("Kedr Furniture");
  const [quantity, setQuantity] = useState("50");
  const [copies, setCopies] = useState("1");
  const [labelSize, setLabelSize] = useState("100x100");
  const [orientation, setOrientation] = useState("portrait");
  const [imageScale, setImageScale] = useState(100);
  const [qrScale, setQrScale] = useState(100);
  const [companyScale, setCompanyScale] = useState(100);
  const [quantityScale, setQuantityScale] = useState(100);
  const [nameScale, setNameScale] = useState(100);

  const imageUrl = templateImageUrl(template.image_url);

  useEffect(() => {
    let active = true;
    const url = `${window.location.origin}/mes/templates/${template.id}`;
    QRCode.toDataURL(url, {
      errorCorrectionLevel: "H",
      margin: 2,
      width: 640,
      color: { dark: "#111111", light: "#FFFFFF" },
    })
      .then((value) => {
        if (active) setQr(value);
      })
      .catch((error) => {
        if (active) setQrError(error.message || "QR yaratilmadi");
      });
    return () => { active = false; };
  }, [template.id]);

  const dimensions = {
    "60x60": [60, 60],
    "100x100": [100, 100],
    "100x150": [100, 150],
    "100x200": [100, 200],
    "150x100": [150, 100],
  }[labelSize];

  const compact = labelSize === "60x60";

  const safe = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);

  const printLabel = () => {
    if (!qr) return;
    const qty = Math.max(1, Math.min(1000000, Number(quantity) || 1));
    const count = Math.max(1, Math.min(500, Number(copies) || 1));
    const [w, h] = dimensions;
    const productName = safe(template.name || "");
    const code = safe(template.code || "");
    const brand = safe(company.trim() || "Kedr Furniture");
    const image = imageUrl ? safe(imageUrl) : "";
    const qrImage = safe(qr);
    const imageWidth = Math.min(85, (compact ? 64 : 65) * imageScale / 100);
    const qrWidth = Math.min(55, (compact ? 35 : 30) * qrScale / 100);
    const companyFont = (compact ? 11 : 38) * companyScale / 100;
    const quantityFont = (compact ? 16 : 30) * quantityScale / 100;
    const nameFont = (compact ? 9 : 23) * nameScale / 100;

    const label = `
      <article class="label">
        <header>${brand}</header>
        <main>
          ${image ? `<img class="product" src="${image}" alt="${productName}">` : ""}
          <img class="qr" src="${qrImage}" alt="QR">
        </main>
        <div class="quantity">${qty} шт</div>
        <footer>${productName}</footer>
      </article>`;

    const win = window.open("", "_blank", "width=900,height=900");
    if (!win) {
      setQrError("Chop etish oynasi bloklandi. Brauzerda ruxsat bering.");
      return;
    }

    win.document.write(`<!doctype html>
      <html lang="uz">
      <head>
        <meta charset="utf-8">
        <title>${code} — yorliq</title>
        <style>
          @page { size: ${w}mm ${h}mm; margin: 0; }
          * { box-sizing: border-box; }
          body { margin: 0; font-family: Arial, sans-serif; color: #000; }
          .label {
            width: ${w}mm; height: ${h}mm;
            padding: ${compact ? "2mm" : "5mm"};
            border: 0.35mm solid #111;
            border-radius: ${compact ? "3mm" : "8mm"};
            display: flex; flex-direction: column; overflow: hidden;
            page-break-after: always; background: white;
          }
          header {
            font-size: ${companyFont}pt;
            font-weight: 800; text-align: center; line-height: 1.05;
            overflow-wrap: anywhere; flex-shrink: 0;
          }
          main {
            flex: 1; min-height: 0; display: flex; align-items: center;
            justify-content: space-around;
            gap: ${compact ? "0.5mm" : "3mm"};
            padding: ${compact ? "0.5mm 0" : "3mm 0"};
          }
          .product { width: ${imageWidth}%; height: 100%; min-width: 0; object-fit: contain; }
          .qr { width: ${qrWidth}%; max-height: 90%; object-fit: contain; }
          .quantity {
            font-size: ${quantityFont}pt; font-weight: 800;
            margin: ${compact ? "0.5mm 0 1mm" : "1mm 0 4mm"};
            flex-shrink: 0;
          }
          footer {
            border: ${compact ? "0.5mm" : "1mm"} solid #111;
            border-radius: 30mm;
            padding: ${compact ? "1mm" : "2mm 3mm"};
            text-align: center; font-size: ${nameFont}pt;
            line-height: 1.05; font-weight: 800; overflow-wrap: anywhere;
            flex-shrink: 0;
          }
          @media screen {
            body { padding: 15px; background: #ddd; }
            .label { margin: 0 auto; box-shadow: 0 2px 12px #888; }
          }
        </style>
      </head>
      <body>
        ${Array.from({length: count}, () => label).join("")}
        <script>
          window.onload = () => {
            const imgs = Array.from(document.images);
            Promise.all(imgs.map(img => img.complete ? Promise.resolve() :
              new Promise(resolve => { img.onload = resolve; img.onerror = resolve; })))
              .then(() => setTimeout(() => window.print(), 400));
          };
        <\/script>
      </body></html>`);
    win.document.close();
    setQrError("");
  };

  const downloadQr = () => {
    if (!qr) return;
    const a = document.createElement("a");
    a.href = qr;
    a.download = `QR-${template.code || template.id}.png`;
    a.click();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-slate-950/70 p-3 sm:p-5">
      <div className="my-auto flex max-h-[96vh] w-full max-w-7xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b px-5 py-4">
          <div>
            <h2 className="text-xl font-bold text-slate-900">QR-kodli yorliqni chop etish</h2>
            <p className="text-sm text-slate-500">Mahsulot yorlig‘i sozlamalari</p>
          </div>
          <button onClick={onClose} className="rounded-lg px-3 py-2 text-xl text-slate-500 hover:bg-slate-100">✕</button>
        </div>

        <div className="grid min-h-0 flex-1 gap-5 overflow-y-auto p-5 lg:grid-cols-[340px_minmax(0,1fr)]">
          <section className="space-y-4">
            <div>
              <label className="mb-1 block text-sm font-semibold text-slate-700">Firma nomi</label>
              <input value={company} onChange={(e) => setCompany(e.target.value)}
                maxLength={60} className="w-full rounded-xl border px-3 py-3 text-lg font-semibold" />
            </div>

            <div>
              <label className="mb-1 block text-sm font-semibold text-slate-700">Mahsulot shabloni</label>
              <div className="rounded-xl border bg-slate-50 p-3">
                <div className="font-mono font-bold">{template.code}</div>
                <div className="text-sm text-slate-600">{template.name}</div>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-sm font-semibold text-slate-700">Chop etish miqdori</label>
              <div className="flex overflow-hidden rounded-xl border">
                <input type="number" min="1" max="1000000" value={quantity}
                  onChange={(e) => setQuantity(e.target.value)}
                  className="w-full min-w-0 px-4 py-3 text-2xl font-bold outline-none" />
                <span className="flex items-center border-l bg-slate-50 px-4 font-bold">шт</span>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-sm font-semibold text-slate-700">Yorliq o‘lchami</label>
              <select value={labelSize} onChange={(e) => setLabelSize(e.target.value)}
                className="w-full rounded-xl border px-3 py-3">
                <option value="60x60">60 × 60 mm</option>
                <option value="100x100">100 × 100 mm</option>
                <option value="100x150">100 × 150 mm</option>
                <option value="100x200">100 × 200 mm</option>
                <option value="150x100">150 × 100 mm</option>
              </select>
            </div>

            <div className="space-y-3 rounded-xl border bg-slate-50 p-3">
              <h3 className="font-bold text-slate-800">Yorliq elementlari o‘lchami</h3>
              {[
                ["Mahsulot rasmi", imageScale, setImageScale],
                ["QR-kod", qrScale, setQrScale],
                ["Firma yozuvi", companyScale, setCompanyScale],
                ["Miqdor (шт)", quantityScale, setQuantityScale],
                ["Mahsulot nomi", nameScale, setNameScale],
              ].map(([label, value, setter]) => (
                <div key={label}>
                  <div className="mb-1 flex justify-between text-sm">
                    <span>{label}</span>
                    <b>{value}%</b>
                  </div>
                  <input type="range" min="50" max="150" step="5"
                    value={value}
                    onChange={(e) => setter(Number(e.target.value))}
                    className="w-full accent-blue-700" />
                </div>
              ))}
              <button type="button"
                onClick={() => {
                  setImageScale(100);
                  setQrScale(100);
                  setCompanyScale(100);
                  setQuantityScale(100);
                  setNameScale(100);
                }}
                className="rounded-lg border bg-white px-3 py-2 text-sm font-semibold">
                Standart holatga qaytarish
              </button>
            </div>

            <div>
              <label className="mb-1 block text-sm font-semibold text-slate-700">Nusxa soni</label>
              <input type="number" min="1" max="500" value={copies}
                onChange={(e) => setCopies(e.target.value)}
                className="w-full rounded-xl border px-3 py-3 text-lg" />
            </div>

            {qrError && <p className="text-sm text-red-600">{qrError}</p>}

            <button onClick={printLabel} disabled={!qr}
              className="w-full rounded-xl bg-blue-700 px-4 py-4 text-lg font-bold text-white hover:bg-blue-800 disabled:opacity-40">
              🖨 Chop etish
            </button>
            <button onClick={downloadQr} disabled={!qr}
              className="w-full rounded-xl border px-4 py-3 font-semibold text-slate-700 disabled:opacity-40">
              QR-kodni PNG yuklab olish
            </button>
            <p className="text-xs text-slate-500">PDF uchun chop etish oynasida “Save as PDF” ni tanlang.</p>
          </section>

          <section className="flex min-h-[430px] items-center justify-center rounded-2xl bg-slate-100 p-4 sm:p-6">
            <div style={{ aspectRatio: `${dimensions[0]} / ${dimensions[1]}` }} className="flex w-full max-w-[620px] flex-col overflow-hidden rounded-[28px] border-2 border-black bg-white p-3 shadow-lg sm:p-5">
              <div style={{ fontSize: `clamp(10px, ${companyScale * 0.32}px, 60px)` }} className="break-words text-center font-extrabold leading-tight text-black">
                {company || "Kedr Furniture"}
              </div>
              <div className="flex min-h-0 flex-1 items-center justify-around gap-3 py-4">
                {imageUrl ? (
                  <img src={imageUrl} alt={template.name}
                    style={{ width: `${Math.min(85, 65 * imageScale / 100)}%` }} className="h-full object-contain" />
                ) : <div className="text-5xl">📦</div>}
                {qr && <img src={qr} alt="QR-kod" style={{ width: `${Math.min(55, 30 * qrScale / 100)}%`, maxHeight: "90%" }} className="object-contain" />}
              </div>
              <div style={{ fontSize: `clamp(12px, ${quantityScale * 0.32}px, 60px)` }} className="mb-2 font-extrabold text-black">
                {Math.max(1, Number(quantity) || 1)} шт
              </div>
              <div style={{ fontSize: `clamp(9px, ${nameScale * 0.25}px, 48px)` }} className="break-words rounded-full border-[3px] border-black px-2 py-2 text-center font-extrabold leading-tight text-black">
                {template.name}
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

function TemplateImageGallery({ template, canEdit, onClose, onChanged }) {
  const [images, setImages] = useState([]);
  const [active, setActive] = useState(0);
  const [dirtyZooms, setDirtyZooms] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef(null);

  const load = async () => {
    try {
      const result = await api.mesGetTemplateImages(template.id);
      const list = result.images || [];
      setImages(list);
      const primary = list.findIndex((x) => x.is_primary);
      setActive(primary >= 0 ? primary : 0);
    } catch (e) {
      setError(e.message || "Rasmlar yuklanmadi");
    }
  };

  useEffect(() => { load(); }, [template.id]);

  const upload = async (files) => {
    const selected = Array.from(files || []).filter((f) => f.type.startsWith("image/"));
    if (!selected.length) return;
    setBusy(true);
    setError("");
    try {
      await api.mesUploadTemplateImages(template.id, selected);
      await load();
      onChanged?.();
    } catch (e) {
      setError(e.message || "Rasm yuklashda xatolik");
    } finally {
      setBusy(false);
    }
  };

  const paste = (e) => {
    const files = Array.from(e.clipboardData?.items || [])
      .filter((x) => x.type.startsWith("image/"))
      .map((x) => x.getAsFile()).filter(Boolean);
    if (files.length) {
      e.preventDefault();
      upload(files);
    }
  };

  const primary = async (image) => {
    setBusy(true);
    try {
      await api.mesSetPrimaryTemplateImage(template.id, image.id);
      await load();
      onChanged?.();
    } catch (e) {
      setError(e.message || "Asosiy rasm almashtirilmadi");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (image) => {
    if (!window.confirm("Rasmni o‘chirishni tasdiqlaysizmi?")) return;
    setBusy(true);
    try {
      await api.mesDeleteTemplateImage(template.id, image.id);
      await load();
      onChanged?.();
    } catch (e) {
      setError(e.message || "Rasm o‘chirilmadi");
    } finally {
      setBusy(false);
    }
  };

  const current = images[active];
  const zoom = current ? Number(current.zoom || 1) : 1;

  const changeZoom = (next) => {
    if (!current) return;
    const value = Math.min(5, Math.max(0.5, next));
    setImages((prev) =>
      prev.map((img) => img.id === current.id ? { ...img, zoom: value } : img)
    );
    setDirtyZooms((prev) => ({ ...prev, [current.id]: value }));
  };

  const closeGallery = async () => {
    if (!canEdit || !Object.keys(dirtyZooms).length) {
      onClose();
      return;
    }

    setBusy(true);
    setError("");
    try {
      const existingIds = new Set(images.map((img) => img.id));
      const changes = Object.entries(dirtyZooms).filter(
        ([id]) => existingIds.has(Number(id))
      );

      await Promise.all(changes.map(([id, value]) =>
        api.mesUpdateTemplateImageZoom(template.id, Number(id), value)
      ));

      setDirtyZooms({});
      onClose();
    } catch (e) {
      setError(e.message || "Rasm o‘lchami saqlanmadi");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/80 p-3"
      onPaste={paste}
      onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        if (canEdit) upload(e.dataTransfer.files);
      }}
    >
      <div className="flex max-h-[95vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl bg-white">
        <header className="flex items-center justify-between border-b p-4">
          <div>
            <h2 className="font-bold text-lg">Mahsulot rasmlari</h2>
            <p className="text-sm text-gray-500">{template.code} · {template.name} · {images.length} ta rasm</p>
          </div>
          <button disabled={busy} onClick={closeGallery} className="rounded-lg px-3 py-2 text-xl hover:bg-gray-100 disabled:opacity-50">✕</button>
        </header>

        <div className="grid min-h-0 flex-1 gap-4 overflow-y-auto p-4 lg:grid-cols-[1fr_260px]">
          <section className="flex min-h-[350px] flex-col">
            <div className={`flex min-h-[300px] flex-1 items-center justify-center overflow-hidden rounded-xl bg-gray-100 ${dragOver ? "ring-4 ring-blue-400" : ""}`}>
              {current ? (
                <img
                  src={templateImageUrl(current.image_url)}
                  alt={current.original_name || template.name}
                  className="max-h-full max-w-full object-contain"
                  style={{ transform: `scale(${zoom})`, transition: "transform .15s" }}
                  onWheel={(e) => {
                    e.preventDefault();
                    changeZoom(zoom + (e.deltaY < 0 ? .15 : -.15));
                  }}
                />
              ) : (
                <div className="p-8 text-center text-gray-400">
                  <div className="text-5xl">🖼️</div>
                  <p className="mt-3">Hozircha rasm yo‘q</p>
                  <p className="text-xs">Rasmni shu oynaga tashlang yoki Ctrl+V bosing</p>
                </div>
              )}
            </div>
            <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
              <button onClick={() => changeZoom(zoom - .25)} className="rounded-lg border px-4 py-2">−</button>
              <span className="min-w-14 text-center text-sm">{Math.round(zoom * 100)}%</span>
              <button onClick={() => changeZoom(zoom + .25)} className="rounded-lg border px-4 py-2">+</button>
              <button onClick={() => changeZoom(1)} className="rounded-lg border px-3 py-2 text-sm">Asl holat</button>
              <button disabled={active <= 0} onClick={() => setActive((i) => i - 1)} className="rounded-lg border px-3 py-2 disabled:opacity-30">←</button>
              <button disabled={active >= images.length - 1} onClick={() => setActive((i) => i + 1)} className="rounded-lg border px-3 py-2 disabled:opacity-30">→</button>
            </div>
            <p className="mt-2 text-center text-xs text-gray-400">Sichqoncha g‘ildiragi bilan ham kattalashtirish mumkin.</p>
          </section>

          <aside className="space-y-3">
            {canEdit && (
              <>
                <button disabled={busy} onClick={() => inputRef.current?.click()} className="w-full rounded-xl bg-blue-600 px-4 py-3 font-semibold text-white disabled:opacity-50">
                  {busy ? "Yuklanmoqda..." : "+ Bir nechta rasm yuklash"}
                </button>
                <input ref={inputRef} type="file" accept="image/*" multiple className="hidden"
                  onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />
                <p className="text-xs text-gray-500">Ctrl+V orqali rasm joylang yoki fayllarni shu oynaga sudrab tashlang.</p>
              </>
            )}
            <div className="grid grid-cols-3 gap-2">
              {images.map((img, i) => (
                <div key={img.id} className={`relative overflow-hidden rounded-lg border-2 ${active === i ? "border-blue-500" : "border-gray-200"}`}>
                  <button onClick={() => setActive(i)} className="aspect-square w-full">
                    <img src={templateImageUrl(img.image_url)} alt="" className="h-full w-full object-contain" />
                  </button>
                  {img.is_primary && <span className="absolute bottom-1 left-1 rounded bg-green-600 px-1 text-[9px] text-white">ASOSIY</span>}
                  {canEdit && (
                    <div className="absolute right-1 top-1 flex gap-1">
                      {!img.is_primary && <button onClick={() => primary(img)} title="Asosiy qilish" className="rounded bg-white px-1.5 shadow">★</button>}
                      <button onClick={() => remove(img)} title="O‘chirish" className="rounded bg-white px-1.5 text-red-600 shadow">✕</button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </aside>
        </div>
        {error && <p className="border-t bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        <footer className="flex justify-end border-t p-3">
          <button disabled={busy} onClick={closeGallery} className="rounded-lg border px-4 py-2 disabled:opacity-50">{busy ? "Saqlanmoqda..." : "Yopish"}</button>
        </footer>
      </div>
    </div>
  );
}

function RelationTree({ templates }) {
  const [expanded, setExpanded] = useState({});

  const toggle = (id) => {
    setExpanded((old) => ({ ...old, [id]: !old[id] }));
  };

  const roots = templates.filter((tpl) => !tpl.parent_template_count);

  const renderNode = (tpl, depth = 0, path = new Set(), factor = null) => {
    if (path.has(tpl.id)) return null;

    const nextPath = new Set(path);
    nextPath.add(tpl.id);

    const children = tpl.child_templates || [];
    const isOpen = expanded[tpl.id] ?? depth === 0;

    return (
      <div
        key={`${tpl.id}-${depth}`}
        className={`min-w-0 rounded-xl border ${
          depth === 0
            ? "border-slate-200 bg-white shadow-sm"
            : "border-slate-100 bg-slate-50"
        }`}
      >
        <div className="flex min-w-0 items-center gap-2 p-3">
          <button
            type="button"
            onClick={() => toggle(tpl.id)}
            disabled={!children.length}
            className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border text-base font-semibold ${
              children.length
                ? "border-slate-200 bg-white text-slate-700 hover:border-blue-300 hover:text-blue-700"
                : "border-transparent text-slate-300"
            }`}
            title={isOpen ? "Yopish" : "Ochish"}
          >
            {children.length ? (isOpen ? "−" : "+") : "•"}
          </button>

          <Link
            to={`/mes/templates/${tpl.id}`}
            className="min-w-0 flex-1"
          >
            <div className="font-mono text-xs text-slate-400">
              {tpl.code}
            </div>
            <div className="truncate text-base font-bold text-slate-800 hover:text-blue-700">
              {tpl.name}
            </div>
          </Link>

          {factor !== null && (
            <span className="shrink-0 rounded-lg bg-blue-50 px-2 py-1 text-xs font-semibold text-blue-700">
              × {factor}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 px-3 py-2">
          <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600">
            BOM {tpl.bom_count ?? tpl.bom_lines_count ?? "—"}
          </span>
          <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${
            children.length
              ? "bg-emerald-50 text-emerald-700"
              : "bg-slate-100 text-slate-500"
          }`}>
            {children.length} ta ichki shablon
          </span>
        </div>

        {isOpen && children.length > 0 && (
          <div className="space-y-2 border-t border-slate-100 p-3">
            {children.map((child) => {
              const childTemplate = templates.find(
                (item) => item.id === child.id
              );

              if (!childTemplate) {
                return (
                  <div
                    key={child.id}
                    className="flex min-w-0 items-center gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2"
                  >
                    <span className="text-slate-400">↳</span>
                    <div className="min-w-0 flex-1">
                      <div className="font-mono text-xs text-slate-400">
                        {child.code || child.id}
                      </div>
                      <div className="truncate text-sm font-semibold text-slate-700">
                        {child.name || "Shablon"}
                      </div>
                    </div>
                    <span className="shrink-0 rounded bg-blue-50 px-2 py-1 text-xs text-blue-700">
                      × {child.required_quantity}
                    </span>
                  </div>
                );
              }

              return (
                <div key={child.id} className="pl-3">
                  {renderNode(
                    childTemplate,
                    depth + 1,
                    nextPath,
                    child.required_quantity
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  if (!roots.length) {
    return (
      <p className="py-3 text-sm text-slate-500">
        Asosiy shablonlar topilmadi.
      </p>
    );
  }

  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
      {roots.map((tpl) => renderNode(tpl))}
    </div>
  );
}

export default function MesTemplatesPage() {
  const { hasPermission, isAdmin } = useAuth();
  const { t } = useLocale();
  const canView = isAdmin || hasPermission("mes_view");
  const canEdit = isAdmin || hasPermission("mes_edit");

  const [templates, setTemplates] = useState([]);
  const [categories, setCategories] = useState([]);
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [relationFilter, setRelationFilter] = useState("all");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [qrTemplate, setQrTemplate] = useState(null);
  const [galleryTemplate, setGalleryTemplate] = useState(null);
  const [showTree, setShowTree] = useState(true);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search), 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  const load = useCallback(async () => {
    if (!canView) return;
    setError("");
    try {
      const [tpl, cats] = await Promise.all([
        api.mesGetTemplates({
          q: debouncedSearch,
          category_id: categoryFilter || undefined,
        }),
        api.mesGetCategories(),
      ]);
      setTemplates(tpl.templates || []);
      setCategories(cats.categories || []);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [canView, debouncedSearch, categoryFilter]);

  useEffect(() => {
    setLoading(true);
    load();
  }, [load]);

  const visibleTemplates = useMemo(() => {
    if (relationFilter === "all") return templates;
    if (relationFilter === "parent") {
      return templates.filter((tpl) => tpl.is_parent_template);
    }
    if (relationFilter === "linked") {
      return templates.filter((tpl) => tpl.is_linked_template);
    }
    if (relationFilter === "standalone") {
      return templates.filter((tpl) => tpl.template_relation === "standalone");
    }
    if (relationFilter === "inactive") {
      return templates.filter((tpl) => !tpl.is_active);
    }
    return templates;
  }, [templates, relationFilter]);

  if (!canView) {
    return <p className="py-12 text-center text-red-500">{t("mes.noAccess")}</p>;
  }

  const parentCount = templates.filter((tpl) => tpl.is_parent_template).length;
  const linkedCount = templates.filter((tpl) => tpl.is_linked_template).length;

  return (
    <div className="space-y-5">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <Link to="/mes" className="text-sm text-[var(--brand-primary)] hover:underline">
          ← {t("mes.backHub")}
        </Link>
        {hasPermission("bom_folder_import") && (
          <Link
            to="/mes/bom-folder-import"
            className="rounded-xl border px-4 py-2 text-sm font-bold"
          >
            Papkadan BOM import
          </Link>
        )}
        {canEdit && (
          <Link
            to="/mes/templates/new"
            className="rounded-xl px-4 py-2 font-bold text-white"
            style={{ backgroundColor: "var(--brand-button)" }}
          >
            + {t("mes.addTemplate")}
          </Link>
        )}
      </div>

      <PageHeader
        title={t("mes.templatesTitle")}
        subtitle="Mahsulot shablonlari, bog‘lanishlar va QR-kodlarni boshqarish"
      />

      <div className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-2xl border bg-white p-4">
          <p className="text-sm text-gray-500">Jami shablonlar</p>
          <p className="mt-1 text-3xl font-black">{templates.length}</p>
        </div>
        <div className="rounded-2xl border bg-white p-4">
          <p className="text-sm text-gray-500">Ichki shablonlari bor</p>
          <p className="mt-1 text-3xl font-black text-emerald-700">{parentCount}</p>
        </div>
        <div className="rounded-2xl border bg-white p-4">
          <p className="text-sm text-gray-500">Biriktirilgan shablonlar</p>
          <p className="mt-1 text-3xl font-black text-blue-700">{linkedCount}</p>
        </div>
      </div>

      <div className="flex flex-col gap-3 rounded-2xl border bg-white p-4 sm:flex-row">
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t("mes.searchTemplates")}
          className="min-w-0 flex-1 rounded-xl border px-4 py-3"
        />
        <select
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="rounded-xl border px-4 py-3"
        >
          <option value="">{t("mes.noCategory")}</option>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        <select
          value={relationFilter}
          onChange={(e) => setRelationFilter(e.target.value)}
          className="rounded-xl border px-4 py-3"
        >
          <option value="all">Barcha shablonlar</option>
          <option value="parent">Asosiy shablonlar</option>
          <option value="linked">Biriktirilgan shablonlar</option>
          <option value="standalone">Mustaqil shablonlar</option>
          <option value="inactive">Faol bo‘lmaganlar</option>
        </select>
      </div>

      {error && <ErrorAlert message={error} />}

      {!loading && templates.length > 0 && (
        <section className="rounded-2xl border bg-white p-4">
          <div className="mb-3 flex items-center justify-between gap-3">
            <div>
              <h2 className="font-bold text-gray-900">Shablonlar bog‘lanish daraxti</h2>
              <p className="text-xs text-gray-500">Asosiy shablondan ichki shablonlargacha</p>
            </div>
            <button
              onClick={() => setShowTree((value) => !value)}
              className="rounded-lg border px-3 py-2 text-sm font-semibold"
            >
              {showTree ? "Yashirish" : "Ko‘rsatish"}
            </button>
          </div>
          {showTree && <RelationTree templates={templates} />}
        </section>
      )}

      {loading ? (
        <LoadingSpinner />
      ) : visibleTemplates.length === 0 ? (
        <p className="py-8 text-center text-[var(--brand-muted)]">
          {t("mes.emptyTemplates")}
        </p>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {visibleTemplates.map((tpl) => (
            <div
              key={tpl.id}
              className="group overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-blue-300 hover:shadow-lg"
            >
              <div className="flex min-h-[176px] gap-3 p-3">
                <Link
                  to={`/mes/templates/${tpl.id}`}
                  className="flex h-36 w-36 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-100 bg-slate-50"
                >
                  {tpl.image_url ? (
                    <img
                      src={templateImageUrl(tpl.image_url)}
                      alt={tpl.name}
                      className="h-full w-full object-contain p-1"
                    />
                  ) : (
                    <span className="text-4xl text-slate-300">📦</span>
                  )}
                </Link>
                <div className="flex min-w-0 flex-1 flex-col justify-center">
                  <p className="font-mono text-xs font-semibold text-slate-500">{tpl.code}</p>
                  <Link
                    to={`/mes/templates/${tpl.id}`}
                    className="mt-1 break-words text-base font-bold leading-tight text-slate-900 hover:text-blue-700 hover:underline"
                  >
                    {tpl.name}
                  </Link>
                  <p className="mt-1 text-sm text-slate-500">
                    {tpl.category_name || t("mes.noCategory")}
                  </p>
                  <div className="mt-3 flex flex-wrap gap-1.5 text-[11px]">
                    <span className={`rounded-full px-2 py-1 font-medium ${relationStyle(tpl)}`}>
                      {relationLabel(tpl)}
                    </span>
                    <span className="rounded-md bg-emerald-50 px-2 py-1 font-medium text-emerald-700">
                      BOM {tpl.bom_count}
                    </span>
                    <span className="rounded-md bg-violet-50 px-2 py-1 font-medium text-violet-700">
                      {t("mes.routeCount")} {tpl.route_count}
                    </span>
                  </div>
                </div>
              </div>

              <div className="border-t border-slate-100 bg-slate-50/80 px-3 py-2.5">
                {tpl.parent_templates?.length > 0 && (
                  <div className="mb-2 text-xs text-gray-600">
                    <span className="font-semibold">Biriktirilgan:</span>
                    {tpl.parent_templates.map((parent) => (
                      <Link
                        key={parent.id}
                        to={`/mes/templates/${parent.id}`}
                        className="ml-2 inline-block text-blue-700 hover:underline"
                      >
                        {parent.code} × {parent.required_quantity}
                      </Link>
                    ))}
                  </div>
                )}
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs text-gray-500">
                    Ichki shablonlar: {tpl.child_template_count || 0}
                  </span>
                  <button
                    onClick={() => setGalleryTemplate(tpl)}
                    className="rounded-lg border bg-white px-3 py-2 text-xs font-semibold text-blue-700 hover:bg-blue-50"
                  >
                    Rasm joylash
                  </button>
                  <Link
                    to={`/mes/templates/${tpl.id}#template-links`}
                    className="rounded-lg border bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                  >
                    Shablon biriktirish
                  </Link>
                  <button
                    onClick={() => setQrTemplate(tpl)}
                    className="rounded-lg border bg-white px-3 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-100"
                  >
                    ▦ QR-kod
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {qrTemplate && (
        <QrDialog template={qrTemplate} onClose={() => setQrTemplate(null)} />
      )}
      {galleryTemplate && (
        <TemplateImageGallery
          template={galleryTemplate}
          canEdit={canEdit}
          onClose={() => setGalleryTemplate(null)}
          onChanged={load}
        />
      )}

      <Toast message={toast} onClose={() => setToast("")} />
    </div>
  );
}
