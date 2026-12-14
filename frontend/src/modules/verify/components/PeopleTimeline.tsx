import { personCropUrl, type PersonCrop } from "../api";
import { fmtTime } from "../lib/format";
import { pairsOf } from "../lib/match";
import { detailsOf, groupPeople } from "../lib/person";
import { Button } from "./ui/bits";
import { useState } from "react";

interface Props {
  crops: PersonCrop[]; // the saved pictures of THIS video
  colorOf: (label: string | null) => string | undefined; // the marking's own colour
  selectedMarkId: number | null;
  waiting: number; // marks the computer was not sure about
  canSeek: boolean; // false when the video file was deleted: the photos stay, the jump does not
  identifyOn: boolean;
  onSeek: (c: PersonCrop) => void;
  onReview: () => void;
  reid?: boolean; // the matching model is installed
  onMatch?: () => void; // open the confirm card
}

/** Photos of the people behind the marks, in time order: IN on one row, OUT on the other (and Other, only if there are such marks). */
export default function PeopleTimeline({ crops, colorOf, selectedMarkId, waiting, canSeek, identifyOn, onSeek, onReview, reid = false, onMatch }: Props) {
  const g = groupPeople(crops);
  const pairs = pairsOf(crops);
  const [hi, setHi] = useState<number | null>(null); // a pair the reviewer clicked: both photos get an outline
  const hiIds = hi !== null && pairs.has(hi) ? new Set([hi, pairs.get(hi)!.id]) : new Set<number>();
  const toCheck = g.out.filter((c) => !(c.match_source === "none" || (c.match_source === "reviewer" && c.matched_crop_id != null && crops.some((x) => x.id === c.matched_crop_id)))).length;
  const lanes = [
    { key: "in", label: "▲ IN", items: g.in },
    { key: "out", label: "▼ OUT", items: g.out },
    ...(g.other.length ? [{ key: "other", label: "• OTHER", items: g.other }] : []),
  ];
  return (
    <section className="card pt" id="people-timeline" aria-labelledby="pt-h">
      <div className="row">
        <h2 id="pt-h">People timeline</h2>
        <span className="muted small">IN {g.in.length} · OUT {g.out.length}{g.other.length ? ` · Other ${g.other.length}` : ""}</span>
        <span className="spacer" />
        {reid && g.out.length > 0 && g.in.length > 0 && onMatch && (
          <Button size="sm" variant={toCheck > 0 ? "primary" : "secondary"} onClick={onMatch} title="Suggests which earlier IN person each OUT person is; you confirm">
            Match OUT to IN{toCheck > 0 ? ` (${toCheck})` : " ✓"}
          </Button>
        )}
        {waiting > 0 && (
          <span className="pt-wait" role="status">
            {waiting} mark{waiting === 1 ? " is" : "s are"} waiting for you to choose the person
            <Button size="sm" onClick={onReview}>Review</Button>
          </span>
        )}
      </div>
      {crops.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>
          {identifyOn ? "No pictures yet. Make a mark and the person behind it appears here." : "No pictures yet. Turn on Identify people in Settings, then mark as usual."}
        </p>
      ) : lanes.map((lane) => (
        <div className="pt-block" key={lane.key}>
          <div className={`pt-label ${lane.key}`}>{lane.label}</div>
          <div className="pt-lane" role="list" aria-label={`${lane.label.slice(2)} pictures, in time order`}>
            {lane.items.length === 0 && <span className="muted small pt-none">none yet</span>}
            {lane.items.map((c) => {
              const mark = c.marking_label ?? (c.direction ? c.direction.toUpperCase() : "Mark");
              const text = `${mark} · ${fmtTime(c.time_s)} · ${detailsOf(c)}`;
              const pair = pairs.get(c.id);
              return (
                <div key={c.id} role="listitem" className="pt-item">
                  <button className={`pt-card${c.mark_id !== null && c.mark_id === selectedMarkId ? " sel" : ""}${hiIds.has(c.id) ? " pair" : ""}`} disabled={!canSeek}
                    title={canSeek ? `${text}. Click to jump to it in the video.` : text} onClick={() => onSeek(c)}>
                    <img className="pt-photo" src={personCropUrl(c.id)} alt="" loading="lazy" />
                    <span className="pt-time num">{fmtTime(c.time_s)}</span>
                    <span className="pt-mark" style={{ color: colorOf(c.marking_label) }}>{mark}</span>
                    <span className="pt-note">{detailsOf(c)}</span>
                  </button>
                  {pair && (
                    <button className="pt-link" aria-pressed={hiIds.has(c.id)} title="Same person: click to outline both photos"
                      onClick={() => setHi(hiIds.has(c.id) ? null : c.id)}>
                      = {pair.direction === "in" ? "IN" : "OUT"} {fmtTime(pair.time_s)}
                    </button>
                  )}
                  {!pair && c.direction === "out" && c.match_source === "none" && <span className="pt-note">no IN match</span>}
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </section>
  );
}
