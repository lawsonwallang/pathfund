import { describe, expect, it } from "vitest";
import { schoolsWithListings, sourceInfo } from "./schools";

describe("schoolsWithListings", () => {
  it("counts a school when any of its own portals has a live listing", () => {
    // uh-cs belongs to UH; tmcf is national and makes no school "live"
    expect(schoolsWithListings({ "uh-cs": 3, pvamu: 0, tmcf: 40 })).toEqual(
      new Set(["University of Houston"]),
    );
  });

  it("treats a source missing from the counts as having none", () => {
    expect(schoolsWithListings({})).toEqual(new Set());
    expect(schoolsWithListings({ unknown: 5 })).toEqual(new Set());
  });
});

describe("sourceInfo", () => {
  it("shares the UH logo across UH's sources and falls back to initials", () => {
    expect(sourceInfo("uh-cs").logo).toBe("uh.svg");
    expect(sourceInfo("pvamu").logo).toBe("pvamu.png");
    expect(sourceInfo("tmcf").logo).toBe("tmcf.png");
    expect(sourceInfo("ghcf")).toMatchObject({ logo: null, initials: "GH" });
    expect(sourceInfo("newsource")).toMatchObject({ label: "newsource", initials: "NEW" });
  });
});
