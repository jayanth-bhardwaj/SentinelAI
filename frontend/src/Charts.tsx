import { useState } from "react";
import {
  Activity,
  Timer,
  TriangleAlert,
  Cpu,
  ArrowUpRight,
  ArrowDownRight,
  ArrowRight,
} from "lucide-react";
import { utc, type Reading, type Service } from "./data";

const metrics = [
  ["rps", "Request rate", "req/s", Activity, "#39dcba"],
  ["latency", "Avg. latency", "ms", Timer, "#7aaaff"],
  ["error", "Error rate", "%", TriangleAlert, "#ffab64"],
  ["cpu", "CPU usage", "%", Cpu, "#b08afc"],
] as const;

function Wave({
  values,
  color,
  id,
  floor,
  ceiling,
}: {
  values: number[];
  color: string;
  id: string;
  floor: number;
  ceiling: number;
}) {
  const points = values
    .map(
      (v, i) =>
        (i * 600) / (values.length - 1) +
        "," +
        (180 - (180 * (v - floor)) / (ceiling - floor || 1)),
    )
    .join(" ");
  return (
    <svg
      className="wave"
      preserveAspectRatio="none"
      viewBox="0 0 600 180"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop stopColor={color} stopOpacity=".26" />
          <stop offset="1" stopColor={color} stopOpacity=".01" />
        </linearGradient>
      </defs>
      <polygon
        points={"0,180 " + points + " 600,180"}
        fill={"url(#" + id + ")"}
      />
      <polyline
        points={points}
        stroke={color}
        strokeWidth="1.85"
        fill="none"
        vectorEffect="non-scaling-stroke"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function Cards({ data, minutes }: { data: Reading[]; minutes: number }) {
  return (
    <div className="cards">
      {metrics.map(([key, label, unit, Icon, color]) => {
        const values = data.map((d) => d[key]),
          last = values[90],
          change = (100 * (last - values[0])) / (values[0] || 1);
        const good = key === "rps" ? change >= 0 : change <= 0;
        const Direction = change >= 0 ? ArrowUpRight : ArrowDownRight;
        const trend = values.filter((_, i) => !(i % 3));
        return (
          <article key={key} className="card metric">
            <div className="flex">
              <Icon size={17} color={color} />
              {label}
            </div>
            <div className="big">
              {last.toLocaleString("en-US")}
              <span>{unit}</span>
            </div>
            <div className="change">
              <b style={{ color: good ? "var(--accent)" : "#ff8993" }}>
                <Direction size={14} />
                {Math.abs(change).toFixed(1)}%
              </b>{" "}
              vs {minutes}m ago
            </div>
            <div className="spark">
              <Wave
                values={trend}
                floor={Math.min(...trend) * 0.95}
                ceiling={Math.max(...trend) * 1.04}
                id={key}
                color={color}
              />
            </div>
          </article>
        );
      })}
    </div>
  );
}
const types = [
  {
    title: "Network traffic",
    keys: ["inbound", "outbound"],
    labels: ["Inbound", "Outbound"],
    unit: "MB/s",
  },
  { title: "Request rate", keys: ["rps"], labels: ["Requests"], unit: "req/s" },
  {
    title: "Response time",
    keys: ["latency"],
    labels: ["Avg. latency"],
    unit: "ms",
  },
] as const;
const colors = ["#34dfbb", "#9781ff"];

export function Chart({ data }: { data: Reading[] }) {
  const [mode, setMode] = useState(0),
    [point, hover] = useState<number | null>(null);
  const { keys, unit, title, labels } = types[mode];
  const values = keys.map((k) => data.map((d) => d[k]));
  const max = Math.max(...values.flat());
  const step = max <= 100 ? 5 : max <= 200 ? 10 : max <= 500 ? 25 : 100;
  const top = Math.ceil(max / 4 / step) * step * 4;
  return (
    <article className="card chart">
      <div className="between">
        <h2>{title}</h2>
        <div className="tabs">
          {["Network", "Requests", "Latency"].map((s, i) => (
            <button
              key={s}
              className={mode === i ? "chosen" : ""}
              onClick={() => setMode(i)}
            >
              {s}
            </button>
          ))}
        </div>
      </div>
      <div className="legend">
        {labels.map((x, i) => (
          <span key={x}>
            <i style={{ background: colors[i] }} />
            {x}
          </span>
        ))}
        <small>{unit}</small>
      </div>
      <div
        className="plot"
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          hover(
            Math.max(
              0,
              Math.min(
                90,
                Math.round(((e.clientX - box.left) / box.width) * 90),
              ),
            ),
          );
        }}
        onPointerLeave={() => hover(null)}
      >
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className="gridline" style={{ top: i * 25 + "%" }}>
            <small>{(top / 4) * (4 - i)}</small>
          </div>
        ))}
        {values.map((v, i) => (
          <Wave
            key={i}
            values={v}
            floor={0}
            ceiling={top}
            color={colors[i]}
            id={"plot" + i}
          />
        ))}
        {[0, 18, 36, 54, 72, 90].map((i) => (
          <small
            className="tick"
            key={i}
            style={{ left: (i / 90) * 100 + "%" }}
          >
            {utc(data[i].at).slice(0, 5)}
          </small>
        ))}
        {point !== null && (
          <div className="cursor" style={{ left: (point / 90) * 100 + "%" }}>
            <div
              className="tooltip"
              style={point > 45 ? { right: 8 } : { left: 8 }}
            >
              {utc(data[point].at)} UTC
              {labels.map((x, i) => (
                <div style={{ color: colors[i] }} key={x}>
                  {x} {values[i][point]} {unit}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </article>
  );
}

export function Health({
  services,
  go,
}: {
  services: Service[];
  go: () => void;
}) {
  const groups = ["Healthy", "Degraded", "Offline"];
  const counts = groups.map(
    (g) => services.filter((s) => s.status === g).length,
  );
  const colors = ["#35dfb3", "#ffb563", "#fc7182"];
  return (
    <article className="card health">
      <div className="between">
        <h2>Service health</h2>
        <button className="link" onClick={go}>
          View all <ArrowRight size={14} />
        </button>
      </div>
      <div className="ring">
        <svg viewBox="0 0 160 160" aria-hidden="true">
          {Array.from({ length: 72 }, (_, i) => (
            <path
              key={i}
              transform={"rotate(" + i * 5 + " 80 80)"}
              d="M80 6v15"
              strokeWidth="3.6"
              stroke={
                colors[
                  i < counts[0] * 12
                    ? 0
                    : i < (counts[0] + counts[1]) * 12
                      ? 1
                      : 2
                ]
              }
            />
          ))}
        </svg>
        <div>
          <strong>{Math.round((counts[0] / services.length) * 100)}%</strong>
          Healthy
        </div>
      </div>
      <div className="summary">
        {groups.map((g, i) => (
          <div key={g}>
            <b>{counts[i]}</b>
            <span>
              <i style={{ background: colors[i] }} />
              {g}
            </span>
          </div>
        ))}
      </div>
    </article>
  );
}
