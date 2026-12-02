"""Teachers by Score Band (HOD + Dean) Excel in the Feedback Summary Report layout,
with a column picker and preview.  Kept apart from ``summary_excel``, whose own report
has its own column choices.  No student identity is read.
"""
from io import BytesIO

from . import db, services
from .analytics import band_for
from .summary_excel import (_AY_SQL, _JOIN_SQL, _add_logo, _clean, _lines, _phase_label,
                            _roman, _sheet_title)
from .teacher_report import _CATEGORY, overall_average

# key -> (heading, width).  The first ten are the college's Summary Report columns, in
# order; the rest are optional extras of the score-band download (off by default).
# ``questions`` expands into one column per question.
_COLS = {
    'sno': ('S.no', 8), 'staff': ('Staff Name', 30), 'emp': ('Employee ID', 14),
    'subject': ('Subject Name', 52), 'semester': ('Semester', 11),
    'section': ('Branch-Section', 24), 'eligible': ('Total Eligible Students', 16),
    'responded': ('Responded Students', 16), 'total': ('Total Percentage', 16),
    'overall': ('Overall Percentage', 16), 'email': ('Email', 32),
    'band': ('Score Band', 28), 'type': ('Feedback Type', 24),
    'not_responded': ('Not Responded Students', 16),
    'response_rate': ('Response Rate %', 14), 'subject_code': ('Subject Code', 16),
    'department': ('Department', 14), 'academic_year': ('Academic Year', 14),
    'phase': ('Phase', 11), 'questions': ('Question-wise Scores', 24)}
DEFAULT_COLUMN_KEYS = ('sno', 'staff', 'emp', 'subject', 'semester', 'section',
                       'eligible', 'responded', 'total', 'overall')
ALL_COLUMN_KEYS = DEFAULT_COLUMN_KEYS + (
    'email', 'band', 'type', 'not_responded', 'response_rate', 'subject_code',
    'department', 'academic_year', 'phase', 'questions')
# Row values that need no special handling.
_PLAIN_ROW_KEYS = ('subject', 'semester', 'section', 'eligible', 'responded', 'band', 'type',
                   'not_responded', 'response_rate', 'subject_code', 'department',
                   'academic_year', 'phase')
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


def _label(key):
    return key[2:] if key.startswith('q:') else _COLS[key][0]


def _width(key):
    return _COLS['questions'][1] if key.startswith('q:') else _COLS[key][1]


def _expand(columns, rows):
    """Replace 'questions' by one 'q:<question text>' key per question in ``rows``."""
    out = []
    for key in columns:
        if key == 'questions':
            out += ['q:' + t for t in dict.fromkeys(t for r in rows for t in r['questions'])]
        else:
            out.append(key)
    return tuple(out) or ('subject',)     # only questions picked and none to show


def _row_values(r):
    """{column key: value} of one summary row ('-' / None handled by the caller)."""
    values = {k: r[k] for k in _PLAIN_ROW_KEYS}
    values['total'] = r['percent']
    values.update(('q:' + text, score) for text, score in r['questions'].items())
    return values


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
    columns = _expand(columns, rows)
    last = len(columns)
    widths = [_width(k) for k in columns]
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
        c = ws.cell(3, i, _label(key))
        c.font = Font(name='Times New Roman', bold=True, size=11)
        c.fill, c.border, c.alignment = head_fill, border, center
    ws.row_dimensions[3].height = max(
        34, max(15 * _lines(_label(k), _width(k)) + 5 for k in columns))
    # Data: the teacher columns are merged over a teacher's rows.
    row_no = 4
    for g in _group_rows(rows):
        items, start = g['items'], row_no
        for r in items:
            values = _row_values(r)
            for key, i in pos.items():
                value = None
                if key not in TEACHER_COLUMN_KEYS:
                    value = values.get(key)
                    if value is None or value == '':
                        value = '-'
                c = ws.cell(row_no, i, value)
                c.font, c.border = font, border
                c.alignment = left if key in ('staff', 'subject', 'email') else center
                if ((key in ('total', 'response_rate') or key.startswith('q:'))
                        and isinstance(value, (int, float))):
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
_LAB_CATEGORIES = ('second', 'lab')       # both are shown as "<subject> Lab"


def _form_details(form_ids):
    """{form_id: row} with the subject code, academic year and phase of each form."""
    ids = sorted(set(form_ids))
    out = {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        for row in db.query(
                f"""SELECT f.id AS fid, COALESCE(f.subject_code, f.snapshot_subject_code, '') AS code,
                           {_AY_SQL} AS ay, COALESCE(f.phase, '') AS phase
                      FROM feedback_forms f {_JOIN_SQL}
                     WHERE f.id IN ({','.join('?' * len(chunk))})""", tuple(chunk)):
            out[row['fid']] = row
    return out


def enrich_band_rows(bands):
    """Copy of ``bands`` whose rows also carry what the summary layout needs:
    ``section`` ("BCA I SEM - Time Table-1"), ``eligible`` (active students enrolled in
    the teacher's sessions of the form) and ``semester`` (roman numeral).

    Only counts are read - no student identity.  Call inside a request / app context.
    """
    sem_cache = {}
    details = _form_details(r['form_id'] for b in bands for r in b['rows'] if r.get('form_id'))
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
            form = details.get(r.get('form_id'))
            if form:
                r['subject_code'] = r.get('subject_code') or form['code']
                r['academic_year'] = form['ay']
                r['phase'] = form['phase']
            rows.append(r)
        out.append(dict(band, rows=rows))
    return out


def band_sheet_rows(band_rows):
    """Band rows -> summary rows, teachers A-Z, then subject and section.

    The score is the band row's own overall score, so the file always agrees with the
    band list on screen.  Second and Lab faculty rows both read "<subject> Lab" (not added
    twice), the same wording as the Summary Report and the teacher PDF.
    """
    out = []
    for r in band_rows:
        subject = _clean(r.get('subject_name') or r.get('subject_code') or r.get('title') or '')
        if r.get('category') in _LAB_CATEGORIES and not subject.lower().endswith('lab'):
            subject = f'{subject} Lab'.strip()
        responded = r.get('valid_responses') or r.get('response_count') or 0
        score = r.get('overall_score')
        percent = round(float(score), 2) if score is not None else None
        eligible = r.get('eligible') if r.get('eligible') is not None else responded
        band = band_for(score)
        questions = {}
        for c in r.get('criteria') or []:
            text = _clean(c.get('text')) or 'Question'
            if text in questions:             # the same wording twice in one form: keep both
                text = f'{text} (2)'
            questions[text] = c.get('score')
        out.append({
            'teacher_id': r.get('teacher_user_id') or r.get('teacher_emp_code') or r.get('teacher_name'),
            'teacher': _clean(r.get('teacher_name') or 'Faculty'),
            'emp_code': r.get('teacher_emp_code') or '', 'subject': subject,
            'email': r.get('teacher_email') or '',
            'semester': r.get('semester') or '', 'section': r.get('section') or '',
            'eligible': eligible, 'responded': responded, 'percent': percent,
            'band': band['label'] if band else '',
            'type': _CATEGORY.get(r.get('category') or 'main', (0, ''))[1],
            'not_responded': eligible - responded,
            'response_rate': round(responded * 100 / eligible, 2) if eligible else None,
            'subject_code': _clean(r.get('subject_code')),
            'department': _department_text([{'section': r.get('section') or ''}]),
            'academic_year': r.get('academic_year') or '',
            'phase': _phase_label(r.get('phase')), 'questions': questions})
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
    columns = _expand(columns, rows)
    groups = []
    for g in _group_rows(rows):
        groups.append({
            'serial': g['serial'], 'staff': g['teacher'], 'emp': g['emp_code'],
            'email': g['email'], 'overall': g['overall'],
            'rows': [_row_values(r) for r in g['items']]})
    return {'title': title, 'department': _department_text(rows),
            'columns': [{'key': k, 'label': _label(k), 'teacher': k in TEACHER_COLUMN_KEYS}
                        for k in columns],
            'groups': groups, 'total_teachers': len(order), 'shown_teachers': len(groups),
            'truncated': len(order) > len(groups)}


def build_band_summary_pdf(bands, title, filter_lines=None, columns=None, notice='',
                           generated_at='', footer=''):
    """The same table as the Excel's 'All bands' sheet, as a PDF: the chosen columns, one
    teacher group per teacher with S.no / Staff Name / Employee ID / Overall merged over the
    teacher's rows.  Landscape once there are more than seven columns.  ``bands`` rows
    should come from :func:`enrich_band_rows`.  Counts only - no student identity."""
    from html import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from .reports import _PENDING_LOGO

    rows = band_sheet_rows([r for b in bands for r in b['rows']])
    columns = _expand(pick_columns(columns) if columns else DEFAULT_COLUMN_KEYS, rows)
    page = landscape(A4) if len(columns) > 7 else A4
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=page, leftMargin=10 * mm, rightMargin=10 * mm,
                            topMargin=10 * mm, bottomMargin=14 * mm, title=title,
                            author='Faculty Feedback System')
    raw = [_width(k) for k in columns]
    scale = doc.width / (sum(raw) * 2.2)          # Excel character widths -> points, then fit
    widths = [w * 2.2 * scale for w in raw]
    size = 9 if sum(raw) * 2.2 * 0.72 <= doc.width else 7.5

    def st(name, bold=False, **kw):
        kw.setdefault('fontSize', size)
        kw.setdefault('leading', kw['fontSize'] * 1.25)
        return ParagraphStyle(name, fontName='Times-Bold' if bold else 'Times-Roman', **kw)

    cell, centre = st('c'), st('cc', alignment=1)
    head = st('h', bold=True, alignment=1)
    boldc = st('bc', bold=True, alignment=1)
    ttl = st('t', bold=True, alignment=1, fontSize=12, leading=16)
    note = st('n', fontSize=8.5, leading=11, textColor=colors.HexColor('#333333'))

    def p(text, style=cell):
        return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)

    logo_w, logo_h = ImageReader(_PENDING_LOGO).getSize()
    dept = _department_text(rows)
    story = [Image(_PENDING_LOGO, width=48 * mm, height=48 * mm * logo_h / logo_w), Spacer(1, 2 * mm),
             p(f'DEPARTMENT OF  {dept}' if dept else 'DEPARTMENT OF', ttl),
             p(f'{title} (Feedback Summary Report)', ttl), Spacer(1, 2 * mm)]
    notice = (notice or '').strip()
    if notice:
        box = Table([[p('Notice to the teachers', head)], [p(notice)]], colWidths=[doc.width])
        box.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.6, colors.black),
                                 ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]))
        story += [box, Spacer(1, 3 * mm)]

    pos = {k: i for i, k in enumerate(columns)}
    data, spans = [[p(_label(k), head) for k in columns]], []
    for g in _group_rows(rows):
        start = len(data)
        emp = g['emp_code']
        teacher_values = {'sno': g['serial'], 'staff': g['teacher'], 'emp': emp,
                          'overall': '-' if g['overall'] is None else f"{g['overall']:.2f}",
                          'email': g['email']}
        for r in g['items']:
            values = _row_values(r)
            row = []
            for key in columns:
                if key in TEACHER_COLUMN_KEYS:
                    row.append(p(teacher_values[key], boldc if key == 'overall' else
                                 (cell if key in ('staff', 'email') else centre))
                               if len(data) == start else '')
                    continue
                v = values.get(key)
                if v is None or v == '':
                    v = '-'
                elif (key in ('total', 'response_rate') or key.startswith('q:')) and isinstance(v, (int, float)):
                    v = f'{v:.2f}'
                row.append(p(v, cell if key == 'subject' else centre))
            data.append(row)
        if len(g['items']) > 1:
            for key in TEACHER_COLUMN_KEYS:
                if key in pos:
                    spans.append(('SPAN', (pos[key], start), (pos[key], len(data) - 1)))
    if len(data) == 1:
        story.append(p('No teachers in this list.'))
    else:
        table = Table(data, colWidths=widths, repeatRows=1)
        table.setStyle(TableStyle([
            ('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#D9E1F2')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 4)] + spans))
        story.append(table)
    story.append(Spacer(1, 3 * mm))
    for line in [str(x) for x in (filter_lines or [])] + ([f'Generated: {generated_at}'] if generated_at else []):
        story.append(p(line, note))

    def decorate(canvas, _doc):
        canvas.saveState()
        canvas.setFont('Times-Roman', 8)
        canvas.drawString(doc.leftMargin, 7 * mm, footer or 'Faculty Feedback System')
        canvas.drawRightString(page[0] - doc.rightMargin, 7 * mm, f'Page {canvas.getPageNumber()}')
        canvas.restoreState()

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
