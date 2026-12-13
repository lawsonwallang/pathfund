"use client";

import { useHealth } from "@/hooks/useHealth";

const UPDATED_DATE = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" });

/** "409 scholarships · 4 sources · updated Dec 12", all from GET /health. */
function DataLine() {
  const health = useHealth();
  if (health.status !== "done") return null;
  const { active_scholarships, sources, last_updated } = health.data;
  const parts = [
    `${active_scholarships} scholarships`,
    `${sources} ${sources === 1 ? "source" : "sources"}`,
    ...(last_updated ? [`updated ${UPDATED_DATE.format(new Date(last_updated))}`] : []),
  ];
  return <DotLine parts={parts} />;
}

/** Parts joined with " · ", each kept whole when the line wraps. */
function DotLine({ parts }: { parts: string[] }) {
  return (
    <p className="flex flex-wrap gap-x-2">
      {parts.map((part, index) => (
        <span key={part} className="whitespace-nowrap">
          {index > 0 && <span aria-hidden="true">· </span>}
          {part}
        </span>
      ))}
    </p>
  );
}

/** Data counts from the API and the privacy line. */
export function Footer() {
  return (
    <footer className="mt-16 flex flex-col gap-1 border-t border-line py-8 font-mono text-xs text-muted">
      <DataLine />
      <DotLine parts={["no account", "no ads", "profile never stored"]} />
    </footer>
  );
}
