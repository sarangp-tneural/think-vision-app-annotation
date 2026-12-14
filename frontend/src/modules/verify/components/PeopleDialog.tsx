import { useCallback, useEffect, useState } from "react";
import { api, personCropUrl, type PersonCrop, type PersonStats } from "../api";
import { fmtTime } from "../lib/format";
import { batchProgress, statsLine } from "../lib/person";
import { ConfirmDialog, Modal } from "./ui/Modal";
import { Button, Spinner } from "./ui/bits";
import { useToast } from "./ui/Toast";

type Ask = { kind: "one"; crop: PersonCrop } | { kind: "video" } | null;

/** Every saved picture of a person in this project, including those whose video was deleted. Pictures stay until deleted here. */
export interface IdentifyAll {
  canRun: boolean; // the project switch is on and the video file exists
  waiting: number; // marks of this video that have no person yet
  running: number; // marks being looked at right now
  batchTotal: number | null; // size of the batch started here, while it runs
  onRun: () => void;
  onCancel: () => void;
}

export default function PeopleDialog({ projectId, videoId, refresh, identify, onClose, onChanged }: {
  projectId: number; videoId: number; refresh: number; identify: IdentifyAll; onClose: () => void; onChanged: () => void;
}) {
  const [crops, setCrops] = useState<PersonCrop[] | null>(null);
  const [stats, setStats] = useState<PersonStats | null>(null);
  const [ask, setAsk] = useState<Ask>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const reload = useCallback(() => {
    api.peopleStats(projectId).then(setStats).catch(() => setStats(null));
    return api.projectPersonCrops(projectId).then(setCrops).catch((e) => { toast.error(e); setCrops([]); });
  }, [projectId, toast]);
  useEffect(() => { void reload(); }, [reload, refresh]); // again whenever the page learns something new (a batch finishing, a choice)

  const [showAll, setShowAll] = useState(false); // also the pictures of other videos and of videos that were deleted
  const mineList = (crops ?? []).filter((c) => c.video_id === videoId);
  const mine = mineList.length;
  const others = (crops ?? []).length - mine;
  const shown = showAll ? (crops ?? []) : mineList;
  async function confirm() {
    if (!ask) return;
    setBusy(true);
    try {
      if (ask.kind === "one") await api.deletePersonCrop(ask.crop.id); else await api.deleteVideoPersonCrops(videoId);
      toast.success(ask.kind === "one" ? "Picture deleted" : "This video's pictures deleted");
      setAsk(null); await reload(); onChanged();
    } catch (e) { toast.error(e); } finally { setBusy(false); }
  }

  return (
    <Modal title="People" onClose={onClose} wide>
      <p className="muted small" style={{ margin: 0 }}>Pictures of the person behind each mark. They stay when a mark or a video is deleted, until you delete them here.</p>
      {stats && statsLine(stats) && <p className="small" style={{ margin: 0 }}>{statsLine(stats)}</p>}
      {identify.batchTotal !== null && identify.running > 0 ? (() => {
        const b = batchProgress(identify.batchTotal, identify.running);
        return (
          <div className="row" role="status">
            <Spinner label="Looking for people" /><span>Looking for the people behind the marks… <b className="num">{b.done} of {b.total}</b></span>
            <span className="spacer" /><Button size="sm" onClick={identify.onCancel}>Cancel</Button>
          </div>
        );
      })() : (
        <div className="row">
          <Button disabled={!identify.canRun || identify.waiting === 0} onClick={identify.onRun}
            title={identify.canRun ? "Look for the person behind every mark of this video that has none yet" : "Turn on Identify people in Settings, and keep the video file, to use this"}>
            Identify the other {identify.waiting} mark{identify.waiting === 1 ? "" : "s"}
          </Button>
          <span className="muted small">Runs in the background, one mark at a time.</span>
        </div>
      )}
      {crops === null && <p><Spinner label="Loading" /> Loading…</p>}
      {crops !== null && others > 0 && (
        <label className="switch small"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Also show the {others} picture{others === 1 ? "" : "s"} of other or deleted videos in this project</label>
      )}
      {crops !== null && shown.length === 0 && <p className="muted">No pictures for this video yet.</p>}
      {crops !== null && shown.length > 0 && (
        <div className="people-grid">
          {shown.map((c) => (
            <figure key={c.id} className="people-item">
              <img src={personCropUrl(c.id)} alt="" loading="lazy" />
              <figcaption className="small">
                <b>{c.marking_label ?? (c.direction ? c.direction.toUpperCase() : "Mark")}</b> · <span className="num">{fmtTime(c.time_s)}</span>
                <div className="muted" title={c.video_name}>{c.video_id === null ? <><span className="vremoved">video deleted</span> {c.video_name}</> : c.video_id === videoId ? "this video" : c.video_name}</div>
                <div className="muted">{c.source === "auto" ? "found by the computer" : c.overridden ? "chosen by you" : "confirmed by you"}</div>
              </figcaption>
              <Button size="sm" variant="ghost" aria-label="Delete this picture" onClick={() => setAsk({ kind: "one", crop: c })}>Delete</Button>
            </figure>
          ))}
        </div>
      )}
      <div className="row" style={{ justifyContent: "space-between" }}>
        <Button variant="danger" disabled={mine === 0} onClick={() => setAsk({ kind: "video" })}>Delete this video's pictures ({mine})</Button>
        <Button onClick={onClose}>Close</Button>
      </div>
      {ask && (
        <ConfirmDialog title="Delete picture" danger confirmLabel={busy ? "Deleting…" : "Delete"} onCancel={() => setAsk(null)} onConfirm={() => { if (!busy) void confirm(); }}
          message={ask.kind === "one" ? "Delete this picture? The mark and the video are not touched. This cannot be undone." : `Delete the ${mine} picture${mine === 1 ? "" : "s"} of this video? The marks and the video are not touched. This cannot be undone.`} />
      )}
    </Modal>
  );
}
