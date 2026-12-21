import { useEffect, useState } from "react";
import { FilterBar } from "../components/FilterBar";
import { MeetingTable } from "../components/MeetingTable";
import { StatsBar } from "../components/StatsBar";
import { EmptyState, ErrorState, LoadingState } from "../components/States";
import { useApi, useDebouncedValue } from "../hooks/useApi";
import { api } from "../services/api";
import type { MeetingFilters, Statistics } from "../types/api";

interface Props {
  stats: Statistics;
  presetFilters: MeetingFilters;
  title: string;
  description: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
}

export function MeetingsPage({ stats, presetFilters, title, description, selectedId, onSelect }: Props) {
  const [filters, setFilters] = useState<MeetingFilters>(presetFilters);
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search);

  // Switching views (all meetings or review queue) resets to that view's preset filters.
  useEffect(() => setFilters(presetFilters), [presetFilters]);

  const query: MeetingFilters = { ...filters, q: debouncedSearch.trim() || undefined };
  const { data, error, loading } = useApi((signal) => api.meetings(query, signal), JSON.stringify(query));

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">{description}</p>
      </div>

      <StatsBar
        stats={stats}
        onSelect={(filter) => {
          setSearch("");
          setFilters(filter);
        }}
      />

      <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-200 p-4">
          <FilterBar filters={filters} search={search} onSearchChange={setSearch} onChange={setFilters} />
        </div>
        {error && <ErrorState message={error} />}
        {!error && loading && !data && <LoadingState label="Loading meetings…" />}
        {!error && data && data.total === 0 && (
          <EmptyState
            title={stats.total_meetings === 0 ? "No meetings ingested" : "No meetings match these filters"}
            hint={stats.total_meetings === 0 ? "Check that both data files are present." : "Try clearing a filter or search term."}
          />
        )}
        {!error && data && data.total > 0 && (
          <>
            <p className="px-4 pt-3 text-xs text-slate-500" aria-live="polite">
              Showing {data.total} of {stats.total_meetings} meetings · times in {stats.timezone}
            </p>
            <MeetingTable meetings={data.items} timeZone={stats.timezone} selectedId={selectedId} onSelect={onSelect} />
          </>
        )}
      </div>
    </div>
  );
}
