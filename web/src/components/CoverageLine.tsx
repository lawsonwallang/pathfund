"use client";

import { useHealth } from "@/hooks/useHealth";

/** "409 live scholarships from 4 official portals. Takes 30 seconds." from GET /health;
 * nothing at all while loading or if /health fails (never a made-up number). */
export function CoverageLine() {
  const health = useHealth();
  if (health.status !== "done") return null;
  const { active_scholarships, sources } = health.data;
  return (
    <p className="-mt-3 text-sm text-muted">
      {active_scholarships} live scholarships from {sources} official{" "}
      {sources === 1 ? "portal" : "portals"}. Takes 30 seconds.
    </p>
  );
}
