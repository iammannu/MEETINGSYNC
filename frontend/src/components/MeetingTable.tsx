import type { MeetingSummary } from "../types/api";
import { formatDate, formatTime } from "../utils/format";
import { FlagBadges, ReconciliationBadge, ScoreBar, SourceBadge, StatusBadge } from "./Badges";

// Only the CRM records a client. With no CRM record the client is unknown (see attendees in the detail view).
function clientLabel(m: MeetingSummary): string {
  if (m.client_name) return m.client_name;
  if (m.client_company) return "—";
  return m.sources.some((s) => s.source === "crm") ? "Internal" : "Not in calendar data";
}

interface Props {
  meetings: MeetingSummary[];
  timeZone: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
}

export function MeetingTable({ meetings, timeZone, selectedId, onSelect }: Props) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
          <tr>
            <th scope="col" className="px-4 py-2.5">Meeting</th>
            <th scope="col" className="px-4 py-2.5">Client</th>
            <th scope="col" className="px-4 py-2.5">When</th>
            <th scope="col" className="px-4 py-2.5">Owner / organizer</th>
            <th scope="col" className="px-4 py-2.5">Sources</th>
            <th scope="col" className="px-4 py-2.5">Match</th>
            <th scope="col" className="px-4 py-2.5">Status</th>
            <th scope="col" className="px-4 py-2.5">Flags</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 bg-white">
          {meetings.map((m) => (
            <tr
              key={m.id}
              onClick={() => onSelect(m.id)}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onSelect(m.id))}
              tabIndex={0}
              aria-selected={selectedId === m.id}
              className={`cursor-pointer align-top outline-none hover:bg-indigo-50/40 focus-visible:bg-indigo-50 ${
                selectedId === m.id ? "bg-indigo-50/70" : ""
              }`}
            >
              <td className="max-w-[16rem] px-4 py-3">
                <p className="font-medium text-slate-900">{m.title ?? "Untitled"}</p>
                {m.location && <p className="mt-0.5 truncate text-xs text-slate-500">{m.location}</p>}
              </td>
              <td className="px-4 py-3">
                <p className="text-slate-800">{clientLabel(m)}</p>
                {m.client_company && <p className="text-xs text-slate-500">{m.client_company}</p>}
              </td>
              <td className="whitespace-nowrap px-4 py-3">
                <p className="text-slate-800">{formatDate(m.start ?? m.meeting_date, timeZone)}</p>
                <p className={`text-xs ${m.time_known ? "text-slate-500" : "italic text-amber-700"}`}>
                  {m.time_known ? formatTime(m.start, timeZone) : "Time unknown"}
                  {m.end && ` – ${formatTime(m.end, timeZone)}`}
                </p>
              </td>
              <td className="px-4 py-3 text-slate-700">
                <p>{m.relationship_owner ?? "—"}</p>
                {m.organizer && <p className="text-xs text-slate-500">{m.organizer}</p>}
              </td>
              <td className="px-4 py-3">
                <div className="flex flex-col items-start gap-1">
                  {m.sources.map((s) => (
                    <SourceBadge key={s.source_id} source={s.source} id={s.source_id} />
                  ))}
                </div>
              </td>
              <td className="px-4 py-3">
                <div className="flex flex-col items-start gap-1.5">
                  <ReconciliationBadge status={m.reconciliation_status} />
                  {m.match_score !== null && <ScoreBar score={m.match_score} />}
                </div>
              </td>
              <td className="px-4 py-3">
                <StatusBadge status={m.status} />
              </td>
              <td className="px-4 py-3">
                <FlagBadges
                  hasConflicts={m.has_conflicts}
                  requiresReview={m.requires_review}
                  potentialDuplicate={m.potential_duplicate}
                  isRecurring={m.is_recurring}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
