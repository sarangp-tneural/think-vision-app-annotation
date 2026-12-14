import { Link } from "../../router";
import type { StorageVideo } from "../../api";
import { fmtBytes, fmtDateShort } from "../../lib/format";
import { TAG_HINT, TAG_LABEL, ageText } from "../../lib/storage";
import { Button } from "../ui/bits";

/** The videos that still have files, with what each takes, how old it is and what would be left behind. */
export default function VideoList({ items, selected, onToggle, onToggleAll, onDelete, busy, maxBytes }: {
  items: StorageVideo[]; selected: Set<number>; onToggle: (id: number) => void; onToggleAll: (on: boolean) => void; onDelete: (v: StorageVideo) => void; busy: boolean; maxBytes: number;
}) {
  const all = items.length > 0 && items.every((v) => selected.has(v.id));
  return (
    <div className="tablewrap">
      <table className="table st-table">
        <thead>
          <tr>
            <th style={{ width: 32 }}><input type="checkbox" checked={all} onChange={(e) => onToggleAll(e.target.checked)} aria-label="Select all on this page" /></th>
            <th>Video</th><th>Recorded</th><th>Size</th><th className="num">Marks</th><th>Left behind if deleted</th><th />
          </tr>
        </thead>
        <tbody>
          {items.map((v) => (
            <tr key={v.id} className={selected.has(v.id) ? "sel" : ""}>
              <td><input type="checkbox" checked={selected.has(v.id)} onChange={() => onToggle(v.id)} aria-label={`Select ${v.name}`} /></td>
              <td><Link to={`/videos/${v.id}`} title="Open this video">{v.name}</Link><div className="small muted">{v.project_name} · {v.source === "rtsp" ? "camera recording" : "upload"}</div></td>
              <td className="nowrap">{fmtDateShort(v.recorded_at)}<div className="small muted">{ageText(v.recorded_at)}</div></td>
              <td className="nowrap">
                <b className="num">{fmtBytes(v.disk_bytes)}</b>
                <span className="st-sbar" aria-hidden><i style={{ width: `${maxBytes > 0 ? Math.max(3, (v.disk_bytes / maxBytes) * 100) : 0}%` }} /></span>
              </td>
              <td className="num">{v.mark_total}</td>
              <td>
                <span className="st-tags">
                  {v.tags.length === 0 && <span className="small muted">Marks and Sakshi result</span>}
                  {v.tags.map((t) => <span key={t} className={`badge ${t === "has_people" ? "unknown" : "warn"}`} title={TAG_HINT[t]}>{TAG_LABEL[t]}</span>)}
                </span>
              </td>
              <td className="nowrap"><Button size="sm" disabled={busy} onClick={() => onDelete(v)} title="Delete only the video file to free space">Delete file</Button></td>
            </tr>
          ))}
          {items.length === 0 && <tr><td colSpan={7} className="muted">No video with a file matches.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
