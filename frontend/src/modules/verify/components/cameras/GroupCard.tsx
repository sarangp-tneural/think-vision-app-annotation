import { useId, useState } from "react";
import { Link } from "../../router";
import type { Camera, CameraGroup } from "../../api";
import { lengthOptions, recordingText, startLabel } from "../../lib/cameras";
import { fmtDateShort } from "../../lib/format";
import { countUrl, MAX_COUNT_TILES, watchUrl } from "../../lib/compare";
import { Button, Spinner } from "../ui/bits";
import RowMenu from "../videos/RowMenu";

interface Props {
  group: CameraGroup;
  cameras: Camera[]; // the group's cameras that still exist
  now: number;
  starting: boolean;
  onStart: (minutes: number) => void;
  onStopGroup: (recordingGroupId: number) => void;
  onEdit: () => void;
  onDelete: () => void;
}

/** A saved set of cameras, shown like a camera card: Start records all of them together, Stop all ends them together. */
export default function GroupCard({ group: g, cameras, now, starting, onStart, onStopGroup, onEdit, onDelete }: Props) {
  const defaultMin = cameras.length ? Math.min(...cameras.map((c) => c.default_minutes)) : 30;
  const [minutes, setMinutes] = useState<number | null>(null);
  const selectId = useId();
  const live = cameras.filter((c) => c.recording_status && c.recording_group_id !== null);
  const other = cameras.filter((c) => c.recording_status && c.recording_group_id === null);
  const last = cameras.map((c) => c.last_recorded_at).filter((t): t is string => !!t).sort().pop();
  const first = live[0];
  const m = minutes ?? defaultMin;
  // while recording, wear the colour of that run's rows in the video list; otherwise the group's own colour
  const hue = ((first?.recording_group_id ?? g.id) * 67) % 360;
  return (
    <article className="camcard" aria-label={`Camera group ${g.name}`}
      style={{ background: `hsl(${hue} 70% 50% / 0.14)`, boxShadow: `inset 4px 0 0 hsl(${hue} 70% 45%)` }}>
      <div className="camhead">
        <h3 title={g.name}>{g.name}</h3>
        {g.area && <span className="badge unknown" title="Area these cameras watch">{g.area}</span>}
        {g.same_event && <span className="badge unknown" title="Different angles of the same moment: can be counted together">same event</span>}
        <RowMenu label={`More actions for group ${g.name}`} items={[{ label: "Edit group…", onSelect: onEdit }, { label: "Delete group…", danger: true, onSelect: onDelete }]} />
      </div>
      <code className="cammask" title={cameras.map((c) => c.name).join(", ")}>{cameras.length} cameras: {cameras.map((c) => c.name).join(" + ") || "none left"}</code>
      <p className="small muted camlast">{last ? `Last recorded ${fmtDateShort(last)}` : "Never recorded"}</p>
      {g.last_run && g.last_run.video_ids.length >= 2 && !first && (
        <p className="small camlast">
          Last run {fmtDateShort(g.last_run.at)} ·{" "}
          {g.last_run.video_ids.length <= MAX_COUNT_TILES && <><Link to={countUrl(g.last_run.video_ids)} title="Count all of them at once">Count together</Link>{" · "}</>}
          <Link to={watchUrl(g.last_run.video_ids)} title="Only watch them side by side">⧉ Side by side</Link>
        </p>
      )}
      {first ? (
        <div className="camlive" role="status">
          {live.some((c) => c.recording_status === "recording")
            ? <span className="badge recording"><span className="live-dot" aria-hidden /> Recording together</span>
            : <span className="badge connecting"><Spinner label="Attempting" /> Attempting</span>}
          <span className="num">{recordingText(first.recording_started_at, first.recording_minutes, now, first.recording_created_at)}</span>
          <span className="spacer" />
          <Button size="sm" variant="danger" onClick={() => onStopGroup(first.recording_group_id as number)}>■ Stop all</Button>
        </div>
      ) : (
        <div className="camact">
          <Button variant="primary" disabled={starting || cameras.length < 2 || other.length > 0}
            title={other.length ? `${other.map((c) => c.name).join(", ")} is recording on its own` : cameras.length < 2 ? "A group needs at least two cameras" : undefined}
            onClick={() => { onStart(m); setMinutes(null); }}>
            {starting ? "Starting…" : <><span className="rec-dot sm" aria-hidden /> {startLabel(m)}</>}
          </Button>
          <label className="sr-only" htmlFor={selectId}>Length of this recording</label>
          <select id={selectId} value={m} disabled={starting} onChange={(e) => setMinutes(Number(e.target.value))}>
            {lengthOptions(defaultMin).map((x) => <option key={x} value={x}>{x} min</option>)}
          </select>
        </div>
      )}
    </article>
  );
}
