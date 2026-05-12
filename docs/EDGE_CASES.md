# Edge Cases Handled

This document catalogs every real-world quirk the parser was hardened against. Each case was identified through empirical analysis of actual WhatsApp chat exports from industrial maintenance groups.

## 1. Date format ambiguity

**Problem:** WhatsApp date format depends on the exporting phone's locale. A date like `3/7/26` could be either March 7, 2026 (US, M/D/YY) or 7 March 2026 (Indian, D/M/YY).

**Solution:** Configurable `DAY_FIRST` flag. Parser also has a fallback — if the primary interpretation produces an invalid date (e.g. day = 31 in February), it automatically tries the alternate ordering.

## 2. Two-digit vs four-digit years

**Problem:** Some exports show `3/7/26`, others `03/07/2026`.

**Solution:** Year < 100 is automatically interpreted as 20XX. Handles both.

## 3. Hidden Unicode characters

**Problem:** WhatsApp Android inserts U+202F (narrow no-break space) and U+00A0 (non-breaking space) around AM/PM markers and elsewhere. These are invisible but break naive string parsing.

**Solution:** Pre-normalize the entire file: `.replace('\u202f', ' ').replace('\xa0', ' ').replace('\u200e', '')`.

## 4. Multi-line messages

**Problem:** A single message often spans multiple lines:

```
3/7/26, 10:10 PM - Person K: EX-145
Hmr 22220
Hydraulic oil 40 ltrs top up
```

The work content is split across three lines but logically belongs to one message.

**Solution:** Line-by-line state machine. Lines starting with a timestamp open new messages; all other lines are appended to the current message's body.

## 5. System messages without colons

**Problem:** WhatsApp system messages have the form `<date>, <time> - <action>` with no colon delimiter:

```
3/7/26, 10:25 AM - Person A added Person M
```

A naive parser treats this as continuation of the previous message, polluting the work-done field.

**Solution:** Two-tier regex — `TIMESTAMP_BOUNDARY_RE` detects *any* timestamped line and closes the active message; `HEADER_RE` only opens a new message if a colon-delimited sender is present.

## 6. Equipment code separator chaos

**Problem:** Operators type the same canonical code in many different ways:

| Canonical | Real-world variants |
|---|---|
| `EX-145` | `EX-145`, `EX 145`, `EX145`, `EX_145`, `EX:-145`, `ex-145`, `EX-145:` |
| `WL-23` | `WL-23`, `WL 23`, `WL_23`, `wl:23`, `WL-23:` |

**Solution:** Each code is converted to a flexible regex that accepts space, dash, underscore, colon, or period (or none) between alphanumeric segments. Built by splitting the code on non-alphanumerics, then rejoining with `[\s\-_:.]{0,3}` between parts.

## 7. Partial-match collision (substring problem)

**Problem:** Without proper word boundaries, code `EX-14` would match inside `EX-145` and steal records belonging to a different machine.

**Solution:**

- Negative lookbehind/lookahead: `(?<![A-Za-z0-9]) ... (?![A-Za-z0-9])` — stricter than `\b` because underscores count as word characters in standard regex, breaking matches like `EX_145_OIL`.
- Codes sorted longest-first before matching — `EX-145` is tested before `EX-14`.

## 8. HMR positional variants

**Problem:** HMR (Hour Meter Reading) appears in many notations:

```
Hmr 22220              # keyword-first, space-separated
Hmr-8045               # keyword-first, dash-separated
Hmr -29311             # keyword-first, dash with space
HMR: 22220             # colon delimiter
(HMR:-13926)           # parenthesized
H.M.R 14500            # dotted abbreviation
28441_ HMR             # number FIRST, keyword AFTER
hour meter 5000        # phrase variant
```

**Solution:** Two regex patterns tried in sequence:

1. `HMR_BEFORE_RE` — matches keyword followed by number (preferred, less ambiguous)
2. `HMR_AFTER_RE` — matches number followed by keyword (fallback for inverted notation)

## 9. HMR vs other numeric mentions

**Problem:** Messages often contain multiple numbers — kilometers, liters, hours-of-service:

```
DPV-596:
Hub Greasing Done
Km-79275
Hmr-11910
```

Without keyword anchoring, the parser could grab `79275` as the HMR.

**Solution:** HMR extraction requires the explicit keyword (`hmr`, `hour meter`, `hr meter`) within 8 characters of the digit run. Pure numbers are ignored.

## 10. Decimal HMR values

**Problem:** Hour meters report fractional hours: `29733.4`. Naive integer parsing loses precision.

**Solution:** Regex captures `\d{2,7}(?:\.\d+)?` allowing optional decimal portion. Excel cells use format `0.##` which displays whole numbers cleanly (no trailing `.0`) but preserves decimals where they exist.

## 11. Time sorting

**Problem:** Time strings like `"10:25 AM"` sort alphabetically — `"10:25 AM"` comes before `"9:30 AM"` because `"1" < "9"`. Wrong chronologically.

**Solution:** Auxiliary `_time_sort` column converts each time to minutes-since-midnight using `datetime.strptime` with multiple format fallbacks (`%I:%M%p`, `%I:%M:%S%p`, `%H:%M`, `%H:%M:%S`). Sort by date + time-minutes.

## 12. Media attachment messages

**Problem:** When operators send photos with text, the message looks like:

```
3/6/26, 4:07 PM - Supervisor C: IMG-20260306-WA0003.jpg (file attached)
HWD-08 machine 50 LTR hydraulic oil top-up.
```

The first line is an attachment marker; the actual work content is on line 2. Skipping the whole message on detection of "(file attached)" would lose data.

**Solution:** No marker-based skipping. The filter is *positive*: a message is kept iff it contains a known equipment code. Pure media messages (no text body) naturally drop out because no code matches.

## 13. Deleted messages

**Problem:** `"This message was deleted"` appears verbatim where the original content used to be.

**Solution:** No equipment code → automatic exclusion. No special handling needed.

## 14. Encoding variations

**Problem:** WhatsApp exports vary: UTF-8 with BOM, UTF-8 without BOM, or rarely Latin-1 on older Android versions.

**Solution:** Try-cascade of `utf-8-sig` → `utf-8` → `latin-1`. First successful read wins.

## 15. Multi-word sender names

**Problem:** Saved contacts can have multi-word names with spaces: `Omi O Saho Kccl Mechanical`.

**Solution:** Non-greedy capture `[^:]+?` between the timestamp and the first colon. Captures everything until the message-delimiting colon.

## 16. Phone-number senders mixed with named senders

**Problem:** In any real WhatsApp group, some members appear as saved contact names (e.g. `Person A`) while unsaved numbers appear as raw phone strings like `+XX XXXXX XXXXX`. The parser must handle both formats as the "sender" field.

**Solution:** No special-casing. The sender capture `[^:]+?` handles both equally — phone numbers contain only `+`, digits, and spaces, never colons, so the capture stops cleanly at the message-delimiting colon.

## 17. Multiple chat files

**Problem:** Real fleet ops have multiple WhatsApp groups (day shift, night shift, different sites). Output must consolidate without duplication of effort.

**Solution:** Parser globs all `*.txt` in `raw_data/`. Each is parsed independently; results are concatenated. The `Source File` column in the output preserves provenance.

## 18. Empty HMR cells in Excel

**Problem:** Pandas `to_numeric(errors='coerce')` produces `NaN` for missing values. Excel may render this as the literal string `"nan"` or as `0`, depending on cell format.

**Solution:** Keep HMR as numeric with `NaN` for missing. Set Excel cell format to `0.##` — `NaN` renders as a blank cell, real numbers render cleanly.

## 19. Codes with no separator at all

**Problem:** Some fleet codes are written as one token: `EX145`, `WL55`. The flexibility-pattern still has to match.

**Solution:** `re.split(r'[^A-Za-z0-9]+', code)` handles single-token codes (returns `['EX145']`) producing a literal-match pattern. Works alongside multi-segment codes.

## 20. Future-proofing the date parser

**Problem:** If a year ever appears with only one digit (`3/7/6`), the year < 100 expansion turns it into `2006`.

**Solution:** Documented limitation. The 2-digit YY convention assumes 2000+. Modify the `parse_date` function for chats spanning 1999-2000 boundary if ever needed.

---

Each case above corresponds to specific defensive code in `scripts/parser.py`. Reviewing the source alongside this document is the fastest way to understand the parser's design choices.
