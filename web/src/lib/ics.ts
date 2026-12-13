// A one-event iCalendar file (RFC 5545) for a scholarship deadline: an all-day event
// on the deadline date with the portal link.

export interface DeadlineEvent {
  key: string;
  name: string;
  deadline: string; // YYYY-MM-DD
  url: string;
}

const MAX_LINE_OCTETS = 75;

/** Text escaped for an iCalendar value: backslash, semicolon, comma and newlines. */
export function escapeText(text: string): string {
  return text
    .replace(/\\/g, "\\\\")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,")
    .replace(/\r?\n/g, "\\n");
}

/** A content line folded to at most 75 octets per line, continuations starting with a space. */
export function foldLine(line: string): string {
  const encoder = new TextEncoder();
  const parts: string[] = [];
  let current = "";
  for (const char of line) {
    const limit = parts.length === 0 ? MAX_LINE_OCTETS : MAX_LINE_OCTETS - 1;
    if (encoder.encode(current + char).length > limit) {
      parts.push(current);
      current = "";
    }
    current += char;
  }
  parts.push(current);
  return parts.join("\r\n ");
}

function compactDate(isoDate: string): string {
  return isoDate.replaceAll("-", "");
}

function nextDay(isoDate: string): string {
  const [year, month, day] = isoDate.split("-").map(Number);
  return new Date(Date.UTC(year ?? NaN, (month ?? NaN) - 1, (day ?? NaN) + 1))
    .toISOString()
    .slice(0, 10);
}

function timestamp(now: Date): string {
  return now
    .toISOString()
    .replace(/[-:]/g, "")
    .replace(/\.\d{3}/, "");
}

/** The .ics file text for one deadline (lines end in CRLF, as the format requires). */
export function buildIcs(event: DeadlineEvent, now: Date): string {
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//pathfund//deadlines//EN",
    "CALSCALE:GREGORIAN",
    "BEGIN:VEVENT",
    `UID:${escapeText(event.key)}@pathfund`,
    `DTSTAMP:${timestamp(now)}`,
    `DTSTART;VALUE=DATE:${compactDate(event.deadline)}`,
    `DTEND;VALUE=DATE:${compactDate(nextDay(event.deadline))}`,
    `SUMMARY:${escapeText(`Deadline: ${event.name}`)}`,
    `DESCRIPTION:${escapeText(`Apply: ${event.url}`)}`,
    `URL:${event.url}`,
    "END:VEVENT",
    "END:VCALENDAR",
  ];
  return lines.map(foldLine).join("\r\n") + "\r\n";
}

/** A safe file name for the download, e.g. "sample-award-1-deadline.ics". */
export function icsFileName(name: string): string {
  const slug = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60);
  return `${slug || "scholarship"}-deadline.ics`;
}
