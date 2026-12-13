/** A small gray mono label, used for profile details and "why you match" reasons. */
export function Chip({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-block rounded-[11px] bg-chip px-2.5 py-0.5 font-mono text-xs text-muted">
      {children}
    </span>
  );
}
