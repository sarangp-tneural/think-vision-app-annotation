import { memo } from "react";
import { Link } from "../../router";
import type { Video } from "../../api";
import { fmtClock, fmtDateShort, fmtTime, recordingProgress } from "../../lib/format";
import { RECORDER_HINT, waitingForRecorder } from "../../lib/cameras";
import { attemptingFor, canRemoveFile, isActive, canConvert, isExportable, isFileRemoved, isOpenable, parseAttempt, processingPhase, secondsBetween, stopLabel } from "../../lib/videoRow";
import { groupTag, groupTint, videoDetails } from "../../lib/videoDetails";
import { Button, Spinner } from "../ui/bits";
import RowMenu, { type MenuItem } from "./RowMenu";

export const COLS = 9;

function StatusCell({ v, now }: { v: Video; now: number }) {
  if (v.status === "connecting") {
    const a = parseAttempt(v.status_reason);
    const secs = attemptingFor(v.created_at, now);
    const waiting = a.n === null && waitingForRecorder(null, v.created_at, now);
    return (
      <div>
        <span className="badge connecting"><Spinner label="Attempting" /> Attempting</span>
        {a.n !== null && <div className="small num muted">try {a.n} · {fmtClock(secs)}</div>}
        {a.n === null && (waiting
          ? <div className="small warnline" title={RECORDER_HINT}>waiting for the recorder… {fmtClock(secs)}</div>
          : <div className="small num muted">starting… {fmtClock(secs)}</div>)}
        {a.note && <div className="small muted attnote" title={a.note}>{a.note}</div>}
      </div>
    );
  }
  if (v.status === "recording") {
    const p = v.started_at ? recordingProgress(v.started_at, v.rtsp_minutes ?? 0, now) : null;
    return (
      <div>
        <span className="badge recording"><span className="live-dot" aria-hidden /> Recording</span>
        {p
          ? <div className="small num muted">{fmtClock(p.elapsed)} / {fmtClock(p.total)}</div>
          : waitingForRecorder(v.started_at, v.created_at, now)
            ? <div className="small warnline" title={RECORDER_HINT}>waiting for the recorder…</div>
            : <div className="small num muted">starting…</div>}
      </div>
    );
  }
  if (v.status === "processing") {
    const phase = processingPhase(v);
    const since = phase === "waiting" ? v.queued_at : phase === "compressing" ? v.converting_at : null;
    const secs = secondsBetween(since, null, now);
    const label = phase === "waiting" ? "Waiting to convert" : phase === "compressing" ? "Compressing" : "Processing";
    return (
      <div>
        <span className="badge processing"><Spinner label={label} /> {label}</span>
        {secs !== null && <div className="small num muted">{fmtClock(secs)}</div>}
      </div>
    );
  }
  const label = v.status === "ready" ? "Ready" : v.status === "partial" ? "Partial" : "Failed";
  return <span className={`badge ${v.status}`} title={v.status_reason ?? undefined}>{label}</span>;
}

interface Props {
  v: Video;
  now: number;
  expanded: boolean;
  onToggle: (id: number) => void;
  onOpen: (v: Video) => void;
  onStop: (v: Video) => void;
  onExport: (v: Video, mode: "files" | "report") => void;
  onImport: (v: Video) => void;
  onDelete: (v: Video) => void;
  onRemoveFile: (v: Video) => void;
  onConvert: (v: Video) => void;
  selected: boolean;
  canSelect: boolean; // playable, and the limit of videos at once is not reached
  onSelect: (v: Video, on: boolean) => void;
}

function VideoRow({ v, now, expanded, onToggle, onOpen, onStop, onExport, onImport, onDelete, onRemoveFile, onConvert, selected, canSelect, onSelect }: Props) {
  const openable = isOpenable(v);
  const menu: MenuItem[] = [];
  if (isExportable(v)) menu.push({ label: "Export video / markings…", onSelect: () => onExport(v, "files") }, { label: "Export report…", onSelect: () => onExport(v, "report") }, { label: "Import markings…", onSelect: () => onImport(v) });
  if (canConvert(v)) menu.push({ label: "Convert to H.264…", onSelect: () => onConvert(v) });
  if (canRemoveFile(v)) menu.push({ label: "Delete video file…", danger: true, onSelect: () => onRemoveFile(v) });
  menu.push({ label: "Delete…", danger: true, onSelect: () => onDelete(v) });
  const detailId = `vd-${v.id}`;
  return (
    <>
      <tr className={openable ? "clickable" : undefined} style={groupTint(v)}
        title={v.group_id != null ? `Recorded together: ${groupTag(v)}${v.group_area ? ` (${v.group_area})` : ""}${v.group_at ? ` · ${fmtDateShort(v.group_at)}` : ""}. Rows with this colour belong together.` : undefined}
        onClick={(e) => {
          if (!openable) return;
          if ((e.target as HTMLElement).closest("a, button, input, select, textarea, [role=menu]")) return; // those do their own thing
          if (window.getSelection()?.toString()) return; // the user was selecting text
          onOpen(v);
        }}>
        <td className="c-sel">
          <input type="checkbox" checked={selected} disabled={!selected && !canSelect} onChange={(e) => onSelect(v, e.target.checked)}
            aria-label={`Select ${v.name} to open side by side`}
            title={!openable ? "Only videos that are ready can be opened side by side" : !selected && !canSelect ? "At most 6 videos at once" : "Select, then open side by side with others"} />
        </td>
        <td className="c-name">
          <div className="namecell">
            <button type="button" className="chev" aria-expanded={expanded} aria-controls={detailId} aria-label={`${expanded ? "Hide" : "Show"} details for ${v.name}`} onClick={() => onToggle(v.id)}>{expanded ? "▾" : "▸"}</button>
            <div className="nm">
              {openable ? <Link className="vname" to={`/videos/${v.id}`} title={v.name}>{v.name}</Link> : <span className="vname" title={v.name}>{v.name}</span>}
              <span className="added-inline small muted">{fmtDateShort(v.created_at)}</span>
              {isFileRemoved(v) && <span className="vremoved small" title="The video file was deleted to free space. Counts and results are kept.">Video removed</span>}
            </div>
          </div>
        </td>
        <td><span className="badge unknown">{v.source === "rtsp" ? "RTSP" : "Upload"}</span></td>
        <td><StatusCell v={v} now={now} /></td>
        <td className="num">{v.duration_s ? fmtTime(v.duration_s) : <span className="muted">—</span>}</td>
        <td className="num nowrap">
          <span className="mk in">IN {v.mark_in}</span> <span className="muted">/</span> <span className="mk out">OUT {v.mark_out}</span>
        </td>
        <td>{v.sakshi_entered ? <span className="sak yes">✓ entered</span> : <span className="sak no">not entered</span>}</td>
        <td className="c-added small muted nowrap">{fmtDateShort(v.created_at)}</td>
        <td className="c-actions">
          <div className="acts">
            {openable && <Link className="btn sm primary" to={`/videos/${v.id}`}>Count</Link>}
            {isActive(v)
              ? <Button size="sm" variant="danger" onClick={() => onStop(v)}>{stopLabel(v)}</Button>
              : <RowMenu label={`More actions for ${v.name}`} items={menu} />}
          </div>
        </td>
      </tr>
      {expanded && (
        <tr className="vdetail" id={detailId}>
          <td colSpan={COLS}>
            <dl className="vgrid">
              {videoDetails(v, now).map((d) => (
                <div key={d.label} className={`vd ${d.wide ? "wide" : ""} ${d.tone ?? ""}`}>
                  <dt>{d.label}</dt>
                  <dd className={d.mono ? "mono" : undefined}>{d.value}</dd>
                </div>
              ))}
            </dl>
          </td>
        </tr>
      )}
    </>
  );
}
export default memo(VideoRow);
