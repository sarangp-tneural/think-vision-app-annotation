import { Fragment, useState } from "react";
import type { Video } from "../../api";
import type { UploadItem } from "../../hooks/useUploads";
import UploadRows from "./UploadRows";
import VideoRow, { COLS } from "./VideoRow";
import GroupHead from "./GroupHead";
import { MAX_TILES } from "../../lib/compare";
import { isOpenable } from "../../lib/videoRow";

interface Props {
  items: Video[];
  uploads: UploadItem[];
  now: number;
  dim?: boolean; // results are being refreshed
  onCancelUpload: (id: number) => void;
  onOpen: (v: Video) => void;
  onStop: (v: Video) => void;
  onExport: (v: Video, mode: "files" | "report") => void;
  onImport: (v: Video) => void;
  onDelete: (v: Video) => void;
  onRemoveFile: (v: Video) => void;
  onConvert: (v: Video) => void;
  selected: Set<number>;
  onSelect: (v: Video, on: boolean) => void;
  onOpenGroup: (groupId: number, how: "count" | "watch") => void; // the buttons on a run's header
  onSelectGroup: (groupId: number) => void;
}

export default function VideoTable({ items, uploads, now, dim, onCancelUpload, onOpen, onStop, onExport, onImport, onDelete, onRemoveFile, onConvert, selected, onSelect, onOpenGroup, onSelectGroup }: Props) {
  const [open, setOpen] = useState<Set<number>>(new Set());
  const toggle = (id: number) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  return (
    <div className={`tablewrap ${dim ? "dim" : ""}`}>
      <table className="table vtable">
        <caption className="sr-only">Videos in this project</caption>
        <thead>
          <tr>
            <th scope="col" className="c-sel"><span className="sr-only">Select</span></th>
            <th scope="col">Name</th><th scope="col">Source</th><th scope="col">Status</th><th scope="col">Duration</th>
            <th scope="col">Marks</th><th scope="col">Sakshi</th><th scope="col" className="c-added">Added</th>
            <th scope="col"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          <UploadRows items={uploads} cols={COLS} onCancel={onCancelUpload} />
          {items.map((v, i) => (
            <Fragment key={v.id}>
              {v.group_id != null && items[i - 1]?.group_id !== v.group_id && (
                <GroupHead v={v} count={items.filter((x) => x.group_id === v.group_id).length} onOpen={(how) => onOpenGroup(v.group_id as number, how)} onSelect={() => onSelectGroup(v.group_id as number)} />
              )}
              <VideoRow v={v} now={now} expanded={open.has(v.id)} onToggle={toggle} onOpen={onOpen} onStop={onStop} onExport={onExport} onImport={onImport} onDelete={onDelete} onRemoveFile={onRemoveFile} onConvert={onConvert}
                selected={selected.has(v.id)} canSelect={isOpenable(v) && !v.video_removed_at && selected.size < MAX_TILES} onSelect={onSelect} />
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}
