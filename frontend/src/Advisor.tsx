import { useState } from "react";
import { ArrowRight, Compass } from "lucide-react";
import { guides, type Kind } from "./guides";

// Deterministic suggestions. This input is never saved or used as a URL.
const matches: Record<Kind, RegExp> = {
  api: /\b(apis?|website|site|web|app|application|frontend|backend|http|endpoint|latency|uptime|url|django|react|fastapi|node|flask|wordpress|mobile)\b/i,
  server:
    /\b(host|servers?|linux|windows|cpu|memory|ram|ec2|vps|containers?|docker|pod|vm|cluster|infrastructure|kubernetes|database|mysql|postgres|cloud|aws|azure)\b/i,
  delivery:
    /\b(git|github|gitlab|repositories|repository|repo|code|ci|cd|builds?|releases?|deployment|deploy|pipeline|jenkins|actions)\b/i,
  logs: /\b(logs?|exceptions?|severity|events?|security|failed|failures?|errors?|crashes?|signin|authentication)\b/i,
  other:
    /\b(csv|excel|spreadsheet|sales|shop|orders?|sheet|revenue|model|ml|queue|count|dataset|reports?|data|finance|analytics|customers?|sensor)\b/i,
};
export function Advisor({ start }: { start: (kind: Kind | "file") => void }) {
  const [text, type] = useState(""),
    [requested, show] = useState(false);
  const chosen = (Object.keys(matches) as Kind[]).filter((k) =>
    matches[k].test(text.replace(/https?:\/\//gi, "")),
  );
  const file =
    /\b(files?|report|json|jsonl|csv|spreadsheet|excel|logs?|dataset)\b/i.test(
      text,
    );
  if (!chosen.length)
    chosen.push(/^https?:\/\//i.test(text.trim()) ? "api" : "other");
  return (
    <div className="advisor">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) show(true);
        }}
      >
        <Compass size={19} />
        <input
          aria-label="Describe your work"
          autoComplete="off"
          maxLength={260}
          placeholder="Describe your work, e.g. a Python API on AWS with GitHub Actions"
          value={text}
          onChange={(e) => {
            type(e.target.value);
            show(false);
          }}
        />
        <button type="submit" disabled={!text.trim()} className="primary">
          Suggest setup <ArrowRight size={15} />
        </button>
      </form>
      {requested && (
        <article className="card pad" aria-live="polite">
          <h2>Suggested monitoring plan</h2>
          <p>
            Based on keywords in your description. Nothing was sent or
            connected.
          </p>
          {chosen.map((k) => (
            <section key={k}>
              <div className="between">
                <h3>{guides[k].title}</h3>
                <button className="link" onClick={() => start(k)}>
                  Set up <ArrowRight size={14} />
                </button>
              </div>
              <p>
                <strong>{guides[k].show}.</strong> {guides[k].need}
              </p>
            </section>
          ))}
          {file && (
            <button className="link" onClick={() => start("file")}>
              Inspect an export to see which fields are usable{" "}
              <ArrowRight size={14} />
            </button>
          )}
        </article>
      )}
    </div>
  );
}
