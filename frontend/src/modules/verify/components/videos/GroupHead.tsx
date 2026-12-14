import type { Video } from "../../api";
import { fmtDateShort } from "../../lib/format";
import { MAX_COUNT_TILES } from "../../lib/compare";
import { groupTag, groupTint } from "../../lib/videoDetails";
import { Button } from "../ui/bits";
import { COLS } from "./VideoRow";

/** The line above the videos recorded together in one go: which run it is, and the ways to open them together. */
export default function GroupHead({ v, count, onOpen, onSelect }: { v: Video; count: number; onOpen: (how: "count" | "watch") => void; onSelect: () => void }) {
  const tint = groupTint(v);
  const total = v.group_size ?? count;
  return (
    <tr className="grouphead" style={tint}>
      <td colSpan={COLS}>
        <div className="row">
          <strong>{groupTag(v)}</strong>
          {v.group_area && <span className="badge unknown" title="Area">{v.group_area}</span>}
          <span className="small muted">{total} cameras{v.group_at ? ` · ${fmtDateShort(v.group_at)}` : ""}{v.group_same_event ? " · same event" : ""}</span>
          <span className="spacer" />
          <Button size="sm" variant="ghost" onClick={onSelect} title="Tick all the videos of this run">Select all {total}</Button>
          <Button size="sm" variant="primary" disabled={total > MAX_COUNT_TILES} onClick={() => onOpen("count")}
            title={total > MAX_COUNT_TILES ? `Counting together shows up to ${MAX_COUNT_TILES} cameras` : "Count all of them at once: one key press marks every camera"}>Count together</Button>
          <Button size="sm" onClick={() => onOpen("watch")} title="Only watch them side by side">⧉ Side by side</Button>
        </div>
      </td>
    </tr>
  );
}
