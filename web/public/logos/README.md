# School logos

Square marks for the result rows, one per school: `<source-id>.svg`, or `.png` if
Commons has no SVG. They are set by `logo` for each source in `src/lib/schools.ts`.
A mark shows in grayscale on a light tile, turns full colour when its row is hovered,
and is slightly dimmed in dark mode. A source with no logo shows its initials.

**Logos only identify the school a listing comes from (nominative use). They don't
imply that any school endorses, sponsors or is affiliated with Pathfund.** The owner
of this project decided to use them this way (2026-12-12).

## Where each file comes from

Each file is the logo linked from the school's English Wikipedia infobox, downloaded
once from Wikimedia Commons on 2026-12-12. Commons lists every one as "Public domain"
(too simple for copyright), with a "trademarked" restriction: the marks are still the
schools' trademarks.

| Used by        | File         | Commons source                                                                      | License / trademark        |
| -------------- | ------------ | ----------------------------------------------------------------------------------- | -------------------------- |
| uhf, uh, uh-cs | `uh.svg`     | https://commons.wikimedia.org/wiki/File:University_of_Houston_full_logo.svg         | Public domain; trademarked |
| uhd            | `uhd.svg`    | https://commons.wikimedia.org/wiki/File:University_of_Houston-Downtown_wordmark.svg | Public domain; trademarked |
| tsu            | `tsu.svg`    | https://commons.wikimedia.org/wiki/File:Texas_Southern_University_wordmark.svg      | Public domain; trademarked |
| utsa           | `utsa.svg`   | https://commons.wikimedia.org/wiki/File:UT_San_Antonio_Logo.svg                     | Public domain; trademarked |
| shsu           | `shsu.svg`   | https://commons.wikimedia.org/wiki/File:Sam_Houston_State_University_logo.svg       | Public domain; trademarked |
| twu            | `twu.png`    | https://commons.wikimedia.org/wiki/File:Texas_woman_univ_logo.png                   | Public domain; trademarked |
| utexas         | `utexas.svg` | https://commons.wikimedia.org/wiki/File:University_of_Texas_at_Austin_logo.svg      | Public domain; trademarked |

### What was changed

Each infobox logo is a full lockup (mark plus the school name), and the name is
unreadable at 20 to 24px. So each file keeps only the compact mark that's part of that
lockup (UH's interlocking UH, the UHD monogram, the TSU box, UTSA's shield, SHSU's "SH",
TWU's mark, UT's shield; no seals). Nothing is redrawn or recoloured:

- SVGs: the original `<svg>` element and paths, unchanged, nested in a square outer `<svg>`
  whose inner viewBox frames only the mark (comments and the XML prologue removed).
- `twu.png`: the mark's original pixels copied into a 466px square; the white
  background made transparent.

Every SVG was checked for scripts, event handlers, external references and embedded
images before use (none found).

## Initials instead (no clean official file)

| Source                    | Why                                                                                                                           |
| ------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| pvamu                     | The infobox logo (`Prairie View A&M University logo.svg`) is a non-free "fair use" file on English Wikipedia, not on Commons. |
| txstate                   | Same: `Texas State University logo.svg` is non-free on English Wikipedia, not on Commons.                                     |
| tmcf                      | Its Wikipedia infobox has no logo.                                                                                            |
| ghcf, rodeohouston, thecb | Not universities; not in scope.                                                                                               |

To change a logo, replace the file, update its row above, and check it at 20 and 24px
in both themes.
