"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV_LINKS = [
  { href: "/", label: "matches" },
  { href: "/sources", label: "sources" },
  { href: "/how-it-works", label: "how it works" },
] as const;

/** The lowercase site links; the current page is shown in the main color. */
export function NavLinks({
  className,
  linkClassName,
  onNavigate,
}: {
  className: string;
  linkClassName: string;
  onNavigate?: () => void;
}) {
  const pathname = usePathname();
  return (
    <ul className={className}>
      {NAV_LINKS.map(({ href, label }) => {
        const current = pathname === href;
        return (
          <li key={href}>
            <Link
              href={href}
              onClick={onNavigate}
              aria-current={current ? "page" : undefined}
              className={`${linkClassName} ${current ? "text-fg" : "text-muted hover:text-fg"}`}
            >
              {label}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
