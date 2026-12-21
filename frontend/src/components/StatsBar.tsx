import type { MeetingFilters, Statistics } from "../types/api";

interface Metric {
  label: string;
  value: number;
  hint: string;
  filter: MeetingFilters;
  tone?: "alert" | "warn";
}

function metrics(stats: Statistics): Metric[] {
  return [
    { label: "Unified meetings", value: stats.total_meetings, hint: `from ${stats.source_records.total} source records`, filter: {} },
    {
      label: "Matched",
      value: stats.matched + stats.probable_matches,
      hint: stats.probable_matches ? `${stats.probable_matches} probable, need review` : "in both sources",
      filter: { reconciliation_status: ["matched", "probable_match"] },
    },
    { label: "CRM only", value: stats.crm_only, hint: "no calendar invite found", filter: { reconciliation_status: ["crm_only"] } },
    {
      label: "Calendar only",
      value: stats.calendar_only,
      hint: "no CRM record found",
      filter: { reconciliation_status: ["calendar_only"] },
    },
    { label: "With conflicts", value: stats.with_conflicts, hint: "sources disagree", filter: { has_conflicts: true }, tone: "alert" },
    { label: "Needs review", value: stats.requiring_review, hint: "human decision needed", filter: { requires_review: true }, tone: "warn" },
    {
      label: "Potential duplicates",
      value: stats.potential_duplicate_meetings,
      hint: `${stats.potential_duplicate_pairs} same-source pair(s)`,
      filter: { potential_duplicate: true },
      tone: "warn",
    },
  ];
}

export function StatsBar({ stats, onSelect }: { stats: Statistics; onSelect: (filter: MeetingFilters) => void }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
      {metrics(stats).map((metric) => {
        const accent =
          metric.tone === "alert" && metric.value
            ? "text-rose-700"
            : metric.tone === "warn" && metric.value
              ? "text-amber-700"
              : "text-slate-900";
        return (
          <button
            key={metric.label}
            type="button"
            onClick={() => onSelect(metric.filter)}
            className="rounded-lg border border-slate-200 bg-white p-3 text-left shadow-sm transition hover:border-indigo-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
            title={`Show: ${metric.label}`}
          >
            <p className="text-xs font-medium text-slate-500">{metric.label}</p>
            <p className={`mt-1 text-2xl font-semibold tabular-nums ${accent}`}>{metric.value}</p>
            <p className="mt-0.5 truncate text-xs text-slate-400">{metric.hint}</p>
          </button>
        );
      })}
    </div>
  );
}
