"""Import old teacher Phase 1 / Phase 2 percentages from an Excel workbook.

Rows go into ``historical_scores`` only.  Re-importing is safe: a row with the
same program, emp code, semester, subject and batch is updated, not duplicated.
"""
import re
from io import BytesIO

import openpyxl

COLUMNS = {
    'program': 'program', 'emp_code': 'emp code', 'teacher_name': 'teacher',
    'semester': 'semester', 'subject': 'subject', 'batch': 'batch',
    'phase1': 'phase 1 %', 'phase2': 'phase 2 %',
}
KEY = ('program', 'emp_code', 'semester', 'subject', 'batch')


class HistoryError(Exception):
    def __init__(self, problems):
        super().__init__('; '.join(problems))
        self.problems = problems


def academic_year(batch):
    """'2026 batch' -> '2026-27'. Any other wording is returned unchanged."""
    match = re.fullmatch(r'\s*(20\d{2})(\s*batch)?\s*', batch or '', re.I)
    if not match:
        return batch
    start = int(match.group(1))
    return f'{start}-{(start + 1) % 100:02d}'


def _text(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return ' '.join(str(value if value is not None else '').split())


def read_scores(data):
    """Return validated row dicts from every sheet, or raise HistoryError."""
    try:
        book = openpyxl.load_workbook(BytesIO(data), read_only=True, data_only=True)
        sheets = [(ws.title, list(ws.iter_rows(values_only=True))) for ws in book.worksheets]
    except Exception:
        raise HistoryError(['The file is not a valid .xlsx workbook.'])

    rows, problems, seen = [], [], set()
    for title, values in sheets:
        if not values:
            continue
        header = [_text(h).lower() for h in values[0]]
        missing = [name for name in COLUMNS.values() if name not in header]
        if missing:
            problems.append(f'Sheet "{title}": missing column(s): {", ".join(missing)}.')
            continue
        index = {field: header.index(name) for field, name in COLUMNS.items()}
        for number, raw in enumerate(values[1:], start=2):
            if all(v is None or _text(v) == '' for v in raw):
                continue
            where = f'Sheet "{title}" row {number}'
            cell = {f: raw[i] if i < len(raw) else None for f, i in index.items()}
            row = {f: _text(cell[f]) for f in
                   ('program', 'emp_code', 'teacher_name', 'subject', 'batch')}
            empty = [COLUMNS[f] for f, v in row.items() if not v]
            if empty:
                problems.append(f'{where}: empty {", ".join(empty)}.')
                continue
            semester = _text(cell['semester'])
            if semester not in {str(n) for n in range(1, 9)}:
                problems.append(f'{where}: semester must be 1 to 8.')
                continue
            row['semester'] = int(semester)
            bad = False
            for field in ('phase1', 'phase2'):
                text = _text(cell[field]).rstrip('%')
                try:
                    score = float(text) if text not in ('', '-') else None
                except ValueError:
                    score = -1
                if score is not None and not 0 <= score <= 100:
                    problems.append(f'{where}: {COLUMNS[field]} must be between 0 and 100.')
                    bad = True
                row[field] = score
            if bad:
                continue
            key = tuple(row[f] for f in KEY)
            if key in seen:
                problems.append(f'{where}: repeats an earlier row.')
                continue
            seen.add(key)
            rows.append(row)
    if problems:
        raise HistoryError(problems[:20])
    if not rows:
        raise HistoryError(['The workbook has no data rows.'])
    return rows


def summarize(rows):
    return {'rows': len(rows),
            'teachers': len({r['emp_code'] for r in rows}),
            'programs': ', '.join(sorted({r['program'] for r in rows})),
            'batches': ', '.join(sorted({r['batch'] for r in rows}))}


def save_scores(conn, rows, user_id):
    """Insert new rows and update existing ones in a single transaction."""
    added = updated = 0
    try:
        for r in rows:
            key = tuple(r[f] for f in KEY)
            found = conn.execute(
                'SELECT id FROM historical_scores WHERE program=? AND emp_code=? '
                'AND semester=? AND subject=? AND batch=?', key).fetchone()
            values = (r['teacher_name'], r['phase1'], r['phase2'], user_id)
            if found:
                conn.execute(
                    'UPDATE historical_scores SET teacher_name=?, phase1=?, phase2=?, '
                    'imported_by=? WHERE id=?', values + (found[0],))
                updated += 1
            else:
                conn.execute(
                    'INSERT INTO historical_scores(program, emp_code, semester, subject, batch, '
                    'teacher_name, phase1, phase2, imported_by) VALUES(?,?,?,?,?,?,?,?,?)',
                    key + values)
                added += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {'added': added, 'updated': updated}


MAX_DELETE = 20000


def parse_ids(raw):
    """'3,5,8' -> [3, 5, 8]. Anything that is not a positive whole number is rejected."""
    ids = []
    for part in (raw or '').split(','):
        part = part.strip()
        if not part:
            continue
        if not re.fullmatch(r'[0-9]{1,12}', part) or int(part) < 1:
            raise HistoryError(['The selected rows were not understood. Reload the page and try again.'])
        ids.append(int(part))
    ids = list(dict.fromkeys(ids))
    if len(ids) > MAX_DELETE:
        raise HistoryError([f'Too many rows selected at once (limit {MAX_DELETE}).'])
    return ids


def delete_scores(conn, ids):
    """Delete the chosen old-score rows in one transaction; returns how many existed.

    Only ``historical_scores`` is touched: current feedback and results are not.
    """
    ids = list(dict.fromkeys(ids))
    deleted = 0
    try:
        for start in range(0, len(ids), 500):
            chunk = tuple(ids[start:start + 500])
            marks = ','.join('?' * len(chunk))
            found = conn.execute(
                f'SELECT COUNT(*) FROM historical_scores WHERE id IN ({marks})', chunk).fetchone()
            conn.execute(f'DELETE FROM historical_scores WHERE id IN ({marks})', chunk)
            deleted += found[0]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return deleted
