import { useState } from "react";
import { ArrowUpRight, ListFilter } from "lucide-react";
import type { Reading } from "./inspect";
import { stamp } from "./data";
import { providerName } from "./Connectors";

type Event = Reading & { id: number; origin: string };
const issue = (r: Event) =>
  r.category || ((r.status ?? 0) >= 400 ? "HTTP " + r.status : "Unclassified");
const failed = (r: Event) =>
  ["critical", "error"].includes(r.level || "") || (r.status ?? 0) >= 400;

export function LogAnalysis({
  rows,
  inspect,
}: {
  rows: Event[];
  inspect: (id: number) => void;
}) {
  const [source, select] = useState("");
  const inputs = rows.filter((r) => r.level || r.status != null);
  const origins = [...new Set(inputs.map((r) => r.origin))];
  const origin = origins.includes(source) ? source : origins[0];
  const events = inputs.filter((r) => r.origin === origin);
  const errors = events.filter(failed);
  const warnings = events.filter((r) => r.level === "warning" && !failed(r));
  const buckets = new Map<number, Event[]>();
  const groups = new Map<string, Event[]>();
  for (const r of errors) {
    const category = issue(r);
    const group = groups.get(category) ?? [];
    group.push(r);
    groups.set(category, group);
    if (r.timestamp != null) {
      const at = Math.floor(r.timestamp / 300) * 300;
      const bucket = buckets.get(at) ?? [];
      bucket.push(r);
      buckets.set(at, bucket);
    }
  }
  const peak = [...buckets].sort(
    ([a, x], [b, y]) => y.length - x.length || b - a,
  )[0];
  const latest = (list: Event[]) =>
    list.reduce((a, b) => ((b.timestamp ?? -1) > (a.timestamp ?? -1) ? b : a));
  if (!events.length) return null;
  return (
    <article className="card pad log-analysis">
      <div className="between">
        <h2 className="flex">
          <ListFilter size={18} />
          Log analysis
        </h2>
        <select
          aria-label="Log source"
          value={origin}
          onChange={(e) => select(e.target.value)}
        >
          {origins.map((o) => (
            <option key={o} value={o}>
              {providerName(o)}
              {o.endsWith("-log") ? " snapshot" : ""}
            </option>
          ))}
        </select>
      </div>
      <p>
        {events.length} outcomes · {errors.length} errors (
        {((100 * errors.length) / events.length).toFixed(1)}%) ·{" "}
        {warnings.length} warnings
      </p>
      {peak && (
        <div className="log-peak">
          <strong>Peak error window · {peak[1].length} errors</strong>
          <small>
            {stamp(peak[0])} to {stamp(peak[0] + 300)} · Five-minute interval
          </small>
          <button className="link" onClick={() => inspect(latest(peak[1]).id)}>
            Inspect latest in window <ArrowUpRight size={14} />
          </button>
        </div>
      )}
      {[...groups]
        .sort((a, b) => b[1].length - a[1].length)
        .map(([name, group]) => {
          const last = latest(group);
          return (
            <div className="issue-line" key={name}>
              <div>
                <b>
                  {name} · {group.length}
                </b>
                <small>
                  {last.timestamp != null ? stamp(last.timestamp) : "Undated"}
                </small>
              </div>
              <button className="link" onClick={() => inspect(last.id)}>
                Reading #{last.id} <ArrowUpRight size={14} />
              </button>
            </div>
          );
        })}
      <small>
        Groups use issue labels or HTTP codes. Only dated failures count toward
        the peak. Raw messages remain on your device.
      </small>
    </article>
  );
}
