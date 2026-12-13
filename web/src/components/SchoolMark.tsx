import Image from "next/image";
import type { SourceInfo } from "@/lib/schools";

// Logos and initials share one square: same size, radius and 1px border, so rows line up.
const BOX = { 20: "size-5 rounded-[5px]", 24: "size-6 rounded-md" } as const;
// Initials stay one mono size per mark size; four letters get slightly smaller type to fit.
const INITIALS = {
  20: { short: "text-[8px]", long: "text-[6.5px]" },
  24: { short: "text-[9px]", long: "text-[7.5px]" },
} as const;

/** The square mark for a source. A logo sits on a light tile in both themes (dark logos
 * would vanish on the dark background), gray until the row is hovered, slightly dimmed
 * in dark mode. Without a logo, the source's initials in mono. Decorative: the source
 * name is always written next to it. */
export function SchoolMark({ info, size }: { info: SourceInfo; size: 20 | 24 }) {
  const box = `${BOX[size]} flex shrink-0 items-center justify-center overflow-hidden border border-line`;
  if (info.logo) {
    return (
      <span aria-hidden="true" className={`${box} bg-white p-px dark:opacity-85`}>
        <Image
          src={`/logos/${info.logo}`}
          alt=""
          width={size}
          height={size}
          unoptimized
          className="size-full object-contain grayscale transition group-hover:grayscale-0"
        />
      </span>
    );
  }
  const type = info.initials.length > 3 ? INITIALS[size].long : INITIALS[size].short;
  return (
    <span
      aria-hidden="true"
      className={`${box} bg-chip font-mono leading-none font-semibold tracking-tight text-muted ${type}`}
    >
      {info.initials}
    </span>
  );
}
