import { useState } from "react";
import { api, type CleanPreview, type StorageProject } from "../../api";
import { fmtBytes } from "../../lib/format";
import { freesLine, pctOf, validateDays } from "../../lib/storage";
import { Button } from "../ui/bits";
import { ConfirmDialog } from "../ui/Modal";
import { useToast } from "../ui/Toast";

/** Space per project, click one to filter the list below. Each project also has its cleanup rule: files older than N days of videos that were counted. */
export default function ProjectUsage({ projects, selected, onSelect, onChanged }: { projects: StorageProject[]; selected: number | null; onSelect: (id: number | null) => void; onChanged: () => void }) {
  const biggest = Math.max(1, ...projects.map((p) => p.bytes));
  const total = projects.reduce((n, p) => n + p.bytes, 0);
  return (
    <section className="card st-projects" aria-label="Space by project">
      <div className="row"><h2 style={{ margin: 0 }}>Space by project</h2><span className="spacer" /><span className="small muted">{fmtBytes(total)} in {projects.length} project{projects.length === 1 ? "" : "s"}</span></div>
      {projects.length === 0 && <p className="muted small">No projects yet.</p>}
      <ul className="st-plist">
        {projects.map((p) => (
          <li key={p.id} className={selected === p.id ? "sel" : ""}>
            <button className="st-prow" aria-pressed={selected === p.id} onClick={() => onSelect(selected === p.id ? null : p.id)} title="Show only this project's videos">
              <b className="st-pname">{p.name}</b>
              <span className="st-pbar"><i style={{ width: `${pctOf(p.bytes, biggest)}%` }} /></span>
              <span className="num st-psize">{fmtBytes(p.bytes)}</span>
              <span className="small muted st-pcount">{p.videos} video{p.videos === 1 ? "" : "s"}</span>
            </button>
            <Rule project={p} onChanged={onChanged} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function Rule({ project: p, onChanged }: { project: StorageProject; onChanged: () => void }) {
  const toast = useToast();
  const [text, setText] = useState(p.cleanup_days ? String(p.cleanup_days) : "");
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<CleanPreview | null>(null);
  const err = validateDays(text);
  const saved = p.cleanup_days ? String(p.cleanup_days) : "";
  const dirty = text.trim() !== saved;

  const save = async () => {
    if (err) return;
    setBusy(true);
    try { await api.updateProject(p.id, { cleanup_days: text.trim() === "" ? 0 : Number(text) }); toast.success(text.trim() ? `Rule saved: files older than ${text.trim()} days` : "Rule turned off"); onChanged(); }
    catch (e) { toast.error(e); } finally { setBusy(false); }
  };
  const look = async () => {
    setBusy(true);
    try { setPreview(await api.cleanPreview(p.id)); } catch (e) { toast.error(e); } finally { setBusy(false); }
  };
  const run = async () => {
    if (!preview) return;
    const ids = preview.items.map((i) => i.id); setPreview(null); setBusy(true);
    try {
      const r = await api.removeFiles(ids);
      toast.success(`Freed ${fmtBytes(r.freed_bytes)}${r.skipped.length ? `, ${r.skipped.length} skipped` : ""}`);
      onChanged();
    } catch (e) { toast.error(e); } finally { setBusy(false); }
  };

  return (
    <div className="st-rule row">
      <label className="small">Clean up files older than
        <input type="text" inputMode="numeric" value={text} placeholder="off" aria-label={`Cleanup days for ${p.name}`} aria-invalid={!!err} style={{ width: 70, margin: "0 6px" }}
          onChange={(e) => setText(e.target.value.replace(/[^\d.]/g, ""))} onKeyDown={(e) => { if (e.key === "Enter") void save(); }} /> days
      </label>
      {err && <span className="small bad">{err}</span>}
      <Button size="sm" disabled={busy || !!err || !dirty} onClick={save}>Save rule</Button>
      <Button size="sm" variant="ghost" disabled={busy || !p.cleanup_days || dirty} onClick={look} title="See which files the rule would delete now. Only videos that have marks are ever offered.">Preview</Button>
      {preview && (
        <ConfirmDialog title={`Clean up “${p.name}”?`} confirmLabel={preview.items.length ? `Delete ${preview.items.length} file${preview.items.length === 1 ? "" : "s"}` : "Close"} danger={preview.items.length > 0}
          onConfirm={preview.items.length ? run : () => setPreview(null)} onCancel={() => setPreview(null)}
          message={preview.items.length
            ? <>Files older than {preview.days} days of videos that have marks: <b>{freesLine(preview.items.length, preview.total_bytes)}</b>. Marks, Sakshi results and people pictures stay; the videos can no longer be watched. This cannot be undone.</>
            : `Nothing to clear: no counted video is older than ${preview.days} days.`} />
      )}
    </div>
  );
}
