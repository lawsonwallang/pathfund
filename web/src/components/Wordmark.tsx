import Link from "next/link";

/** The small "pathfund" wordmark with its curved path icon; links home. */
export function Wordmark() {
  return (
    <Link
      href="/"
      className="flex min-h-11 items-center gap-2 text-[15px] font-semibold tracking-tight"
    >
      <svg
        aria-hidden="true"
        width="18"
        height="18"
        viewBox="0 0 18 18"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      >
        <path d="M3 15c0-5 4-5 6-8s2-4 6-4" />
        <circle cx="3" cy="15" r="1.5" fill="currentColor" stroke="none" />
        <circle cx="15" cy="3" r="1.5" fill="currentColor" stroke="none" />
      </svg>
      pathfund
    </Link>
  );
}
