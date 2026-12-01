"""Teachers by Score Band (HOD + Dean) Excel in the Feedback Summary Report layout,
with a column picker and preview.  Kept apart from ``summary_excel``, whose own report
has its own column choices.  No student identity is read.
"""
from io import BytesIO

from . import db, services
from .summary_excel import _add_logo, _clean, _lines, _roman, _sheet_title
from .teacher_report import overall_average

# key -> (heading, width).  The first ten are the college's Summary Report columns, in
# order; ``email`` is an optional extra of the score-band download (off by default).
_COLS = {
    'sno': ('S.no', 8), 'staff': ('Staff Name', 30), 'emp': ('Employee ID', 14),
    'subject': ('Subject Name', 52), 'semester': ('Semester', 11),
    'section': ('Branch-Section', 24), 'eligible': ('Total Eligible Students', 16),
    'responded': ('Responded Students', 16), 'total': ('Total Percentage', 16),
    'overall': ('Overall Percentage', 16), 'email': ('Email', 32)}
DEFAULT_COLUMN_KEYS = ('sno', 'staff', 'emp', 'subject', 'semester', 'section',
                       'eligible', 'responded', 'total', 'overall')
ALL_COLUMN_KEYS = DEFAULT_COLUMN_KEYS + ('email',)
# Filled once per teacher and merged over that teacher's rows.
TEACHER_COLUMN_KEYS = ('sno', 'staff', 'emp', 'overall', 'email')


def column_options():
    """[(key, heading, checked_by_default)] for the column picker."""
    return [(k, _COLS[k][0], k in DEFAULT_COLUMN_KEYS) for k in ALL_COLUMN_KEYS]


def pick_columns(requested=None):
    """Valid column keys in the sheet's own order.

    ``requested`` is a list of keys or of comma-separated keys (a query string's
    ``cols``).  Unknown names are ignored; nothing valid (or nothing asked) gives the
    default ten columns, so a bad request can never produce an empty sheet.
    """
    wanted = {k.strip().lower() for item in (requested or []) for k in str(item).split(',')}
    picked = tuple(k for k in ALL_COLUMN_KEYS if k in wanted)
    return picked or DEFAULT_COLUMN_KEYS


def _group_rows(rows):
    """Consecutive rows of one teacher -> [{serial, teacher_id, teacher, emp_code, email,
    overall, items}].  ``overall`` is the mean of the rows' scores, like the teacher PDF."""
    groups = []
    for r in rows:
        if not groups or groups[-1]['teacher_id'] != r['teacher_id']:
            groups.append({'teacher_id': r['teacher_id'], 'items': []})
        groups[-1]['items'].append(r)
    for serial, g in enumerate(groups, 1):
        first = g['items'][0]
        g.update(serial=serial, teacher=first['teacher'], emp_code=first['emp_code'],
                 email=first.get('email') or '',
                 overall=overall_average([{'average': r['percent']} for r in g['items']]))
    return groups


def _write_sheet(ws, heading, subtitle, rows, notes=None, columns=DEFAULT_COLUMN_KEYS):
    """Lay one worksheet out in the college's Feedback Summary Report format.

    ``rows``: [{teacher_id, teacher, emp_code, subject, semester, section, eligible,
    responded, percent}] already ordered; consecutive rows of one teacher share the
    merged S.no / Staff Name / Employee ID / Overall Percentage cells.  ``columns`` are
    the keys to write (see :func:`pick_columns`).  ``notes`` are plain lines (filters,
    time stamp) written under the table.  Shared by the Summary Report and the
    Teachers-by-Score-Band Excel so both look identical.
    """
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style='thin', color='000000')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill('solid', fgColor='D9E1F2')
    center = Alignment(horizontal='center', vertical='center', wrap_text=True)
    left = Alignment(horizontal='left', vertical='center', wrap_text=True)
    columns = tuple(columns)
    last = len(columns)
    widths = [_COLS[k][1] for k in columns]
    pos = {k: i for i, k in enumerate(columns, 1)}
    font = Font(name='Times New Roman', size=11)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    # Row 1: logo + college line.
    if last > 1:
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last)
    logo_h = _add_logo(ws, widths)
    top = ws.cell(1, 1, 'Applicable for Students of Aditya Engineering College (A)')
    top.font = Font(name='Times New Roman', bold=True, size=12)
    top.alignment = Alignment(horizontal='center', vertical='bottom')
    ws.row_dimensions[1].height = (logo_h + 34) * 0.75 if logo_h else 24
    # Row 2: department + report title.
    if last > 1:
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=last)
    title = ws.cell(2, 1, f'{heading}\n{subtitle}')
    title.font = Font(name='Times New Roman', bold=True, size=13)
    title.alignment = center
    ws.row_dimensions[2].height = 42
    # Row 3: column headings.
    for i, key in enumerate(columns, 1):
        c = ws.cell(3, i, _COLS[key][0])
        c.font = Font(name='Times New Roman', bold=True, size=11)
        c.fill, c.border, c.alignment = head_fill, border, center
    ws.row_dimensions[3].height = 34
    # Data: the teacher columns are merged over a teacher's rows.
    row_no = 4
    for g in _group_rows(rows):
        items, start = g['items'], row_no
        for r in items:
            row_values = {
                'subject': r['subject'], 'semester': r['semester'], 'section': r['section'],
                'eligible': r['eligible'], 'responded': r['responded'],
                'total': r['percent'] if r['percent'] is not None else '-'}
            for key, i in pos.items():
                c = ws.cell(row_no, i, row_values.get(key))
                c.font, c.border = font, border
                c.alignment = left if key in ('staff', 'subject', 'email') else center
                if key == 'total' and r['percent'] is not None:
                    c.number_format = '0.00'
            # Tall enough for a long subject or (single-row teacher) a long name.
            lines = max(_lines(r['subject'], _COLS['subject'][1]) if 'subject' in pos else 1,
                        _lines(g['teacher'], _COLS['staff'][1])
                        if 'staff' in pos and len(items) == 1 else 1)
            ws.row_dimensions[row_no].height = max(20, 15 * lines + 5)
            row_no += 1
        emp = g['emp_code']
        teacher_values = {
            'sno': g['serial'], 'staff': g['teacher'],
            'emp': int(emp) if str(emp).isdigit() else emp,
            'overall': g['overall'] if g['overall'] is not None else '-',
            'email': g['email']}
        for key in TEACHER_COLUMN_KEYS:
            if key in pos:
                cell = ws.cell(start, pos[key], teacher_values[key])
                if key == 'overall':
                    cell.font = Font(name='Times New Roman', bold=True, size=11)
                    if g['overall'] is not None:
                        cell.number_format = '0.00'
                if row_no - 1 > start:
                    ws.merge_cells(start_row=start, start_column=pos[key],
                                   end_row=row_no - 1, end_column=pos[key])
    if notes:
        row_no += 1
        for line in notes:
            ws.cell(row_no, 1, str(line)).font = Font(name='Times New Roman', italic=True, size=10)
            row_no += 1
    ws.freeze_panes = 'A4'
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = '3:3'


# --------------------------------------------------------------------------- #
# Teachers by Score Band (HOD + Dean) in the same layout
# --------------------------------------------------------------------------- #
_CATEGORY_SUFFIX = {'second': 'Second Faculty', 'lab': 'Lab Faculty'}


def enrich_band_rows(bands):
    """Copy of ``bands`` whose rows also carry what the summary layout needs:
    ``section`` ("BCA I SEM - Time Table-1"), ``eligible`` (active students enrolled in
    the teacher's sessions of the form) and ``semester`` (roman numeral).

    Only counts are read - no student identity.  Call inside a request / app context.
    """
    sem_cache = {}
    out = []
    for band in bands:
        rows = []
        for r in band['rows']:
            r = dict(r)
            sids = (services.teacher_form_session_ids(r['teacher_user_id'], r['form_id'])
                    if r.get('teacher_user_id') and r.get('form_id') else [])
            sections = services.sessions_by_section(sids)
            r['section'] = '; '.join(f"{s['branch']} - {s['timetable']}" for s in sections)
            responded = r.get('valid_responses') or r.get('response_count') or 0
            r['eligible'] = max(services.eligible_count_for_sessions(sids), responded)
            sem_id = r.get('semester_id')
            if sem_id and sem_id not in sem_cache:
                row = db.query('SELECT number FROM semesters WHERE id=?', (sem_id,), one=True)
                sem_cache[sem_id] = _roman(row['number']) if row else ''
            r['semester'] = sem_cache.get(sem_id, '')
            rows.append(r)
        out.append(dict(band, rows=rows))
    return out


def band_sheet_rows(band_rows):
    """Band rows -> summary rows, teachers A-Z, then subject and section.

    The score is the band row's own overall score, so the file always agrees with the
    band list on screen.  Second / Lab faculty rows say so after the subject, because
    the same teacher and subject can appear under several categories.
    """
    out = []
    for r in band_rows:
        subject = _clean(r.get('subject_name') or r.get('subject_code') or r.get('title') or '')
        suffix = _CATEGORY_SUFFIX.get(r.get('category'))
        if suffix:
            subject = f'{subject} ({suffix})' if subject else suffix
        responded = r.get('valid_responses') or r.get('response_count') or 0
        score = r.get('overall_score')
        out.append({
            'teacher_id': r.get('teacher_user_id') or r.get('teacher_emp_code') or r.get('teacher_name'),
            'teacher': _clean(r.get('teacher_name') or 'Faculty'),
            'emp_code': r.get('teacher_emp_code') or '', 'subject': subject,
            'email': r.get('teacher_email') or '',
            'semester': r.get('semester') or '', 'section': r.get('section') or '',
            'eligible': r.get('eligible') if r.get('eligible') is not None else responded,
            'responded': responded,
            'percent': round(float(score), 2) if score is not None else None})
    out.sort(key=lambda x: (x['teacher'].lower(), str(x['teacher_id']),
                            x['subject'].lower(), x['section']))
    return out


def _department_text(rows):
    codes = []
    for r in rows:
        for part in (r['section'] or '').split('; '):
            code = part.split(' - ')[0].strip()
            if code and code not in codes:
                codes.append(code)
    return ', '.join(codes).upper()


def build_band_workbook(bands, title, filter_lines=None, columns=None):
    """Excel for the Teachers by Score Band downloads, in the Feedback Summary Report
    layout: an 'All bands' sheet (every band, one teacher group per teacher) plus one
    sheet per non-empty band.  ``bands`` rows should come from :func:`enrich_band_rows`
    (rows without it still work; section / eligible then fall back to blank / responses).
    ``columns``: keys to include (see :func:`pick_columns`); default is the ten standard ones.
    """
    from openpyxl import Workbook

    columns = pick_columns(columns) if columns else DEFAULT_COLUMN_KEYS

    notes = [str(x) for x in (filter_lines or [])]
    sheets = []
    everything = [r for b in bands for r in b['rows']]
    sheets.append(('All bands', 'All bands', title, band_sheet_rows(everything)))
    for b in bands:
        if b['rows']:
            sheets.append((b['label'], b['label'], f"Teachers by Score Band \u2014 {b['label']}",
                           band_sheet_rows(b['rows'])))
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for name, _label, heading, rows in sheets:
        ws = wb.create_sheet(_sheet_title(name.replace('\u2013', '-'), used))
        dept = _department_text(rows)
        _write_sheet(ws, f'DEPARTMENT OF  {dept}' if dept else 'DEPARTMENT OF',
                     f'{heading} (Feedback Summary Report)', rows, notes, columns)
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


PREVIEW_MAX_TEACHERS = 25


def preview_payload(bands, title, columns=None, limit=PREVIEW_MAX_TEACHERS):
    """What the Excel would contain, as JSON-ready data for the on-screen preview.

    Same rows, order, merged teacher cells and Overall Percentage as the file.  Only the
    first ``limit`` teachers (A-Z) are enriched and returned, so the preview stays quick;
    ``total_teachers`` / ``truncated`` say so.  Counts only - no student identity.
    """
    columns = pick_columns(columns) if columns else DEFAULT_COLUMN_KEYS
    raw = [r for b in bands for r in b['rows']]
    keyed = sorted(raw, key=lambda r: (_clean(r.get('teacher_name') or 'Faculty').lower(),
                                       str(r.get('teacher_user_id') or r.get('teacher_emp_code')
                                           or r.get('teacher_name'))))

    def tkey(r):
        return r.get('teacher_user_id') or r.get('teacher_emp_code') or r.get('teacher_name')

    order = []
    for r in keyed:
        if tkey(r) not in order:
            order.append(tkey(r))
    keep = set(order[:limit])
    limited = [dict(b, rows=[r for r in b['rows'] if tkey(r) in keep]) for b in bands]
    rows = band_sheet_rows([r for b in enrich_band_rows(limited) for r in b['rows']])
    groups = []
    for g in _group_rows(rows):
        groups.append({
            'serial': g['serial'], 'staff': g['teacher'], 'emp': g['emp_code'],
            'email': g['email'], 'overall': g['overall'],
            'rows': [{'subject': r['subject'], 'semester': r['semester'],
                      'section': r['section'], 'eligible': r['eligible'],
                      'responded': r['responded'], 'total': r['percent']}
                     for r in g['items']]})
    return {'title': title, 'department': _department_text(rows),
            'columns': [{'key': k, 'label': _COLS[k][0], 'teacher': k in TEACHER_COLUMN_KEYS}
                        for k in columns],
            'groups': groups, 'total_teachers': len(order), 'shown_teachers': len(groups),
            'truncated': len(order) > len(groups)}
