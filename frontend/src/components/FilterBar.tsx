import { Search, X } from "lucide-react";
import type { MeetingFilters, ReconciliationStatus, SourceName } from "../types/api";
import { RECONCILIATION_LABELS } from "../utils/format";

interface Props {
  filters: MeetingFilters;
  search: string;
  onSearchChange: (value: string) => void;
  onChange: (filters: MeetingFilters) => void;
}

const inputClass =
  "rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800 shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500";

export function FilterBar({ filters, search, onSearchChange, onChange }: Props) {
  const status = filters.reconciliation_status?.length === 1 ? filters.reconciliation_status[0] : "";
  const active = Boolean(
    search ||
      filters.date_from ||
      filters.date_to ||
      filters.source ||
      filters.reconciliation_status?.length ||
      filters.has_conflicts ||
      filters.requires_review ||
      filters.potential_duplicate,
  );

  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="relative min-w-[14rem] flex-1">
        <span className="sr-only">Search meetings</span>
        <Search size={15} className="pointer-events-none absolute left-2.5 top-2.5 text-slate-400" aria-hidden />
        <input
          type="search"
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          placeholder="Search title, client, person, location or record ID…"
          className={`${inputClass} w-full pl-8`}
        />
      </label>

      <label className="flex flex-col gap-1 text-xs font-medium text-slate-500">
        Reconciliation
        <select
          className={inputClass}
          value={status}
          onChange={(e) =>
            onChange({
              ...filters,
              reconciliation_status: e.target.value ? [e.target.value as ReconciliationStatus] : undefined,
            })
          }
        >
          <option value="">All outcomes</option>
          {(Object.keys(RECONCILIATION_LABELS) as ReconciliationStatus[]).map((key) => (
            <option key={key} value={key}>
              {RECONCILIATION_LABELS[key]}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1 text-xs font-medium text-slate-500">
        Contains source
        <select
          className={inputClass}
          value={filters.source ?? ""}
          onChange={(e) => onChange({ ...filters, source: (e.target.value || undefined) as SourceName | undefined })}
        >
          <option value="">Any</option>
          <option value="crm">CRM</option>
          <option value="calendar">Calendar</option>
        </select>
      </label>

      <label className="flex flex-col gap-1 text-xs font-medium text-slate-500">
        From
        <input
          type="date"
          className={inputClass}
          value={filters.date_from ?? ""}
          onChange={(e) => onChange({ ...filters, date_from: e.target.value || undefined })}
        />
      </label>
      <label className="flex flex-col gap-1 text-xs font-medium text-slate-500">
        To
        <input
          type="date"
          className={inputClass}
          value={filters.date_to ?? ""}
          onChange={(e) => onChange({ ...filters, date_to: e.target.value || undefined })}
        />
      </label>

      <div className="flex items-center gap-4 pb-1.5 text-sm text-slate-700">
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            checked={Boolean(filters.has_conflicts)}
            onChange={(e) => onChange({ ...filters, has_conflicts: e.target.checked || undefined })}
          />
          Conflicts
        </label>
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            checked={Boolean(filters.requires_review)}
            onChange={(e) => onChange({ ...filters, requires_review: e.target.checked || undefined })}
          />
          Needs review
        </label>
      </div>

      {active && (
        <button
          type="button"
          onClick={() => {
            onSearchChange("");
            onChange({});
          }}
          className="mb-0.5 inline-flex items-center gap-1 rounded-md px-2 py-1.5 text-sm text-slate-600 hover:bg-slate-100"
        >
          <X size={14} aria-hidden /> Clear
        </button>
      )}
    </div>
  );
}
