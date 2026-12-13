import { describe, expect, it } from "vitest";
import { buildIcs, escapeText, foldLine, icsFileName } from "./ics";

const EVENT = {
  key: "uhf:https://sample.example.com/opportunities/1",
  name: "Sample: Award 1, Engineering; Spring",
  deadline: "2026-12-31",
  url: "https://sample.example.com/opportunities/1/apply",
};
const NOW = new Date(Date.UTC(2026, 11, 12, 18, 5, 9, 123));

describe("buildIcs", () => {
  const ics = buildIcs(EVENT, NOW);
  const unfolded = ics.replace(/\r\n /g, "");

  it("is one all-day event on the deadline, ending the next day", () => {
    expect(unfolded).toContain("DTSTART;VALUE=DATE:20261231\r\n");
    expect(unfolded).toContain("DTEND;VALUE=DATE:20270101\r\n");
    expect(unfolded).toContain("DTSTAMP:20261212T180509Z\r\n");
    expect(ics.startsWith("BEGIN:VCALENDAR\r\n")).toBe(true);
    expect(ics.endsWith("END:VCALENDAR\r\n")).toBe(true);
  });

  it("escapes the name and links the portal", () => {
    expect(unfolded).toContain("SUMMARY:Deadline: Sample: Award 1\\, Engineering\\; Spring\r\n");
    expect(unfolded).toContain(`URL:${EVENT.url}\r\n`);
  });

  it("uses CRLF line endings only and keeps every line within 75 octets", () => {
    expect(ics.replace(/\r\n/g, "")).not.toMatch(/[\r\n]/);
    for (const line of ics.split("\r\n")) {
      expect(new TextEncoder().encode(line).length).toBeLessThanOrEqual(75);
    }
  });
});

describe("helpers", () => {
  it("escapes backslashes, separators and newlines", () => {
    expect(escapeText("a\\b;c,d\ne")).toBe("a\\\\b\\;c\\,d\\ne");
  });

  it("folds long lines without splitting a multi-byte character", () => {
    const folded = foldLine(`SUMMARY:${"é".repeat(60)}`);
    expect(folded.replace(/\r\n /g, "")).toBe(`SUMMARY:${"é".repeat(60)}`);
    for (const line of folded.split("\r\n")) {
      expect(new TextEncoder().encode(line).length).toBeLessThanOrEqual(75);
    }
  });

  it("makes a safe file name", () => {
    expect(icsFileName("Sample: Award #1 (Spring)")).toBe("sample-award-1-spring-deadline.ics");
    expect(icsFileName("!!!")).toBe("scholarship-deadline.ics");
  });
});
