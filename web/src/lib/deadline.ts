// Deadlines arrive as "YYYY-MM-DD" (a calendar date, no time zone). Days left are
// counted on the client from the student's own calendar date.

/** A deadline this many days away or fewer is shown in the urgent color. */
export const URGENT_DAYS = 14;

const MS_PER_DAY = 24 * 60 * 60 * 1000;

const SHORT_DATE = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

function parseDate(deadline: string): number {
  const [year, month, day] = deadline.split("-").map(Number);
  return Date.UTC(year ?? NaN, (month ?? NaN) - 1, day ?? NaN);
}

/** Whole days from today's local date to the deadline (0 = due today, negative = past). */
export function daysUntil(deadline: string, today: Date): number {
  const start = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((parseDate(deadline) - start) / MS_PER_DAY);
}

/** "Dec 20" for "2026-12-20". */
export function shortDate(deadline: string): string {
  return SHORT_DATE.format(parseDate(deadline));
}

/** The compact days-left label: "today", or "8d". */
export function daysLabel(days: number): string {
  return days === 0 ? "today" : `${days}d`;
}

/** The same, for screen readers: "due today", "1 day left", "8 days left". */
export function daysSpoken(days: number): string {
  if (days === 0) return "due today";
  return days === 1 ? "1 day left" : `${days} days left`;
}

/** True when the deadline is close enough to show in the urgent color. */
export function isUrgent(days: number): boolean {
  return days <= URGENT_DAYS;
}
