import { AlertTriangle, CalendarDays, Copy, Database, Eye, Repeat } from "lucide-react";
import type { ReactNode } from "react";
import type { Comparison, ReconciliationStatus, Severity, SourceName } from "../types/api";
import { RECONCILIATION_LABELS, capitalize } from "../utils/format";

function Pill({ className, children, title }: { className: string; children: ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${className}`}
    >
      {children}
    </span>
  );
}

export function SourceBadge({ source, id }: { source: SourceName; id?: string }) {
  const isCrm = source === "crm";
  return (
    <Pill
      className={isCrm ? "bg-indigo-50 text-indigo-700 ring-indigo-200" : "bg-teal-50 text-teal-700 ring-teal-200"}
      title={id ? `${isCrm ? "CRM" : "Calendar"} record ${id}` : undefined}
    >
      {isCrm ? <Database size={12} aria-hidden /> : <CalendarDays size={12} aria-hidden />}
      {id ?? (isCrm ? "CRM" : "Calendar")}
    </Pill>
  );
}

const RECON_STYLES: Record<ReconciliationStatus, string> = {
  matched: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  probable_match: "bg-amber-50 text-amber-800 ring-amber-200",
  ambiguous: "bg-orange-50 text-orange-800 ring-orange-200",
  crm_only: "bg-slate-50 text-slate-700 ring-slate-200",
  calendar_only: "bg-slate-50 text-slate-700 ring-slate-200",
};

export function ReconciliationBadge({ status }: { status: ReconciliationStatus }) {
  return <Pill className={RECON_STYLES[status]}>{RECONCILIATION_LABELS[status]}</Pill>;
}

export function StatusBadge({ status }: { status: string | null }) {
  const cancelled = status === "cancelled";
  return (
    <Pill
      className={
        cancelled ? "bg-rose-50 text-rose-700 ring-rose-200 line-through decoration-rose-400" : "bg-white text-slate-700 ring-slate-200"
      }
    >
      {capitalize(status)}
    </Pill>
  );
}

const COMPARISON_STYLES: Record<Comparison, string> = {
  agree: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  compatible: "bg-sky-50 text-sky-700 ring-sky-200",
  conflict: "bg-rose-50 text-rose-700 ring-rose-200",
  crm_only: "bg-slate-50 text-slate-600 ring-slate-200",
  calendar_only: "bg-slate-50 text-slate-600 ring-slate-200",
  missing: "bg-slate-50 text-slate-400 ring-slate-200",
};

export function ComparisonBadge({ comparison, severity }: { comparison: Comparison; severity?: string | null }) {
  const label = comparison === "conflict" && severity ? `${capitalize(severity)} conflict` : capitalize(comparison);
  return <Pill className={COMPARISON_STYLES[comparison]}>{label}</Pill>;
}

const SEVERITY_STYLES: Record<Severity, string> = {
  error: "bg-rose-50 text-rose-700 ring-rose-200",
  warning: "bg-amber-50 text-amber-800 ring-amber-200",
  info: "bg-slate-50 text-slate-600 ring-slate-200",
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  return <Pill className={SEVERITY_STYLES[severity]}>{capitalize(severity)}</Pill>;
}

export function FlagBadges({
  hasConflicts,
  requiresReview,
  potentialDuplicate,
  isRecurring,
}: {
  hasConflicts: boolean;
  requiresReview: boolean;
  potentialDuplicate: boolean;
  isRecurring: boolean;
}) {
  return (
    <div className="flex flex-wrap gap-1">
      {hasConflicts && (
        <Pill className="bg-rose-50 text-rose-700 ring-rose-200">
          <AlertTriangle size={12} aria-hidden /> Conflict
        </Pill>
      )}
      {requiresReview && (
        <Pill className="bg-amber-50 text-amber-800 ring-amber-200">
          <Eye size={12} aria-hidden /> Review
        </Pill>
      )}
      {potentialDuplicate && (
        <Pill className="bg-orange-50 text-orange-800 ring-orange-200">
          <Copy size={12} aria-hidden /> Duplicate?
        </Pill>
      )}
      {isRecurring && (
        <Pill className="bg-slate-50 text-slate-600 ring-slate-200">
          <Repeat size={12} aria-hidden /> Recurring
        </Pill>
      )}
    </div>
  );
}

export function ScoreBar({ score }: { score: number }) {
  const color = score >= 70 ? "bg-emerald-500" : score >= 45 ? "bg-amber-500" : "bg-slate-400";
  return (
    <div className="flex items-center gap-2" title={`Heuristic match score ${score} / 100 (not a probability)`}>
      <div className="h-1.5 w-14 overflow-hidden rounded-full bg-slate-200">
        <div className={`h-full ${color}`} style={{ width: `${Math.min(100, score)}%` }} />
      </div>
      <span className="tabular-nums text-xs font-medium text-slate-700">{Math.round(score)}</span>
    </div>
  );
}
