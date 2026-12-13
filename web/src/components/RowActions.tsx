"use client";

import type { ScholarshipResult } from "@/lib/api";
import { buildIcs, icsFileName } from "@/lib/ics";

function downloadIcs(result: ScholarshipResult, deadline: string) {
  const url = result.apply_url ?? result.url;
  const text = buildIcs({ key: result.key, name: result.name, deadline, url }, new Date());
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/calendar;charset=utf-8" }));
  link.download = icsFileName(result.name);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 0); // after the browser has started the download
}

/** "Apply on portal" (the official page, new tab) and "Add to calendar" (an .ics download). */
export function RowActions({ result }: { result: ScholarshipResult }) {
  const { deadline } = result;
  return (
    <div className="flex flex-wrap gap-3">
      <a
        href={result.apply_url ?? result.url}
        target="_blank"
        rel="noopener noreferrer"
        className="flex min-h-11 items-center rounded-full bg-fg px-5 text-sm font-medium text-bg"
      >
        Apply on portal <span aria-hidden="true">&nbsp;↗</span>
        <span className="sr-only"> (opens in a new tab)</span>
      </a>
      {deadline && (
        <button
          type="button"
          onClick={() => downloadIcs(result, deadline)}
          className="min-h-11 rounded-full border border-line px-5 text-sm hover:border-fg"
        >
          Add to calendar
        </button>
      )}
    </div>
  );
}
