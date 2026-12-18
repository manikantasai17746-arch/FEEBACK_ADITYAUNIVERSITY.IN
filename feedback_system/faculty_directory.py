"""Faculty Details list (PDF and Excel), department by department.

Layout follows the department "Faculty Details" sheet: Sl.No, name, photo,
designation and course expertise written as ``Course(times taught)``.

* HOD / Dean see the departments in their scope; Admin sees every department.
* "Times taught" is the number of distinct (academic year, semester) terms in which
  the teacher was the Main Faculty of that subject in any imported timetable of the
  department.  Teaching a subject for the first time gives 1, the second time 2, and
  so on, so the number grows with every semester imported.  Several sections of the
  same subject in one term count once.
* Only active teachers who have at least one class session in the department are
  listed.  Nothing here reads feedback, students or submissions.
* Read-only: no schema change and nothing is written except an audit entry.
"""
import re
from collections import Counter
from io import BytesIO
from xml.sax.saxutils import escape

from flask import g, has_request_context, Blueprint, Response, abort, jsonify, render_template, request
from . import semester_lifecycle as lifecycle
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (Image, PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

from . import db
from .security import (audit, current_user, require_branch_access, role_required,
                       scoped_branches)
from .teacher_report import _LOGO, _PhotoCache, _logo_ratio

bp = Blueprint('faculty_directory', __name__)

_XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
_NO_DESIGNATION = '—'


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #
def _subject_key(name):
    return re.sub(r'[^a-z0-9]+', ' ', (name or '').lower()).strip()


def _natural(text):
    """'Time Table-10' sorts after 'Time Table-2'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', text or '')]


def designation_rank(designation):
    """Seniority order used in the department sheet (HoD first, then Deputy HoDs,
    Professors, Associate and Assistant Professors).  Unknown / empty goes last."""
    d = (designation or '').lower()
    if not d.strip():
        return 6
    if 'deputy' in d:
        return 1
    if 'hod' in d or 'head of' in d:
        return 0
    if 'assoc' in d:
        return 3
    if 'asst' in d or 'assistant' in d:
        return 4
    if 'prof' in d:
        return 2
    return 5


def format_courses(courses):
    """[(course, times)] -> 'Course A(6), Course B(3)'."""
    return ', '.join(f'{name}({times})' for name, times in courses)


def _designations(emp_codes):
    """{EMP CODE: designation}.  The teacher account wins; an HOD / Dean account of
    the same employee fills the gap when the teacher row has none."""
    wanted = {c for c in emp_codes if c}
    if not wanted:
        return {}
    rows = db.query(
        "SELECT UPPER(emp_code) AS code, role, designation FROM users "
        "WHERE role IN ('teacher','hod','dean') AND is_active=1 "
        "AND designation IS NOT NULL AND TRIM(designation)<>'' ORDER BY id")
    found = {}
    for r in sorted(rows, key=lambda r: r['role'] != 'teacher'):
        code = r['code']
        if code in wanted and code not in found:
            found[code] = r['designation'].strip()
    return found


def departments(branches):
    """``branches``: iterable of {'id','code','name'}.  Returns
    [{'id','code','name','faculty': [{'emp_code','name','designation','email','courses','detail'}]}]
    for the departments that have at least one teacher, ordered by name.  Each
    ``courses`` entry is (course name, times taught), most-taught first."""
    branches = [dict(b) for b in branches]
    ids = [int(b['id']) for b in branches]
    if not ids:
        return []
    period_sql = lifecycle.report_term_clause('t') if has_request_context() and 'report_period' in g else '1=1'
    rows = db.query(
        f"""SELECT u.id AS teacher_id, u.name AS teacher_name, u.emp_code,
                   u.designation, u.email, t.branch_id,
                   COALESCE(t.academic_year_id, 0) AS year_id,
                   t.semester_id, cs.subject_name, cs.subject_code,
                   t.code AS timetable_code, sm.number AS sem_number,
                   sm.label AS sem_label, ay.name AS year_name
              FROM class_sessions cs
              JOIN timetables t ON t.id=cs.timetable_id
              JOIN users u ON u.id=cs.teacher_user_id
              LEFT JOIN semesters sm ON sm.id=t.semester_id
              LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
             WHERE cs.is_deleted=0 AND t.is_deleted=0
               AND {period_sql}
               AND u.role='teacher' AND u.is_active=1
               AND t.branch_id IN ({','.join('?' * len(ids))})""", tuple(ids))
    people = {}                                 # (branch, teacher) -> accumulator
    for r in rows:
        key = (r['branch_id'], r['teacher_id'])
        person = people.setdefault(key, {
            'emp_code': (r['emp_code'] or '').strip(), 'name': (r['teacher_name'] or '').strip(),
            'designation': (r['designation'] or '').strip(),
            'email': (r['email'] or '').strip(),
            'terms': {}, 'spellings': {}, 'extra': {}})
        subject = _subject_key(r['subject_name'])
        if not subject:
            continue
        person['terms'].setdefault(subject, set()).add((r['year_id'], r['semester_id']))
        extra = person['extra'].setdefault(subject, {'codes': [], 'tts': [], 'terms': {}})
        code = (r['subject_code'] or '').strip()
        if code and code not in extra['codes']:
            extra['codes'].append(code)
        tt = (r['timetable_code'] or '').strip()
        if tt and tt not in extra['tts']:
            extra['tts'].append(tt)
        sem = (r['sem_label'] or (f"Semester {r['sem_number']}" if r['sem_number'] else '')).strip()
        year = (r['year_name'] or '').strip()
        extra['terms'][(r['year_id'], r['semester_id'])] = (
            year, r['sem_number'] or 0, f'{sem} / {year}' if sem and year else (sem or year))
        person['spellings'].setdefault(subject, Counter())[
            (r['subject_name'] or '').strip()] += 1
    fallback = _designations(p['emp_code'].upper() for p in people.values()
                             if not p['designation'])
    by_branch = {}
    for (branch_id, _teacher_id), p in people.items():
        entries = [(p['spellings'][s].most_common(1)[0][0], len(terms), s)
                   for s, terms in p['terms'].items()]
        entries.sort(key=lambda e: (-e[1], e[0].lower()))
        courses = [(name, times) for name, times, _key in entries]
        detail = []
        for name, times, key in entries:
            extra = p['extra'].get(key, {'codes': [], 'tts': [], 'terms': {}})
            terms = [label for _y, _n, label in sorted(extra['terms'].values()) if label]
            detail.append({'course': name, 'times': times, 'codes': sorted(extra['codes']),
                           'terms': terms, 'timetables': sorted(extra['tts'], key=_natural)})
        by_branch.setdefault(branch_id, []).append({
            'emp_code': p['emp_code'], 'name': p['name'],
            'designation': p['designation'] or fallback.get(p['emp_code'].upper(), ''),
            'email': p['email'], 'courses': courses, 'detail': detail})
    result = []
    for b in sorted(branches, key=lambda b: ((b.get('name') or '').lower(), b['id'])):
        faculty = by_branch.get(b['id'])
        if not faculty:
            continue
        faculty.sort(key=lambda f: (designation_rank(f['designation']),
                                    f['name'].lower(), f['emp_code']))
        result.append({'id': b['id'], 'code': b['code'], 'name': b['name'],
                       'faculty': faculty})
    return result


def all_branches():
    return [dict(r) for r in db.query('SELECT id, code, name FROM branches ORDER BY name, id')]


def branches_for(user, branch_id=None):
    """Departments the user may export (Admin: all).  ``branch_id`` narrows to one
    and is checked against the user's scope on the server."""
    if user['role'] == 'admin':
        rows = all_branches()
    else:
        selected = lifecycle.report_period().get('branch_id')
        rows = [dict(b) for b in scoped_branches(user) if not selected or b['id'] == selected]
    if branch_id is None:
        return rows
    if user['role'] != 'admin':
        require_branch_access(user, branch_id)
    chosen = [b for b in rows if b['id'] == branch_id]
    if not chosen:
        abort(404)
    return chosen


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def _style(name, bold=False, **kw):
    kw.setdefault('fontSize', 9)
    kw.setdefault('leading', kw['fontSize'] * 1.25)
    return ParagraphStyle(name, fontName='Times-Bold' if bold else 'Times-Roman', **kw)


class _ListPhotos(_PhotoCache):
    """Photos sized for a table row; also finds the bundled portraits that live in
    ``static/img/teachers`` when no uploaded photo exists."""
    BOX = (22 * mm, 25 * mm)

    def _load(self, emp_code):
        found = super()._load(emp_code)
        if found or not emp_code:
            return found
        try:
            from reportlab.lib.utils import ImageReader
            from . import photos
            path = photos._legacy_static_path(photos.normalize_emp(emp_code))
            if not path:
                return None
            with open(path, 'rb') as fh:
                data = fh.read()
            w, h = ImageReader(BytesIO(data)).getSize()
            scale = min(self.BOX[0] / w, self.BOX[1] / h)
            return data, w * scale, h * scale
        except Exception:
            return None


_PDF_MM = {'sno': 10, 'name': 42, 'emp_code': 18, 'photo': 24, 'designation': 30, 'email': 46,
           'subject': 40, 'subject_times': 16, 'course': 50, 'subject_code': 24, 'term': 36,
           'timetable': 28, 'department': 26, 'total_courses': 20}
# The PDF keeps its original five columns unless the person ticks others.
PDF_STANDARD = ('sno', 'name', 'photo', 'designation', 'course')


def build_pdf_columns(depts, cols):
    """Chosen columns, one row per subject.  Always A4 portrait: the columns are squeezed
    to the page width and the text (and photo) shrink to suit when many are ticked."""
    cols = pick_columns(cols) if not isinstance(cols, list) else cols
    buffer = BytesIO()
    many = len(cols) > 6
    side = 8 * mm if many else 12 * mm
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=side, rightMargin=side,
                            topMargin=10 * mm, bottomMargin=12 * mm,
                            title='Faculty Details', author='Faculty Feedback System')
    raw = [_PDF_MM[k] * mm for k, _l in cols]
    scale = doc.width / sum(raw)
    widths = [w * scale for w in raw]
    size = 9 if scale >= 0.85 else 7.5 if scale >= 0.65 else 6.5 if scale >= 0.5 else 5.5
    pad = 3 if scale >= 0.65 else 2
    cell = _style('c', alignment=1, fontSize=size)
    left = _style('l', fontSize=size)
    head = _style('h', bold=True, alignment=1, fontSize=size)
    title = _style('t', bold=True, alignment=1, fontSize=10)
    subtitle = _style('s', bold=True, alignment=1, fontSize=12.5)
    photos = _ListPhotos()
    index = {k: n for n, (k, _l) in enumerate(cols)}

    def p(text, style=cell):
        return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)

    story = []
    for dept in depts:
        if story:
            story.append(PageBreak())
        story += [Image(_LOGO, width=48 * mm, height=48 * mm * _logo_ratio()),
                  Spacer(1, 1.5 * mm),
                  p(f"DEPARTMENT OF {dept['name']}".upper(), title),
                  p('Faculty Details', subtitle), Spacer(1, 1.5 * mm)]
        data = [[p(label, head) for _k, label in cols]]
        spans = []
        for r in sheet_rows(dept):
            row = []
            for key, _label in cols:
                if key in TEACHER_KEYS and not r['first']:
                    row.append('')
                elif key == 'photo':
                    photo = photos.get(r['person']['emp_code'])
                    if photo is None:
                        from . import photos as photo_service
                        photo = p(photo_service.initials(r['person']['name']),
                                  _style('i', bold=True, alignment=1, fontSize=min(16, size * 1.8)))
                    else:                 # never wider than its (possibly narrowed) column
                        room = widths[index['photo']] - 2 * pad
                        if photo.drawWidth > room:
                            shrink = room / photo.drawWidth
                            photo.drawWidth *= shrink
                            photo.drawHeight *= shrink
                    row.append(photo)
                else:
                    row.append(p(r[key], left if key in _LEFT else cell))
            if r['first'] and r['span'] > 1:
                top = len(data)
                for key in TEACHER_KEYS & set(index):
                    spans.append(('SPAN', (index[key], top), (index[key], top + r['span'] - 1)))
            data.append(row)
        table = Table(data, colWidths=widths, repeatRows=1)
        table.setStyle(TableStyle([
            ('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#c8c8c8')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), pad), ('RIGHTPADDING', (0, 0), (-1, -1), pad),
            ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3)] + spans))
        story.append(table)
    if not story:
        story.append(p('No faculty with class sessions were found for these departments.', left))
    doc.build(story)
    return buffer.getvalue()


def build_pdf(depts, cols=None):
    """One section per department, each starting on a new page.  With ``cols`` (comma
    separated keys) the chosen columns are used; without it the original layout."""
    if cols:
        return build_pdf_columns(depts, cols)
    cell = _style('c', alignment=1)
    left = _style('l')
    head = _style('h', bold=True, alignment=1)
    title = _style('t', bold=True, alignment=1, fontSize=10)
    subtitle = _style('s', bold=True, alignment=1, fontSize=12.5)
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=10 * mm, bottomMargin=12 * mm,
                            title='Faculty Details', author='Faculty Feedback System')
    widths = [10 * mm, 46 * mm, 26 * mm, 27 * mm, doc.width - 109 * mm]
    photos = _ListPhotos()

    def p(text, style=cell):
        return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)

    story = []
    for dept in depts:
        if story:
            story.append(PageBreak())
        story += [Image(_LOGO, width=48 * mm, height=48 * mm * _logo_ratio()),
                  Spacer(1, 1.5 * mm),
                  p(f"DEPARTMENT OF {dept['name']}".upper(), title),
                  p('Faculty Details', subtitle), Spacer(1, 1.5 * mm)]
        data = [[p('Sl.No', head), p('Name of the Faculty', head), p('Photo', head),
                 p('Designation', head), p('Course Expertise (Course Taught for no.of times )', head)]]
        for number, person in enumerate(dept['faculty'], 1):
            photo = photos.get(person['emp_code'])
            if photo is None:
                from . import photos as photo_service
                photo = p(photo_service.initials(person['name']),
                          _style('i', bold=True, alignment=1, fontSize=16))
            data.append([p(number), p(person['name'].upper(), left), photo,
                         p(person['designation'] or _NO_DESIGNATION),
                         p(format_courses(person['courses']) or '—')])
        table = Table(data, colWidths=widths, repeatRows=1)
        table.setStyle(TableStyle([
            ('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#c8c8c8')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (2, 1), (2, -1), 'CENTER'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]))
        story.append(table)
    if not story:
        story.append(p('No faculty with class sessions were found for these departments.', left))
    doc.build(story)
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
def _text(value):
    """Plain text for a cell.  Strings are stored as text so a value that starts with
    '=' is never run as a formula."""
    return '' if value is None else str(value)


def _set(ws, ref, value, **style):
    cell = ws[ref]
    cell.value = _text(value) if isinstance(value, str) else value
    if isinstance(value, str):
        cell.data_type = 's'
    for key, val in style.items():
        setattr(cell, key, val)
    return cell


def _excel_photo(photos, emp_code):
    """(PNG bytes, width px, height px) for a small picture, or None."""
    try:
        from PIL import Image as PILImage
        found = photos.get_photo(emp_code) if emp_code else None
        if not found:
            return None
        img = PILImage.open(BytesIO(found['data']))
        img = img.convert('RGB')
        img.thumbnail((72, 90))
        out = BytesIO()
        img.save(out, format='PNG')
        return out.getvalue(), img.width, img.height
    except Exception:
        return None


# (key, label, ticked by default).  Order = column order in the sheet.
COLUMNS = [
    ('sno', 'Sl.No', 1), ('name', 'Name of the Faculty', 1), ('emp_code', 'Emp Code', 1),
    ('photo', 'Photo', 1), ('designation', 'Designation', 1), ('email', 'Email', 1),
    ('subject', 'Subject (listed once)', 1), ('subject_times', 'Total Times Taught', 1),
    ('course', 'Course Expertise (Course Taught for no.of times)', 1),
    ('subject_code', 'Subject Code', 1), ('term', 'Semester(s) / Academic Year(s)', 1),
    ('timetable', 'Time Table', 1), ('department', 'Department (taught in)', 1),
    ('total_courses', 'Total Courses', 1),
]
# Columns that describe the teacher, not one subject: merged over the teacher's rows.
TEACHER_KEYS = {'sno', 'name', 'emp_code', 'photo', 'designation', 'email', 'total_courses'}
_WIDTHS = {'sno': 7, 'name': 34, 'emp_code': 12, 'photo': 14, 'designation': 24, 'email': 30,
           'subject': 34, 'subject_times': 11, 'course': 44, 'subject_code': 16, 'term': 30,
           'timetable': 18, 'department': 18, 'total_courses': 10}
_LEFT = {'name', 'email', 'subject', 'course', 'subject_code', 'term', 'timetable'}


def pick_columns(raw):
    """Comma separated keys -> [(key, label)] in request order; unknown keys are ignored
    and nothing valid gives the standard columns."""
    labels = {key: label for key, label, _std in COLUMNS}
    wanted = dict.fromkeys(key.strip() for key in (raw or '').split(','))
    cols = [(key, labels[key]) for key in wanted if key in labels]
    return cols or [(k, label) for k, label, std in COLUMNS if std]


def sheet_rows(dept):
    """One row per subject the teacher taught in this department.  ``first`` / ``span``
    tell the sheet where a teacher's block starts and how many rows it covers."""
    rows = []
    for number, person in enumerate(dept['faculty'], 1):
        details = person.get('detail') or [
            {'course': '—', 'times': '', 'codes': [], 'terms': [], 'timetables': []}]
        for i, d in enumerate(details):
            rows.append({
                'person': person, 'first': i == 0, 'span': len(details),
                'sno': number, 'name': person['name'].upper(), 'emp_code': person['emp_code'],
                'photo': '', 'designation': person['designation'] or _NO_DESIGNATION,
                'email': person.get('email') or '',
                'subject': d['course'], 'subject_times': d['times'],
                'course': f"{d['course']}({d['times']})" if d['times'] != '' else '—',
                'subject_code': ', '.join(d['codes']), 'term': '\n'.join(d['terms']),
                'timetable': ', '.join(d['timetables']),
                'department': dept['code'] or dept['name'],
                'total_courses': len(person.get('detail') or [])})
    return rows


def preview(depts, cols):
    """JSON for the column picker: exactly the cells the workbook will hold, with the
    merged teacher cells left blank after the first row of a block."""
    branches = []
    for dept in depts:
        rows = []
        for r in sheet_rows(dept):
            row = {}
            for key, _label in cols:
                if key in TEACHER_KEYS and not r['first']:
                    row[key] = ''
                elif key == 'photo':
                    row[key] = '[photo]'
                else:
                    row[key] = '' if r[key] is None else str(r[key])
            rows.append(row)
        branches.append({'name': dept['name'], 'rows': rows})
    return {'title': 'Faculty Details', 'columns': [{'key': k, 'label': l} for k, l in cols],
            'branches': branches}


def _sheet_title(dept, used):
    # Excel sheet names stop at 31 characters: use the full name when it fits,
    # otherwise the department code (a cut-off name reads badly).
    name = re.sub(r'[\[\]:*?/\\]', ' ', dept['name'] or '').strip()
    code = re.sub(r'[\[\]:*?/\\]', ' ', dept['code'] or '').strip()
    base = (name if 0 < len(name) <= 31 else (code or name or 'Department'))[:31].strip()
    title, n = base or 'Department', 2
    while title.lower() in used:
        suffix = f' {n}'
        title, n = (base[:31 - len(suffix)] + suffix), n + 1
    used.add(title.lower())
    return title


def build_xlsx(depts, cols=None):
    """One worksheet per department; ``cols`` = comma separated column keys (see COLUMNS)."""
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XlImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from . import photos

    cols = pick_columns(cols) if not isinstance(cols, list) else cols
    index = {key: n for n, (key, _l) in enumerate(cols, 1)}
    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style='thin', color='000000')
    thick = Side(style='medium', color='000000')
    grey = PatternFill('solid', fgColor='C8C8C8')
    centre = Alignment(horizontal='center', vertical='center', wrap_text=True)
    wrap = Alignment(horizontal='left', vertical='center', wrap_text=True)
    used = set()
    for dept in depts:
        ws = wb.create_sheet(_sheet_title(dept, used))
        for key, n in index.items():
            ws.column_dimensions[get_column_letter(n)].width = _WIDTHS[key]
        last = len(cols)
        _set(ws, 'A1', 'ADITYA UNIVERSITY', font=Font(bold=True, size=14), alignment=centre)
        _set(ws, 'A2', f"DEPARTMENT OF {dept['name']}".upper(),
             font=Font(bold=True, size=11), alignment=centre)
        _set(ws, 'A3', 'Faculty Details', font=Font(bold=True, size=13), alignment=centre)
        for row in (1, 2, 3):
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last)
        for n, (_key, text) in enumerate(cols, 1):
            c = ws.cell(5, n)
            c.value, c.data_type = text, 's'
            c.font, c.fill, c.alignment = Font(bold=True), grey, centre
            c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
        ws.row_dimensions[5].height = 42
        row = 6
        merges = []                       # merged after every cell is written
        for r in sheet_rows(dept):
            start, end = row, row + r['span'] - 1
            # keep a teacher's block tall enough for the photo and any wrapped text
            height = max(72 / r['span'], 16 * (r['term'].count('\n') + 1) + 8, 30)
            for key, n in index.items():
                c = ws.cell(row, n)
                if key == 'photo' or (key in TEACHER_KEYS and not r['first']):
                    value = None
                else:
                    value = r[key]
                    if value == '':
                        value = None
                c.value = value
                if isinstance(value, str):
                    c.data_type = 's'
                c.border = Border(left=thin, right=thin,
                                  top=thick if row == start else thin,
                                  bottom=thick if row == end else thin)
                c.alignment = wrap if key in _LEFT else centre
            ws.row_dimensions[row].height = height
            if r['first'] and r['span'] > 1:
                for key in TEACHER_KEYS & set(index):
                    n = index[key]
                    merges.append((start, n, end))
            if r['first'] and 'photo' in index:
                pic = _excel_photo(photos, r['person']['emp_code'])
                if pic:
                    try:
                        image = XlImage(BytesIO(pic[0]))
                        image.width, image.height = pic[1], pic[2]
                        ws.add_image(image, f"{get_column_letter(index['photo'])}{start}")
                    except Exception:
                        pass
            row += 1
        for start, n, end in merges:
            ws.merge_cells(start_row=start, start_column=n, end_row=end, end_column=n)
        ws.freeze_panes = 'A6'
        # prints on A4 portrait, one page wide however many columns are ticked
        ws.page_setup.orientation = 'portrait'
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = '5:5'
        ws.print_options.horizontalCentered = True
        ws.page_margins.left = ws.page_margins.right = 0.3
        ws.page_margins.top = ws.page_margins.bottom = 0.4
    if not wb.worksheets:
        ws = wb.create_sheet('Faculty Details')
        _set(ws, 'A1', 'No faculty with class sessions were found for these departments.')
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
def _branch_arg():
    raw = (request.args.get('branch_id') or '').strip()
    if not raw:
        return None
    if not raw.isdigit():
        abort(400)
    return int(raw)


def _file_label(depts):
    if len(depts) == 1:
        return re.sub(r'[^A-Za-z0-9_-]+', '_', depts[0]['code'] or 'department') or 'department'
    return 'all_departments'


def _download(fmt):
    user = current_user()
    depts = departments(branches_for(user, _branch_arg()))
    label = _file_label(depts)
    if fmt == 'pdf':
        data, mime, ext = build_pdf(depts, request.args.get('cols')), 'application/pdf', 'pdf'
    else:
        data, mime, ext = build_xlsx(depts, request.args.get('cols')), _XLSX_MIME, 'xlsx'
    audit(f"{user['role']}.faculty_directory.{ext}", 'branches', None,
          f"Faculty list {ext.upper()}: {len(depts)} department(s), "
          f"{sum(len(d['faculty']) for d in depts)} faculty")
    return Response(data, mimetype=mime, headers={
        'Content-Disposition': f'attachment; filename=faculty_details_{label}.{ext}',
        'Content-Length': str(len(data)),
        'Cache-Control': 'no-store'})


def _preview():
    user = current_user()
    depts = departments(branches_for(user, _branch_arg()))
    response = jsonify(preview(depts, pick_columns(request.args.get('cols'))))
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.route('/hod/faculty-directory-preview')
@role_required('hod')
def hod_preview():
    return _preview()


@bp.route('/dean/faculty-directory-preview')
@role_required('dean')
def dean_preview():
    return _preview()


@bp.route('/admin/faculty-directory-preview')
@role_required('admin')
def admin_preview():
    return _preview()


@bp.route('/hod/faculty-directory.<any(pdf,xlsx):fmt>')
@role_required('hod')
def hod_download(fmt):
    return _download(fmt)


@bp.route('/dean/faculty-directory.<any(pdf,xlsx):fmt>')
@role_required('dean')
def dean_download(fmt):
    return _download(fmt)


@bp.route('/admin/faculty-directory.<any(pdf,xlsx):fmt>')
@role_required('admin')
def admin_download(fmt):
    return _download(fmt)


@bp.route('/admin/faculty-directory')
@role_required('admin')
def admin_page():
    depts = departments(all_branches())
    response = Response(render_template(
        'admin_faculty_directory.html', user=current_user(), depts=depts,
        total=sum(len(d['faculty']) for d in depts)))
    response.headers['Cache-Control'] = 'no-store'
    return response
