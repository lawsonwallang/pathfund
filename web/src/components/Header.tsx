"use client";

import { useState } from "react";
import { NavLinks } from "./NavLinks";
import { ThemeToggle } from "./ThemeToggle";
import { Wordmark } from "./Wordmark";

/** Wordmark, links and theme toggle. On phones the links move into a menu. */
export function Header() {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <header className="border-b border-line">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:rounded-full focus:bg-fg focus:px-4 focus:py-2 focus:text-bg"
      >
        Skip to content
      </a>
      <div className="flex h-16 items-center justify-between gap-4">
        <Wordmark />
        <nav aria-label="Main" className="hidden sm:block">
          <NavLinks
            className="flex items-center gap-5 text-sm"
            linkClassName="flex min-h-11 items-center"
          />
        </nav>
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <button
            type="button"
            aria-expanded={menuOpen}
            aria-controls="mobile-menu"
            onClick={() => setMenuOpen((open) => !open)}
            className="flex min-h-11 items-center rounded-full border border-line px-4 text-sm text-muted hover:text-fg sm:hidden"
          >
            {menuOpen ? "close" : "menu"}
          </button>
        </div>
      </div>
      <nav id="mobile-menu" aria-label="Main" hidden={!menuOpen} className="pb-3 sm:hidden">
        <NavLinks
          className="flex flex-col text-[15px]"
          linkClassName="flex min-h-11 items-center"
          onNavigate={() => setMenuOpen(false)}
        />
      </nav>
    </header>
  );
}
