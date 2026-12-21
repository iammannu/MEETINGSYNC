import { CircleCheck, CircleHelp, CircleMinus, CircleX } from "lucide-react";
import type { MatchEvaluation, SignalOutcome } from "../../types/api";
import { ScoreBar } from "../Badges";

const OUTCOME: Record<SignalOutcome, { icon: typeof CircleCheck; className: string; label: string }> = {
  support: { icon: CircleCheck, className: "text-emerald-600", label: "Supports" },
  contradict: { icon: CircleX, className: "text-rose-600", label: "Contradicts" },
  neutral: { icon: CircleMinus, className: "text-slate-400", label: "Neutral" },
  missing: { icon: CircleHelp, className: "text-slate-400", label: "Missing" },
};

const DECISION_LABEL: Record<MatchEvaluation["decision"], string> = {
  high_confidence: "High-confidence match",
  needs_review: "Probable match: needs review",
  ambiguous: "Ambiguous: not merged",
  below_threshold: "Below threshold: not matched",
};

export function MatchEvidence({ evaluation }: { evaluation: MatchEvaluation }) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium text-slate-800">
          {evaluation.crm_id} ↔ {evaluation.calendar_id}
          <span className="ml-2 text-xs font-normal text-slate-500">{DECISION_LABEL[evaluation.decision]}</span>
        </p>
        <ScoreBar score={evaluation.score} />
      </div>
      <p className="text-sm text-slate-600">{evaluation.explanation}</p>
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th scope="col" className="py-1 pr-2">Signal</th>
            <th scope="col" className="py-1 pr-2 text-right">Points</th>
            <th scope="col" className="py-1">Evidence</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {evaluation.contributions.map((c) => {
            const outcome = OUTCOME[c.outcome];
            const Icon = outcome.icon;
            return (
              <tr key={c.feature} className="align-top">
                <td className="whitespace-nowrap py-1.5 pr-2 text-slate-700">
                  <span className="inline-flex items-center gap-1.5">
                    <Icon size={14} className={outcome.className} aria-label={outcome.label} />
                    {c.label}
                  </span>
                </td>
                <td
                  className={`whitespace-nowrap py-1.5 pr-2 text-right tabular-nums ${
                    c.points < 0 ? "text-rose-700" : c.points > 0 ? "text-slate-900" : "text-slate-400"
                  }`}
                >
                  {c.points > 0 ? "+" : ""}
                  {c.points} <span className="text-xs text-slate-400">/ {c.max_points}</span>
                </td>
                <td className="py-1.5 text-slate-600">{c.detail}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {evaluation.missing.length > 0 && (
        <p className="text-xs text-slate-500">
          Missing evidence (scored 0, not counted against the match): {evaluation.missing.join(", ")}.
        </p>
      )}
    </div>
  );
}
