import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type StorageSummary, type StorageVideo, type StorageVideos } from "../api";
import DiskBar from "../components/storage/DiskBar";
import ProjectUsage from "../components/storage/ProjectUsage";
import VideoList from "../components/storage/VideoList";
import { Button, LoadError, Spinner } from "../components/ui/bits";
import { ConfirmDialog } from "../components/ui/Modal";
import { useToast } from "../components/ui/Toast";
import { fmtBytes } from "../lib/format";
import { freesLine, riskSummary, selectionBytes } from "../lib/storage";
import { removeFileWarning } from "../lib/videoRow";

const SORTS = [{ v: "oldest", label: "Oldest first" }, { v: "largest", label: "Biggest first" }, { v: "newest", label: "Newest first" }];
const TAGS = [{ v: "", label: "All videos" }, { v: "no_marks", label: "Not counted yet" }, { v: "no_result", label: "No Sakshi result" }, { v: "safe", label: "Counted with a result (safest)" }];

/** Storage & Cleanup: how much disk the videos use, the oldest ones first, and a safe way to delete the video FILES to get space back. */
export default function Storage() {
  const toast = useToast();
  const [summary, setSummary] = useState<StorageSummary | null>(null);
  const [list, setList] = useState<StorageVideos | null>(null);
  const [err, setErr] = useState("");
  const [project, setProject] = useState<number | null>(null);
  const [sort, setSort] = useState("oldest");
  const [tag, setTag] = useState("");
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [one, setOne] = useState<StorageVideo | null>(null);
  const [bulk, setBulk] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => { const t = setTimeout(() => { setQ(search); setPage(1); }, 300); return () => clearTimeout(t); }, [search]);
  const load = useCallback(() => {
    api.storageSummary().then((s) => { setSummary(s); setErr(""); }).catch((e) => setErr(e.message));
    api.storageVideos({ project_id: project, sort, q, tag, page }).then(setList).catch((e) => setErr(e.message));
  }, [project, sort, q, tag, page]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { setSelected(new Set()); }, [project, sort, q, tag, page]);

  const items = list?.items ?? [];
  const maxBytes = useMemo(() => Math.max(0, ...items.map((v) => v.disk_bytes)), [items]);
  const bytes = selectionBytes(items, selected);
  const risk = riskSummary(items, selected);
  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const remove = async (ids: number[]) => {
    setBusy(true);
    try {
      const r = await api.removeFiles(ids);
      if (r.removed.length) toast.success(`Freed ${fmtBytes(r.freed_bytes)} from ${r.removed.length} video${r.removed.length === 1 ? "" : "s"}`);
      if (r.skipped.length) toast.error(new Error(`${r.skipped.length} not deleted: ${r.skipped[0].reason}`));
      setSelected(new Set()); load();
    } catch (e) { toast.error(e); } finally { setBusy(false); }
  };

  const pages = list ? Math.max(1, Math.ceil(list.total / list.page_size)) : 1;
  return (
    <main className="page wide storage">
      <div className="row ptitle"><h1>Storage &amp; Cleanup</h1><span className="spacer" />
        <span className="small muted">Deleting a video file keeps its marks, Sakshi result and people pictures.</span></div>
      {err && <LoadError message={err} onRetry={load} />}
      {!summary && !err && <div><Spinner /> Loading…</div>}
      {summary && <div className="st-top"><DiskBar s={summary} /><ProjectUsage projects={summary.projects} selected={project} onSelect={(id) => { setProject(id); setPage(1); }} onChanged={load} /></div>}

      {summary && (
        <section className="card st-list" aria-label="Videos with files">
          <div className="row st-filters">
            <h2 style={{ margin: 0 }}>Videos on disk</h2>
            <span className="small muted">{list ? `${list.total} video${list.total === 1 ? "" : "s"} · ${fmtBytes(list.total_bytes)}` : ""}{project ? " in this project" : ""}</span>
            <span className="spacer" />
            <input type="search" placeholder="Search by name" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search videos" />
            <select value={tag} onChange={(e) => setTag(e.target.value)} aria-label="Show">{TAGS.map((t) => <option key={t.v} value={t.v}>{t.label}</option>)}</select>
            <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort">{SORTS.map((t) => <option key={t.v} value={t.v}>{t.label}</option>)}</select>
            {project !== null && <Button size="sm" variant="ghost" onClick={() => setProject(null)}>All projects</Button>}
          </div>
          {selected.size > 0 && (
            <div className="st-bulk" role="status">
              <b>{freesLine(selected.size, bytes)}</b>
              {(risk.noMarks > 0 || risk.noResult > 0) && <span className="small bad"> · {risk.noMarks > 0 ? `${risk.noMarks} not counted yet` : ""}{risk.noMarks > 0 && risk.noResult > 0 ? ", " : ""}{risk.noResult > 0 ? `${risk.noResult} without a Sakshi result` : ""}</span>}
              <span className="spacer" />
              <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Clear</Button>
              <Button size="sm" variant="danger" disabled={busy} onClick={() => setBulk(true)}>Delete {selected.size} file{selected.size === 1 ? "" : "s"}</Button>
            </div>
          )}
          {!list ? <div><Spinner /> Loading…</div> : (
            <VideoList items={items} selected={selected} onToggle={toggle} busy={busy} maxBytes={maxBytes}
              onToggleAll={(on) => setSelected(on ? new Set(items.map((v) => v.id)) : new Set())} onDelete={setOne} />
          )}
          {list && pages > 1 && (
            <div className="row" style={{ justifyContent: "center" }}>
              <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
              <span className="small muted">Page {page} of {pages}</span>
              <Button size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
            </div>
          )}
        </section>
      )}

      {one && <ConfirmDialog title="Delete this video file?" confirmLabel="Delete file" danger onCancel={() => setOne(null)}
        onConfirm={() => { const id = one.id; setOne(null); void remove([id]); }}
        message={removeFileWarning({ name: one.name, mark_total: one.mark_total, sakshi_entered: one.sakshi_entered, disk_bytes: one.disk_bytes, file_size: null }, fmtBytes)} />}
      {bulk && <ConfirmDialog title={`Delete ${selected.size} video file${selected.size === 1 ? "" : "s"}?`} confirmLabel="Delete files" danger onCancel={() => setBulk(false)}
        onConfirm={() => { setBulk(false); void remove([...selected]); }}
        message={<>{freesLine(selected.size, bytes)}. {risk.noMarks > 0 && <b>{risk.noMarks} {risk.noMarks === 1 ? "has" : "have"} no marks yet, so {risk.noMarks === 1 ? "it" : "they"} can never be counted. </b>}{risk.noResult > 0 && <>{risk.noResult} {risk.noResult === 1 ? "has" : "have"} no Sakshi result. </>}Marks, Sakshi results and people pictures stay; the videos can no longer be watched. This cannot be undone.</>} />}
    </main>
  );
}
