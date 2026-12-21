import type {
  DataQualityResponse,
  MeetingFilters,
  MeetingListResponse,
  Statistics,
  UnifiedMeeting,
} from "../types/api";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { signal, headers: { Accept: "application/json" } });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiError("Cannot reach the MeetingSync API. Is the backend running on port 8000?", 0);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : `Request failed (${response.status}).`;
    throw new ApiError(detail, response.status);
  }
  return (await response.json()) as T;
}

function toQuery(filters: MeetingFilters): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value === undefined || value === "" || value === null) continue;
    if (Array.isArray(value)) value.forEach((v) => params.append(key, v));
    else params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

export const api = {
  meetings: (filters: MeetingFilters, signal?: AbortSignal) =>
    getJson<MeetingListResponse>(`/api/meetings${toQuery(filters)}`, signal),
  meeting: (id: string, signal?: AbortSignal) =>
    getJson<UnifiedMeeting>(`/api/meetings/${encodeURIComponent(id)}`, signal),
  statistics: (signal?: AbortSignal) => getJson<Statistics>("/api/statistics", signal),
  dataQuality: (signal?: AbortSignal) => getJson<DataQualityResponse>("/api/data-quality", signal),
};
