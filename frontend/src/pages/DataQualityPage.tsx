import { useState } from "react";
import { SeverityBadge, SourceBadge } from "../components/Badges";
import { EmptyState, ErrorState, LoadingState } from "../components/States";
import { useApi } from "../hooks/useApi";
import { api } from "../services/api";
import type { Severity } from "../types/api";

const SEVERITIES: Severity[] = ["error", "warning", "info"];

export function DataQualityPage({ onSelect }: { onSelect: (id: string) => void }) {
  const { data, error, loading } = useApi((signal) => api.dataQuality(signal), "data-quality");
  const [severity, setSeverity] = useState<Severity | "all">("all");

  if (error) return <ErrorState message={error} />;
  if (loading || !data) return <LoadingState label="Loading data quality report…" />;

  const items = severity === "all" ? data.items : data.items.filter((i) => i.severity === severity);

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Data quality</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          Every issue found while ingesting the source files. <strong>Warnings</strong> are values that were recovered or
          interpreted and should be confirmed. <strong>Info</strong> covers missing optional data and harmless format
          differences. No record was dropped.
        </p>
      </div>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by severity">
        {(["all", ...SEVERITIES] as const).map((s) => (
          <button
            key={s}
            type="button"
            onClick={() => setSeverity(s)}
            aria-pressed={severity === s}
            className={`rounded-md border px-3 py-1.5 text-sm ${
              severity === s ? "border-indigo-600 bg-indigo-600 text-white" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            {s === "all" ? `All (${data.total})` : `${s[0].toUpperCase()}${s.slice(1)} (${data.by_severity[s]})`}
          </button>
        ))}
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
        {items.length === 0 ? (
          <EmptyState title="No issues at this severity" />
        ) : (
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th scope="col" className="px-4 py-2.5">Severity</th>
                <th scope="col" className="px-4 py-2.5">Record</th>
                <th scope="col" className="px-4 py-2.5">Field</th>
                <th scope="col" className="px-4 py-2.5">Issue</th>
                <th scope="col" className="px-4 py-2.5">Original → normalized</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((issue, index) => (
                <tr key={`${issue.source_id}-${issue.code}-${index}`} className="align-top">
                  <td className="px-4 py-2.5">
                    <SeverityBadge severity={issue.severity} />
                  </td>
                  <td className="px-4 py-2.5">
                    {issue.meeting_id ? (
                      <button type="button" onClick={() => onSelect(issue.meeting_id!)} className="hover:opacity-80" title="Open meeting">
                        <SourceBadge source={issue.source} id={issue.source_id} />
                      </button>
                    ) : (
                      <SourceBadge source={issue.source} id={issue.source_id} />
                    )}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs text-slate-600">{issue.field}</td>
                  <td className="px-4 py-2.5 text-slate-700">{issue.message}</td>
                  <td className="px-4 py-2.5 font-mono text-xs text-slate-500">
                    {issue.original_value !== null ? JSON.stringify(issue.original_value) : "—"}
                    {issue.normalized_value !== null && ` → ${JSON.stringify(issue.normalized_value)}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
