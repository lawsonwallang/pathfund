import type { Metadata } from "next";
import { SchoolMark } from "@/components/SchoolMark";
import { SOURCES } from "@/lib/schools";

export const metadata: Metadata = { title: "sources · pathfund" };

/** The portals Pathfund reads, from the same map that labels each result. */
export default function SourcesPage() {
  return (
    <article className="flex flex-col gap-6 pt-14 pb-8 sm:pt-20">
      <h1 className="text-[32px] leading-[1.1] font-semibold tracking-[-0.03em] sm:text-[44px]">
        Sources
      </h1>
      <p className="text-muted">
        Every listing comes from a school&apos;s own scholarship portal or a public foundation page,
        read politely (robots.txt respected, slow requests). Nothing is sponsored or paid for. Not
        every portal below has listings loaded yet; the footer shows how many currently do.
      </p>
      <ul className="border-y border-line">
        {Object.entries(SOURCES).map(([id, info]) => (
          <li
            key={id}
            className="flex min-h-12 items-center gap-3 border-t border-line py-3 first:border-t-0"
          >
            <SchoolMark info={info} size={24} />
            <span className="flex-1 text-[15px]">{info.label}</span>
            <span className="font-mono text-xs text-muted">{info.kind}</span>
          </li>
        ))}
      </ul>
    </article>
  );
}
