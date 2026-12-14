import type { StorageSummary } from "../../api";
import { fmtBytes } from "../../lib/format";
import { pctOf } from "../../lib/storage";

/** The disk in one bar: this user's videos, everything else on the disk, what is free. */
export default function DiskBar({ s }: { s: StorageSummary }) {
  const mine = pctOf(s.user_videos_bytes, s.total_bytes), other = pctOf(s.other_bytes, s.total_bytes);
  const room = Math.max(0, s.free_bytes - s.min_free_bytes);
  return (
    <section className="card st-disk" aria-label="Disk space">
      <div className="row st-disk-head">
        <h2 style={{ margin: 0 }}>Disk space</h2>
        <span className={`badge ${s.low ? "bad" : "good"}`}>{s.low ? "Running low" : "Enough space"}</span>
        <span className="spacer" />
        <span className="small muted">{fmtBytes(s.free_bytes)} free of {fmtBytes(s.total_bytes)}</span>
      </div>
      <div className="st-bar" role="img" aria-label={`Your videos ${fmtBytes(s.user_videos_bytes)}, other data ${fmtBytes(s.other_bytes)}, free ${fmtBytes(s.free_bytes)}`}>
        <i className="st-mine" style={{ width: `${mine}%` }} /><i className="st-other" style={{ width: `${other}%` }} />
      </div>
      <ul className="st-legend">
        <li><i className="st-mine" /> Your videos <b className="num">{fmtBytes(s.user_videos_bytes)}</b></li>
        <li><i className="st-other" /> Everything else on the disk <b className="num">{fmtBytes(s.other_bytes)}</b></li>
        <li><i className="st-free" /> Free <b className="num">{fmtBytes(s.free_bytes)}</b></li>
      </ul>
      <p className={`small ${s.low ? "bad" : "muted"}`} style={{ margin: 0 }}>
        {s.low
          ? `Recording stops when less than ${fmtBytes(s.min_free_bytes)} is free. Delete some video files below to get space back.`
          : `About ${fmtBytes(room)} can still be recorded before recording stops (at ${fmtBytes(s.min_free_bytes)} free).`}
      </p>
    </section>
  );
}
