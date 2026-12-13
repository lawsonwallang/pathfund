import { describe, expect, it } from "vitest";
import {
  EMPTY_FORM,
  NOT_LISTED,
  parseGpa,
  parseStoredForm,
  profileChips,
  toStudentProfile,
  type ProfileForm,
} from "./profile";

const FORM: ProfileForm = {
  school: "University of Houston",
  majors: ["computer science"],
  year: "junior",
  gpa: "3.5",
  texasResident: true,
};

describe("toStudentProfile", () => {
  it("maps the form onto the API's fields", () => {
    expect(toStudentProfile(FORM)).toEqual({
      school: "University of Houston",
      majors: ["computer science"],
      level: "undergraduate",
      gpa: 3.5,
      state: "TX",
    });
  });

  it("turns each undergraduate year into undergraduate, and graduate into graduate", () => {
    for (const year of ["freshman", "sophomore", "junior", "senior"] as const) {
      expect(toStudentProfile({ ...FORM, year }).level).toBe("undergraduate");
    }
    expect(toStudentProfile({ ...FORM, year: "graduate" }).level).toBe("graduate");
  });

  it("sends blanks as null or an empty list, never as empty strings", () => {
    expect(toStudentProfile(EMPTY_FORM)).toEqual({
      school: null,
      majors: [],
      level: null,
      gpa: null,
      state: null,
    });
  });

  it("searches with no school when the student's school isn't listed", () => {
    expect(toStudentProfile({ ...FORM, school: NOT_LISTED }).school).toBeNull();
  });

  it("sends up to two distinct majors", () => {
    const majors = ["nursing", "biology", "nursing", "chemistry"];
    expect(toStudentProfile({ ...FORM, majors }).majors).toEqual(["nursing", "biology"]);
  });

  it("sends only fields the API accepts (year and 'not listed' stay in the browser)", () => {
    expect(Object.keys(toStudentProfile(FORM)).sort()).toEqual([
      "gpa",
      "level",
      "majors",
      "school",
      "state",
    ]);
  });
});

describe("parseGpa", () => {
  it("accepts 0 to 5 and blank", () => {
    expect(parseGpa("3.5")).toBe(3.5);
    expect(parseGpa(" 4 ")).toBe(4);
    expect(parseGpa("0")).toBe(0);
    expect(parseGpa("5.0")).toBe(5);
    expect(parseGpa("")).toBeNull();
  });

  it("refuses anything else", () => {
    for (const text of ["5.1", "-1", "abc", "3,5", "1e1", "Infinity"]) {
      expect(parseGpa(text)).toBe("invalid");
    }
  });
});

describe("profileChips", () => {
  it("shows filled fields as short lowercase chips", () => {
    expect(profileChips({ ...FORM, majors: ["computer science", "mathematics"] })).toEqual([
      "uh",
      "computer science",
      "mathematics",
      "junior",
      "gpa 3.5",
      "tx resident",
    ]);
    expect(profileChips({ ...EMPTY_FORM, school: NOT_LISTED })).toEqual(["school not listed"]);
    expect(profileChips(EMPTY_FORM)).toEqual([]);
  });
});

describe("parseStoredForm", () => {
  it("reads back a saved form", () => {
    expect(parseStoredForm(JSON.stringify(FORM))).toEqual(FORM);
    const notListed = { ...FORM, school: NOT_LISTED };
    expect(parseStoredForm(JSON.stringify(notListed))).toEqual(notListed);
  });

  it("ignores missing, broken, outdated or wrongly shaped values", () => {
    expect(parseStoredForm(null)).toBeNull();
    expect(parseStoredForm("{not json")).toBeNull();
    expect(parseStoredForm(JSON.stringify({ ...FORM, year: "fifth" }))).toBeNull();
    expect(parseStoredForm(JSON.stringify({ ...FORM, school: "Rice University" }))).toBeNull();
    expect(parseStoredForm(JSON.stringify({ ...FORM, majors: ["a", "b", "c"] }))).toBeNull();
    // the first version's shape: free-text school and a single "major"
    const firstVersion = {
      school: "UH",
      major: "CS",
      year: "junior",
      gpa: "3.5",
      texasResident: true,
    };
    expect(parseStoredForm(JSON.stringify(firstVersion))).toBeNull();
  });
});
