import { CalendarSync } from "lucide-react";
import { useCallback, useState } from "react";
import { MeetingDrawer } from "./components/MeetingDrawer";
import { ErrorState, LoadingState } from "./components/States";
import { useApi } from "./hooks/useApi";
import { DataQualityPage } from "./pages/DataQualityPage";
import { MeetingsPage } from "./pages/MeetingsPage";
import { api } from "./services/api";
import type { MeetingFilters } from "./types/api";

type View = "meetings" | "review" | "quality";

// Stable references, so switching views resets filters exactly once.
const ALL_FILTERS: MeetingFilters = {};
const REVIEW_FILTERS: MeetingFilters = { requires_review: true };

export default function App() {
  const [view, setView] = useState<View>("meetings");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const { data: stats, error, loading } = useApi((signal) => api.statistics(signal), "stats");
  const closeDrawer = useCallback(() => setSelectedId(null), []);

  const tabs: { id: View; label: string; count?: number }[] = [
    { id: "meetings", label: "All meetings", count: stats?.total_meetings },
    { id: "review", label: "Review queue", count: stats?.requiring_review },
    { id: "quality", label: "Data quality", count: stats ? stats.data_quality_issues.warning + stats.data_quality_issues.error : undefined },
  ];

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[90rem] flex-wrap items-center justify-between gap-3 px-6 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-800 text-white">
              <CalendarSync size={18} aria-hidden />
            </div>
            <div>
              <p className="text-base font-semibold leading-tight text-slate-900">MeetingSync</p>
              <p className="text-xs leading-tight text-slate-500">CRM + Calendar reconciliation</p>
            </div>
          </div>
          <nav className="flex gap-1" aria-label="Views">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setView(tab.id)}
                aria-current={view === tab.id ? "page" : undefined}
                className={`rounded-md px-3 py-1.5 text-sm font-medium ${
                  view === tab.id ? "bg-indigo-50 text-indigo-800" : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {tab.label}
                {tab.count !== undefined && (
                  <span className="ml-1.5 rounded-full bg-white px-1.5 text-xs tabular-nums text-slate-500 ring-1 ring-slate-200">
                    {tab.count}
                  </span>
                )}
              </button>
            ))}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-[90rem] px-6 py-6">
        {error && <ErrorState message={error} />}
        {!error && (loading || !stats) && <LoadingState label="Loading reconciliation results…" />}
        {stats && view === "meetings" && (
          <MeetingsPage
            stats={stats}
            presetFilters={ALL_FILTERS}
            title="Unified meetings"
            description={`${stats.source_records.crm} CRM records and ${stats.source_records.calendar} calendar events reconciled into ${stats.total_meetings} meetings. Select a meeting to see why its records were matched or kept apart, which source each value came from, and where the sources disagree.`}
            selectedId={selectedId}
            onSelect={setSelectedId}
          />
        )}
        {stats && view === "review" && (
          <MeetingsPage
            stats={stats}
            presetFilters={REVIEW_FILTERS}
            title="Review queue"
            description="Meetings that need a human decision: probable or ambiguous matches, significant conflicts between sources, possible duplicates, or values recovered from malformed data."
            selectedId={selectedId}
            onSelect={setSelectedId}
          />
        )}
        {stats && view === "quality" && <DataQualityPage onSelect={setSelectedId} />}
      </main>

      {selectedId && stats && (
        <MeetingDrawer meetingId={selectedId} timeZone={stats.timezone} onClose={closeDrawer} onNavigate={setSelectedId} />
      )}
    </div>
  );
}
