"""Per-teacher feedback report (Main + Second + Lab in one PDF).

The HOD prints it and hands it over.  The teacher can also download it from a
public page with Emp ID + access code (faculty sign-in does not exist).

Only closed / archived forms are included.  Everything is aggregated from the
anonymous answers; no student identity is ever read.
"""
import base64
import hashlib
import hmac
import os
import re
from io import BytesIO
from itertools import combinations
from xml.sax.saxutils import escape

from flask import (Blueprint, Response, current_app, flash, render_template,
                   request)
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (Image, PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

from . import db, scoring, services
from .security import (audit, clear_login_failures, login_locked,
                       register_login_failure)

bp = Blueprint('teacher_report', __name__)

_CATEGORY = {'main': (0, 'Main Faculty Feedback'),
             'second': (1, 'Second Faculty Feedback'),
             'lab': (2, 'Lab Faculty Feedback')}
CATEGORY_KEYS = tuple(_CATEGORY)          # ('main', 'second', 'lab')
_ROMAN = ('', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X')
_LOGO = os.path.join(os.path.dirname(__file__), 'static', 'img', 'aditya-logo.png')
_XLSX_LOGO = os.path.join(os.path.dirname(__file__), 'static', 'img', 'aditya-logo-excel.png')


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #
def report_forms(teacher_id, branch_ids=None, categories=None):
    """Closed / archived forms about this teacher.  ``branch_ids`` (an HOD's
    departments, or the branches an access code covers) limits them.
    ``categories`` (a subset of main / second / lab) keeps only those feedback types."""
    sql = f"""SELECT DISTINCT f.id, f.category, f.subject_code, f.subject_name,
                     f.snapshot_subject_code, f.title, f.phase, f.branch_id
                FROM feedback_forms f
                JOIN form_sessions fs ON fs.form_id=f.id
                JOIN class_sessions cs ON cs.id=fs.session_id
                {services.SFA_JOIN_SQL}
               WHERE {services.FACULTY_OF_FORM_SQL}=? AND f.is_deleted=0
                 AND f.status IN ('closed','archived')"""
    args = [teacher_id]
    if branch_ids is not None:
        ids = [int(b) for b in branch_ids]
        if not ids:
            return []
        sql += f" AND f.branch_id IN ({','.join('?' * len(ids))})"
        args += ids
    forms = [dict(r) for r in db.query(sql, tuple(args))]
    if categories is not None:
        wanted = set(categories)
        forms = [f for f in forms if (f['category'] or 'main') in wanted]
    forms.sort(key=lambda f: (_CATEGORY.get(f['category'] or 'main', (9, ''))[0],
                              f['subject_name'] or '', f['id']))
    return forms


def teachers_with_reports(branch_ids):
    """[{id, name, emp_code, forms, branches}] for faculty with a closed or
    archived form in these departments (one query)."""
    ids = [int(b) for b in branch_ids]
    if not ids:
        return []
    rows = db.query(
        f"""SELECT DISTINCT u.id, u.name, u.emp_code, f.id AS form_id, f.branch_id
              FROM feedback_forms f
              JOIN form_sessions fs ON fs.form_id=f.id
              JOIN class_sessions cs ON cs.id=fs.session_id
              {services.SFA_JOIN_SQL}
              JOIN users u ON u.id={services.FACULTY_OF_FORM_SQL}
             WHERE u.role='teacher' AND f.is_deleted=0
               AND f.status IN ('closed','archived')
               AND f.branch_id IN ({','.join('?' * len(ids))})
             ORDER BY u.name, u.id""", tuple(ids))
    teachers = {}
    for r in rows:
        t = teachers.setdefault(r['id'], {
            'id': r['id'], 'name': r['name'], 'emp_code': r['emp_code'],
            'form_ids': set(), 'branches': set()})
        t['form_ids'].add(r['form_id'])
        t['branches'].add(r['branch_id'])
    for t in teachers.values():
        t['forms'] = len(t.pop('form_ids'))
    return list(teachers.values())


def _section_parts(session_id, phase):
    """(semester roman, phase text, section code, academic year) of one class session."""
    row = db.query("""SELECT t.code, s.number, ay.name AS year FROM class_sessions cs
        JOIN timetables t ON t.id=cs.timetable_id
        JOIN semesters s ON s.id=t.semester_id
        LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
        WHERE cs.id=?""", (session_id,), one=True)
    number = row['number'] or 0
    semester = _ROMAN[number] if 0 < number < len(_ROMAN) else str(number)
    phase_text = {'phase1': 'Phase-I', 'phase2': 'Phase-II'}.get(phase)
    return semester, phase_text, row['code'], (row['year'] or '')


<<<<<<< ours
def _department_name(form):
    """Department (branch) the form belongs to, e.g. 'Computer Science and Engineering'."""
    try:                       # dict rows (PostgreSQL) and sqlite3.Row both support form[...]
        branch_id = form['branch_id']
    except (KeyError, IndexError):
        branch_id = None
=======
def _section_label(session_id, phase):
    semester, phase_text, code, _year = _section_parts(session_id, phase)
    return '_'.join(p for p in (f'{semester} SEM', phase_text, code) if p)


def _department(form):
    """(name, code) of the department (branch) a form belongs to, e.g.
    ('Computer Science and Engineering', 'CSE')."""
    branch_id = form.get('branch_id')
>>>>>>> theirs
    if not branch_id:
        return '', ''
    row = db.query('SELECT name, code FROM branches WHERE id=?', (branch_id,), one=True)
    return ((row['name'] or '', row['code'] or '') if row else ('', ''))


def _department_name(form):
    """Department (branch) the form belongs to, e.g. 'Computer Science and Engineering'."""
    return _department(form)[0]


def _form_entry(form, section, session_ids, parts=None):
    """One page: a form for one section."""
    scores = scoring.compute_form_scores(form['id'], min_responses=1,
                                         session_ids=session_ids)
    percent = {c['question_id']: c['score'] for c in scores['criteria']}
    tables, comments = {}, []
    for q in services.question_stats(form['id'], session_ids=session_ids):
        if q['qtype'] == 'text':
            comments += q['suggestions']
        elif q['options']:
            # Questions sharing a rating scale share one table.
            options = sorted(q['options'], key=lambda o: scoring.rating_rank(o['label']))
            columns = tuple(o['label'] for o in options)
            tables.setdefault(columns, []).append(
                {'text': q['text'], 'counts': [o['count'] for o in options],
                 'percent': percent.get(q['id'])})
    students = services.response_count(form['id'], session_ids=session_ids)
    marks = scoring.form_marks(form['id'], 0, session_ids=session_ids)
    semester, phase_text, section_code, year = parts or ('', None, '', '')
    return {
        'department': _department_name(form),
        'department_code': _department(form)[1],
        'semester': semester, 'phase': phase_text or '',
        'section_code': section_code, 'academic_year': year,
        'category': _CATEGORY.get(form['category'] or 'main', (0, 'Feedback'))[1],
        'subject': (form['subject_name'] or form['subject_code']
                    or form['snapshot_subject_code'] or form['title'] or ''),
        'section': section,
        'tables': list(tables.items()),
        'students': students,
        'average': marks['score_pct'] if students else None,
        'comments': comments,
    }


def report_entries(teacher_id, branch_ids=None, categories=None):
    entries = []
    for form in report_forms(teacher_id, branch_ids, categories):
        session_ids = services.teacher_form_session_ids(teacher_id, form['id'])
        for sec in services.sessions_by_section(session_ids):
            first = sec['session_ids'][0]
            entries.append(_form_entry(
                form, _section_label(first, form['phase']), sec['session_ids'],
                _section_parts(first, form['phase'])))
    return entries


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def _style(name, bold=False, **kw):
    kw.setdefault('fontSize', 10.5)
    kw.setdefault('leading', kw['fontSize'] * 1.3)
    return ParagraphStyle(name, fontName='Times-Bold' if bold else 'Times-Roman', **kw)


def build_pdf(reports, with_average=False):
    """``reports``: [{'name', 'emp_code', 'entries', 'access_code'?}].  Each form
    and section starts on its own page.  ``with_average`` puts each teacher's
    overall average summary page before their detailed pages."""
    cell, bold = _style('c'), _style('b', bold=True)
    mid, midb = _style('m', alignment=1), _style('mb', bold=True, alignment=1)
    head_style = _style('h', bold=True, alignment=1, fontSize=9.5)
    small = _style('s', fontSize=9, textColor=colors.HexColor('#444444'))
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=12 * mm, bottomMargin=14 * mm,
                            title='Faculty Feedback Report', author='Faculty Feedback System')
    width = doc.width
    grid = [('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]

    def p(text, style=cell):
        return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)

    def pct(value):
        return 'No responses' if value is None else f'{value:.2f}%'

    photos = _PhotoCache()
    story = []
    for report in reports:
        if with_average and report['entries']:
            if story:
                story.append(PageBreak())
            story += _average_page(report, width, photos)
        for number, entry in enumerate(report['entries']):
            if story:
                story.append(PageBreak())
            story += [Image(_LOGO, width=62 * mm, height=62 * mm * _logo_ratio()),
                      Spacer(1, 3 * mm)]
            photo = photos.get(report['emp_code'])
            rows = [
                [p(f"Faculty Name: {report['name']} ({report['emp_code']})", midb), ''],
                [p('Department', bold), p(entry.get('department') or '-', bold)],
                [p('Subject', bold), p(entry['subject'], bold)],
                [p('Branch-Sem-Section', bold), p(entry['section'], bold)],
                [p('Feedback', bold), p(entry['category'], bold)],
            ]
            if photo:
                # Photo in its own cell on the right, spanning every row.
                for r in rows:
                    r.append('')
                rows[0][2] = photo
                head = Table(rows, colWidths=[width * 0.30, width * 0.50, width * 0.20])
                head.setStyle(TableStyle(grid + [
                    ('SPAN', (0, 0), (1, 0)), ('SPAN', (2, 0), (2, len(rows) - 1)),
                    ('ALIGN', (2, 0), (2, len(rows) - 1), 'CENTER')]))
            else:
                head = Table(rows, colWidths=[width * 0.4, width * 0.6])
                head.setStyle(TableStyle(grid + [('SPAN', (0, 0), (-1, 0))]))
            story.append(head)
            for columns, rows in entry['tables']:
                first, last = width * 0.33, width * 0.15
                each = (width - first - last) / len(columns)
                data = [[''] + [p(c, head_style) for c in columns] + [p('Percentage', head_style)]]
                for row in rows:
                    data.append([p(row['text'])] + [p(n, mid) for n in row['counts']]
                                + [p(pct(row['percent']), mid)])
                table = Table(data, colWidths=[first] + [each] * len(columns) + [last],
                              repeatRows=1)
                table.setStyle(TableStyle(grid))
                story.append(table)
            total = Table([[p('No. of Students'), p(entry['students'], mid),
                            p('Average', mid), p(pct(entry['average']), mid)]],
                          colWidths=[width * 0.33, width * 0.12, width * 0.40, width * 0.15])
            total.setStyle(TableStyle(grid))
            story += [total, Spacer(1, 3 * mm)]
            if entry['comments']:
                # Numbered, bordered table; the heading row repeats on every page it spans.
                data = [[p('No.', head_style), p(f"Suggestions ({len(entry['comments'])})", midb)]]
                data += [[p(n, mid), p(comment)] for n, comment in enumerate(entry['comments'], 1)]
                table = Table(data, colWidths=[width * 0.08, width * 0.92], repeatRows=1)
                table.setStyle(TableStyle(grid + [
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eeeeee')),
                    ('VALIGN', (0, 1), (-1, -1), 'TOP')]))
                story.append(table)
            else:
                story += [p('Suggestions:', bold), p('No written comments.')]
            if number == 0 and report.get('access_code'):
                story += [Spacer(1, 6 * mm), p(
                    f"To download your report online: {report['url']}\n"
                    f"Emp ID: {report['emp_code']}    Access code: {report['access_code']}\n"
                    'Keep this code private.', small)]
    if not story:
        story.append(p('No closed feedback forms to report.', bold))
    doc.build(story)
    return buffer.getvalue()


def overall_average(entries):
    """Simple mean of the scores listed in the report (each row counts equally).
    Rows without responses are left out; None when nothing has a score."""
    scores = [round(float(e['average']), 2) for e in entries if e.get('average') is not None]
    return round(sum(scores) / len(scores) + 1e-9, 2) if scores else None


def _average_page(report, width, photos):
    """Flowables of one teacher's overall average summary page."""
    mid, midb = _style('m', alignment=1), _style('mb', bold=True, alignment=1)
    cell, head = _style('c'), _style('h', bold=True, alignment=1, fontSize=9.5)
    grid = [('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]

    def p(text, style=cell):
        return Paragraph(escape(str(text)), style)

    def pct(value):
        return 'No responses' if value is None else f'{value:.2f}%'

    story = []
    rows = [[p(f"Faculty Name: {report['name']} ({report['emp_code']})", midb)],
            [p('Overall Feedback Summary', midb)]]
    photo = photos.get(report['emp_code'])
    if photo:
        # Photo in its own cell on the right, spanning both rows.
        title = Table([rows[0] + [photo], rows[1] + ['']],
                      colWidths=[width * 0.80, width * 0.20])
        title.setStyle(TableStyle(grid + [
            ('SPAN', (1, 0), (1, 1)), ('ALIGN', (1, 0), (1, 1), 'CENTER')]))
    else:
        title = Table(rows, colWidths=[width])
        title.setStyle(TableStyle(grid))
    story += [Image(_LOGO, width=62 * mm, height=62 * mm * _logo_ratio()),
              Spacer(1, 3 * mm), title, Spacer(1, 4 * mm)]
    if not report['entries']:
        story.append(p('No closed feedback forms to report.', midb))
    else:
        data = [[p(h, head) for h in
                 ('No.', 'Feedback', 'Subject', 'Branch-Sem-Section', 'Students', 'Average')]]
        for n, e in enumerate(report['entries'], 1):
            data.append([p(n, mid), p(e['category']), p(e['subject']), p(e['section']),
                         p(e['students'], mid), p(pct(e['average']), mid)])
        data.append([p('Overall Average', midb), '', '', '', '',
                     p(pct(overall_average(report['entries'])), midb)])
        table = Table(data, repeatRows=1, colWidths=[
            width * w for w in (0.07, 0.20, 0.25, 0.23, 0.11, 0.14)])
        table.setStyle(TableStyle(grid + [
            ('SPAN', (0, -1), (4, -1)),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eeeeee')),
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#eeeeee'))]))
        story.append(table)
    return story


def build_average_pdf(*reports):
    """Summary for each teacher given: every feedback score and the overall
    average.  Each teacher starts on a new page."""
    midb = _style('mb', bold=True, alignment=1)
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=12 * mm, bottomMargin=14 * mm,
                            title='Overall Feedback Summary', author='Faculty Feedback System')
    width = doc.width
    photos = _PhotoCache()
    story = []
    for report in reports:
        if story:
            story.append(PageBreak())
        story += _average_page(report, width, photos)
    if not story:
        story.append(Paragraph('No closed feedback forms to report.', midb))
    doc.build(story)
    return buffer.getvalue()


def build_comments_pdf(*reports):
    """Written comments only: for each teacher, every subject / section with comments,
    grouped by subject then section.  Comments keep the order ``report_entries`` gives
    them (never answer or submission order), and no student identity is read."""
    cell, bold = _style('c'), _style('b', bold=True)
    mid, midb = _style('m', alignment=1), _style('mb', bold=True, alignment=1)
    head_style = _style('h', bold=True, alignment=1, fontSize=9.5)
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=12 * mm, bottomMargin=14 * mm,
                            title='Faculty Feedback Comments', author='Faculty Feedback System')
    width = doc.width
    grid = [('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]

    def p(text, style=cell):
        return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)

    photos = _PhotoCache()
    story = []
    for report in reports:
        entries = [e for e in report['entries'] if e['comments']]
        if not entries:
            continue
        if story:
            story.append(PageBreak())
        story += [Image(_LOGO, width=62 * mm, height=62 * mm * _logo_ratio()), Spacer(1, 3 * mm)]
        photo = photos.get(report['emp_code'])
        if photo:
            title = Table([[p('Written Comments', midb), photo]],
                          colWidths=[width * 0.80, width * 0.20])
            title.setStyle(TableStyle(grid + [('ALIGN', (1, 0), (1, 0), 'CENTER')]))
        else:
            title = Table([[p('Written Comments', midb)]], colWidths=[width])
            title.setStyle(TableStyle(grid))
        story += [title, Spacer(1, 4 * mm)]
        # Group by subject, then section (entries are already ordered by category/subject).
        subjects = {}
        for e in entries:
            subjects.setdefault((e['category'], e['subject']), []).append(e)
        for (category, subject), group in subjects.items():
            for e in group:
                data = [[p(f"{subject} - {e['section']} - {category}", bold), ''],
                        [p('No.', head_style),
                         p(f"Comments ({len(e['comments'])})", midb)]]
                data += [[p(n, mid), p(c)] for n, c in enumerate(e['comments'], 1)]
                table = Table(data, colWidths=[width * 0.08, width * 0.92], repeatRows=2)
                table.setStyle(TableStyle(grid + [
                    ('SPAN', (0, 0), (-1, 0)),
                    ('BACKGROUND', (0, 0), (-1, 1), colors.HexColor('#eeeeee')),
                    ('VALIGN', (0, 2), (-1, -1), 'TOP')]))
                story += [table, Spacer(1, 5 * mm)]
    if not story:
        story.append(p('No written comments to report.', bold))
    doc.build(story)
    return buffer.getvalue()


class _PhotoCache:
    """Teacher photos for the PDF, looked up once per Emp code.  A teacher without a
    photo (or an unreadable image) simply prints no photo."""
    BOX = (28 * mm, 34 * mm)            # max width, height (fits the details table)

    def __init__(self):
        self._seen = {}

    def get(self, emp_code):
        key = (emp_code or '').strip().upper()
        if key not in self._seen:
            self._seen[key] = self._load(key)
        found = self._seen[key]
        # A new flowable each time: the same one cannot sit on several pages.
        return Image(BytesIO(found[0]), width=found[1], height=found[2]) if found else None

    def _load(self, emp_code):
        from reportlab.lib.utils import ImageReader
        from . import photos
        try:
            found = photos.get_photo(emp_code) if emp_code else None
            if not found:
                return None
            w, h = ImageReader(BytesIO(found['data'])).getSize()
            scale = min(self.BOX[0] / w, self.BOX[1] / h)
            return found['data'], w * scale, h * scale
        except Exception:
            return None


def _logo_ratio():
    from reportlab.lib.utils import ImageReader
    w, h = ImageReader(_LOGO).getSize()
    return h / w


def pdf_response(data, name):
    safe = re.sub(r'[^A-Za-z0-9_-]+', '_', name) or 'teacher'
    return Response(data, mimetype='application/pdf', headers={
        'Content-Disposition': f'attachment; filename=feedback_{safe}.pdf',
        'Cache-Control': 'no-store'})


# --------------------------------------------------------------------------- #
# Excel summary (one sheet per department, one block of rows per teacher)
# --------------------------------------------------------------------------- #
_SUMMARY_HEADERS = ('S.no', 'Staff Name', 'Employee ID', 'Subject Name', 'Semester',
                    'Branch-Section', 'Total Students', 'Total Percentage')
_SUMMARY_WIDTHS = (8, 30, 14, 50, 12, 16, 15, 18)
_COLLEGE_LINE = 'Applicable for Students of Aditya Engineering College (A)'


def _sheet_name(text, used):
    """Excel sheet name: <= 31 characters, no \\ / * ? : [ ], unique in the workbook."""
    name = re.sub(r'[\\/*?:\[\]]', '', text).strip()[:31] or 'Sheet'
    base, n = name, 2
    while name.lower() in used:
        name = f'{base[:28]}_{n}'
        n += 1
    used.add(name.lower())
    return name


def build_summary_xlsx(reports):
    """Phase summary workbook: S.no / Staff / Employee ID / Subject / Semester /
    Branch-Section / Total Students / Total Percentage.

    One sheet per department (and per semester + phase when a department has more than
    one), a letterhead and a title on top, and each teacher's S.no, name and Employee ID
    merged over their rows.  ``reports`` is the list built by ``hod._report_for``."""
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XlImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    # (department, semester, phase) -> [(report, [entries])], teachers in report order.
    groups = {}
    for report in reports:
        mine = {}
        for e in report['entries']:
            key = (e.get('department_code') or e.get('department') or 'Department',
                   e.get('semester') or '', e.get('phase') or '')
            mine.setdefault(key, []).append(e)
        for key, entries in mine.items():
            groups.setdefault(key, []).append((report, entries))

    per_department = {}
    for dept, _sem, _phase in groups:
        per_department[dept] = per_department.get(dept, 0) + 1

    font = lambda **kw: Font(name='Times New Roman', size=kw.pop('size', 12), **kw)
    thin = Side(style='thin')
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    white = PatternFill('solid', fgColor='FFFFFF')
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for (dept, sem, phase), teachers in sorted(groups.items(), key=lambda kv: kv[0]):
        label = dept if per_department[dept] == 1 else ' '.join(
            p for p in (dept, sem, phase) if p)
        ws = wb.create_sheet(_sheet_name(label, used))
        for i, width in enumerate(_SUMMARY_WIDTHS):
            ws.column_dimensions[chr(65 + i)].width = width
        # Row 1: letterhead image with the college line under it; row 2: report title.
        ws.merge_cells('A1:H1')
        ws.row_dimensions[1].height = 105
        ws['A1'] = _COLLEGE_LINE
        ws['A1'].font = font(size=14, color='333333')
        ws['A1'].alignment = Alignment(horizontal='center', vertical='bottom', wrap_text=True)
        if os.path.exists(_XLSX_LOGO):
            from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
            from openpyxl.drawing.xdr import XDRPositiveSize2D
            from openpyxl.utils.units import pixels_to_EMU
            from PIL import Image as PilImage
            with PilImage.open(_XLSX_LOGO) as im:
                ratio = im.height / im.width
            logo = XlImage(_XLSX_LOGO)
            logo.height = 90
            logo.width = round(90 / ratio)
            # Centred over columns A:H (Excel column width ~ 7 px per character + 5).
            # The offset must stay inside the anchor cell, or Excel hides the picture,
            # so anchor in the column where the logo's left edge falls.
            col_px = [round(w * 7 + 5) for w in _SUMMARY_WIDTHS]
            left = max(0, (sum(col_px) - logo.width) // 2)
            col = 0
            while col < len(col_px) - 1 and left >= col_px[col]:
                left -= col_px[col]
                col += 1
            logo.anchor = OneCellAnchor(
                _from=AnchorMarker(col=col, row=0, colOff=pixels_to_EMU(left),
                                   rowOff=pixels_to_EMU(6)),
                ext=XDRPositiveSize2D(pixels_to_EMU(logo.width), pixels_to_EMU(logo.height)))
            ws.add_image(logo)
        years = sorted({e['academic_year'] for _r, es in teachers for e in es
                        if e.get('academic_year')})
        title = f'DEPARTMENT OF  {dept.upper()}\n' + ' '.join(
            p for p in (sem and f'{sem} Sem', phase, 'Feedback Summary Report') if p)
        if years:
            title += f"({', '.join(years)})"
        ws.merge_cells('A2:H2')
        ws.row_dimensions[2].height = 51
        ws['A2'] = title
        ws['A2'].font = font(size=14)
        ws['A2'].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        for col in range(1, 9):
            ws.cell(row=2, column=col).border = box
            c = ws.cell(row=3, column=col, value=_SUMMARY_HEADERS[col - 1])
            c.font, c.fill, c.border = font(bold=True), white, box
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        ws.row_dimensions[3].height = 31.5
        row, serial = 4, 0
        for report, entries in teachers:
            serial += 1
            first = row
            emp = str(report.get('emp_code') or '')
            for e in entries:
                cells = (serial if row == first else None,
                         (report['name'] or '').strip() if row == first else None,
                         (int(emp) if emp.isdigit() else emp) if row == first else None,
                         (e['subject'] or '').strip(), e.get('semester') or '',
                         e.get('section_code') or e['section'], e['students'],
                         e['average'] if e['average'] is None else round(float(e['average']), 2))
                for col, value in enumerate(cells, 1):
                    c = ws.cell(row=row, column=col, value=value)
                    c.font, c.fill, c.border = font(size=14 if col == 1 else 12), white, box
                    c.alignment = Alignment(
                        horizontal='left' if col in (2, 4) else 'center',
                        vertical='center', wrap_text=True)
                ws.cell(row=row, column=8).number_format = '0.00'
                ws.row_dimensions[row].height = 25.5
                row += 1
            if row - first > 1:
                for col in (1, 2, 3):
                    ws.merge_cells(start_row=first, start_column=col,
                                   end_row=row - 1, end_column=col)
        ws.page_setup.orientation = 'landscape'
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
        ws.print_title_rows = '3:3'
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def xlsx_response(data, name):
    safe = re.sub(r'[^A-Za-z0-9_-]+', '_', name) or 'teacher'
    return Response(data, mimetype=(
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'), headers={
        'Content-Disposition': f'attachment; filename=feedback_{safe}.xlsx',
        'Cache-Control': 'no-store'})


# --------------------------------------------------------------------------- #
# Access codes
# --------------------------------------------------------------------------- #
# Derived from SECRET_KEY, so nothing is stored.  A code is bound to a teacher
# AND the departments it was issued for: an HOD's code never opens feedback from
# a department outside that HOD's scope.  Changing SECRET_KEY changes all codes.
def access_code(teacher_id, emp_code, branch_ids):
    message = 'teacher-report|v1|%d|%s|%s' % (
        teacher_id, (emp_code or '').upper(),
        ','.join(str(b) for b in sorted(set(branch_ids))))
    digest = hmac.new(str(current_app.config['SECRET_KEY']).encode(),
                      message.encode(), hashlib.sha256).digest()
    text = base64.b32encode(digest).decode()[:10]
    return f'{text[:5]}-{text[5:]}'


def enabled_branch_ids():
    """Departments whose HOD has switched the public download link ON.  Off by default."""
    return {r['branch_id'] for r in db.query(
        'SELECT branch_id FROM teacher_report_access WHERE enabled=1')}


def set_download_enabled(branch_ids, enabled, user_id=None):
    """Switch the public link on / off for these departments (HOD action)."""
    for bid in branch_ids:
        db.execute(
            """INSERT INTO teacher_report_access(branch_id, enabled, changed_by, changed_at)
               VALUES(?,?,?,CURRENT_TIMESTAMP)
               ON CONFLICT(branch_id) DO UPDATE SET enabled=excluded.enabled,
                   changed_by=excluded.changed_by, changed_at=excluded.changed_at""",
            (int(bid), 1 if enabled else 0, user_id))


def teacher_branches(teacher_id, scope=None):
    """Departments where this teacher has a published form (open, closed or archived),
    limited to ``scope`` (an HOD's departments) when given."""
    rows = db.query(
        f"""SELECT DISTINCT f.branch_id
              FROM feedback_forms f
              JOIN form_sessions fs ON fs.form_id=f.id
              JOIN class_sessions cs ON cs.id=fs.session_id
              {services.SFA_JOIN_SQL}
             WHERE {services.FACULTY_OF_FORM_SQL}=? AND f.is_deleted=0
               AND f.status IN ('open','closed','archived')""", (teacher_id,))
    found = {r['branch_id'] for r in rows if r['branch_id'] is not None}
    if scope is not None:
        found &= {int(b) for b in scope}
    return sorted(found)


def teacher_code(teacher_id, emp_code, scope=None):
    """THE teacher's access code: one code for the public report page AND the public
    pending-students page.  Bound to the departments the teacher has forms in (inside
    ``scope`` for an HOD), so it never opens another department's data."""
    return access_code(teacher_id, emp_code, teacher_branches(teacher_id, scope))


def _branches_for_code(teacher_id, emp_code, code):
    """The departments ``code`` was issued for, or None if it is wrong."""
    given = re.sub(r'[^A-Z0-9]', '', (code or '').upper())
    branches = teacher_branches(teacher_id)[:10]
    for size in range(len(branches), 0, -1):
        for subset in combinations(branches, size):
            expected = access_code(teacher_id, emp_code, subset).replace('-', '')
            if hmac.compare_digest(given.encode(), expected.encode()):
                return list(subset)
    return None


# --------------------------------------------------------------------------- #
# Public download page (teachers only know their own code)
# --------------------------------------------------------------------------- #
_CLOSED = ('Teacher report downloads are not open right now. '
           'Please ask your HOD to enable them.')


@bp.route('/teacher-report', methods=['GET', 'POST'])
def download():
    # The link works only while an HOD has allowed it.  When every department is
    # switched off nobody can use it, and no Emp ID / code is even checked.
    enabled = enabled_branch_ids()
    if not enabled:
        flash(_CLOSED, 'error')
        return _page(403, closed=True)
    if request.method == 'POST':
        emp = (request.form.get('emp_code') or '').strip().upper()[:40]
        code = (request.form.get('access_code') or '')[:40]
        config = current_app.config
        limits = ((f'report:{emp}:{request.remote_addr}', config['LOGIN_MAX_ATTEMPTS']),
                  (f'report-ip:{request.remote_addr}', config['LOGIN_MAX_ATTEMPTS'] * 4))
        wait = max(login_locked(key) for key, _ in limits)
        if wait:
            flash(f'Too many failed attempts. Please try again in {wait} seconds.', 'error')
            return _page(429)
        user = db.query("""SELECT id, name, emp_code FROM users
            WHERE role='teacher' AND is_active=1 AND UPPER(emp_code)=?""", (emp,), one=True)
        branches = _branches_for_code(user['id'], user['emp_code'], code) if user else None
        if branches and not enabled.intersection(branches):
            # Right code, but this teacher's department has the link switched off.
            flash(_CLOSED, 'error')
            return _page(403, closed=True)
        if branches:
            branches = [b for b in branches if b in enabled]
            clear_login_failures(limits[0][0])
            data = build_pdf([{'name': user['name'], 'emp_code': user['emp_code'],
                               'entries': report_entries(user['id'], branches)}])
            audit('teacher_report.download', 'users', user['id'],
                  'Report downloaded with access code')
            return pdf_response(data, user['emp_code'])
        for key, maximum in limits:
            register_login_failure(key, maximum, config['LOGIN_LOCKOUT_SECONDS'])
        flash('Emp ID or access code is not correct. Ask your HOD for the code '
              'printed on your report.', 'error')
        return _page(403)
    return _page(200)


def _page(status, closed=False):
    response = current_app.make_response(
        (render_template('teacher_report.html', closed=closed), status))
    response.headers['Cache-Control'] = 'no-store'
    return response


# --------------------------------------------------------------------------- #
# Pending students: public page for teachers (Emp ID + default access code)
# --------------------------------------------------------------------------- #
def pending_code(teacher_id, emp_code):
    """Default access code for a teacher's pending-students page.  Derived from
    SECRET_KEY like the report codes, so nothing is stored or set up."""
    message = 'teacher-pending|v1|%d|%s' % (teacher_id, (emp_code or '').upper())
    digest = hmac.new(str(current_app.config['SECRET_KEY']).encode(),
                      message.encode(), hashlib.sha256).digest()
    text = base64.b32encode(digest).decode()[:10]
    return f'{text[:5]}-{text[5:]}'


def _pending_page(status, closed=False, **ctx):
    ctx['closed'] = closed
    response = current_app.make_response(
        (render_template('teacher_pending.html', **ctx), status))
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.route('/teacher-pending', methods=['GET', 'POST'])
def pending():
    """Teacher sees which of their students have not submitted yet (roll numbers
    only) for every open form, and can download it as a PDF."""
    # Same HOD switch as the report link: off (the default) means nobody can use it.
    enabled = enabled_branch_ids()
    if not enabled:
        flash(_CLOSED, 'error')
        return _pending_page(403, closed=True)
    if request.method != 'POST':
        return _pending_page(200)
    from . import hod
    emp = (request.form.get('emp_code') or '').strip().upper()[:40]
    code = re.sub(r'[^A-Z0-9]', '', (request.form.get('access_code') or '').upper())[:40]
    config = current_app.config
    limits = ((f'pending:{emp}:{request.remote_addr}', config['LOGIN_MAX_ATTEMPTS']),
              (f'pending-ip:{request.remote_addr}', config['LOGIN_MAX_ATTEMPTS'] * 4))
    wait = max(login_locked(key) for key, _ in limits)
    if wait:
        flash(f'Too many failed attempts. Please try again in {wait} seconds.', 'error')
        return _pending_page(429)
    user = db.query("""SELECT id, name, emp_code FROM users
        WHERE role='teacher' AND is_active=1 AND UPPER(emp_code)=?""", (emp,), one=True)
    # The teacher's one access code (same as the report page); older pending-only codes
    # that were already handed out keep working.
    ok = bool(user) and (
        hmac.compare_digest(code.encode(), pending_code(
            user['id'], user['emp_code']).replace('-', '').encode())
        or bool(_branches_for_code(user['id'], user['emp_code'], code)))
    if ok and not enabled.intersection(teacher_branches(user['id'])):
        flash(_CLOSED, 'error')                  # right code, department switched off
        return _pending_page(403, closed=True)
    if not ok:
        for key, maximum in limits:
            register_login_failure(key, maximum, config['LOGIN_LOCKOUT_SECONDS'])
        flash('Emp ID or access code is not correct. Ask your HOD for your access code.', 'error')
        return _pending_page(403)
    clear_login_failures(limits[0][0])
    # Only departments whose HOD switched the link ON are shown.
    sections = hod._teacher_pending_sections(sorted(enabled)).get(user['id']) or []
    if request.form.get('download') and sections:
        data = hod._pending_pdf(sections, 'Faculty Feedback System')
        audit('teacher_pending.download', 'users', user['id'], 'Pending list downloaded')
        return Response(data, mimetype='application/pdf', headers={
            'Content-Disposition': f"attachment; filename=pending_{user['emp_code']}.pdf",
            'Cache-Control': 'no-store'})
    return _pending_page(200, teacher=user, sections=sections,
                         emp_code=emp, access_code=request.form.get('access_code') or '')
