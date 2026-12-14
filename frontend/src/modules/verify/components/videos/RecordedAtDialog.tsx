import { useState } from "react";
import { fromInputValue, guessRecordedAt, toInputValue } from "../../lib/recordedAt";
import { Button } from "../ui/bits";
import { Modal } from "../ui/Modal";

/** Before files go up: when did each recording REALLY start? The name is read for a date and time and the guess is filled in;
 *  correct it or leave it empty. Real times are what stay time and bounce rate are worked out from. */
export default function RecordedAtDialog({ files, onConfirm, onCancel }: { files: File[]; onConfirm: (times: (string | null)[]) => void; onCancel: () => void }) {
  const [vals, setVals] = useState(() => files.map((f) => toInputValue(guessRecordedAt(f.name))));
  const set = (i: number, v: string) => setVals((cur) => cur.map((x, k) => (k === i ? v : x)));
  const guessed = files.filter((f) => guessRecordedAt(f.name)).length;
  const bad = vals.some((v) => v !== "" && fromInputValue(v) === null);
  return (
    <Modal title={files.length === 1 ? "When was this recorded?" : `When were these ${files.length} videos recorded?`} onClose={onCancel} wide>
      <p className="muted small" style={{ margin: 0 }}>
        The real date and time the footage started (your local time). It is used to show when people came in and out and how long they stayed.
        {guessed > 0 ? ` ${guessed === files.length ? "Read from the file names" : `Read from ${guessed} of the file names`}: please check.` : " The file names do not contain a time, so type it in, or leave it empty and set it later on the video's page."}
      </p>
      <div className="stack" style={{ maxHeight: "50vh", overflow: "auto" }}>
        {files.map((f, i) => (
          <div className="field" key={i}>
            <label htmlFor={`rec-${i}`} title={f.name} style={{ overflowWrap: "anywhere" }}>{f.name}</label>
            <input id={`rec-${i}`} type="datetime-local" step={1} value={vals[i]} aria-invalid={vals[i] !== "" && fromInputValue(vals[i]) === null}
              onChange={(e) => set(i, e.target.value)} />
          </div>
        ))}
      </div>
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <Button onClick={onCancel}>Cancel</Button>
        <Button onClick={() => onConfirm(files.map(() => null))} title="Upload without a recorded time; set it later">Skip dates</Button>
        <Button variant="primary" disabled={bad} onClick={() => onConfirm(vals.map(fromInputValue))}>Upload {files.length === 1 ? "video" : `${files.length} videos`}</Button>
      </div>
    </Modal>
  );
}
