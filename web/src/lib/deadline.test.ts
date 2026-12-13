import { describe, expect, it } from "vitest";
import { daysLabel, daysSpoken, daysUntil, isUrgent, shortDate } from "./deadline";

const TODAY = new Date(2026, 11, 12, 23, 30); // Dec 12, late evening local time

describe("daysUntil", () => {
  it("counts calendar days from today's local date", () => {
    expect(daysUntil("2026-12-20", TODAY)).toBe(8);
    expect(daysUntil("2026-12-12", TODAY)).toBe(0);
    expect(daysUntil("2026-12-13", TODAY)).toBe(1);
    expect(daysUntil("2026-12-11", TODAY)).toBe(-1);
  });

  it("crosses months, years and the DST change", () => {
    expect(daysUntil("2027-01-01", TODAY)).toBe(20);
    expect(daysUntil("2027-03-15", new Date(2027, 2, 1))).toBe(14);
  });
});

describe("labels", () => {
  it("formats the date and the days left", () => {
    expect(shortDate("2026-12-20")).toBe("Dec 20");
    expect(daysLabel(8)).toBe("8d");
    expect(daysLabel(0)).toBe("today");
  });

  it("spells days out for screen readers", () => {
    expect(daysSpoken(0)).toBe("due today");
    expect(daysSpoken(1)).toBe("1 day left");
    expect(daysSpoken(8)).toBe("8 days left");
  });
});

describe("isUrgent", () => {
  it("is urgent at 14 days or fewer", () => {
    expect(isUrgent(14)).toBe(true);
    expect(isUrgent(0)).toBe(true);
    expect(isUrgent(15)).toBe(false);
  });
});
