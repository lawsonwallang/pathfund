// The profile form and how it maps onto the API's StudentProfile. The form keeps a
// little more than the API needs (the year, for the "junior" chip; "school not
// listed"); only toStudentProfile's output is ever sent.

import type { StudentProfile } from "./api";
import { SCHOOL_LIST, schoolShort } from "./schools";

export const YEARS = ["freshman", "sophomore", "junior", "senior", "graduate"] as const;
export type Year = (typeof YEARS)[number];

/** The school select's "My school isn't listed": searched with no school. */
export const NOT_LISTED = "not-listed";

/** StudentProfile.majors is a list; the form offers up to this many. */
export const MAX_MAJORS = 2;

export interface ProfileForm {
  school: string; // a canonical name from SCHOOL_LIST, NOT_LISTED, or "" (not set)
  majors: string[]; // canonical majors from GET /majors; [] = undecided or not set
  year: Year | "";
  gpa: string;
  texasResident: boolean;
}

export const EMPTY_FORM: ProfileForm = {
  school: "",
  majors: [],
  year: "",
  gpa: "",
  texasResident: false,
};

const GPA_MAX = 5; // the API accepts 0-5 (some schools use a 5-point scale)

/** The GPA as a number, null when blank, or "invalid" when it isn't a number from 0 to 5. */
export function parseGpa(text: string): number | null | "invalid" {
  const trimmed = text.trim();
  if (trimmed === "") return null;
  if (!/^\d+(\.\d+)?$/.test(trimmed)) return "invalid";
  const gpa = Number(trimmed);
  return gpa <= GPA_MAX ? gpa : "invalid";
}

function isListedSchool(school: string): boolean {
  return SCHOOL_LIST.some((listed) => listed.name === school);
}

/** The request body for POST /match. Year becomes the API's level; Texas resident becomes state "TX". */
export function toStudentProfile(form: ProfileForm): StudentProfile {
  const gpa = parseGpa(form.gpa);
  return {
    school: isListedSchool(form.school) ? form.school : null,
    majors: [...new Set(form.majors)].slice(0, MAX_MAJORS),
    level: form.year === "" ? null : form.year === "graduate" ? "graduate" : "undergraduate",
    gpa: typeof gpa === "number" ? gpa : null,
    state: form.texasResident ? "TX" : null,
  };
}

/** The profile as short lowercase chips, e.g. ["uh", "computer science", "junior", "gpa 3.5", "tx resident"]. */
export function profileChips(form: ProfileForm): string[] {
  const gpa = parseGpa(form.gpa);
  const school =
    form.school === NOT_LISTED ? "school not listed" : form.school && schoolShort(form.school);
  return [
    school,
    ...form.majors,
    form.year,
    typeof gpa === "number" ? `gpa ${gpa}` : "",
    form.texasResident ? "tx resident" : "",
  ].filter((chip) => chip !== "");
}

/** A stored form (JSON text) read back, or null if it is missing or not a valid form. */
export function parseStoredForm(raw: string | null): ProfileForm | null {
  if (raw === null) return null;
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return null;
  }
  return isProfileForm(value) ? value : null;
}

function isProfileForm(value: unknown): value is ProfileForm {
  if (typeof value !== "object" || value === null) return false;
  const form = value as Record<string, unknown>;
  return (
    typeof form.school === "string" &&
    (form.school === "" || form.school === NOT_LISTED || isListedSchool(form.school)) &&
    Array.isArray(form.majors) &&
    form.majors.length <= MAX_MAJORS &&
    form.majors.every((major) => typeof major === "string") &&
    typeof form.gpa === "string" &&
    typeof form.texasResident === "boolean" &&
    (form.year === "" || YEARS.includes(form.year as Year))
  );
}
