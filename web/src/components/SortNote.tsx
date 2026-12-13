import type { Sort } from "@/lib/api";

const LABELS: Record<Sort, string> = { deadline: "deadline", relevance: "best match" };

/** "sorted by deadline · best match": the current order and a button for the other one. */
export function SortNote({ sort, onChange }: { sort: Sort; onChange: (sort: Sort) => void }) {
  const other: Sort = sort === "deadline" ? "relevance" : "deadline";
  return (
    <p className="flex flex-wrap items-center gap-x-2 font-mono text-xs text-muted">
      <span>sorted by {LABELS[sort]}</span>
      <span aria-hidden="true">·</span>
      <button
        type="button"
        onClick={() => onChange(other)}
        className="min-h-11 underline underline-offset-4 hover:text-fg"
      >
        sort by {LABELS[other]}
      </button>
    </p>
  );
}
