// The universities Pathfund covers and how each source is shown. A source is the part
// of a scholarship key before the first ":" (the ids in data/sources.json). Logos are
// files in public/logos/; each one's origin and license is recorded in its README.

export interface School {
  name: string; // the canonical name /match compares against (validation's alias table)
  short: string; // the profile chip
}

/** The universities whose own portals Pathfund reads, for the profile's school select. */
export const SCHOOLS = {
  uh: { name: "University of Houston", short: "uh" },
  uhd: { name: "University of Houston-Downtown", short: "uhd" },
  pvamu: { name: "Prairie View A&M University", short: "pvamu" },
  tsu: { name: "Texas Southern University", short: "tsu" },
  txstate: { name: "Texas State University", short: "txst" },
  utsa: { name: "The University of Texas at San Antonio", short: "utsa" },
  shsu: { name: "Sam Houston State University", short: "shsu" },
  twu: { name: "Texas Woman's University", short: "twu" },
  utexas: { name: "The University of Texas at Austin", short: "ut austin" },
} satisfies Record<string, School>;

type SchoolId = keyof typeof SCHOOLS;

export const SCHOOL_LIST: School[] = Object.values(SCHOOLS);

export interface SourceInfo {
  label: string; // shown in muted next to the mark
  initials: string; // the mark's fallback, 1-4 characters
  logo: string | null; // file name in public/logos/, or null for initials
  school: SchoolId | null; // the university whose own portal this is; null for national/state/foundations
  kind: "school portal" | "foundation" | "national" | "state";
}

function portal(
  label: string,
  initials: string,
  school: SchoolId,
  logo: string | null = null,
): SourceInfo {
  return { label, initials, logo, school, kind: "school portal" };
}

function other(label: string, initials: string, kind: SourceInfo["kind"]): SourceInfo {
  return { label, initials, logo: null, school: null, kind };
}

export const SOURCES: Record<string, SourceInfo> = {
  uhf: portal("UH Foundation", "UH", "uh", "uh.svg"),
  uh: portal("University of Houston", "UH", "uh", "uh.svg"),
  "uh-cs": portal("UH Computer Science", "UH", "uh", "uh.svg"),
  uhd: portal("UH-Downtown", "UHD", "uhd", "uhd.svg"),
  pvamu: portal("Prairie View A&M", "PV", "pvamu"), // logo is non-free on Wikipedia, not on Commons
  tsu: portal("Texas Southern", "TSU", "tsu", "tsu.svg"),
  txstate: portal("Texas State", "TXST", "txstate"), // logo is non-free on Wikipedia, not on Commons
  utsa: portal("UT San Antonio", "UTSA", "utsa", "utsa.svg"),
  shsu: portal("Sam Houston State", "SHSU", "shsu", "shsu.svg"),
  twu: portal("Texas Woman's", "TWU", "twu", "twu.png"),
  utexas: portal("UT Austin", "UT", "utexas", "utexas.svg"),
  tmcf: other("Thurgood Marshall College Fund", "TM", "national"), // no logo on its Wikipedia page
  ghcf: other("Greater Houston Community Foundation", "GH", "foundation"),
  rodeohouston: other("RodeoHouston", "RH", "foundation"),
  thecb: other("Texas Higher Education Coordinating Board", "TX", "state"),
};

/** Display info for a source id; an unknown id shows as itself. */
export function sourceInfo(source: string): SourceInfo {
  return SOURCES[source] ?? other(source, source.slice(0, 3).toUpperCase(), "school portal");
}

/** The chip text for a school's canonical name ("University of Houston" -> "uh"). */
export function schoolShort(name: string): string {
  return SCHOOL_LIST.find((school) => school.name === name)?.short ?? name.toLowerCase();
}

/** Canonical names of the schools with at least one live listing from their own portal(s),
 * from /health's per-source counts (a source with none is absent there). */
export function schoolsWithListings(liveBySource: Record<string, number>): Set<string> {
  return new Set(
    Object.entries(SOURCES).flatMap(([source, { school }]) =>
      school !== null && (liveBySource[source] ?? 0) > 0 ? [SCHOOLS[school].name] : [],
    ),
  );
}
