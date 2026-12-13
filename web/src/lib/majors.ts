// Choices for the major picker: "Undecided / not listed" first, then the API's
// canonical majors that contain what the student typed.

/** The picker's "Undecided / not listed" choice. It sends no majors. */
export const UNDECIDED = "undecided";
export const UNDECIDED_LABEL = "Undecided / not listed";

/** The text a choice shows. */
export function majorLabel(value: string): string {
  return value === UNDECIDED ? UNDECIDED_LABEL : value;
}

/** Choices whose label contains the query (any case), with Undecided first when
 * `withUndecided` (only the first picker: Undecided means no majors at all).
 * `exclude` drops majors already picked in another slot. */
export function filterMajors(
  majors: string[],
  query: string,
  { exclude = [], withUndecided = true }: { exclude?: string[]; withUndecided?: boolean } = {},
): string[] {
  const needle = query.trim().toLowerCase();
  const matches = majors.filter(
    (major) => !exclude.includes(major) && major.toLowerCase().includes(needle),
  );
  return withUndecided ? [UNDECIDED, ...matches] : matches;
}
