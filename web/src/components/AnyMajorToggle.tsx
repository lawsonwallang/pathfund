/** The "only open to any major" switch; filters the loaded results on the client. */
export function AnyMajorToggle({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      onClick={() => onChange(!on)}
      className="flex min-h-11 items-center gap-2.5 self-start font-mono text-xs text-muted hover:text-fg"
    >
      <span
        aria-hidden="true"
        className={`flex h-5 w-9 items-center rounded-full border p-0.5 transition-colors ${
          on ? "border-fg bg-fg" : "border-line bg-chip"
        }`}
      >
        <span
          className={`size-3.5 rounded-full transition-transform ${
            on ? "translate-x-4 bg-bg" : "bg-muted"
          }`}
        />
      </span>
      only open to any major
    </button>
  );
}
