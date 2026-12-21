// Mirrors the FastAPI response schemas (backend/app/models). See http://localhost:8000/docs.

export type SourceName = "crm" | "calendar";

export type ReconciliationStatus = "matched" | "probable_match" | "ambiguous" | "crm_only" | "calendar_only";

export type Comparison = "agree" | "compatible" | "conflict" | "crm_only" | "calendar_only" | "missing";

export type Severity = "info" | "warning" | "error";

export type SignalOutcome = "support" | "contradict" | "neutral" | "missing";

export interface SourceRef {
  source: SourceName;
  source_id: string;
}

export interface MeetingSummary {
  id: string;
  title: string | null;
  client_name: string | null;
  client_company: string | null;
  relationship_owner: string | null;
  organizer: string | null;
  meeting_date: string | null;
  start: string | null;
  end: string | null;
  time_known: boolean;
  location: string | null;
  status: string | null;
  sources: SourceRef[];
  reconciliation_status: ReconciliationStatus;
  match_score: number | null;
  has_conflicts: boolean;
  conflict_fields: string[];
  requires_review: boolean;
  review_reasons: string[];
  potential_duplicate: boolean;
  is_recurring: boolean;
  data_quality_warnings: number;
}

export interface MeetingListResponse {
  total: number;
  items: MeetingSummary[];
}

export interface FeatureContribution {
  feature: string;
  label: string;
  points: number;
  max_points: number;
  outcome: SignalOutcome;
  detail: string;
}

export interface MatchEvaluation {
  crm_id: string;
  calendar_id: string;
  score: number;
  decision: "high_confidence" | "needs_review" | "ambiguous" | "below_threshold";
  contributions: FeatureContribution[];
  supporting: string[];
  contradicting: string[];
  missing: string[];
  explanation: string;
}

export type FieldValue = string | number | boolean | string[] | null;

export interface FieldProvenance {
  field: string;
  label: string;
  value: FieldValue;
  selected_source: SourceName | "both" | null;
  crm_value: FieldValue;
  calendar_value: FieldValue;
  crm_original: FieldValue;
  calendar_original: FieldValue;
  comparison: Comparison;
  severity: "minor" | "significant" | null;
  reason: string;
  normalization_notes: string[];
}

export interface DataQualityIssue {
  source: SourceName;
  source_id: string;
  field: string;
  severity: Severity;
  code: string;
  message: string;
  original_value: FieldValue;
  normalized_value: FieldValue;
}

export interface DuplicateFlag {
  record: SourceRef;
  duplicate_of: SourceRef;
  other_meeting_id: string;
  score: number;
  reasons: string[];
  explanation: string;
}

export interface RecurringSeries {
  series_key: string;
  occurrence_ids: string[];
  explanation: string;
}

export interface UnifiedMeeting extends Omit<MeetingSummary, "match_score" | "potential_duplicate" | "is_recurring" | "data_quality_warnings"> {
  meeting_format: string | null;
  match: MatchEvaluation | null;
  competing_candidates: MatchEvaluation[];
  fields: FieldProvenance[];
  data_quality: DataQualityIssue[];
  duplicate_flags: DuplicateFlag[];
  recurring_series: RecurringSeries | null;
  raw_records: { crm: Record<string, unknown> | null; calendar: Record<string, unknown> | null };
}

export interface Statistics {
  total_meetings: number;
  matched: number;
  probable_matches: number;
  ambiguous: number;
  crm_only: number;
  calendar_only: number;
  with_conflicts: number;
  requiring_review: number;
  potential_duplicate_meetings: number;
  potential_duplicate_pairs: number;
  recurring_series: number;
  source_records: { crm: number; calendar: number; total: number };
  source_records_accounted_for: number;
  data_quality_issues: Record<Severity, number>;
  timezone: string;
  internal_domains: string[];
}

export interface DataQualityItem extends DataQualityIssue {
  meeting_id: string | null;
}

export interface DataQualityResponse {
  total: number;
  by_severity: Record<Severity, number>;
  items: DataQualityItem[];
}

export interface MeetingFilters {
  q?: string;
  date_from?: string;
  date_to?: string;
  source?: SourceName;
  reconciliation_status?: ReconciliationStatus[];
  has_conflicts?: boolean;
  requires_review?: boolean;
  potential_duplicate?: boolean;
}
