"use client";

import { useId, useState } from "react";
import { sourceOf, type ScholarshipResult } from "@/lib/api";
import { daysLabel, daysSpoken, daysUntil, isUrgent, shortDate } from "@/lib/deadline";
import { sourceInfo } from "@/lib/schools";
import { CheckFirstBox } from "./CheckFirstBox";
import { Chip } from "./Chip";
import { RowActions } from "./RowActions";
import { SchoolMark } from "./SchoolMark";

const AMOUNT = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
const MAX_AMOUNT_TEXT = 24; // longer amount text is prose; the portal has the details

/** "$1,000", or a short written amount like "varies", or nothing. */
function amountLabel(result: ScholarshipResult): string | null {
  if (result.amount !== null) return AMOUNT.format(result.amount);
  const text = result.amount_text?.trim();
  return text && text.length <= MAX_AMOUNT_TEXT ? text.toLowerCase() : null;
}

function Deadline({ deadline, today }: { deadline: string | null; today: Date }) {
  if (deadline === null) return <span className="text-muted">no deadline listed</span>;
  const days = daysUntil(deadline, today);
  return (
    <time dateTime={deadline} className={isUrgent(days) ? "text-urgent" : "text-muted"}>
      <span className="sr-only">Deadline </span>
      {shortDate(deadline)} · <span aria-hidden="true">{daysLabel(days)}</span>
      <span className="sr-only">{daysSpoken(days)}</span>
    </time>
  );
}

/** One match. The whole row toggles its details: check-first notes and the apply/calendar buttons. */
export function ResultRow({ result, today }: { result: ScholarshipResult; today: Date }) {
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const info = sourceInfo(sourceOf(result.key));
  const amount = amountLabel(result);

  return (
    <li className="group relative border-t border-line py-4 first:border-t-0">
      <div className="result-grid">
        <span className="hidden pt-0.5 [grid-area:mark] sm:block">
          <SchoolMark info={info} size={24} />
        </span>
        <h3 className="[grid-area:name]">
          {/* The button stretches over the whole row (after:inset-0), so tapping anywhere toggles it. */}
          <button
            type="button"
            aria-expanded={open}
            aria-controls={detailsId}
            onClick={() => setOpen((value) => !value)}
            className="text-left text-[15px] leading-snug font-semibold outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-fg"
          >
            {result.name}
          </button>
        </h3>
        <span className="font-mono text-[13px] [grid-area:deadline] sm:text-right">
          <Deadline deadline={result.deadline} today={today} />
        </span>
        <span className="flex items-center gap-2 text-sm text-muted [grid-area:source]">
          <span className="sm:hidden">
            <SchoolMark info={info} size={20} />
          </span>
          {info.label}
        </span>
        <span className="text-right font-mono text-[13px] [grid-area:amount]">
          {amount && (
            <>
              <span className="sr-only">Amount </span>
              {amount}
            </>
          )}
        </span>
        <ul aria-label="Why you match" className="mt-1.5 flex flex-wrap gap-1.5 [grid-area:chips]">
          {result.open_to_all_majors && (
            <li>
              <Chip>any major</Chip>
            </li>
          )}
          {result.why.map((reason) => (
            <li key={reason}>
              <Chip>{reason}</Chip>
            </li>
          ))}
        </ul>
      </div>
      <div id={detailsId} hidden={!open} className="relative z-10 mt-4 flex flex-col gap-4 sm:ml-9">
        {result.check_eligibility.length > 0 && <CheckFirstBox notes={result.check_eligibility} />}
        <RowActions result={result} />
      </div>
    </li>
  );
}
