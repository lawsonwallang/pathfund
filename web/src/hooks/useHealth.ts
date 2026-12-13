"use client";

import { fetchHealth, type Health } from "@/lib/api";
import { useRequest, type RequestState } from "./useRequest";

// One GET /health per page load, shared by everything that shows its numbers.
let shared: Promise<Health> | null = null;

function loadHealth(): Promise<Health> {
  shared ??= fetchHealth(new AbortController().signal).catch((error: unknown) => {
    shared = null; // a failure isn't remembered, so a later mount can try again
    throw error;
  });
  return shared;
}

/** The API's /health answer (counts and last update), fetched once and shared. */
export function useHealth(): RequestState<Health> {
  return useRequest("health", loadHealth)[0];
}
