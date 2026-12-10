import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { useAuth } from "../../context/AuthContext";
import { importPlan } from "./bomFolderImportPlan";

const PAGE_SIZE = 40;

function reasonText(reason) {
  if (reason === "quantity_missing") return "Miqdor yo‘q";
  if (reason === "content_conflict") return "Fayl mazmuni mos kelmaydi";
  if (reason === "quantity_mismatch") return "Miqdorlar farq qiladi";
  if (reason === "generic_name") return "Деталь nomi ishlatilmaydi";
  if (reason === "source_unreadable") return "Fayl o‘qilmadi";
  return reason || "";
}

export default function BomFolderImportPage() {
  const { hasPermission } = useAuth();
  const allowed = hasPermission("bom_folder_import");
  const [roots, setRoots] = useState([]);
  const [rootId, setRootId] = useState("");
  const [rootMessage, setRootMessage] = useState("");
  const [tree, setTree] = useState({});
  const [openPaths, setOpenPaths] = useState({ "": true });
  const [path, setPath] = useState("");
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState([]);
  const [details, setDetails] = useState([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [checked, setChecked] = useState({});
  const [assignments, setAssignments] = useState({});
  const [templateQuery, setTemplateQuery] = useState("");
  const [templates, setTemplates] = useState([]);
  const [suggestions, setSuggestions] = useState([]);
  const [chosenTemplate, setChosenTemplate] = useState(null);
  const [projectId, setProjectId] = useState(null);
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [history, setHistory] = useState([]);
  const [historyOpen, setHistoryOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [inspect, setInspect] = useState(null);

  const loadTree = useCallback(async (id, folderPath) => {
    const payload = await api.bomFolderTree(id, folderPath);
    setTree((current) => ({ ...current, [folderPath]: payload.folders || [] }));
    return payload;
  }, []);

  useEffect(() => {
    if (!allowed) return;
    let cancelled = false;
    setLoading(true);
    api.bomFolderRoots()
      .then((payload) => {
        if (cancelled) return;
        const rows = payload.roots || [];
        setRoots(rows);
        const first = rows.find((row) => row.available) || rows[0];
        if (first) {
          setRootId(first.id);
          setRootMessage(first.available ? "" : first.message);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || "Papkalar manbasi yuklanmadi");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    api.bomFolderHistory().then((payload) => setHistory(payload.batches || [])).catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [allowed]);

  useEffect(() => {
    if (!allowed || !rootId) return;
    setError("");
    loadTree(rootId, "").catch((err) => setError(err.message || "Papka daraxti yuklanmadi"));
  }, [allowed, rootId, loadTree]);

  const loadDetails = useCallback(async (folderPath, nextOffset = 0) => {
    if (!rootId) return;
    setLoading(true);
    setError("");
    try {
      const payload = await api.bomFolderDetails(rootId, folderPath, nextOffset, PAGE_SIZE);
      setDetails(payload.details || []);
      setTotal(payload.total || 0);
      setOffset(payload.offset || 0);
      setPath(folderPath);
    } catch (err) {
      setError(err.message || "Detallar yuklanmadi");
      setDetails([]);
    } finally {
      setLoading(false);
    }
  }, [rootId]);

  const assignedRows = useMemo(
    () => Object.values(assignments),
    [assignments],
  );
  const plan = useMemo(() => importPlan(assignedRows), [assignedRows]);
  const pageIds = details.map((row) => row.fingerprint);
  const allChecked = pageIds.length > 0 && pageIds.every((id) => checked[id]);

  async function toggleFolder(folderPath) {
    setOpenPaths((current) => ({ ...current, [folderPath]: !current[folderPath] }));
    if (!tree[folderPath]) {
      try {
        await loadTree(rootId, folderPath);
      } catch (err) {
        setError(err.message || "Papka ochilmadi");
      }
    }
  }

  async function searchFolders(event) {
    event.preventDefault();
    if (!rootId) return;
    try {
      const payload = await api.bomFolderSearch(rootId, query);
      setMatches(payload.matches || []);
    } catch (err) {
      setError(err.message || "Qidiruv bajarilmadi");
    }
  }

  async function searchTemplates(event) {
    event.preventDefault();
    const payload = await api.bomFolderTemplates(templateQuery, path.split("/").pop() || "");
    setTemplates(payload.templates || []);
    setSuggestions(payload.suggestions || []);
  }

  async function ensureProject() {
    if (projectId) return projectId;
    const created = await api.bomFolderCreateProject({ root_id: rootId });
    setProjectId(created.id);
    return created.id;
  }

  function selectionPayload(rows) {
    return rows.map((row) => ({
      folder_path: row.folderPath,
      detail_key: row.detailKey,
      primary_relative_path: row.relativePath,
      template_id: row.templateId,
      detail_name: row.detailName,
      content_sha256: row.contentSha256 || "",
    }));
  }

  async function bindChecked() {
    if (!chosenTemplate) {
      setError("Avval ERP mahsulot shablonini tanlang");
      return;
    }
    const selected = details.filter((row) => checked[row.fingerprint]);
    if (!selected.length) {
      setError("Kamida bitta detalni belgilang");
      return;
    }
    const next = { ...assignments };
    for (const row of selected) {
      next[`${row.fingerprint}:${chosenTemplate.id}`] = {
        fingerprint: row.fingerprint,
        detailKey: row.detail_key,
        detailName: row.detail_name,
        folderPath: path,
        relativePath: row.relative_path,
        quantity: row.quantity,
        blockedReason: row.blocked_reason || "",
        templateId: chosenTemplate.id,
        templateLabel: `${chosenTemplate.code} — ${chosenTemplate.name}`,
        contentSha256: row.content_sha256,
      };
    }
    setAssignments(next);
    setError("");
    try {
      const id = await ensureProject();
      await api.bomFolderSaveProject(id, { selections: selectionPayload(Object.values(next)) });
    } catch (err) {
      setError(err.message || "Moslik saqlanmadi");
    }
  }

  async function openPreview() {
    setBusy(true);
    setError("");
    try {
      const id = await ensureProject();
      await api.bomFolderSaveProject(id, { selections: selectionPayload(assignedRows) });
      const payload = await api.bomFolderPreview(id);
      setPreview(payload);
    } catch (err) {
      setError(err.message || "Tasdiqlash oynasi ochilmadi");
    } finally {
      setBusy(false);
    }
  }

  async function runImport() {
    setBusy(true);
    setError("");
    try {
      const payload = await api.bomFolderImport(projectId);
      setResult(payload);
      setPreview(null);
      const historyPayload = await api.bomFolderHistory();
      setHistory(historyPayload.batches || []);
    } catch (err) {
      setError(err.message || "Import bekor qilindi");
    } finally {
      setBusy(false);
    }
  }

  function renderFolders(folderPath, depth) {
    const rows = tree[folderPath] || [];
    return rows.map((folder) => {
      const isOpen = openPaths[folder.relative_path];
      return (
        <div key={folder.relative_path} style={{ paddingLeft: depth * 12 }}>
          <div className="flex items-center gap-1">
            <button type="button" className="px-1 text-xs" onClick={() => toggleFolder(folder.relative_path)}>
              {isOpen ? "▾" : "▸"}
            </button>
            <button
              type="button"
              className={`truncate text-left text-sm ${path === folder.relative_path ? "font-bold" : ""}`}
              onClick={() => {
                setChecked({});
                setOffset(0);
                loadDetails(folder.relative_path, 0);
              }}
            >
              {folder.name}
              <span className="ml-1 text-xs text-[var(--brand-muted)]">{folder.file_count}</span>
            </button>
          </div>
          {isOpen ? renderFolders(folder.relative_path, depth + 1) : null}
        </div>
      );
    });
  }

  if (!allowed) {
    return <p className="py-12 text-center text-red-500">BOM import ruxsati yo‘q</p>;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link to="/mes/templates" className="text-sm text-[var(--brand-primary)] hover:underline">← Mahsulot shablonlari</Link>
          <h1 className="text-2xl font-black">Papkadan BOM import</h1>
        </div>
        <button
          type="button"
          disabled={!plan.canImport || busy}
          onClick={openPreview}
          className="rounded-xl px-4 py-3 text-sm font-bold text-white disabled:opacity-50"
          style={{ backgroundColor: "var(--brand-button)" }}
        >
          TANLANGAN BOM'LARNI IMPORT QILISH
        </button>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        <Stat label="Tanlangan detallar" value={plan.selected} />
        <Stat label="Moslashtirilgan mahsulotlar" value={plan.products} />
        <Stat label="Tekshirish talab qiladi" value={plan.skipped} />
        <Stat label="Import qilinadigan qatorlar" value={plan.ready} />
      </div>
      {error ? <p className="rounded-xl border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p> : null}
      {rootMessage ? <p className="rounded-xl border px-4 py-3 text-sm">{rootMessage}</p> : null}
      {result ? (
        <p className="rounded-xl border px-4 py-3 text-sm">
          Import tugadi. Yozildi: {result.imported || 0}. O‘tkazildi: {(result.skipped || 0) + (result.duplicates || 0) + (result.changed || 0)}.
        </p>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
        <aside className="rounded-2xl border bg-[var(--brand-card)] p-3">
          <form onSubmit={searchFolders} className="mb-3 flex gap-2">
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Papka qidirish" className="w-full rounded-lg border px-2 py-1 text-sm" />
            <button type="submit" className="rounded-lg border px-2 text-sm">OK</button>
          </form>
          {matches.map((match) => (
            <button
              key={match.relative_path}
              type="button"
              className="block w-full truncate text-left text-xs text-[var(--brand-primary)]"
              onClick={() => loadDetails(match.relative_path, 0)}
            >
              {match.relative_path}
            </button>
          ))}
          <div className="mt-2 max-h-[70vh] overflow-auto">
            <button type="button" className="mb-1 text-sm font-bold" onClick={() => loadDetails("", 0)}>
              {roots.find((row) => row.id === rootId)?.label || "Manba"}
            </button>
            {renderFolders("", 0)}
          </div>
        </aside>

        <section className="rounded-2xl border bg-[var(--brand-card)] p-3">
          <div className="mb-3 flex flex-wrap items-end gap-2">
            <form onSubmit={searchTemplates} className="flex flex-1 gap-2">
              <input value={templateQuery} onChange={(event) => setTemplateQuery(event.target.value)} placeholder="ERP mahsulot kodi yoki nomi" className="w-full rounded-lg border px-3 py-2 text-sm" />
              <button type="submit" className="rounded-lg border px-3 text-sm">Qidirish</button>
            </form>
            <button type="button" onClick={bindChecked} className="rounded-lg px-3 py-2 text-sm font-bold text-white" style={{ backgroundColor: "var(--brand-button)" }}>
              Belgilanganlarni mahsulotga bog‘lash
            </button>
          </div>
          {suggestions.length ? (
            <p className="mb-2 text-xs text-[var(--brand-muted)]">
              Tavsiya, avtomatik tasdiqlanmaydi: {suggestions.map((item) => `${item.code} ${item.name}`).join(", ")}
            </p>
          ) : null}
          <div className="mb-3 flex flex-wrap gap-2">
            {templates.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setChosenTemplate(item)}
                className={`rounded-full border px-3 py-1 text-xs ${chosenTemplate?.id === item.id ? "font-bold" : ""}`}
              >
                {item.code} — {item.name}
              </button>
            ))}
          </div>
          <p className="mb-2 text-sm text-[var(--brand-muted)]">
            {path || "Ildiz"} · {total} detal {loading ? "· yuklanmoqda" : ""}
            {chosenTemplate ? ` · tanlangan mahsulot ${chosenTemplate.code}` : ""}
          </p>
          <div className="max-h-[62vh] overflow-auto">
            <table className="w-full text-left text-sm">
              <thead className="sticky top-0 bg-[var(--brand-card)]">
                <tr>
                  <th className="p-2">
                    <input
                      type="checkbox"
                      checked={allChecked}
                      onChange={(event) => {
                        const next = { ...checked };
                        for (const id of pageIds) next[id] = event.target.checked;
                        setChecked(next);
                      }}
                    />
                  </th>
                  <th className="p-2">Detal</th>
                  <th className="p-2">Fayl</th>
                  <th className="p-2">Turi</th>
                  <th className="p-2">Miqdor</th>
                  <th className="p-2">Holat</th>
                </tr>
              </thead>
              <tbody>
                {details.map((row) => (
                  <tr key={row.fingerprint} className="border-t">
                    <td className="p-2">
                      <input
                        type="checkbox"
                        checked={Boolean(checked[row.fingerprint])}
                        onChange={(event) => setChecked((current) => ({ ...current, [row.fingerprint]: event.target.checked }))}
                      />
                    </td>
                    <td className="p-2">
                      <button type="button" className="text-left font-medium" onClick={() => setInspect(row)}>{row.detail_name}</button>
                    </td>
                    <td className="p-2">{row.original_filename}</td>
                    <td className="p-2">{row.extension}</td>
                    <td className="p-2">{row.quantity ?? "—"}</td>
                    <td className="p-2">
                      {row.blocked_reason ? reasonText(row.blocked_reason) : row.kompas_present ? "KOMPAS bor" : "OK"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!loading && details.length === 0 ? <p className="p-4 text-sm text-[var(--brand-muted)]">Bu papkada BOM detali yo‘q yoki papka hali ochilmagan.</p> : null}
          </div>
          <div className="mt-3 flex gap-2">
            <button type="button" disabled={offset === 0} className="rounded border px-3 py-1 text-sm" onClick={() => loadDetails(path, Math.max(0, offset - PAGE_SIZE))}>Oldingi</button>
            <button type="button" disabled={offset + PAGE_SIZE >= total} className="rounded border px-3 py-1 text-sm" onClick={() => loadDetails(path, offset + PAGE_SIZE)}>Keyingi</button>
          </div>
        </section>
      </div>

      <section className="rounded-2xl border p-3">
        <h2 className="mb-2 font-bold">Import tarixi</h2>
        {history.length === 0 ? <p className="text-sm text-[var(--brand-muted)]">Hali import yo‘q</p> : null}
        {history.map((batch) => (
          <button key={batch.id} type="button" className="block text-left text-sm" onClick={() => api.bomFolderHistoryItem(batch.id).then(setHistoryOpen)}>
            #{batch.id} · {batch.status} · {batch.username} · {batch.created_at}
          </button>
        ))}
        {historyOpen ? (
          <pre className="mt-2 max-h-60 overflow-auto rounded bg-black/5 p-3 text-xs">{JSON.stringify(historyOpen.rows || historyOpen, null, 2)}</pre>
        ) : null}
      </section>

      {inspect ? (
        <dialog open className="w-full max-w-lg rounded-2xl border p-5">
          <h3 className="font-bold">{inspect.detail_name}</h3>
          <p className="mt-2 text-sm">Papka: {inspect.folder_path || path}</p>
          <ul className="mt-2 text-sm">
            {(inspect.source_files || []).map((file) => <li key={file.relative_path}>{file.extension} · {file.relative_path}</li>)}
            {(inspect.attachments || []).map((file) => <li key={file.relative_path}>qo‘shimcha {file.extension} · {file.relative_path}</li>)}
          </ul>
          <button type="button" className="mt-3 rounded border px-3 py-1" onClick={() => setInspect(null)}>Yopish</button>
        </dialog>
      ) : null}

      {preview ? (
        <dialog open className="w-full max-w-2xl rounded-2xl border p-5">
          <h3 className="text-lg font-black">Importni tasdiqlash</h3>
          <ul className="mt-3 space-y-1 text-sm">
            <li>ERP mahsulotlari: {preview.products}</li>
            <li>Tanlangan detallar: {preview.selected}</li>
            <li>Yaratiladigan BOM qatorlari: {preview.ready}</li>
            <li>Miqdori noaniq yoki konflikt: {preview.skipped}</li>
            <li>Allaqachon yozilgan: {preview.duplicates}</li>
            <li>O‘zgargan fayl: {preview.changed}</li>
          </ul>
          <div className="mt-3 max-h-60 overflow-auto text-xs">
            {(preview.rows || []).map((row) => (
              <p key={`${row.template_id}-${row.fingerprint}`}>
                {row.template_code} · {row.detail_name} · {row.status} {row.message ? `· ${row.message}` : ""}
              </p>
            ))}
          </div>
          <div className="mt-4 flex gap-2">
            <button type="button" disabled={busy || !preview.ready} onClick={runImport} className="rounded-xl px-4 py-2 font-bold text-white disabled:opacity-50" style={{ backgroundColor: "var(--brand-button)" }}>
              {busy ? "Import qilinmoqda..." : "Tasdiqlash"}
            </button>
            <button type="button" className="rounded-xl border px-4 py-2" onClick={() => setPreview(null)}>Bekor qilish</button>
          </div>
        </dialog>
      ) : null}
    </div>
  );
}

function Stat({ label, value }) {
  return (
    <div className="rounded-2xl border bg-[var(--brand-card)] p-3">
      <p className="text-xs text-[var(--brand-muted)]">{label}</p>
      <p className="text-2xl font-black">{value}</p>
    </div>
  );
}
