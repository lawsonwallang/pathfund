import type { Metadata } from "next";

export const metadata: Metadata = { title: "how it works · pathfund" };

const STEPS = [
  {
    title: "Read the portals",
    text: "Pathfund reads Texas universities' own scholarship portals and a few public foundation pages, slowly and within each site's robots.txt.",
  },
  {
    title: "Pull out who can apply",
    text: "A language model reads each listing and writes down its eligibility: school, level, major, GPA, location and anything else it states. Numbers it reports (amounts, GPAs, deadlines) must appear in the listing's own text, and awards only for high school seniors, staff, or that have closed are dropped.",
  },
  {
    title: "Filter on what you told us",
    text: "Only scholarships you are eligible for are shown. A field you leave blank never hides one: you'll see it, with a note to check that condition yourself.",
  },
  {
    title: "Rank by fit",
    text: "The rest are ranked by how closely they fit your profile, with a small boost for awards at your own school or in your area. You can also sort by deadline.",
  },
];

/** A short plain-language explanation of where listings come from and how matching works. */
export default function HowItWorksPage() {
  return (
    <article className="flex flex-col gap-6 pt-14 pb-8 sm:pt-20">
      <h1 className="text-[32px] leading-[1.1] font-semibold tracking-[-0.03em] sm:text-[44px]">
        How it works
      </h1>
      <ol className="border-y border-line">
        {STEPS.map((step, index) => (
          <li key={step.title} className="flex gap-4 border-t border-line py-5 first:border-t-0">
            <span className="font-mono text-sm text-muted">{index + 1}</span>
            <div>
              <h2 className="text-[15px] font-semibold">{step.title}</h2>
              <p className="mt-1 text-muted">{step.text}</p>
            </div>
          </li>
        ))}
      </ol>
      <p className="text-muted">
        No account, no ads. Your profile stays in your browser tab and is sent only to find your
        matches; it is never logged or stored.
      </p>
    </article>
  );
}
