"""
KCCL WhatsApp Maintenance Chat Parser
======================================
Reads all .txt chat exports in ../raw_data/, looks up valid equipment codes
from ../equipment_codes.xlsx, and produces ../output/maintenance_report.xlsx

How to run: just double-click run.bat in the project root.
"""

import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter


# ----------------------------- CONFIG -----------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RAW_DATA_DIR = PROJECT_ROOT / "raw_data"
CODES_FILE = PROJECT_ROOT / "equipment_codes.xlsx"
OUTPUT_DIR = PROJECT_ROOT / "output"
OUTPUT_FILE = OUTPUT_DIR / "maintenance_report.xlsx"

# Your chat is in M/D/YY format (verified from sample data: 3/6 -> 3/7 sequential).
# If a future chat export comes from a phone set to Indian locale (D/M/YY),
# change this to True.
DAY_FIRST = False
# ------------------------------------------------------------------


# Matches the first line of every regular WhatsApp message.
# Handles Android format (3/7/26, 10:10 PM - sender: text)
# and iPhone format ([3/7/26, 10:10:30 PM] sender: text)
HEADER_RE = re.compile(
    r'^\[?'
    r'(?P<date>\d{1,2}/\d{1,2}/\d{2,4}),\s+'
    r'(?P<time>\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AaPp][Mm])?)'
    r'\]?\s*'
    r'(?:-\s+)?'
    r'(?P<sender>[^:]+?):\s?'
    r'(?P<text>.*)$'
)

# Catches ANY line beginning with a timestamp - used to detect message
# boundaries even for system messages like "X added Y" which have no colon.
TIMESTAMP_BOUNDARY_RE = re.compile(
    r'^\[?\d{1,2}/\d{1,2}/\d{2,4},\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AaPp][Mm])?\]?\s+-?\s+'
)

# HMR appearing BEFORE the number: "Hmr 22220", "HMR: 22220", "h.m.r-22220"
HMR_BEFORE_RE = re.compile(
    r'(?:h\.?\s*m\.?\s*r|hour\s*meter|hr\s*meter)'
    r'[^\d\n]{0,8}'
    r'(?P<value>\d{2,7}(?:\.\d+)?)',
    re.IGNORECASE
)

# HMR appearing AFTER the number: "28441_ HMR", "13926 HMR"
HMR_AFTER_RE = re.compile(
    r'(?P<value>\d{2,7}(?:\.\d+)?)'
    r'[^\dA-Za-z\n]{0,6}'
    r'(?:h\.?\s*m\.?\s*r|hour\s*meter|hr\s*meter)\b',
    re.IGNORECASE
)


def load_equipment_codes(codes_file: Path):
    """Load equipment codes from first column of Excel."""
    if not codes_file.exists():
        print(f"\n[ERROR] equipment_codes.xlsx not found at:")
        print(f"  {codes_file}")
        print(f"\nPlease create it with equipment codes in column A (one per row),")
        print(f"with a header row like 'Equipment Code' in row 1.")
        sys.exit(1)

    df = pd.read_excel(codes_file, dtype=str)
    if df.empty:
        print(f"[ERROR] equipment_codes.xlsx is empty.")
        sys.exit(1)

    raw_codes = df.iloc[:, 0].dropna().astype(str).str.strip().tolist()
    # Drop blanks and dedupe (preserve order, case-insensitive)
    seen, codes = set(), []
    for c in raw_codes:
        if not c:
            continue
        key = c.upper()
        if key not in seen:
            seen.add(key)
            codes.append(c)
    print(f"Loaded {len(codes)} equipment codes from equipment_codes.xlsx")
    return codes


def make_code_pattern(code: str):
    """
    Build a flexible regex that matches the code with any reasonable separator.
    'TE-46' will match: TE-46, TE 46, TE46, TE_46, TE:46, TE:-46, te-46
    Boundaries use (?<![A-Za-z0-9]) so 'TE-46' won't match inside 'TE-460'
    and WILL match inside 'TE_46_HYD' (underscore counts as boundary).
    """
    parts = [p for p in re.split(r'[^A-Za-z0-9]+', code) if p]
    if not parts:
        return None
    inner_sep = r'[\s\-_:.]{0,3}'
    pattern_str = inner_sep.join(re.escape(p) for p in parts)
    return re.compile(
        r'(?<![A-Za-z0-9])' + pattern_str + r'(?![A-Za-z0-9])',
        re.IGNORECASE
    )


def parse_date(date_str: str, day_first: bool):
    """Convert 'M/D/YY' or 'D/M/YYYY' to datetime.date. None on failure."""
    parts = date_str.split('/')
    if len(parts) != 3:
        return None
    try:
        a, b, y = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if y < 100:
        y += 2000

    # Primary attempt based on day_first setting
    attempts = [(b, a)] if not day_first else [(a, b)]
    # Fallback to the other order if the first fails (handles mixed-format chats)
    attempts.append((a, b) if not day_first else (b, a))

    for day, month in attempts:
        try:
            return datetime(y, month, day).date()
        except ValueError:
            continue
    return None


def find_hmr(text: str) -> str:
    """Return the HMR value as a string, or '' if none found."""
    # Try "HMR <number>" first (more reliable)
    m = HMR_BEFORE_RE.search(text)
    if m:
        return m.group('value')
    # Then try "<number> HMR"
    m = HMR_AFTER_RE.search(text)
    if m:
        return m.group('value')
    return ''


def parse_time_for_sort(time_str: str) -> int:
    """Convert a time string like '10:25 AM' or '14:30' to minutes-since-midnight."""
    s = time_str.strip().upper().replace(' ', '')
    for fmt in ('%I:%M%p', '%I:%M:%S%p', '%H:%M', '%H:%M:%S'):
        try:
            t = datetime.strptime(s, fmt)
            return t.hour * 60 + t.minute
        except ValueError:
            continue
    return 0


def parse_chat_file(filepath: Path, code_patterns):
    """Parse one WhatsApp .txt and return list of record dicts."""
    # Try UTF-8 first (WhatsApp default), fall back to latin-1
    raw = None
    for enc in ('utf-8-sig', 'utf-8', 'latin-1'):
        try:
            raw = filepath.read_text(encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    if raw is None:
        print(f"  [WARN] Could not read {filepath.name} - skipping")
        return []

    # Normalize WhatsApp's hidden Unicode (narrow no-break space, NBSP)
    raw = raw.replace('\u202f', ' ').replace('\xa0', ' ').replace('\u200e', '')

    # Group lines into messages (one message may span multiple lines).
    # Any line beginning with a timestamp closes the current message.
    # If that line has the full "sender: text" form, it starts a new message.
    # If it's a system line (no colon, e.g. "X added Y"), it's ignored.
    messages = []
    current = None
    for line in raw.splitlines():
        if TIMESTAMP_BOUNDARY_RE.match(line):
            if current:
                messages.append(current)
                current = None
            m = HEADER_RE.match(line)
            if m:
                current = {
                    'date_raw': m.group('date'),
                    'time': m.group('time').strip(),
                    'sender': m.group('sender').strip(),
                    'text': m.group('text'),
                }
            # else: system message line - drop it, current stays None
        else:
            if current is not None and line.strip():
                current['text'] += '\n' + line
    if current:
        messages.append(current)

    # Keep only messages containing a known equipment code
    records = []
    for msg in messages:
        text = msg['text']
        if not text.strip():
            continue

        equipment_code = None
        for code, pattern in code_patterns:
            if pattern.search(text):
                equipment_code = code
                break
        if equipment_code is None:
            continue

        hmr = find_hmr(text)
        date_obj = parse_date(msg['date_raw'], DAY_FIRST)
        date_str = date_obj.strftime('%d-%m-%Y') if date_obj else msg['date_raw']

        records.append({
            'Date': date_str,
            'Time': msg['time'],
            'Sender': msg['sender'],
            'Equipment Code': equipment_code,
            'HMR': hmr,
            'Work Done': text.strip(),
            '_sort_key': date_obj or datetime(1900, 1, 1).date(),
            '_time_sort': parse_time_for_sort(msg['time']),
            '_source': filepath.name,
        })

    return records


def write_excel(df: pd.DataFrame, output_path: Path):
    """Write DataFrame to Excel with proper formatting."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(output_path, sheet_name='Maintenance Log', index=False)

    # Format with openpyxl
    wb = load_workbook(output_path)
    ws = wb['Maintenance Log']

    header_font = Font(name='Calibri', bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill('solid', start_color='305496')
    body_font = Font(name='Calibri', size=10)
    thin = Side(border_style='thin', color='CCCCCC')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Header row
    for col_idx in range(1, ws.max_column + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal='center', vertical='center')
        cell.border = border

    # Body cells
    for row_idx in range(2, ws.max_row + 1):
        for col_idx in range(1, ws.max_column + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.font = body_font
            cell.alignment = Alignment(vertical='top', wrap_text=True)
            cell.border = border

    # Column widths
    widths = {
        'S.No': 6, 'Date': 12, 'Time': 10, 'Sender': 24,
        'Equipment Code': 14, 'HMR': 10, 'Work Done': 55, 'Source File': 18
    }
    for col_idx, col_name in enumerate(df.columns, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = widths.get(col_name, 15)

    # HMR column: format as integer when whole, decimal otherwise.
    # "0.##" means: max 2 decimal places, hide trailing zeros.
    if 'HMR' in df.columns:
        hmr_col = df.columns.get_loc('HMR') + 1
        for row in range(2, ws.max_row + 1):
            ws.cell(row=row, column=hmr_col).number_format = '0.##'

    # Freeze top row
    ws.freeze_panes = 'A2'

    wb.save(output_path)


def main():
    print("=" * 60)
    print("KCCL Maintenance Chat Parser")
    print("=" * 60)

    if not RAW_DATA_DIR.exists():
        print(f"\n[ERROR] raw_data folder not found at:\n  {RAW_DATA_DIR}")
        sys.exit(1)

    codes = load_equipment_codes(CODES_FILE)
    # Longer codes first to avoid 'TE-6' matching inside 'TE-60'
    codes_sorted = sorted(codes, key=len, reverse=True)
    code_patterns = [(c, make_code_pattern(c)) for c in codes_sorted]
    code_patterns = [(c, p) for c, p in code_patterns if p is not None]

    chat_files = sorted(RAW_DATA_DIR.glob('*.txt'))
    if not chat_files:
        print(f"\n[ERROR] No .txt files found in {RAW_DATA_DIR}")
        print(f"Please put your WhatsApp chat exports there.")
        sys.exit(1)

    print(f"\nFound {len(chat_files)} chat file(s):")
    for f in chat_files:
        print(f"  - {f.name}")

    all_records = []
    for chat_file in chat_files:
        print(f"\nParsing {chat_file.name} ...")
        recs = parse_chat_file(chat_file, code_patterns)
        print(f"  -> extracted {len(recs)} maintenance records")
        all_records.extend(recs)

    if not all_records:
        print("\n[WARNING] No maintenance records extracted.")
        print("Check that your equipment_codes.xlsx codes actually appear in the chats.")
        sys.exit(0)

    df = pd.DataFrame(all_records)
    df = df.sort_values(by=['_sort_key', '_time_sort'], kind='stable').reset_index(drop=True)
    df.insert(0, 'S.No', range(1, len(df) + 1))
    df = df.rename(columns={'_source': 'Source File'})
    df = df[['S.No', 'Date', 'Time', 'Sender',
             'Equipment Code', 'HMR', 'Work Done', 'Source File']]

    # HMR stays numeric (for Excel calculations) but displays cleanly:
    # whole numbers as "28441", decimals as "29733.4". Empty -> blank cell.
    df['HMR'] = pd.to_numeric(df['HMR'], errors='coerce')

    print(f"\nWriting {len(df)} records to maintenance_report.xlsx ...")
    write_excel(df, OUTPUT_FILE)

    print(f"\n[DONE] Output saved to:")
    print(f"  {OUTPUT_FILE}")
    print(f"\nSummary:")
    print(f"  Total records:    {len(df)}")
    print(f"  With HMR:         {df['HMR'].notna().sum()}")
    print(f"  Without HMR:      {df['HMR'].isna().sum()}")
    print(f"  Unique equipment: {df['Equipment Code'].nunique()}")
    if len(df):
        print(f"  Date range:       {df['Date'].iloc[0]} to {df['Date'].iloc[-1]}")


if __name__ == '__main__':
    main()
