"use client";

import { useCallback, useEffect, useEffectEvent, useState } from "react";

export type RequestState<T> =
  { status: "idle" } | { status: "loading" } | { status: "error" } | { status: "done"; data: T };

type Settled<T> = { id: string; ok: true; data: T } | { id: string; ok: false };

/** Runs load() whenever `key` changes (null: nothing to load), aborting the previous
 * request. Returns its state and a retry function that runs it again. */
export function useRequest<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
): [RequestState<T>, () => void] {
  const [attempt, setAttempt] = useState(0);
  const [settled, setSettled] = useState<Settled<T> | null>(null);
  const id = key === null ? null : `${attempt}:${key}`;

  // `key` identifies what load() fetches, so a new load function alone doesn't refetch.
  const start = useEffectEvent((signal: AbortSignal) => load(signal));

  useEffect(() => {
    if (id === null) return;
    const controller = new AbortController();
    start(controller.signal).then(
      (data) => setSettled({ id, ok: true, data }),
      () => {
        if (!controller.signal.aborted) setSettled({ id, ok: false });
      },
    );
    return () => controller.abort();
  }, [id]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  if (id === null) return [{ status: "idle" }, retry];
  if (settled?.id !== id) return [{ status: "loading" }, retry];
  return [settled.ok ? { status: "done", data: settled.data } : { status: "error" }, retry];
}
