# West University Place Crime Watch

Community-maintained archive of the weekly crime reports published by the
West University Place, Texas Police Department.

**Unofficial.** Data is scraped from the publicly posted
[News Flash crime reports](https://www.westutx.gov/m/newsflash) on
westutx.gov. Listed incidents are alleged offenses reported to police; they
are not evidence of guilt, and not all reported incidents result in charges.
This project is not affiliated with or endorsed by the City of West University
Place or its police department.

## What's here

| File | What it is |
|---|---|
| `index.html` | The static viewer app (no build step, no dependencies) |
| `data.js` | Data payload consumed by the app (`window.WESTU_DATA`) |
| `data.csv` | Flat CSV of every incident |

The data files are regenerated weekly by an automated scraper maintained
alongside this repo's private working copy, and pushed automatically.

## Viewing

Open `index.html` — locally (`file://` works) or via any static host
(including the Vercel deployment of this repo).