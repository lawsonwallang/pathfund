"use client";

import { useId } from "react";
import { useHealth } from "@/hooks/useHealth";
import { NOT_LISTED } from "@/lib/profile";
import { SCHOOL_LIST, schoolsWithListings } from "@/lib/schools";

/** The school select: the universities Pathfund reads, or "My school isn't listed"
 * (which searches with no school, after one honest line about coverage). A school whose
 * portals have no live listings yet (per /health) says "(coming soon)"; if /health
 * can't be read, no school is marked either way. */
export function SchoolSelect({
  value,
  onChange,
}: {
  value: string;
  onChange: (school: string) => void;
}) {
  const id = useId();
  const health = useHealth();
  const live = health.status === "done" ? schoolsWithListings(health.data.live_by_source) : null;
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        School
      </label>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-describedby={value === NOT_LISTED ? `${id}-note` : undefined}
        className="min-h-11 w-full rounded-lg border border-line bg-bg px-3 text-[15px]"
      >
        <option value="">Not set</option>
        {SCHOOL_LIST.map((school) => (
          <option key={school.name} value={school.name}>
            {school.name}
            {live && !live.has(school.name) ? " (coming soon)" : ""}
          </option>
        ))}
        <option value={NOT_LISTED}>My school isn&apos;t listed</option>
      </select>
      {value === NOT_LISTED && (
        <p id={`${id}-note`} className="text-sm text-muted">
          We cover {SCHOOL_LIST.length} Texas universities plus national HBCU awards (TMCF), and
          more are coming. You&apos;ll still see statewide and national scholarships.
        </p>
      )}
    </div>
  );
}
