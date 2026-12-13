// The non-result states of the matches list: loading, API down, and nothing to show.

/** Gray placeholder rows while matches load. */
export function LoadingSkeleton() {
  return (
    <div role="status" aria-live="polite">
      <span className="sr-only">Loading matches</span>
      <ul aria-hidden="true" className="border-y border-line">
        {[0, 1, 2, 3].map((row) => (
          <li key={row} className="flex flex-col gap-2 border-t border-line py-5 first:border-t-0">
            <div className="h-4 w-2/3 animate-pulse rounded bg-chip" />
            <div className="h-3 w-1/3 animate-pulse rounded bg-chip" />
            <div className="flex gap-1.5">
              <div className="h-5 w-24 animate-pulse rounded-full bg-chip" />
              <div className="h-5 w-32 animate-pulse rounded-full bg-chip" />
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The API couldn't be reached or its database is down. */
export function ErrorState({ onRetry }: { onRetry: () => void }) {
  return (
    <div role="alert" className="border-y border-line py-10">
      <p className="font-semibold">Can&apos;t reach Pathfund right now.</p>
      <p className="mt-1 text-sm text-muted">
        The matching service is down or unreachable. Your profile is still here, so you can try
        again in a minute.
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-4 min-h-11 rounded-full border border-line px-5 text-sm hover:border-fg"
      >
        Try again
      </button>
    </div>
  );
}

/** A tab or a whole result list with nothing in it: a title and one line of why. */
export function EmptyState({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-y border-line py-10">
      <p className="font-semibold">{title}</p>
      <p className="mt-1 text-sm text-muted">{children}</p>
    </div>
  );
}
