# Architecture & Design Decisions

This document explains the *why* behind the parser's design — the trade-offs evaluated, options rejected, and conventions enforced.

## Overall design philosophy

**Single responsibility:** the parser does one thing — convert unstructured WhatsApp chat into a structured Excel report. It does not classify maintenance types, calculate KPIs, generate dashboards, or notify users. Anything downstream is the consumer's job.

This decision keeps the codebase small (~290 lines), testable, and reusable. Want to feed the output into Power BI? Tableau? A SQL warehouse? A Streamlit app? All work — because the output is a clean, standard `.xlsx`.

## Why not SQLite (or any database)?

A SQLite-backed approach was evaluated and rejected. The reasoning:

| Consideration | Verdict |
|---|---|
| Data volume | ~1,500 records/month — orders of magnitude below where Excel struggles |
| Concurrent access | Single user, single workstation — no contention |
| Query complexity | Filter / sort / pivot — all native Excel operations, faster to do via UI than SQL |
| Update workflow | Re-running the parser is idempotent and fast (<3 sec); no need to "store" between runs |
| Output portability | An `.xlsx` opens on any machine without dependencies; a `.db` requires a viewer |
| Downstream pipeline | Power BI, Tableau, and pandas all consume Excel natively |

**The bar for adding a database:** would need to track relationships (operators → equipment → parts → costs), need concurrent writers, or hit volumes where Excel becomes painful (~100k+ rows). None of those apply here.

The lesson: **don't add infrastructure until the problem demands it.** A parser that emits Excel is more useful, more portable, and more debuggable than one that emits a SQLite file most users will never query directly.

## Why pandas + openpyxl?

`pandas` handles DataFrame construction and the initial Excel write. `openpyxl` then re-opens the file to apply granular formatting — number formats, header fills, frozen panes, column widths, cell wrapping.

This two-step approach is more work than a single `to_excel()` call but produces a polished output that looks like it was hand-crafted. The user-facing experience of opening the report matters; recruiters and stakeholders judge data work partly on presentation.

## Why regex instead of a parsing library?

WhatsApp chat format is too small and ad-hoc to justify a full parser combinator or grammar. Regex is:

- Standard library (no dependencies)
- Familiar to data engineers reviewing the code
- Fast enough (<3 sec on 3,400-line input)
- Easy to extend (new HMR notation → add another pattern)

The trade-off: regex doesn't easily handle deeply nested or recursive structures. Fortunately, WhatsApp chat has neither — it's effectively line-oriented with clear timestamp boundaries.

## Why two HMR regex patterns instead of one?

A single combined regex with alternations would be hard to read and harder to debug. Two clearly named patterns (`HMR_BEFORE_RE` and `HMR_AFTER_RE`) with a deliberate priority order (keyword-first preferred over keyword-last) communicate intent and allow each to be tuned independently.

Code clarity often beats code cleverness in maintenance-heavy domains.

## Why a master codes list instead of pattern detection?

The parser could in principle auto-discover equipment codes by pattern (`[A-Z]{2,3}-\d{1,4}`). This was rejected because:

1. **False positives:** the same pattern would catch dates (`3/7/26`), phone numbers, hours-of-service references, IMG filenames (`IMG-20260306-WA0003`)
2. **No canonical form:** `TE_46` vs `TE-46` vs `TE:-46` would each be treated as different machines without a normalization target
3. **Domain knowledge loss:** the master list *is* the registry of equipment that exists. Discovering codes from chat would invert authority — chat becomes the source of truth, not the inventory system.

The master list acts as both a filter and a normalizer. Output is always canonical regardless of how operators typed it.

## Why M/D/YY as the default date format?

Empirically determined from the source chat: dates `3/6 → 3/7` were sequential days, which is only consistent with M/D/YY. The exporting phone was set to US locale. A `DAY_FIRST` flag exists for D/M/YY exports — flipping it is a one-line change.

A more sophisticated approach would auto-detect locale by scanning multiple dates and applying probabilistic inference. Deemed unnecessary for the current scope; documented as a possible enhancement.

## Why time-as-minutes-since-midnight for sorting?

Time strings sort alphabetically by default, which gets `9:30 AM > 10:25 AM` wrong. Options considered:

1. **Parse time into a `datetime.time` object** — requires combining with date for full datetime comparison
2. **Pad single-digit hours to two** — `"09:30 AM"` sorts correctly but rewrites display
3. **Auxiliary sort column with minute count** — chosen approach

Option 3 keeps the display format untouched (operators see `9:30 AM` in the report, not `09:30 AM`) while ensuring correct order. The sort column is internal and dropped before Excel output.

## Why parse messages line-by-line instead of splitting on the timestamp pattern?

Splitting on the timestamp regex would be terse but lossy — content between matches needs careful reconstruction. A line-by-line state machine is more verbose but:

- Easier to reason about (one state variable: `current` message being built)
- Handles malformed lines gracefully (just append to current message)
- Makes the system-message exclusion clean (timestamp + no colon → close current, don't open new)

Verbosity is sometimes the right answer.

## Why a `.bat` launcher?

The primary user is a non-developer engineer running this on a Windows workstation. Three considerations:

1. **Zero terminal knowledge required** — double-click and go
2. **Auto-install of dependencies** — `pip install pandas openpyxl` runs invisibly on first launch
3. **Clear error messages** — Python missing, packages failed to install, etc. all surface as readable messages, not Python tracebacks

A cross-platform shell wrapper would be ideal but adds complexity. On Mac/Linux, users run `python scripts/parser.py` directly — documented in the README.

## Anti-patterns deliberately avoided

- **No silent failures:** every error condition either prints a clear message or raises a visible exception
- **No "magic" auto-detection of column meanings:** the schema is hardcoded because the schema is the contract
- **No nested config files:** two settings (`DAY_FIRST` and the HMR regex) live as constants at the top of the script
- **No premature optimization:** the parser scans the chat linearly with regex — no indexes, no caching, no parallelization. It's fast enough.
- **No dependency injection or abstract base classes:** for a 290-line script with one path through it, OO ceremony would obscure rather than clarify

## Future architectural considerations

If the project grows, sensible expansion points:

1. **Maintenance type classifier** — adds a column ("PMS", "Breakdown", "Lubrication") via keyword + HMR-delta logic. Should be a separate module called from `main()` after parsing.
2. **Multi-site consolidation** — already partially supported via multi-file ingestion. A `Site` column could be derived from filename or a config map.
3. **Power BI direct refresh** — emit a CSV alongside the XLSX, point Power BI at the CSV with auto-refresh on file change.
4. **CLI flags** — replace `DAY_FIRST` constant with `argparse`. Useful once the audience grows beyond one user.

None of these are needed for v1. The current scope serves the actual problem well.
