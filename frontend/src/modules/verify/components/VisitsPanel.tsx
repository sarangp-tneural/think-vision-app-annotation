import { useEffect, useMemo, useState } from "react";
import { api, personCropUrl, type PersonCrop, type VisitsData } from "../api";
import { fromInputValue, toInputValue } from "../lib/recordedAt";
import { fmtClock, fmtDateTime, fmtRate, fmtStay, sortVisits, type VisitSort } from "../lib/visits";
import { Button, LoadError, Spinner } from "./ui/bits";
import { useToast } from "./ui/Toast";

interface Props {
  videoId: number;
  sessionId?: number | null; // counting together: the visits of all the cameras of the session
  crops: PersonCrop[]; // this video's saved pictures (to jump to a moment)
  refresh: string; // changes when pictures or matches or settings changed: the numbers are asked for again
  canSeek: boolean;
  identifyOn: boolean;
  onSeek: (c: PersonCrop) => void;
  onOpenSettings: () => void;
  onRecordedAt: () => void; // the video's recorded-at changed: the page reloads the video
}

/** How long people stayed (real clock time) and the bounce rate, from the IN/OUT pictures a person matched. Under the People timeline. */
export default function VisitsPanel({ videoId, sessionId = null, crops, refresh, canSeek, identifyOn, onSeek, onOpenSettings, onRecordedAt }: Props) {
  const toast = useToast();
  const [data, setData] = useState<VisitsData | null>(null);
  const [err, setErr] = useState("");
  const [sort, setSort] = useState<VisitSort>("in");
  const [editing, setEditing] = useState(false);
  const [val, setVal] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => { setErr(""); (sessionId !== null ? api.sessionVisits(sessionId, videoId) : api.videoVisits(videoId)).then(setData).catch((e) => setErr(e.message)); };
  useEffect(() => { setData(null); }, [videoId]);
  useEffect(load, [videoId, sessionId, refresh]); // eslint-disable-line react-hooks/exhaustive-deps
  const byId = useMemo(() => new Map(crops.map((c) => [c.id, c])), [crops]);
  const rows = useMemo(() => (data ? sortVisits(data.visits, sort) : []), [data, sort]);

  const save = async (iso: string | null) => {
    setBusy(true);
    try { await api.setRecordedAt(videoId, iso); setEditing(false); onRecordedAt(); load(); toast.success(iso ? "Recorded time saved" : "Recorded time cleared"); }
    catch (e) { toast.error(e); } finally { setBusy(false); }
  };
  const startEdit = () => { setVal(toInputValue(data?.started_at)); setEditing(true); };

  if (err) return <section className="card vp"><LoadError message={err} onRetry={load} /></section>;
  if (!data) return <section className="card vp"><Spinner /></section>;
  const s = data.stats;
  const noClock = data.started_at === null;
  const sameDay = (a: string, b: string) => new Date(a).toDateString() === new Date(b).toDateString();
  return (
    <section className="card vp" id="visits" aria-labelledby="vp-h">
      <div className="row">
        <h2 id="vp-h">Visits</h2>
        <span className="muted small">how long people stayed, in real time{sessionId !== null ? " · all the cameras of this counting session" : ""}</span>
        <span className="spacer" />
        <span className="small muted">Recorded at: <b className="num">{noClock ? "not set" : fmtDateTime(data.started_at)}</b></span>
        {!editing && <Button size="sm" onClick={startEdit}>{noClock ? "Set time" : "Change"}</Button>}
      </div>
      {editing && (
        <div className="row vp-edit">
          <label htmlFor="vp-rec">When did this video start (your local time)?</label>
          <input id="vp-rec" type="datetime-local" step={1} value={val} onChange={(e) => setVal(e.target.value)} />
          <Button size="sm" variant="primary" disabled={busy || fromInputValue(val) === null} onClick={() => save(fromInputValue(val))}>Save</Button>
          {!noClock && <Button size="sm" disabled={busy} onClick={() => save(null)} title="Forget the recorded time">Clear</Button>}
          <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
        </div>
      )}
      {noClock && !editing && (
        <p className="vp-note" role="status">This video has no recorded time, so stays cannot be worked out. Set when it started (the time on the camera, or in the file name).</p>
      )}
      <div className="vp-tiles" role="group" aria-label="Visit numbers">
        <div className="vp-tile"><span className="cl">Visits</span><b className="num">{s.matched}</b><span className="small muted">matched IN to OUT</span></div>
        <div className="vp-tile"><span className="cl">Average stay</span><b className="num">{fmtStay(s.average_s)}</b><span className="small muted">median {fmtStay(s.median_s)}</span></div>
        <div className={`vp-tile ${s.bounce_rate !== null && s.bounce_rate > 0 ? "warn" : ""}`}>
          <span className="cl">Bounce rate</span><b className="num">{fmtRate(s.bounce_rate)}</b>
          <span className="small muted">{s.bounced} of {s.matched} under {fmtStay(data.bounce_s)} · <button className="linklike" onClick={onOpenSettings}>change</button></span>
        </div>
        <div className="vp-tile"><span className="cl">Still inside</span><b className="num">{s.still_inside}</b><span className="small muted">IN, not matched to an OUT</span></div>
      </div>
      {s.matched === 0 ? (
        <p className="muted" style={{ margin: 0 }}>
          {!identifyOn ? "Turn on Identify people in Settings to get pictures of people, then match each OUT person to their IN person."
            : s.out_unchecked > 0 ? `No matched visits yet. Use “Match OUT to IN” above: ${s.out_unchecked} OUT picture${s.out_unchecked === 1 ? " is" : "s are"} waiting.`
            : "No matched visits yet. Match OUT people to their IN person (the Match OUT to IN button above) and they appear here."}
        </p>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table className="table vp-table">
            <thead><tr>
              <th scope="col">IN</th><th scope="col">OUT</th>
              <th scope="col"><button className="linklike" aria-pressed={sort === "in"} onClick={() => setSort("in")}>Came in{sort === "in" ? " ▲" : ""}</button></th>
              <th scope="col">Went out</th>
              <th scope="col"><button className="linklike" aria-pressed={sort === "stay"} onClick={() => setSort("stay")}>Stayed{sort === "stay" ? " ▼" : ""}</button></th>
              <th scope="col" />
            </tr></thead>
            <tbody>
              {rows.map((v) => {
                const inC = byId.get(v.in_id), outC = byId.get(v.out_id);
                const photo = (id: number, c: PersonCrop | undefined) => (
                  <button className="pcrop-btn" disabled={!c || !canSeek} onClick={() => c && onSeek(c)} title={c && canSeek ? "Jump to this moment in the video" : undefined}>
                    <img className="vp-photo" src={personCropUrl(id)} alt="" loading="lazy" />
                  </button>
                );
                return (
                  <tr key={v.out_id} className={v.bounced ? "bounced" : ""}>
                    <td>{photo(v.in_id, inC)}</td><td>{photo(v.out_id, outC)}</td>
                    <td className="num">{fmtClock(v.in_at)}{sessionId !== null && <div className="small muted">{v.in_video_name}</div>}</td>
                    <td className="num">{fmtClock(v.out_at)}{!sameDay(v.in_at, v.out_at) && <span className="small muted"> (next day)</span>}{sessionId !== null && <div className="small muted">{v.out_video_name}</div>}</td>
                    <td className="num"><b>{fmtStay(v.stay_s)}</b></td>
                    <td>{v.bounced && <span className="badge unknown" title={`Shorter than ${fmtStay(data.bounce_s)}`}>Bounce</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {(s.out_no_in > 0 || s.out_unchecked > 0 || data.problems.length > 0) && (
        <p className="small muted vp-foot">
          Not in the numbers: {[
            s.out_unchecked > 0 && `${s.out_unchecked} OUT not matched yet`,
            s.out_no_in > 0 && `${s.out_no_in} OUT with no IN found`,
            data.problems.length > 0 && `${data.problems.length} matched pair${data.problems.length === 1 ? "" : "s"} that cannot be timed (${data.problems.some((p) => p.why === "no_clock") ? "no recorded time" : "OUT earlier than IN"})`,
          ].filter(Boolean).join(" · ")}.
        </p>
      )}
    </section>
  );
}
