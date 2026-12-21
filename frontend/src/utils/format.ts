import type { FieldValue, ReconciliationStatus } from "../types/api";

// Meeting times are shown in the reconciliation timezone the API reports, not the browser's zone, so
// every user sees the same wall-clock time the sources describe.
export function formatDate(iso: string | null, timeZone: string): string {
  if (!iso) return "Unknown date";
  const date = iso.length === 10 ? new Date(`${iso}T12:00:00Z`) : new Date(iso);
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: iso.length === 10 ? "UTC" : timeZone,
  }).format(date);
}

export function formatTime(iso: string | null, timeZone: string, withZone = false): string {
  if (!iso) return "Time unknown";
  return new Intl.DateTimeFormat("en-US", {
    hour: "numeric",
    minute: "2-digit",
    timeZone,
    ...(withZone ? { timeZoneName: "short" } : {}),
  }).format(new Date(iso));
}

const ISO_DATETIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

export function formatValue(value: FieldValue, timeZone: string): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string" && ISO_DATETIME.test(value)) {
    return `${formatDate(value, timeZone)}, ${formatTime(value, timeZone, true)}`;
  }
  return String(value).replace(/_/g, " ");
}

export const RECONCILIATION_LABELS: Record<ReconciliationStatus, string> = {
  matched: "Matched",
  probable_match: "Probable match",
  ambiguous: "Ambiguous",
  crm_only: "CRM only",
  calendar_only: "Calendar only",
};

export function capitalize(text: string | null): string {
  if (!text) return "—";
  return text.charAt(0).toUpperCase() + text.slice(1).replace(/_/g, " ");
}
