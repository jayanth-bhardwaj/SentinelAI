import { useState } from "react";
import { Clock3, TrendingUp } from "lucide-react";
import { api, stamp } from "./data";
import { signals, units, type Metric } from "./inspect";
import { providerName } from "./Connectors";
import type { Project } from "./guides";
type Results = { median: number; forest: number; combined: number };
type Version = {
  id: number;
  trained: number;
  through: number;
  training: number;
  method: string;
  expected: number;
  excluded: number;
  validation: {
    fit_count: number;
    tested: number;
    test_from: number;
    test_through: number;
    flagged: Results;
    correct: Results;
    reviewed: number;
    forest_available: boolean;
  };
};
type Stream = {
  origin: string;
  metric: Metric;
  count: number;
  new: number;
  versions: Version[];
  shift: null | { before: number; after: number; distance: number };
  forecast: null | {
    at: number;
    as_of: number;
    count: number;
    r2: number;
    value: number;
  };
};
export type Learning = {
  auto: boolean;
  training: boolean;
  due: number | null;
  minimum: number;
  refresh: number;
  window: number;
  streams: Stream[];
};
const streamId = (s: Stream) => s.origin + "-" + s.metric;
const method = { median: "Median", forest: "Forest", combined: "Combined" };
export function ModelHistory({
  project,
  data,
  canWrite,
  refresh,
}: {
  project: Project;
  data: Learning;
  canWrite: boolean;
  refresh: () => void;
}) {
  const [busy, wait] = useState(false),
    [notice, tell] = useState(""),
    [selected, choose] = useState(""),
    [version, view] = useState(0);
  const series =
    data.streams.find((s) => streamId(s) === selected) ||
    data.streams.find((s) => s.versions.length) ||
    data.streams[0];
  const name = (s: Stream) =>
    providerName(s.origin) +
    (s.origin.endsWith("-log") ? " snapshot" : "") +
    " · " +
    (s.metric === "value" ? project.metric_name : signals[s.metric]);
  const active = series?.versions[0],
    v = series?.versions.find((item) => item.id === version) || active;
  const valid = v?.validation;
  async function command(action: "train" | "pause" | "resume") {
    wait(true);
    tell("");
    try {
      const r = await api<{ saved?: number }>(
        "projects/" + project.id + "/models",
        { action },
      );
      if (action === "train")
        tell(
          r.saved
            ? "Saved " +
                r.saved +
                (r.saved === 1 ? " new model version." : " new model versions.")
            : "No new eligible history. Check sample counts, timestamps and reviews.",
        );
      else
        tell(
          action === "pause"
            ? "Automatic training paused."
            : "Automatic training enabled.",
        );
      view(0);
      refresh();
    } catch (e) {
      tell((e as Error).message);
    } finally {
      wait(false);
    }
  }
  const label = (n: number, k: Metric) =>
    n.toLocaleString("en-US", { maximumSignificantDigits: 5 }) + units[k];
  return (
    <section className="card pad learning">
      <div className="between">
        <h2 className="flex">
          <Clock3 size={18} /> Model history
        </h2>
        <small>
          {data.auto ? "Automatic training on" : "Automatic training paused"}
        </small>
      </div>
      <p>
        The first version needs {data.minimum} dated readings per source and
        metric. Automatic training runs again after {data.refresh} new readings
        within the latest {data.window} samples or a change in review labels.
        Confirmed anomalies stay out of new models.
      </p>
      {canWrite && (
        <div className="ml-actions">
          <button
            className="outline"
            disabled={
              busy ||
              data.training ||
              !data.streams.some((s) => s.count >= data.minimum)
            }
            onClick={() => command("train")}
          >
            {busy ? "Working…" : "Train now"}
          </button>
          <button
            className="link"
            disabled={busy}
            onClick={() => command(data.auto ? "pause" : "resume")}
          >
            {data.auto ? "Pause retraining" : "Resume retraining"}
          </button>
        </div>
      )}
      {notice && <p role="status">{notice}</p>}
      {data.training && (
        <small role="status">
          Training in progress. New readings can still arrive.
        </small>
      )}
      {data.auto && data.due != null && (
        <small>Next training check · {stamp(data.due)}</small>
      )}
      {series && (
        <>
          <div className="ml-actions">
            <select
              aria-label="Model stream"
              value={streamId(series)}
              onChange={(e) => {
                choose(e.target.value);
                view(0);
              }}
            >
              {data.streams.map((s) => (
                <option key={streamId(s)} value={streamId(s)}>
                  {name(s)}
                </option>
              ))}
            </select>
            {active && (
              <select
                aria-label="Saved version"
                value={v.id}
                onChange={(e) => view(Number(e.target.value))}
              >
                {series.versions.map((item) => (
                  <option key={item.id} value={item.id}>
                    Version #{item.id}
                    {item === active ? " · Active" : ""}
                  </option>
                ))}
              </select>
            )}
          </div>
          {v && valid ? (
            <div className="validation">
              <p>
                <b>{v.method}</b> · Saved {stamp(v.trained)}
              </p>
              <small>
                {v.training} training samples · Window ending {stamp(v.through)}{" "}
                · {v.excluded} confirmed anomalies excluded · {v.expected}{" "}
                expected labels in the window
              </small>
              <h3>Chronological validation</h3>
              <p>
                Fit on {valid.fit_count} earlier readings and checked on{" "}
                {valid.tested} later readings, then refit for future use.
              </p>
              <div className="compare-models">
                {(Object.keys(method) as (keyof Results)[]).map((k) => (
                  <div key={k}>
                    <small>{method[k]}</small>
                    {k === "forest" && !valid.forest_available ? (
                      <b>Flat history</b>
                    ) : (
                      <>
                        <b>{valid.flagged[k]} flagged</b>
                        {valid.reviewed > 0 && (
                          <small>
                            {valid.correct[k]} of {valid.reviewed} reviews
                            matched
                          </small>
                        )}
                      </>
                    )}
                  </div>
                ))}
              </div>
              <small>
                {valid.reviewed
                  ? "Only reviewed readings count as matches. These selected examples cannot establish accuracy."
                  : "No reviewed labels in this interval. Flag counts alone cannot establish accuracy."}
              </small>
            </div>
          ) : (
            <p>
              {series.count} dated readings ·{" "}
              {series.count < data.minimum
                ? data.minimum - series.count + " more needed."
                : "Waiting for training. Tied times or confirmed anomalies may leave too little history."}
            </p>
          )}
        </>
      )}
      {data.streams.some((s) => s.shift || s.forecast) && (
        <h3 className="flex">
          <TrendingUp size={16} /> Changes and capacity
        </h3>
      )}
      {data.streams
        .filter((s) => s.shift || s.forecast)
        .map((s) => (
          <div className="change-note" key={streamId(s)}>
            <b>{name(s)}</b>
            {s.shift && (
              <p>
                Possible drift · Recent median {label(s.shift.after, s.metric)}{" "}
                vs {label(s.shift.before, s.metric)} earlier. Check the last 12
                readings for a sustained change.
              </p>
            )}
            {s.forecast && (
              <p>
                From {label(s.forecast.value, s.metric)} at{" "}
                {stamp(s.forecast.as_of)}, the trend across {s.forecast.count}{" "}
                samples projects 100% at {stamp(s.forecast.at)} (R²{" "}
                {s.forecast.r2}). This is an extrapolation from the recorded
                period.
              </p>
            )}
          </div>
        ))}
    </section>
  );
}
