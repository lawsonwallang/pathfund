"use client";

// The profile lives in this tab's sessionStorage only: it is gone when the tab
// closes, never sent to a server except in POST /match, and never logged.

import { useCallback, useMemo, useSyncExternalStore } from "react";
import { parseStoredForm, type ProfileForm } from "@/lib/profile";

const STORAGE_KEY = "pathfund.profile";
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function readStored(): string | null {
  return window.sessionStorage.getItem(STORAGE_KEY);
}

function serverSnapshot(): undefined {
  return undefined; // not known until the page runs in the browser
}

/** The saved profile form (null: none yet; ready is false until the browser has been read) and a saver. */
export function useStoredProfile(): {
  ready: boolean;
  form: ProfileForm | null;
  save: (form: ProfileForm) => void;
} {
  const raw = useSyncExternalStore(subscribe, readStored, serverSnapshot);
  const form = useMemo(() => (raw === undefined ? null : parseStoredForm(raw)), [raw]);
  const save = useCallback((next: ProfileForm) => {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    listeners.forEach((listener) => listener());
  }, []);
  return { ready: raw !== undefined, form, save };
}
