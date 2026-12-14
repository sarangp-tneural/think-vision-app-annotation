import { useCallback, useEffect, useRef, useState } from "react";
import { api, personCropUrl, type PersonCrop, type ReidSuggestions } from "../api";
import { fmtTime } from "../lib/format";
import { fmtClock } from "../lib/visits";
import { isTypingTarget } from "../lib/keyEvents";
import { matchKeyAction, matchProgress, percent, unmatchedOuts } from "../lib/match";
import { candidateColor } from "../lib/person";
import { Button } from "./ui/bits";
import { useToast } from "./ui/Toast";

interface Props {
  crops: PersonCrop[]; // this video's saved pictures
  colorOf: (label: string | null) => string | undefined;
  onSeek: (c: PersonCrop) => void; // show the video at that moment
  onChanged: () => void; // an answer was saved: reload the pictures
  onClose: () => void;
}

interface Step { id: number; pos: number; saved: boolean; kind: "matched" | "none" | "skipped" }

/** The confirm card: one OUT person on the left, the earlier IN people that look most like them on the right.
 *  Press 1-3 for the same person, 0 for nobody, S to skip, Backspace to undo. The computer only suggests. */
export default function MatchReview({ crops, colorOf, onSeek, onChanged, onClose }: Props) {
  const toast = useToast();
  const [queue] = useState(() => unmatchedOuts(crops).map((c) => c.id)); // fixed at open, so answered ones do not shift under the reviewer
  const [pos, setPos] = useState(0);
  const [steps, setSteps] = useState<Step[]>([]);
  const [data, setData] = useState<ReidSuggestions | null>(null);
  const [busy, setBusy] = useState(false);
  const cache = useRef(new Map<number, Promise<ReidSuggestions>>());
  const seek = useRef(onSeek); seek.current = onSeek;
  const byId = useCallback((id: number) => crops.find((c) => c.id === id), [crops]);
  const curId = queue[pos] ?? null;
  const cur = curId !== null ? byId(curId) : undefined;
  const get = useCallback((id: number) => {
    let p = cache.current.get(id);
    if (!p) { p = api.reidSuggestions(id); cache.current.set(id, p); p.catch(() => cache.current.delete(id)); }
    return p;
  }, []);

  useEffect(() => { // load the suggestions of the one on screen (and the next one ahead of time); show the moment in the video
    setData(null);
    if (curId === null) return;
    let live = true;
    get(curId).then((d) => { if (live) setData(d); }).catch((e) => { if (live) toast.error(e); });
    const next = queue[pos + 1];
    if (next !== undefined) get(next).catch(() => {});
    const c = crops.find((x) => x.id === curId);
    if (c) seek.current(c);
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [curId]);

  const advance = useCallback((kind: Step["kind"], saved: boolean) => {
    setSteps((s) => [...s, { id: queue[pos], pos, saved, kind }]);
    setPos(pos + 1);
  }, [queue, pos]);
  const answer = useCallback((inCropId: number | null, rank: number | null) => {
    if (curId === null || busy) return;
    setBusy(true);
    api.setMatch(curId, inCropId, rank).then(() => { cache.current.clear(); onChanged(); advance(inCropId === null ? "none" : "matched", true); })
      .catch(toast.error).finally(() => setBusy(false));
  }, [curId, busy, onChanged, advance, toast]);
  const pick = useCallback((rank: number) => { const s = data?.suggestions[rank - 1]; if (s) answer(s.crop_id, rank); }, [data, answer]);
  const skip = useCallback(() => { if (curId !== null && !busy) advance("skipped", false); }, [curId, busy, advance]);
  const back = useCallback(() => {
    const last = steps[steps.length - 1];
    if (!last || busy) return;
    const undo = last.saved ? (setBusy(true), api.clearMatch(last.id).then(() => { cache.current.clear(); onChanged(); }).finally(() => setBusy(false))) : Promise.resolve();
    undo.then(() => { setSteps((s) => s.slice(0, -1)); setPos(last.pos); }).catch(toast.error);
  }, [steps, busy, onChanged, toast]);

  useEffect(() => { // keys win over the counting keys while the card is open
    const ranks = (data?.suggestions ?? []).map((_, i) => i + 1);
    const onKey = (e: KeyboardEvent) => {
      if (isTypingTarget(e.target)) return;
      const a = matchKeyAction(e, curId === null ? [] : ranks);
      if (!a) return;
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      if (a.type === "close") onClose();
      else if (a.type === "back") back();
      else if (curId === null) return;
      else if (a.type === "pick") pick(a.rank);
      else if (a.type === "none") answer(null, null);
      else if (a.type === "skip") skip();
      else if (a.type === "video" && cur) onSeek(cur);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [data, curId, cur, pick, answer, skip, back, onClose, onSeek]);

  const count = (k: Step["kind"]) => steps.filter((s) => s.kind === k).length;
  const mark = (c: PersonCrop) => c.marking_label ?? "OUT";
  return (
    <section className="card mr" role="dialog" aria-label="Match OUT people with IN people">
      <div className="row">
        <strong>Match OUT to IN</strong>
        {curId !== null && <span className="muted small">{matchProgress(steps.length, queue.length - pos)}</span>}
        <span className="spacer" />
        <Button size="sm" variant="ghost" onClick={back} disabled={steps.length === 0 || busy} title="Undo the last answer (Backspace)">Undo</Button>
        <Button size="sm" onClick={onClose} title="Esc">Close</Button>
      </div>
      {queue.length === 0 || curId === null || !cur ? (
        <p className="mr-done" role="status">
          {queue.length === 0 ? "Every OUT person is already checked." : `All checked: ${count("matched")} matched, ${count("none")} with nobody, ${count("skipped")} skipped.`}
        </p>
      ) : data && !data.available ? (
        <p className="mr-done" role="status">The matching model is not installed on this server (see docs/DEPLOY.md).</p>
      ) : (
        <div className="mr-body">
          <div className="mr-side">
            <div className="mr-cap out">▼ OUT</div>
            <img className="mr-photo" src={personCropUrl(cur.id)} alt="The person going out" />
            <span className="pt-time num">{fmtTime(cur.time_s)}</span>
            <span className="pt-mark" style={{ color: colorOf(cur.marking_label) }}>{mark(cur)}</span>
          </div>
          <div className="mr-arrow" aria-hidden>looks<br />like →</div>
          <div className="mr-side wide">
            <div className="mr-cap in">▲ IN, earlier</div>
            {!data ? <span className="muted small">Looking…</span> : data.suggestions.length === 0 ? (
              <span className="muted small">No earlier IN person to match with. Press 0 for nobody.</span>
            ) : (
              <div className="mr-ins">
                {data.suggestions.map((s, i) => {
                  const rank = i + 1, taken = s.taken_by !== null ? byId(s.taken_by) : undefined;
                  return (
                    <button key={s.crop_id} className="mr-in" disabled={busy} onClick={() => pick(rank)} title={`Same person (${rank})`}>
                      <span className="mr-badge" style={{ background: candidateColor(rank) }}>{rank}</span>
                      <img className="mr-photo" src={personCropUrl(s.crop_id)} alt={`Suggestion ${rank}`} />
                      {s.video_id != null && cur && s.video_id !== cur.video_id ? (
                        <><span className="pt-time num" title={s.clock_at ? `${fmtClock(s.clock_at)} real time, on another camera` : "On another camera"}>{fmtTime(s.time_s)}</span><span className="pt-note" title={s.video_name}>{s.video_name}</span></>
                      ) : <span className="pt-time num">{fmtTime(s.time_s)}</span>}
                      <span className="pt-note">{percent(s.score)}% alike</span>
                      {taken && <span className="mr-taken">already matched to OUT {fmtTime(taken.time_s)}</span>}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
          <div className="mr-actions">
            <Button onClick={() => answer(null, null)} disabled={busy} title="None of these (0)">0 · Nobody</Button>
            <Button variant="ghost" onClick={skip} disabled={busy} title="Decide later (S)">S · Skip</Button>
            <Button variant="ghost" onClick={() => onSeek(cur)} title="Show this moment in the video (V)">V · See in video</Button>
          </div>
        </div>
      )}
      <div className="muted small mr-keys">1–3 same person · 0 nobody · S skip · Backspace undo · V see in video · Esc close</div>
    </section>
  );
}
