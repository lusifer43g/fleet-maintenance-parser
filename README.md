# Fleet Maintenance Log Parser

> Automated ETL pipeline that transforms unstructured WhatsApp maintenance chat logs into clean, queryable Excel datasets for fleet analytics.

[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/Status-Production-success.svg)]()

---

## The Problem

At industrial mining and construction sites, maintenance activities for heavy equipment (excavators, wheel loaders, dump trucks, crushers) are routinely logged informally over WhatsApp groups by operators and mechanics working across shifts. Messages are unstructured and noisy:

```
3/7/26, 10:10 PM - Person K: EX-145
Hmr 22220
Hydraulic oil 40 ltrs top up
```

Critical operational data — equipment IDs, Hour Meter Readings (HMR), and work performed — sits buried in free-text chat that no analytics tool can consume directly. Manually compiling this for monthly maintenance reviews can consume **6+ hours per week** of a junior engineer's time.

## The Solution

A Python ETL pipeline that:

1. **Ingests** any number of WhatsApp chat exports (`.txt`) from a `raw_data/` folder
2. **Parses** multi-line, irregularly-formatted operator messages
3. **Matches** mentions against a master equipment-code registry (with fuzzy separator handling)
4. **Extracts** HMR values regardless of position or notation style
5. **Outputs** a clean, sorted, formatted Excel report ready for downstream analytics (Power BI, Tableau, etc.)

A one-click `.bat` launcher means non-technical users can run it without touching code.

---

## Results

Performance on the included sanitized sample chat:

| Metric | Value |
|---|---|
| Lines parsed | 3,180 |
| Maintenance records extracted | **1,328** |
| HMR readings auto-captured | **979** (74%) |
| Unique equipment tracked | **44** |
| Parse runtime | **<3 seconds** |

---

## Output Sample

| S.No | Date | Time | Sender | Equipment Code | HMR | Work Done |
|---|---|---|---|---|---|---|
| 1 | 05-03-2026 | 7:30 AM | Person K | CR-12 | 12500 | Coolant top-up 50 ltr, radiator cleaning done |
| 2 | 05-03-2026 | 7:35 AM | Person G | DT-364 | 8708 | Daily greasing complete - all points |
| 4 | 05-03-2026 | 8:09 AM | Person D | EX-145 | 27705 | Sprocket inspection - wear within limits |
| 6 | 05-03-2026 | 8:49 AM | Person H | WL-74 | 19738 | Idler greasing complete |

---

## Architecture

```
┌─────────────────────┐     ┌────────────────────┐     ┌──────────────────┐
│  raw_data/*.txt     │────▶│   scripts/         │────▶│ output/          │
│  WhatsApp exports   │     │   parser.py        │     │ maintenance_     │
│  (any number)       │     │                    │     │ report.xlsx      │
└─────────────────────┘     │  • Line-by-line    │     └──────────────────┘
                            │    state machine   │              │
┌─────────────────────┐     │  • Regex parsing   │              ▼
│ equipment_codes     │────▶│  • Code matching   │     ┌──────────────────┐
│ .xlsx (master list) │     │  • HMR extraction  │     │   Power BI /     │
└─────────────────────┘     │  • Date parsing    │     │   Tableau /      │
                            │  • Time sorting    │     │   downstream BI  │
                            └────────────────────┘     └──────────────────┘
```

---

## Engineering Highlights

### 1. Robust message boundary detection

WhatsApp messages span multiple lines, and system messages (`X added Y`, `Messages encrypted...`) interleave with real ones. The parser uses a two-tier regex strategy:

- **`TIMESTAMP_BOUNDARY_RE`** — detects *any* line beginning with a timestamp (closes the current message)
- **`HEADER_RE`** — detects *valid* sender messages with a colon delimiter (opens a new message)

System lines close the previous message *without* opening a new one — preventing their content from leaking into the next operator's message.

### 2. Fuzzy equipment code matching

Operators type codes inconsistently. A canonical code `EX-145` must match all of these:

```
EX-145, EX 145, EX145, EX_145, EX:-145, ex-145, Ex 145, EX-145:
```

But must **not** match `EX-1450`. Solution:

```python
def make_code_pattern(code):
    parts = [p for p in re.split(r'[^A-Za-z0-9]+', code) if p]
    inner = r'[\s\-_:.]{0,3}'
    pattern = inner.join(re.escape(p) for p in parts)
    return re.compile(
        r'(?<![A-Za-z0-9])' + pattern + r'(?![A-Za-z0-9])',
        re.IGNORECASE
    )
```

Negative lookbehind and lookahead enforce word boundaries that respect non-word characters like underscores (where standard `\b` would fail).

### 3. Bidirectional HMR extraction

HMR can appear in seven different positional variants seen in real chats:

| Notation | Example |
|---|---|
| Keyword before, space-separated | `Hmr 22220` |
| Keyword before, dash-separated | `Hmr-8045` |
| Keyword before, with negative-looking spacing | `Hmr -29311` |
| Parenthesized with colon-dash | `(HMR:-13926)` |
| Dotted abbreviation | `H.M.R 14500` |
| **Number before keyword** | `28441_ HMR` |
| Phrase form | `hour meter 5000` |

Two regex patterns (`HMR_BEFORE_RE`, `HMR_AFTER_RE`) tried in sequence — keyword-prefix takes priority since it's less ambiguous.

### 4. Anti-leak guards

- **Unicode normalization** — strips WhatsApp's hidden `\u202f` (narrow no-break space) inserted around AM/PM
- **Date ambiguity fallback** — if primary date parse fails (e.g. mixed locale chats), tries alternate day/month order
- **Chronological time sorting** — parses `10:25 AM` properly so it sorts *after* `9:30 AM`, not before (alphabetic sort gets this wrong)
- **Encoding fallback** — tries UTF-8-BOM → UTF-8 → Latin-1 in sequence
- **Longest-first code matching** — `EX-145` matched before `EX-14` to prevent false partial hits

### 5. Excel output formatting

- HMR column formatted as `0.##` — displays `28441` not `28441.0`, but preserves `29733.4` as `29733.4`
- Empty HMR cells stay genuinely blank (true `None`, not `"NaN"` or `"0"`)
- Frozen header row, color-coded header, wrapped multi-line Work Done cells
- Output remains a *real* numeric column — chartable directly in BI tools

---

## Quickstart

### Prerequisites

- Python 3.10 or newer ([download](https://python.org/downloads) — tick "Add Python to PATH" during install)
- Windows for the `.bat` launcher (on Mac/Linux, run `python scripts/parser.py` directly)

### Run the included sample

```bash
git clone https://github.com/<your-username>/fleet-maintenance-parser.git
cd fleet-maintenance-parser

# Copy the sample chat into raw_data
cp sample_data/sample_chat.txt raw_data/

# Windows: double-click run.bat
# Linux/Mac:
python scripts/parser.py
```

Then open `output/maintenance_report.xlsx`. You should see ~1,419 records extracted.

### Use with your own data

1. Export a WhatsApp chat: open the group → tap header → **Export Chat** → **Without Media**
2. Move the resulting `.txt` file(s) into `raw_data/`
3. Edit `equipment_codes.xlsx` — replace the fictional codes with your real fleet inventory (one per row in column A)
4. Run

---

## Repository Structure

```
fleet-maintenance-parser/
├── scripts/
│   └── parser.py                # Core ETL engine (~290 lines)
├── raw_data/                    # User drops WhatsApp .txt exports here
│   └── .gitkeep
├── sample_data/
│   ├── sample_chat.txt          # Fictional WhatsApp chat (mock data)
│   └── sample_output.xlsx       # Pre-generated parse result for reference
├── output/                      # Auto-populated with maintenance_report.xlsx
│   └── .gitkeep
├── docs/
│   ├── EDGE_CASES.md            # Catalog of real-world quirks handled
│   └── ARCHITECTURE.md          # Design decisions & trade-offs
├── equipment_codes.xlsx         # Master equipment registry (one column)
├── requirements.txt             # pandas, openpyxl
├── run.bat                      # One-click Windows launcher
├── .gitignore
├── LICENSE
└── README.md
```

---

## Configuration

Two settings inside `scripts/parser.py`:

| Setting | Default | Purpose |
|---|---|---|
| `DAY_FIRST` | `False` | Set `True` if your phone exports dates as D/M/YY instead of M/D/YY |
| HMR regex constants | `HMR_BEFORE_RE` / `HMR_AFTER_RE` | Edit if your operators use a unique HMR notation |

The `equipment_codes.xlsx` master list is your primary "data input" — codes go in column A, one per row.

---

## Tech Stack

- **Python 3.10+** — core language
- **pandas** — DataFrame construction, Excel I/O
- **openpyxl** — granular Excel cell formatting (number formats, fills, borders, freeze panes)
- **re** (stdlib) — all parsing logic

Deliberately kept dependency-light. No frameworks, no databases — a SQLite layer was evaluated and rejected as over-engineering for the data volume (see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)).

---

## A Note on Sample Data

The chat log in `sample_data/sample_chat.txt` is **entirely fictional** — generated by a script using generic person labels (`Person A` through `Person L`), zero phone numbers, and a fictional fleet inventory (EX-/WL-/DT-/CR-/SP- prefixes). It demonstrates the parser's capabilities on realistic-looking data without exposing any real organization's operations or any real individual's contact information. The maintenance phrasing, equipment behavior patterns, and message formatting were modeled on industry-standard practices for heavy-equipment fleet management.

---

## Roadmap

- [ ] Power BI dashboard template consuming the output Excel
- [ ] Maintenance type classifier (200/500/1000/2000 hour services) via keyword + HMR-delta logic
- [ ] Operator productivity analytics (records per operator, equipment coverage)
- [ ] Anomaly detection (HMR regression flagging meter resets or data entry errors)
- [ ] Multi-site consolidation across chat groups

---

## License

MIT — see [LICENSE](LICENSE).
