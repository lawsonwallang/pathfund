"use client";

import { useState } from "react";
import type { MatchResponse, ScholarshipResult, Sort } from "@/lib/api";
import { AnyMajorToggle } from "./AnyMajorToggle";
import { ResultRow } from "./ResultRow";
import { SortNote } from "./SortNote";
import { EmptyState } from "./states";
import { TabSwitch, type Tab } from "./TabSwitch";

type TabId = "open" | "check" | "reopening";

const PANEL_ID = "match-panel";
const THIN_RESULTS = 5; // fewer eligible matches than this: say the data is still thin

/** Open = no check-first notes; Check first = at least one. */
function splitByNotes(results: ScholarshipResult[]) {
  return {
    open: results.filter((r) => r.check_eligibility.length === 0),
    check: results.filter((r) => r.check_eligibility.length > 0),
  };
}

function TabContent({
  tab,
  rows,
  today,
  anyMajorOnly,
}: {
  tab: TabId;
  rows: ScholarshipResult[];
  today: Date;
  anyMajorOnly: boolean;
}) {
  if (tab === "reopening") {
    // The API only returns open awards; closed or recurring ones aren't tracked yet.
    return (
      <EmptyState title="Back in March.">
        School portals are between cycles. Pathfund doesn&apos;t track closed or recurring awards
        yet, so these will show here once their portals reopen and list them again.
      </EmptyState>
    );
  }
  if (rows.length === 0 && anyMajorOnly) {
    return (
      <EmptyState title="None open to any major here.">
        Every match in this tab is limited to certain majors. Turn off &ldquo;only open to any
        major&rdquo; to see them.
      </EmptyState>
    );
  }
  if (rows.length === 0) {
    return tab === "open" ? (
      <EmptyState title="Nothing without conditions.">
        Every match has something to check before you apply. See Check first.
      </EmptyState>
    ) : (
      <EmptyState title="Nothing to check.">
        All your matches are under Open, with no extra conditions to confirm.
      </EmptyState>
    );
  }
  return (
    <ul className="border-y border-line">
      {rows.map((result) => (
        <ResultRow key={result.key} result={result} today={today} />
      ))}
    </ul>
  );
}

/** The tabs, the sort note and the result list for one /match response. */
export function Results({
  data,
  school,
  onSort,
}: {
  data: MatchResponse;
  school: string;
  onSort: (sort: Sort) => void;
}) {
  const [tab, setTab] = useState<TabId>("open");
  const [anyMajorOnly, setAnyMajorOnly] = useState(false);
  const today = new Date();
  const shown = anyMajorOnly ? data.results.filter((r) => r.open_to_all_majors) : data.results;
  const { open, check } = splitByNotes(shown);

  if (data.results.length === 0) {
    return (
      <EmptyState title="No matches yet.">
        {school ? `We don't have scholarships for ${school} that fit this profile yet. ` : ""}
        Pathfund only reads a few portals so far, so some schools have very few listings. Try
        leaving the major or school blank to see statewide and national awards.
      </EmptyState>
    );
  }

  const tabs: Tab<TabId>[] = [
    { id: "open", label: "Open", count: open.length },
    { id: "check", label: "Check first", count: check.length },
    { id: "reopening", label: "Reopening", count: null },
  ];
  const rows = tab === "open" ? open : check;

  return (
    <section aria-labelledby="matches-heading" className="flex flex-col gap-4">
      <h2 id="matches-heading" className="sr-only">
        Matches
      </h2>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <TabSwitch tabs={tabs} selected={tab} onSelect={setTab} panelId={PANEL_ID} />
        <SortNote sort={data.sort} onChange={onSort} />
      </div>
      <AnyMajorToggle on={anyMajorOnly} onChange={setAnyMajorOnly} />
      <p className="font-mono text-xs text-muted">
        {data.results.length < data.eligible_count
          ? `showing ${data.results.length} of ${data.eligible_count} you're eligible for`
          : `${data.eligible_count} you're eligible for`}
        {school &&
          data.eligible_count < THIN_RESULTS &&
          " · listings for your school are still thin"}
      </p>
      <div id={PANEL_ID} role="tabpanel" aria-labelledby={`tab-${tab}`}>
        <TabContent tab={tab} rows={rows} today={today} anyMajorOnly={anyMajorOnly} />
      </div>
    </section>
  );
}
