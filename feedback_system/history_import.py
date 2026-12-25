"""Import old teacher Phase 1 / Phase 2 percentages from an Excel workbook.

Typed and legacy rows have separate storage.  Re-importing is safe: a row with the
same program, emp code, semester, subject, batch and faculty type is updated, not duplicated.
"""
import re
from io import BytesIO

import openpyxl
from openpyxl.worksheet.datavalidation import DataValidation

# Prefix typed row IDs so the admin can select records from both tables safely.
SCORE_ROWS = """SELECT * FROM (
    SELECT CAST(id AS TEXT) AS id, program, emp_code, teacher_name, semester, subject,
           batch, phase1, phase2, '' AS faculty_type FROM historical_scores
    UNION ALL
    SELECT 't' || CAST(id AS TEXT), program, emp_code, teacher_name, semester, subject,
           batch, phase1, phase2, faculty_type FROM historical_faculty_scores
) AS imported_scores"""

COLUMNS = {
    'program': 'program', 'emp_code': 'emp code', 'teacher_name': 'teacher name',
    'semester': 'semester', 'subject': 'subject', 'batch': 'batch',
    'phase1': 'phase 1 %', 'phase2': 'phase 2 %', 'faculty_type': 'faculty type',
}
KEY = ('program', 'emp_code', 'semester', 'subject', 'batch')
# Other header names that are accepted for each column (the first row of every sheet).
ALIASES = {
    'program': ('program', 'department'),
    'emp_code': ('emp code', 'employee id', 'employee code', 'emp id'),
    'teacher_name': ('teacher', 'staff name', 'teacher name', 'faculty name'),
    'semester': ('semester', 'sem'),
    'subject': ('subject', 'subject name'),
    'batch': ('batch', 'academic year'),
    'phase1': ('phase 1 %', 'phase 1'),
    'phase2': ('phase 2 %', 'phase 2'),
    'faculty_type': ('faculty type', 'type', 'faculty type (optional)'),
}
# On these columns a blank cell under a teacher's first row (merged cells) repeats the cell above.
CARRY = ('program', 'semester', 'subject')


def blank_template_xlsx():
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Teacher scores'
    sheet.append([label.title() for label in COLUMNS.values()])
    sheet.freeze_panes = 'A2'
    choices = DataValidation(type='list', formula1='"Theory,Lab,Second"', allow_blank=True,
                             showErrorMessage=True, showInputMessage=True)
    choices.prompt = 'Optional. Choose Theory, Lab or Second, or leave blank.'
    choices.error = choices.prompt
    sheet.add_data_validation(choices)
    choices.add('I2:I1048576')
    for field, cell in zip(COLUMNS, sheet[1]):
        column = sheet.column_dimensions[cell.column_letter]
        column.width = 32 if field in ('teacher_name', 'subject') else 18
        if field in ('emp_code', 'batch'):
            column.number_format = '@'
        cell.font = openpyxl.styles.Font(bold=True)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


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


def normalize_batch(batch):
    """'2026-27' -> '2026 batch' (the stored wording). Anything else is returned unchanged."""
    match = re.fullmatch(r'\s*(20\d{2})\s*[-/]\s*(\d{2}|\d{4})\s*', batch or '')
    if match:
        start = int(match.group(1))
        if int(match.group(2)) % 100 == (start + 1) % 100:
            return f'{start} batch'
    return batch


def _batch_spellings(batch):
    """The stored wording and the 'YYYY-YY' wording of the same batch (old imports may use either)."""
    return (batch, academic_year(batch))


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
        index = {field: next((header.index(n) for n in names if n in header), None)
                 for field, names in ALIASES.items()}
        missing = [COLUMNS[f] for f, i in index.items() if i is None and f != 'faculty_type']
        if missing:
            problems.append(f'Sheet "{title}": missing column(s): {", ".join(missing)}.')
            continue
        last = {}
        for number, raw in enumerate(values[1:], start=2):
            if all(v is None or _text(v) == '' for v in raw):
                continue
            where = f'Sheet "{title}" row {number}'
            cell = {f: raw[i] if i is not None and i < len(raw) else None for f, i in index.items()}
            # Teacher-wise layout: teacher and code are written once; the rows under them
            # (merged cells) leave them blank and repeat the program, semester and subject.
            if last and not _text(cell['teacher_name']) and not _text(cell['emp_code']):
                cell['teacher_name'], cell['emp_code'] = last['teacher_name'], last['emp_code']
                for f in CARRY:
                    if not _text(cell[f]):
                        cell[f] = last[f]
            last = {f: cell[f] for f in ('teacher_name', 'emp_code') + CARRY}
            row = {f: _text(cell[f]) for f in
                   ('program', 'emp_code', 'teacher_name', 'subject', 'batch')}
            empty = [COLUMNS[f] for f, v in row.items() if not v]
            if empty:
                problems.append(f'{where}: empty {", ".join(empty)}.')
                continue
            row['batch'] = normalize_batch(row['batch'])
            semester = _text(cell['semester'])
            if semester not in {str(n) for n in range(1, 13)}:
                problems.append(f'{where}: semester must be 1 to 12.')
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
            role = _text(cell['faculty_type']).casefold().removesuffix(' faculty')
            role = 'main' if role == 'theory' else role  # sheets may say Theory or Main
            if role not in ('', 'main', 'lab', 'second'):
                problems.append(f'{where}: Faculty Type must be Theory, Lab, Second or blank.')
                continue
            row['faculty_type'] = role
            key = tuple(row[f] for f in KEY) + (role,)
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
            role = r.get('faculty_type')
            table = 'historical_faculty_scores' if role else 'historical_scores'
            role_args = (role,) if role else ()
            found = conn.execute(
                f'SELECT id FROM {table} WHERE program=? AND emp_code=? '
                'AND semester=? AND subject=? AND batch IN (?, ?)' +
                (' AND faculty_type=?' if role else ''),
                key[:4] + _batch_spellings(r['batch']) + role_args).fetchone()
            values = (r['teacher_name'], r['phase1'], r['phase2'], user_id)
            if found:
                conn.execute(
                    f'UPDATE {table} SET teacher_name=?, phase1=?, phase2=?, '
                    'imported_by=? WHERE id=?', values + (found[0],))
                updated += 1
            else:
                fields = KEY + ('teacher_name', 'phase1', 'phase2', 'imported_by')
                if role:
                    fields += ('faculty_type',)
                marks = ','.join('?' * len(fields))
                conn.execute(f"INSERT INTO {table}({','.join(fields)}) VALUES({marks})",
                             key + values + role_args)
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
        if not re.fullmatch(r't?[0-9]{1,12}', part) or int(part.lstrip('t')) < 1:
            raise HistoryError(['The selected rows were not understood. Reload the page and try again.'])
        ids.append(part if part.startswith('t') else int(part))
    ids = list(dict.fromkeys(ids))
    if len(ids) > MAX_DELETE:
        raise HistoryError([f'Too many rows selected at once (limit {MAX_DELETE}).'])
    return ids


def delete_scores(conn, ids):
    """Delete the chosen old-score rows in one transaction; returns how many existed.

    Only historical score tables are touched: current feedback and results are not.
    """
    ids = list(dict.fromkeys(ids))
    deleted = 0
    try:
        for typed, table in ((False, 'historical_scores'), (True, 'historical_faculty_scores')):
            selected = {int(str(i).lstrip('t')) for i in ids if str(i).startswith('t') == typed}
            selected = list(selected)
            for start in range(0, len(selected), 500):
                chunk = tuple(selected[start:start + 500])
                marks = ','.join('?' * len(chunk))
                found = conn.execute(
                    f'SELECT COUNT(*) FROM {table} WHERE id IN ({marks})', chunk).fetchone()
                conn.execute(f'DELETE FROM {table} WHERE id IN ({marks})', chunk)
                deleted += found[0]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return deleted
