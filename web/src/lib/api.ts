// The only code that talks to the Pathfund API. Every shape comes from api-types.ts,
// which is generated from the API's /openapi.json (npm run gen:api); never hand-write them.
//
// Privacy: the student's profile is sent only in the POST /match body. It is never
// logged, put in a URL, or sent anywhere else.

import type { components, operations } from "./api-types";

export type StudentProfile = components["schemas"]["StudentProfile"];
export type MatchResponse = components["schemas"]["MatchResponse"];
export type ScholarshipResult = components["schemas"]["ScholarshipResult"];
export type Health = components["schemas"]["Health"];
type Majors = components["schemas"]["Majors"];
export type Sort = NonNullable<
  NonNullable<operations["match_match_post"]["parameters"]["query"]>["sort"]
>;

/** The most results /match returns in one call (the API's own limit). */
export const MATCH_LIMIT = 50;

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** The API answered with an error status (e.g. 503 when its database is down). */
export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`Pathfund API answered ${status}`);
  }
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { ...init, cache: "no-store" });
  if (!response.ok) throw new ApiError(response.status);
  return (await response.json()) as T;
}

/** Scholarships the student is eligible for, sorted by deadline or by best match. */
export function fetchMatches(
  profile: StudentProfile,
  sort: Sort,
  signal: AbortSignal,
): Promise<MatchResponse> {
  const query = new URLSearchParams({ limit: String(MATCH_LIMIT), sort });
  return request<MatchResponse>(`/match?${query}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(profile),
    signal,
  });
}

/** The canonical majors a profile can choose from (validation's alias table). */
export async function fetchMajors(signal: AbortSignal): Promise<string[]> {
  return (await request<Majors>("/majors", { signal })).majors;
}

/** Service status: scholarship and source counts and when the data was last loaded. */
export function fetchHealth(signal: AbortSignal): Promise<Health> {
  return request<Health>("/health", { signal });
}

/** The source id of a scholarship key ("pvamu:https://..." -> "pvamu"). */
export function sourceOf(key: string): string {
  return key.slice(0, key.indexOf(":"));
}
