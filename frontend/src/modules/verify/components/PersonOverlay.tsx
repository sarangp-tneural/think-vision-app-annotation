import { useRef, type RefObject } from "react";
import type { PersonCandidate } from "../api";
import { boxAt, candidateColor, type Box, type Track } from "../lib/person";
import { useTick } from "../lib/useTick";
import type { BoxPx } from "./lines/LinesOverlay";
import { Button } from "./ui/bits";

/** A saved person to follow on the video while the playhead is near their mark. */
export interface PersonBoxData { markId: number; label: string; track: Track }

const boxArea = (b: number[]) => Math.max(0, b[2] - b[0]) * Math.max(0, b[3] - b[1]);
const POOL = 6; // boxes of saved people drawn at once (people at the same moment); more than this is not readable anyway

interface Props {
  box: BoxPx; // where the picture is, in pixels of the stage
  videoRef: RefObject<HTMLVideoElement | null>;
  people: PersonBoxData[]; // saved people (drawn green while the playhead is within their track)
  review: { markId: number; candidates: PersonCandidate[] } | null; // the mark being decided: numbered boxes to click
  note: string; // what the banner says while reviewing
  busy: boolean;
  onChoose: (rank: number) => void;
  onNone: () => void;
  onClickPerson: () => void; // "I'll click them myself": the next click on the video is the person
  clicking: boolean; // that click is being waited for
  onCancel: () => void;
  mark?: { label: string; color: string; icon: string; time: string } | null; // which mark is being decided, shown at the top of the video
  progress?: string; // "Mark 2 of 5", while going through all the unsure marks
  hint?: string; // the keys that work while reviewing
  onSkip?: () => void; // only in a session: leave this mark for later and go to the next
}

/** Boxes over the picture. Positions are set straight on the SVG from the video's current time (no React render per frame). */
export default function PersonOverlay({ box, videoRef, people, review, note, busy, onChoose, onNone, onClickPerson, clicking, onCancel, mark, progress, hint, onSkip }: Props) {
  const boxRef = useRef(box); boxRef.current = box;
  const saved = useRef<(SVGGElement | null)[]>([]);
  const cands = useRef<(SVGGElement | null)[]>([]);

  const place = (g: SVGGElement | null, b: Box) => {
    if (!g) return;
    const { w, h } = boxRef.current;
    const x = b[0] * w, y = b[1] * h, bw = Math.max(2, (b[2] - b[0]) * w), bh = Math.max(2, (b[3] - b[1]) * h);
    g.setAttribute("transform", `translate(${x},${y})`);
    g.setAttribute("visibility", "visible");
    const r = g.querySelector("rect");
    if (r) { r.setAttribute("width", String(bw)); r.setAttribute("height", String(bh)); }
  };

  useTick(() => {
    const v = videoRef.current; if (!v) return;
    const t = v.currentTime;
    if (review) {
      review.candidates.forEach((c) => place(cands.current[c.rank], boxAt(c.track as Track, t, 0.6) ?? (c.box as Box)));
    }
    let n = 0;
    if (!review) {
      for (const p of people) {
        if (n >= POOL) break;
        const b = boxAt(p.track, t, 0.2);
        if (!b) continue;
        const g = saved.current[n];
        place(g, b);
        const label = g?.querySelector("text");
        if (label && label.textContent !== p.label) label.textContent = p.label;
        n++;
      }
    }
    for (; n < POOL; n++) saved.current[n]?.setAttribute("visibility", "hidden");
  }, 33);

  return (
    <>
      <svg className="person-overlay" style={{ left: box.x, top: box.y, width: box.w, height: box.h }} viewBox={`0 0 ${Math.max(1, box.w)} ${Math.max(1, box.h)}`} aria-label="People">
        {Array.from({ length: POOL }, (_, i) => (
          <g key={`s${i}`} ref={(el) => { saved.current[i] = el; }} visibility="hidden" className="pbox saved">
            <rect rx={3} />
            <text x={4} y={-5} className="pbox-label">✓</text>
          </g>
        ))}
        {/* larger boxes first, so a small box (the person in front) is drawn on top and stays clickable */}
        {review && [...review.candidates].sort((a, b) => boxArea(b.box) - boxArea(a.box)).map((c) => {
          const color = candidateColor(c.rank);
          const b = c.box;
          return (
            <g key={c.rank} ref={(el) => { cands.current[c.rank] = el; }} className="pbox cand"
              transform={`translate(${b[0] * box.w},${b[1] * box.h})`}>
              <rect data-ui rx={3} width={Math.max(2, (b[2] - b[0]) * box.w)} height={Math.max(2, (b[3] - b[1]) * box.h)} stroke={color}
                className="pbox-hit" style={clicking ? { pointerEvents: "none" } : undefined} /* while the reviewer clicks the person themselves, the suggested boxes must let the click through to the video */ role="button" aria-label={`Choose person ${c.rank}`} onClick={() => !busy && onChoose(c.rank)} />
              <g className="pbox-tag" style={{ pointerEvents: "none" }}>
                <rect x={0} y={-28} width={28} height={28} rx={6} style={{ fill: color, stroke: "#fff", strokeWidth: 2.5 }} /> {/* inline style: the box CSS would make a plain fill transparent */}
                <text x={14} y={-7} textAnchor="middle" fill="#000" className="pbox-num">{c.rank}</text>
              </g>
            </g>
          );
        })}
      </svg>
      {review && mark && (
        <div className="review-mark" style={{ color: mark.color, borderColor: mark.color }} role="status" aria-label={`Mark being reviewed: ${mark.label} at ${mark.time}`}>
          <span aria-hidden>{mark.icon}</span> <b>{mark.label}</b> <span className="review-time num">{mark.time}</span>
        </div>
      )}
      {review && (
        <div className="pickbanner person-banner" role="status" data-ui>
          <span>👤 {progress && <b>{progress} · </b>}{note}</span>
          <Button size="sm" disabled={busy} variant={clicking ? "primary" : undefined} onClick={onClickPerson} title="Click the person on the video yourself (C)">{clicking ? "Click or drag a box on the video…" : "Click / draw a box"}</Button>
          <Button size="sm" disabled={busy} onClick={onNone}>None of these</Button>
          {onSkip && <Button size="sm" disabled={busy} onClick={onSkip}>Skip</Button>}
          <Button size="sm" variant="ghost" onClick={onCancel}>{progress ? "Stop (Esc)" : "Cancel (Esc)"}</Button>
          {hint && <span className="person-hint">{hint}</span>}
        </div>
      )}
    </>
  );
}
