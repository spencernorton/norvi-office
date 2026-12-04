# Font library plan

## Recommends for `packaging/control` (proposal; not yet applied)

`fonts-inter` (already a Depends), `fonts-crosextra-carlito`,
`fonts-crosextra-caladea`, `fonts-urw-base35`, `fonts-dejavu-core`,
`fonts-ibm-plex`, `fonts-adobe-sourcesans3`, `fonts-ebgaramond`,
`fonts-jetbrains-mono`, `fonts-inconsolata`. All are in the Ubuntu 26.04
archive. Recommends, not Depends, so nothing blocks engine updates.

## Bundled (OFL-1.1, pinned in `fonts.lock.json`, fetched by `fetch_fonts.py`)

| Family | Why it is bundled |
| --- | --- |
| Source Serif 4 | editorial serif with an optical-size axis; stand-in for New York and Aptos Serif; not in the archive |
| Gelasio | metric-compatible with Georgia; not in the archive |
| Plus Jakarta Sans | display sans with a real weight range for the Studio deck and covers; stand-in for Avenir and Century Gothic; not in the archive |
| Selawik | metric-compatible with Segoe UI (stated by its authors); not in the archive; no italics |

Binaries are never committed. Each family ships with its unmodified licence
text (`licenses/`). Source: google/fonts at the pinned commit, and the
Selawik 1.01 release archive. Reserved font names are respected because the
files are unmodified.

## Metric-compatible mappings

Calibri to Carlito, Cambria to Caladea, Georgia to Gelasio, Segoe UI to
Selawik, Menlo to DejaVu Sans Mono (its ancestor), Palatino to P052. All other
mappings are closest open design and can move line breaks. The table lives in
`design_data.REPLACEMENTS`.
