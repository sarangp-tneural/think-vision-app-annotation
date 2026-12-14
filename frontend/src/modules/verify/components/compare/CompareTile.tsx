import { useCallback, useEffect, useRef, useState } from "react";
import type { Video } from "../../api";
import { useStreamSrc } from "../../hooks/useStreamSrc";
import { fmtTime } from "../../lib/format";
import { Button } from "../ui/bits";
import { Link } from "../../router";
import VideoUnavailable from "../VideoUnavailable";
import LinesOverlay from "../lines/LinesOverlay";
import RoiOverlay from "../lines/RoiOverlay";
import { containRect } from "../../lib/contentRect";
import type { VirtualLine } from "../../lib/lines";
import { stageToNorm } from "../../lib/contentRect";
import { IDENTITY } from "../../lib/viewport";
import PersonOverlay, { type PersonBoxData } from "../PersonOverlay";
import type { PersonCandidate } from "../../api";

/** Choosing the person behind a mark on THIS camera (the counting page, when the mark belongs to this tile's door). */
export interface TilePeople {
  boxes: PersonBoxData[]; // saved people of this camera, followed by a box
  review: { markId: number; candidates: PersonCandidate[] } | null;
  note: string; busy: boolean; clicking: boolean;
  mark?: { label: string; color: string; icon: string; time: string } | null;
  progress?: string; hint?: string;
  onChoose: (rank: number) => void; onNone: () => void; onClickPerson: () => void; onCancel: () => void; onSkip?: () => void;
  onPick: (x: number, y: number, corner?: { x: number; y: number }) => void; // the click (or, with corner, the box dragged out) on the picture while "Click the person" is on
}

const NOOP = () => {};

/** The picture of one tile with its virtual lines drawn over it (look only: lines are edited on the main video). */
function TileVideo({ video: v, register, onTogglePlay, showRoi, people }: { video: Video; register: (el: HTMLVideoElement | null) => void; onTogglePlay: () => void; showRoi?: boolean; people?: TilePeople }) {
  const box = useRef<HTMLDivElement>(null);
  const el = useRef<HTMLVideoElement | null>(null);
  const [rubber, setRubber] = useState<{ x1: number; y1: number; x2: number; y2: number } | null>(null); // the box being drawn, in pixels of the tile
  const dragFrom = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const justDrew = useRef(false); // the click the browser sends after a drag must not count as a second pick
  const [size, setSize] = useState({ w: 0, h: 0, vw: 0, vh: 0 });
  const measure = useCallback(() => {
    const b = box.current, e = el.current;
    if (b && e) setSize((o) => (o.w === b.clientWidth && o.h === b.clientHeight && o.vw === e.videoWidth && o.vh === e.videoHeight ? o : { w: b.clientWidth, h: b.clientHeight, vw: e.videoWidth, vh: e.videoHeight }));
  }, []);
  useEffect(() => {
    const b = box.current; if (!b) return;
    const ro = new ResizeObserver(measure); ro.observe(b);
    return () => ro.disconnect();
  }, [measure]);
  const setRef = useCallback((node: HTMLVideoElement | null) => { el.current = node; register(node); }, [register]); // stable, so the tile is not detached on each render
  const lines = (v.lines ?? []) as VirtualLine[];
  const stream = useStreamSrc(v.id);
  return (
    <div className="cmp-stage" ref={box}>
      <video ref={setRef} src={stream.src} onError={stream.onError} preload="auto" playsInline muted onLoadedMetadata={measure}
        style={people?.clicking ? { cursor: "crosshair", touchAction: "none" } : undefined}
        onPointerDown={(e) => { if (people?.clicking && e.button === 0) { const r = e.currentTarget.getBoundingClientRect(); dragFrom.current = { x: e.clientX - r.left, y: e.clientY - r.top, moved: false }; e.currentTarget.setPointerCapture(e.pointerId); } }}
        onPointerMove={(e) => {
          const d = dragFrom.current; if (!d) return;
          const r = e.currentTarget.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
          if (!d.moved && Math.hypot(x - d.x, y - d.y) > 5) d.moved = true;
          if (d.moved) setRubber({ x1: d.x, y1: d.y, x2: x, y2: y });
        }}
        onPointerUp={(e) => {
          const d = dragFrom.current; dragFrom.current = null; setRubber(null);
          if (!d || !d.moved || !people?.clicking) return;
          justDrew.current = true; setTimeout(() => { justDrew.current = false; }, 0);
          const r = e.currentTarget.getBoundingClientRect(), pic = containRect(size.w, size.h, size.vw, size.vh);
          const a = stageToNorm(d.x, d.y, pic, IDENTITY), b = stageToNorm(e.clientX - r.left, e.clientY - r.top, pic, IDENTITY);
          if (a.inside || b.inside) people.onPick(a.x, a.y, { x: b.x, y: b.y });
        }}
        onPointerCancel={() => { dragFrom.current = null; setRubber(null); }}
        onClick={(e) => {
          if (justDrew.current) return;
          if (people?.clicking) { // "Click the person": where on the picture (not on the black bars)
            const r = e.currentTarget.getBoundingClientRect();
            const p = stageToNorm(e.clientX - r.left, e.clientY - r.top, containRect(size.w, size.h, size.vw, size.vh), IDENTITY);
            if (p.inside) people.onPick(p.x, p.y);
            return;
          }
          onTogglePlay();
        }} />
      {rubber && <div className="rubber" style={{ left: Math.min(rubber.x1, rubber.x2), top: Math.min(rubber.y1, rubber.y2), width: Math.abs(rubber.x2 - rubber.x1), height: Math.abs(rubber.y2 - rubber.y1) }} />}
      {size.vw > 0 && showRoi && v.roi && <RoiOverlay roi={v.roi} readOnly onChange={NOOP} box={containRect(size.w, size.h, size.vw, size.vh)} />}
      {size.vw > 0 && lines.length > 0 && (
        <LinesOverlay lines={lines} editing={false} selectedId={null} onSelect={NOOP} onChange={NOOP} box={containRect(size.w, size.h, size.vw, size.vh)} />
      )}
      {size.vw > 0 && people && (people.boxes.length > 0 || people.review) && (
        <PersonOverlay box={containRect(size.w, size.h, size.vw, size.vh)} videoRef={el} people={people.boxes} review={people.review} note={people.note} mark={people.mark}
          busy={people.busy} onChoose={people.onChoose} onNone={people.onNone} onClickPerson={people.onClickPerson} clicking={people.clicking} onCancel={people.onCancel}
          progress={people.progress} hint={people.hint} onSkip={people.onSkip} />
      )}
    </div>
  );
}

interface Props {
  video: Video;
  playable: boolean;
  register: (el: HTMLVideoElement | null) => void;
  nudge: number; // seconds this tile was moved by hand
  audio: boolean;
  big: boolean;
  onNudge: (delta: number) => void;
  onAudio?: () => void; // omitted on the counting page: only the active video has sound
  onFocus: () => void;
  focusTitle?: string;
  showRoi?: boolean; // draw this camera's focus area (while the main video's is being edited)
  noCount?: boolean; // hide the link that opens this video alone
  chip?: string; // small text next to the name, e.g. this camera's marks
  onRemove: () => void;
  onTogglePlay: () => void;
  timeOf: () => number; // the video time this tile shows now (for "Open to count")
  people?: TilePeople; // person boxes and the review of this camera's marks
}

/** One video of the side-by-side view. */
export default function CompareTile({ video: v, playable, register, nudge, audio, big, onNudge, onAudio, onFocus, focusTitle, noCount, showRoi, chip, onRemove, onTogglePlay, timeOf, people }: Props) {
  const label = v.camera_name ?? v.name;
  return (
    <figure className={`cmp-tile ${big ? "big" : ""}`} aria-label={`Video ${v.name}`}>
      <figcaption className="cmp-head">
        <strong className="cmp-name" title={v.name}>{label}</strong>
        {v.group_area && <span className="badge unknown" title="Area">{v.group_area}</span>}
        {chip && <span className="badge unknown num" title="Marks on this camera">{chip}</span>}
        {playable && v.duration_s ? <span className="small muted num">{fmtTime(v.duration_s)}</span> : null}
        <span className="spacer" />
        {playable && (
          <span className="cmp-nudge" role="group" aria-label={`Line up ${label}`}>
            <Button size="sm" variant="ghost" title="Show this camera 1 s earlier" onClick={() => onNudge(-1)}>−1</Button>
            <Button size="sm" variant="ghost" title="Show this camera 0.1 s earlier" onClick={() => onNudge(-0.1)}>◀</Button>
            <span className="small num muted" title="How far this tile was moved by hand">{nudge === 0 ? "0.0" : (nudge > 0 ? "+" : "") + nudge.toFixed(1)}s</span>
            <Button size="sm" variant="ghost" title="Show this camera 0.1 s later" onClick={() => onNudge(0.1)}>▶</Button>
            <Button size="sm" variant="ghost" title="Show this camera 1 s later" onClick={() => onNudge(1)}>+1</Button>
          </span>
        )}
        {playable && onAudio && <Button size="sm" variant="ghost" aria-pressed={audio} title="Hear this camera" onClick={onAudio}>{audio ? "🔊" : "🔇"}</Button>}
        {playable && <Button size="sm" variant="ghost" aria-pressed={big} title={focusTitle ?? (big ? "Back to the grid" : "Make this one big")} onClick={onFocus}>⤢</Button>}
        {playable && !noCount && <Link className="btn sm ghost" to={`/videos/${v.id}?t=${timeOf().toFixed(1)}`} title="Open this video alone, to count, at this moment">Count</Link>}
        <Button size="sm" variant="ghost" aria-label={`Remove ${label} from this view`} title="Take it out of this view" onClick={onRemove}>×</Button>
      </figcaption>
      {playable
        ? <TileVideo video={v} register={register} onTogglePlay={onTogglePlay} showRoi={showRoi} people={people} />
        : <div className="cmp-na"><VideoUnavailable removedAt={v.video_removed_at} compact /><p className="small muted">{v.video_removed_at ? "The file was deleted." : `Not ready yet (${v.status}).`}</p></div>}
    </figure>
  );
}
