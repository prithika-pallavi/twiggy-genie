import { useState } from "react";
import { Check, LoaderCircle, ShieldX } from "lucide-react";
import type { Stats, Step } from "../types";

const ICONS = {
  running: <LoaderCircle size={16} className="spin" aria-label="Working" />,
  done: <Check size={16} aria-label="Done" />,
  refused: <ShieldX size={16} aria-label="Refused" />,
};

/** What Genie did for this answer: every tool call, in plain words, with the raw details one tap away. */
export function Steps({ steps, stats, busy }: { steps: Step[]; stats?: Stats; busy?: boolean }) {
  const [open, setOpen] = useState(false);
  if (!steps.length) return null;
  return (
    <div className="steps">
      <ol>
        {steps.map((step) => (
          <li key={step.id} className={step.status}>
            {ICONS[step.status]}
            <div>
              <span className="step-label">{step.label}</span>
              {step.summary && step.tool === "search_restaurants" && <span className="step-found">{step.summary.split(". ")[0].replace(/\.$/, "")}.</span>}
              {step.status === "refused" && <span className="step-found">{step.summary}</span>}
              {open && (
                <pre>
                  {step.tool}({JSON.stringify(step.arguments, null, 1).replace(/\n\s*/g, " ")}){"\n"}
                  {step.summary}
                </pre>
              )}
            </div>
            {step.ms !== undefined && <span className="step-ms">{step.ms} ms</span>}
          </li>
        ))}
      </ol>
      {!busy && (
        <p className="steps-foot">
          <button onClick={() => setOpen(!open)} aria-expanded={open}>
            {open ? "Hide tool calls" : "Show tool calls"}
          </button>
          {stats && (
            <span>
              {stats.tool_calls} {stats.tool_calls === 1 ? "call" : "calls"} in {(stats.ms / 1000).toFixed(1)} s
              {stats.llm_calls ? `, read by ${stats.read_by} for $${stats.cost_usd}` : ", no LLM needed"}
            </span>
          )}
        </p>
      )}
    </div>
  );
}
