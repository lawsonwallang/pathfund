import { describe, expect, it } from "vitest";
import { filterMajors, majorLabel, UNDECIDED, UNDECIDED_LABEL } from "./majors";

const MAJORS = ["biology", "computer engineering", "computer science", "nursing"];

describe("filterMajors", () => {
  it("keeps majors containing the query, in any case, with Undecided first", () => {
    expect(filterMajors(MAJORS, "COMPUTER")).toEqual([
      UNDECIDED,
      "computer engineering",
      "computer science",
    ]);
    expect(filterMajors(MAJORS, "sci")).toEqual([UNDECIDED, "computer science"]);
  });

  it("lists everything for an empty query and only Undecided for no match", () => {
    expect(filterMajors(MAJORS, "  ")).toEqual([UNDECIDED, ...MAJORS]);
    expect(filterMajors(MAJORS, "astronomy")).toEqual([UNDECIDED]);
  });

  it("leaves out a major already picked in the other slot", () => {
    expect(filterMajors(MAJORS, "computer", { exclude: ["computer science"] })).toEqual([
      UNDECIDED,
      "computer engineering",
    ]);
  });

  it("can leave Undecided out (the second picker)", () => {
    expect(filterMajors(MAJORS, "nurs", { withUndecided: false })).toEqual(["nursing"]);
    expect(filterMajors(MAJORS, "astronomy", { withUndecided: false })).toEqual([]);
  });
});

describe("majorLabel", () => {
  it("shows Undecided's label and majors as they are", () => {
    expect(majorLabel(UNDECIDED)).toBe(UNDECIDED_LABEL);
    expect(majorLabel("nursing")).toBe("nursing");
  });
});
