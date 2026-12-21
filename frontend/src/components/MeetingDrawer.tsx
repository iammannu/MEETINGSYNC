import { AlertTriangle, ChevronRight, Copy, Repeat, X } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { useApi } from "../hooks/useApi";
import { api } from "../services/api";
import type { UnifiedMeeting } from "../types/api";
import { formatDate, formatTime } from "../utils/format";
import { ReconciliationBadge, SeverityBadge, SourceBadge, StatusBadge } from "./Badges";
import { FieldComparison } from "./detail/FieldComparison";
import { MatchEvidence } from "./detail/MatchEvidence";
import { ErrorState, LoadingState } from "./States";

interface Props {
  meetingId: string;
  timeZone: string;
  onClose: () => void;
  onNavigate: (id: string) => void;
}

export function MeetingDrawer({ meetingId, timeZone, onClose, onNavigate }: Props) {
  const { data, error, loading } = useApi((signal) => api.meeting(meetingId, signal), meetingId);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-30 flex justify-end" role="dialog" aria-modal="true" aria-label="Meeting details">
      <button type="button" aria-label="Close details" className="absolute inset-0 bg-slate-900/20" onClick={onClose} />
      <aside className="relative flex h-full w-full max-w-4xl flex-col overflow-hidden bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Meeting details</p>
          <button type="button" onClick={onClose} className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Close">
            <X size={18} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto">
          {loading && !data && <LoadingState label="Loading meeting…" />}
          {error && <ErrorState message={error} />}
          {data && <MeetingDetail meeting={data} timeZone={timeZone} onNavigate={onNavigate} />}
        </div>
      </aside>
    </div>
  );
}

function Section({ title, children, subtitle }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <section className="border-b border-slate-100 px-5 py-4">
      <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
      {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

function MeetingDetail({ meeting, timeZone, onNavigate }: { meeting: UnifiedMeeting; timeZone: string; onNavigate: (id: string) => void }) {
  const isMatch = meeting.match !== null;
  const attendees = meeting.fields.find((f) => f.field === "attendees")?.value;

  return (
    <div>
      <header className="space-y-2 border-b border-slate-100 px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <ReconciliationBadge status={meeting.reconciliation_status} />
          <StatusBadge status={meeting.status} />
          {meeting.sources.map((s) => (
            <SourceBadge key={s.source_id} source={s.source} id={s.source_id} />
          ))}
        </div>
        <h2 className="text-lg font-semibold text-slate-900">{meeting.title ?? "Untitled meeting"}</h2>
        <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
          <Detail label="When">
            {formatDate(meeting.start ?? meeting.meeting_date, timeZone)} ·{" "}
            {meeting.time_known ? formatTime(meeting.start, timeZone, true) : "time unknown"}
            {meeting.end && ` – ${formatTime(meeting.end, timeZone)}`}
          </Detail>
          <Detail label="Client">
            {[meeting.client_name, meeting.client_company].filter(Boolean).join(", ") || "—"}
          </Detail>
          <Detail label="Owner">{meeting.relationship_owner ?? "—"}</Detail>
          <Detail label="Organizer">{meeting.organizer ?? "—"}</Detail>
          <Detail label="Location">{meeting.location ?? "—"}</Detail>
          <Detail label="Attendees">{Array.isArray(attendees) && attendees.length ? attendees.join(", ") : "—"}</Detail>
        </dl>
        <p className="font-mono text-[11px] text-slate-400">Unified ID {meeting.id}</p>
      </header>

      {meeting.requires_review && (
        <div className="mx-5 my-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="flex items-center gap-1.5 font-medium">
            <AlertTriangle size={15} aria-hidden /> Needs review
          </p>
          <ul className="mt-1.5 list-disc space-y-1 pl-5">
            {meeting.review_reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      )}

      {isMatch && meeting.match && (
        <Section
          title="Why these records were matched"
          subtitle="Heuristic score out of 100 from independent signals. It's a ranking aid, not a probability."
        >
          <MatchEvidence evaluation={meeting.match} />
        </Section>
      )}

      {!isMatch && (
        <Section
          title={meeting.reconciliation_status === "ambiguous" ? "Competing candidates (not merged)" : "Why this record stands alone"}
          subtitle={
            meeting.reconciliation_status === "ambiguous"
              ? "More than one candidate scored within the ambiguity margin. A person should choose."
              : meeting.competing_candidates.length
                ? "The closest candidate from the other source, and why it wasn't accepted."
                : "No record in the other source falls on the same date."
          }
        >
          <div className="space-y-6">
            {meeting.competing_candidates.map((c) => (
              <MatchEvidence key={`${c.crm_id}-${c.calendar_id}`} evaluation={c} />
            ))}
          </div>
        </Section>
      )}

      <Section
        title="Field-by-field comparison"
        subtitle="Original values from each source, the value shown, where it came from, and why. Conflicts are highlighted."
      >
        <FieldComparison fields={meeting.fields} timeZone={timeZone} />
      </Section>

      {isMatch && meeting.competing_candidates.length > 0 && (
        <Section title="Other candidates considered" subtitle="Plausible pairings that lost to the selected match.">
          <div className="space-y-6">
            {meeting.competing_candidates.map((c) => (
              <MatchEvidence key={`${c.crm_id}-${c.calendar_id}`} evaluation={c} />
            ))}
          </div>
        </Section>
      )}

      {meeting.duplicate_flags.length > 0 && (
        <Section title="Potential same-source duplicate" subtitle="Both records are kept. Nothing was merged or deleted.">
          {meeting.duplicate_flags.map((flag) => (
            <div key={flag.duplicate_of.source_id} className="rounded-lg border border-orange-200 bg-orange-50/60 p-3 text-sm">
              <p className="flex items-center gap-1.5 font-medium text-orange-900">
                <Copy size={14} aria-hidden /> {flag.record.source_id} may duplicate {flag.duplicate_of.source_id}
                <span className="font-normal text-orange-800">(similarity {Math.round(flag.score)})</span>
              </p>
              <p className="mt-1 text-orange-900">{flag.explanation}</p>
              <p className="mt-1 text-xs text-orange-800">Evidence: {flag.reasons.join("; ")}.</p>
              <button
                type="button"
                onClick={() => onNavigate(flag.other_meeting_id)}
                className="mt-2 inline-flex items-center gap-0.5 text-xs font-medium text-indigo-700 hover:underline"
              >
                Open {flag.duplicate_of.source_id} <ChevronRight size={13} aria-hidden />
              </button>
            </div>
          ))}
        </Section>
      )}

      {meeting.recurring_series && (
        <Section title="Recurring series">
          <p className="flex items-start gap-1.5 text-sm text-slate-700">
            <Repeat size={14} className="mt-0.5 shrink-0" aria-hidden /> {meeting.recurring_series.explanation}
          </p>
        </Section>
      )}

      <Section title="Data quality" subtitle="Issues found while ingesting the member records.">
        {meeting.data_quality.length === 0 ? (
          <p className="text-sm text-slate-500">No issues.</p>
        ) : (
          <ul className="space-y-2">
            {meeting.data_quality.map((issue, index) => (
              <li key={`${issue.code}-${index}`} className="flex items-start gap-2 text-sm">
                <SeverityBadge severity={issue.severity} />
                <span className="text-slate-700">
                  <span className="font-medium">
                    {issue.source_id} · {issue.field}
                  </span>
                  : {issue.message}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Raw source records" subtitle="Exactly as received. Never modified.">
        <details className="group">
          <summary className="cursor-pointer text-sm font-medium text-indigo-700">Show raw JSON</summary>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {(["crm", "calendar"] as const).map((source) => (
              <div key={source}>
                <p className="mb-1 text-xs font-semibold uppercase text-slate-500">{source}</p>
                <pre className="max-h-80 overflow-auto rounded-md bg-slate-900 p-3 text-xs leading-relaxed text-slate-100">
                  {meeting.raw_records[source] ? JSON.stringify(meeting.raw_records[source], null, 2) : "No record from this source."}
                </pre>
              </div>
            ))}
          </div>
        </details>
      </Section>
    </div>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex gap-2">
      <dt className="w-20 shrink-0 text-slate-500">{label}</dt>
      <dd className="text-slate-800">{children}</dd>
    </div>
  );
}
