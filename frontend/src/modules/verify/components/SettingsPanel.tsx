import { useEffect, useRef, useState } from "react";
import { useSettings } from "../SettingsContext";
import { api, type MarkingType } from "../api";
import MarkingsEditor from "./MarkingsEditor";
import { ACTIONS, keyLabel, labelOf, rebind, swap } from "../keys/registry";
import { capture } from "../keys/capture";
import { Button, Keycap } from "./ui/bits";
import { ConfirmDialog } from "./ui/Modal";
import { bounceError, joinBounce, splitBounce } from "../lib/visits";
import { useToast } from "./ui/Toast";

function setCapture(on: boolean) { capture.active = on; window.dispatchEvent(new Event("sv-capture")); }

/** Used both in the Project > Settings tab and in the Count-screen drawer. */
export default function SettingsPanel({ projectId, onMarkingsChange, onStillMomentsChange, onIdentifyPeopleChange }: { projectId?: number; onMarkingsChange?: (t: MarkingType[]) => void; onStillMomentsChange?: (on: boolean) => void; onIdentifyPeopleChange?: (on: boolean) => void }) {
  const { settings, update, reset } = useSettings();
  const toast = useToast();
  const [capturing, setCapturing] = useState<string | null>(null);
  const [conflict, setConflict] = useState<{ action: string; code: string; with: string } | null>(null);
  const [note, setNote] = useState<{ action: string; text: string } | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const [delay, setDelay] = useState(settings.reaction_delay_s);
  const delayTimer = useRef<number | undefined>(undefined);
  const b = settings.key_bindings;
  const [stillMoments, setStillMoments] = useState<boolean | null>(null); // null while loading
  const [keepFormat, setKeepFormat] = useState<boolean | null>(null); // null while loading
  const [identifyPeople, setIdentifyPeople] = useState<boolean | null>(null); // null while loading
  const [bounce, setBounce] = useState<{ min: string; sec: string }>({ min: "2", sec: "0" }); // the project's bounce time, as typed
  const [bounceSaved, setBounceSaved] = useState(120);
  const [personModel, setPersonModel] = useState<string>(""); // "" = the server's default
  const [models, setModels] = useState<{ models: { name: string; available: boolean }[]; default: string } | null>(null);
  useEffect(() => {
    if (projectId === undefined) return;
    let alive = true;
    api.projects().then((ps) => {
      if (!alive) return;
      const p = ps.find((x) => x.id === projectId);
      setStillMoments(p?.still_moments ?? false);
      setKeepFormat(p?.keep_format ?? false);
      setIdentifyPeople(p?.identify_people ?? false);
      setPersonModel(p?.person_model ?? "");
      const b = splitBounce(p?.bounce_s ?? 120);
      setBounce({ min: String(b.min), sec: String(b.sec) }); setBounceSaved(p?.bounce_s ?? 120);
    }, () => {});
    api.personModels().then((m) => { if (alive) setModels(m); }, () => {});
    return () => { alive = false; };
  }, [projectId]);
  const chooseKeepFormat = (on: boolean) => {
    if (projectId === undefined || on === keepFormat) return;
    const prev = keepFormat;
    setKeepFormat(on);
    api.updateProject(projectId, { keep_format: on }).then(() => toast.success(on ? "Videos keep the stream's own format" : "Videos are converted to H.264"))
      .catch((e) => { setKeepFormat(prev); toast.error(e); });
  };
  const chooseIdentifyPeople = (on: boolean) => {
    if (projectId === undefined || on === identifyPeople) return;
    const prev = identifyPeople;
    setIdentifyPeople(on);
    api.updateProject(projectId, { identify_people: on }).then(() => { onIdentifyPeopleChange?.(on); toast.success(on ? "Identify people turned on" : "Identify people turned off"); })
      .catch((e) => { setIdentifyPeople(prev); toast.error(e); });
  };
  const bounceTotal = joinBounce(Number(bounce.min || 0), Number(bounce.sec || 0));
  const bounceProblem = bounceError(bounceTotal);
  const saveBounce = () => {
    if (projectId === undefined || bounceProblem || bounceTotal === bounceSaved) return;
    api.updateProject(projectId, { bounce_s: bounceTotal }).then(() => { setBounceSaved(bounceTotal); toast.success("Bounce time saved"); })
      .catch((e) => { const b = splitBounce(bounceSaved); setBounce({ min: String(b.min), sec: String(b.sec) }); toast.error(e); });
  };
  const choosePersonModel = (name: string) => {
    if (projectId === undefined || name === personModel) return;
    const prev = personModel;
    setPersonModel(name);
    api.updateProject(projectId, { person_model: name }).then(() => toast.success(name ? `People are found with ${name}` : "People are found with the server's default model"))
      .catch((e) => { setPersonModel(prev); toast.error(e); });
  };
  const chooseStillMoments = (on: boolean) => {
    if (projectId === undefined || on === stillMoments) return;
    const prev = stillMoments;
    setStillMoments(on);
    api.updateProject(projectId, { still_moments: on }).then(() => { onStillMomentsChange?.(on); toast.success(on ? "Still moments turned on" : "Still moments turned off"); })
      .catch((e) => { setStillMoments(prev); toast.error(e); });
  };

  useEffect(() => { setDelay(settings.reaction_delay_s); }, [settings.reaction_delay_s]);
  useEffect(() => { setCapture(capturing !== null); return () => setCapture(false); }, [capturing]);
  useEffect(() => () => clearTimeout(delayTimer.current), []);

  const save = (patch: Parameters<typeof update>[0], ok = "Saved") => update(patch).then(() => toast.success(ok)).catch(toast.error);

  useEffect(() => {
    if (!capturing) return;
    const onKey = (e: KeyboardEvent) => {
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      if (e.code === "Escape") { setCapturing(null); return; }
      const r = rebind(b, capturing, e.code);
      if (r.ok) { void save({ key_bindings: r.bindings }); setCapturing(null); }
      else if (r.reason === "conflict") { setConflict({ action: capturing, code: e.code, with: r.with }); setCapturing(null); }
      else setNote({ action: capturing, text: "That key can't be used (modifiers, Tab, Esc and Enter are reserved). Press another key, or Esc to cancel." });
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  });

  const onDelay = (v: number) => {
    if (!(v >= 0 && v <= 3)) return;
    setDelay(v);
    clearTimeout(delayTimer.current);
    delayTimer.current = window.setTimeout(() => void save({ reaction_delay_s: v }), 450);
  };

  return (
    <div className="stack">
      {projectId !== undefined && <MarkingsEditor projectId={projectId} onChange={onMarkingsChange} />}
      {projectId !== undefined && (
        <section className="stack">
          <h3 id="format-h">Video format</h3>
          <div role="radiogroup" aria-labelledby="format-h" className="stack">
            <label className="switch"><input type="radio" name="keep-format" disabled={keepFormat === null} checked={keepFormat === true} onChange={() => chooseKeepFormat(true)} /> Keep the stream's own format (no conversion)</label>
            <label className="switch"><input type="radio" name="keep-format" disabled={keepFormat === null} checked={keepFormat === false} onChange={() => chooseKeepFormat(false)} /> Convert to H.264 (up to 1280 px wide)</label>
          </div>
          <span className="hint">Convert (the default): slower, but plays in every browser. Keep: each video is copied exactly as the stream gave it, with no loss of quality, and is ready in seconds. HEVC (H.265) streams play only in some browsers (Safari, and Chrome with hardware decoding). Applies to videos recorded or uploaded from now on.</span>
        </section>
      )}
      {projectId !== undefined && (
        <section className="stack">
          <h3 id="still-h">Still moments</h3>
          <div role="radiogroup" aria-labelledby="still-h" className="stack">
            <label className="switch"><input type="radio" name="still-moments" disabled={stillMoments === null} checked={stillMoments === false} onChange={() => chooseStillMoments(false)} /> Off</label>
            <label className="switch"><input type="radio" name="still-moments" disabled={stillMoments === null} checked={stillMoments === true} onChange={() => chooseStillMoments(true)} /> On</label>
          </div>
          <span className="hint">On: each video of this project gets a Find still moments button. It looks through the video once, so Left/Right and playback can skip the quiet parts. Off hides it; nothing already found is deleted.</span>
        </section>
      )}
      {projectId !== undefined && (
        <section className="stack">
          <h3 id="people-h">Identify people</h3>
          <div role="radiogroup" aria-labelledby="people-h" className="stack">
            <label className="switch"><input type="radio" name="identify-people" disabled={identifyPeople === null} checked={identifyPeople === false} onChange={() => chooseIdentifyPeople(false)} /> Off</label>
            <label className="switch"><input type="radio" name="identify-people" disabled={identifyPeople === null} checked={identifyPeople === true} onChange={() => chooseIdentifyPeople(true)} /> On</label>
          </div>
          <span className="hint">On: each new mark is matched in the background to the person behind it, using the video's line (draw one with Lines and set which side is IN). A sure match is saved by itself; otherwise you click the right person on the video. Pictures of people are kept even if the video is deleted, until you delete them (People button). Off: nothing new is looked for; saved pictures stay.</span>
          <div className="field">
            <label htmlFor="person-model">Detection model</label>
            <select id="person-model" value={personModel} disabled={models === null} onChange={(e) => choosePersonModel(e.target.value)}>
              <option value="">Server default{models ? ` (${models.default})` : ""}</option>
              {models?.models.map((m) => <option key={m.name} value={m.name}>{m.name}{m.available ? "" : " (not installed)"}</option>)}
            </select>
            <span className="hint">Bigger models (s, m) find far-away and partly hidden people better but take longer for each mark. A model marked "not installed" needs its file on the server (docs/DEPLOY.md).</span>
          </div>
        </section>
      )}
      {projectId !== undefined && (
        <section className="stack">
          <h3 id="bounce-h">Visits and bounce</h3>
          <div className="row" role="group" aria-labelledby="bounce-h">
            <label htmlFor="bounce-min">A visit shorter than</label>
            <input id="bounce-min" type="number" min={0} max={1440} style={{ width: 70 }} value={bounce.min} onChange={(e) => setBounce((b) => ({ ...b, min: e.target.value }))} onBlur={saveBounce} onKeyDown={(e) => { if (e.key === "Enter") saveBounce(); }} aria-invalid={!!bounceProblem} /> min
            <input id="bounce-sec" aria-label="seconds" type="number" min={0} max={59} style={{ width: 70 }} value={bounce.sec} onChange={(e) => setBounce((b) => ({ ...b, sec: e.target.value }))} onBlur={saveBounce} onKeyDown={(e) => { if (e.key === "Enter") saveBounce(); }} aria-invalid={!!bounceProblem} /> s
            <span>is a bounce</span>
          </div>
          {bounceProblem && <span className="hint" role="alert" style={{ color: "var(--danger)" }}>{bounceProblem}</span>}
          <span className="hint">Every shop is different: set how short a stay has to be to count as someone who came in and left straight away. The bounce rate is the share of matched visits (an OUT person matched to their IN person) shorter than this. Changing it updates every number at once.</span>
        </section>
      )}
      <section className="stack">
        <h3>Counting</h3>
        <div className="field">
          <label htmlFor="delay">Reaction delay</label>
          <div className="row">
            <input id="delay-range" aria-label="Reaction delay slider" type="range" min={0} max={3} step={0.05} value={delay} onChange={(e) => onDelay(Number(e.target.value))} style={{ flex: 1, minWidth: 120 }} />
            <input id="delay" type="number" min={0} max={3} step={0.05} value={delay} onChange={(e) => onDelay(Number(e.target.value))} style={{ width: 80 }} /> <span>s</span>
          </div>
          <span className="hint">Marks are placed this many seconds (× playback speed) before the key press.</span>
        </div>
        <label className="switch"><input type="checkbox" checked={settings.sound_enabled} onChange={(e) => void save({ sound_enabled: e.target.checked })} /> Click sound on each mark</label>
        <label className="switch"><input type="checkbox" checked={settings.slow_after_jump} onChange={(e) => void save({ slow_after_jump: e.target.checked })} /> Slow to 1x for 5 s after jumping back</label>
      </section>

      <section>
        <div className="row"><h3>Player shortcuts</h3><span className="spacer" /><Button size="sm" onClick={() => setConfirmAll(true)}>Reset all</Button></div>
        <p className="small muted" style={{ margin: "4px 0" }}>Click Change, then press the new key. Esc cancels. Single keys only. Counting keys are set per marking, above.</p>
        <div role="list">
          {ACTIONS.map((a) => {
            const isCap = capturing === a.name;
            const c = conflict?.action === a.name ? conflict : null;
            return (
              <div key={a.name} role="listitem" className={`keyrow ${isCap ? "capturing" : ""}`}>
                <span>{a.label}</span>
                {isCap ? <span className="small" role="status">Press a key… <span className="muted">(Esc cancels)</span></span> : <Keycap code={b[a.name]} />}
                <span className="row">
                  {isCap
                    ? <Button size="sm" onClick={() => setCapturing(null)}>Cancel</Button>
                    : <Button size="sm" onClick={() => { setNote(null); setConflict(null); setCapturing(a.name); }} aria-label={`Change key for ${a.label}`}>Change</Button>}
                  <Button size="sm" variant="ghost" disabled={b[a.name] === a.default} onClick={() => void reset(a.name).then(() => toast.success(`${a.label} reset`)).catch(toast.error)} aria-label={`Reset ${a.label} to default`}>Reset</Button>
                </span>
                {c && (
                  <div className="conflict" role="alert">
                    <span><Keycap code={c.code} /> is already used by <b>{labelOf(c.with)}</b>.</span>
                    <Button size="sm" variant="primary" onClick={() => { void save({ key_bindings: swap(b, c.action, c.code) }, "Keys swapped"); setConflict(null); }}>
                      Swap (gives {labelOf(c.with)} {keyLabel(b[c.action])})
                    </Button>
                    <Button size="sm" onClick={() => setConflict(null)}>Cancel</Button>
                  </div>
                )}
                {note?.action === a.name && <div className="conflict" role="alert">{note.text}</div>}
              </div>
            );
          })}
        </div>
      </section>
      {confirmAll && (
        <ConfirmDialog title="Reset all shortcuts?" message="Every shortcut goes back to its default key." confirmLabel="Reset all" danger
          onCancel={() => setConfirmAll(false)}
          onConfirm={() => { setConfirmAll(false); void reset().then(() => toast.success("Shortcuts reset")).catch(toast.error); }} />
      )}
    </div>
  );
}
