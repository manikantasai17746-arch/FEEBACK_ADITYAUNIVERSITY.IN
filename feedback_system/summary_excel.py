"""Feedback Summary Report (Excel) for the HOD and the Dean.

One workbook, one sheet per department, laid out like the college's manual
"III Sem Phase-I Feedback Summary Report" sheets:

    S.no | Staff Name | Employee ID | Subject Name | Section |
    Total Eligible Students | Responded Students | Total Percentage | Overall Percentage

Section reads "Time Table-1" (the department is in the sheet heading).
Overall Percentage is the teacher's overall average over the rows listed for them on
that sheet, worked out exactly like the Overall Average of the teacher PDF (simple mean
of the row scores; rows without responses are left out), merged over the teacher's rows.

The user may pick which columns to download (``cols`` in the query string); no pick
means the nine above (the sheet heading already names the semester and phase, so
Semester and Phase are optional).  Optional extras (``_EXTRA_COLUMNS``) follow them:
semester, phase, not responded,
response rate, feedback type, subject code, department, academic year,
performance band (the Performance page's score bands, on Total Percentage) and one
column per question (the same per-question percentage as the teacher PDF).
The column order is always kept.

A "Phase-I & II" report (phase ``both``) is offered for a semester and academic year
that have closed forms in both phases.  There the Total Percentage column becomes three:
Phase-I %, Phase-II % and Subject Overall (the mean of the two phases; a phase without
responses is left out), and the teacher's Overall Percentage is the mean of the Subject
Overall values.  Question-wise scores are not shown for it.

Only closed / archived forms are counted, exactly like the teacher reports.  The
numbers come from the same functions as the PDF reports (``scoring.form_marks`` and
``services.response_count``), so the two always agree.  No student identity is read.
"""
import os
import re
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from flask import (Blueprint, Response, flash, jsonify, redirect, render_template,
                   request, url_for)

from . import db, hod_release, scoring, semester_lifecycle as lifecycle, services
from .analytics import band_for
from .security import audit, current_user, pick_department, role_required, scoped_branches
from .teacher_report import CATEGORY_KEYS, _CATEGORY, _ROMAN, overall_average

bp = Blueprint('summary_excel', __name__)

_LOGO = os.path.join(os.path.dirname(__file__), 'static', 'img', 'aditya-logo.png')
_XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
_PHASE_TEXT = {'phase1': 'Phase-I', 'phase2': 'Phase-II', 'both': 'Phase-I & II'}
_BOTH = 'both'
_CLOSED = "f.status IN ('closed','archived') AND f.is_deleted=0"


def _closed(archived=False):
    """Closed forms of current terms, or (``archived``) of archived terms only, so the
    two never mix in one summary."""
    return f"{_CLOSED} AND {'' if archived else 'NOT '}{lifecycle.archived_form_clause('f')}"

# Academic year / semester of a form: the live row, else the value saved on the form.
_AY_SQL = "COALESCE(acy.name, f.snapshot_academic_year, '')"
_SEM_SQL = 'COALESCE(sem.number, f.snapshot_semester)'
_JOIN_SQL = ('LEFT JOIN academic_years acy ON acy.id=f.academic_year_id '
             'LEFT JOIN semesters sem ON sem.id=f.semester_id')


def _roman(number):
    number = int(number or 0)
    return _ROMAN[number] if 0 < number < len(_ROMAN) else str(number or '')


def _phase_label(phase):
    return _PHASE_TEXT.get(phase or '', '')


def report_label(ay, semester, phase):
    """'III Sem · Phase-I · 2024-25' (parts that do not exist are left out)."""
    parts = [f'{_roman(semester)} Sem' if semester else '', _phase_label(phase), ay]
    return ' · '.join(p for p in parts if p)


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #
def _released(releases, branch_id, phase, semester=None):
    """``releases`` is None for the Dean (everything); for an HOD only published phases
    (and, when a semester is given, only published semesters)."""
    if releases is None:
        return True
    phases = releases.get(branch_id, ())
    if semester is None:
        return hod_release.phase_published(phases, phase)
    return hod_release.form_released(phases, phase, semester)


def available_reports(branch_ids, releases=None, archived=False):
    """[{key, label, ay, semester, phase}]: academic year / semester / phase
    combinations that have at least one closed form in these departments."""
    ids = [int(b) for b in branch_ids]
    if not ids:
        return []
    rows = db.query(
        f"""SELECT DISTINCT f.branch_id, {_AY_SQL} AS ay, {_SEM_SQL} AS semester,
                   COALESCE(f.phase, '') AS phase
              FROM feedback_forms f {_JOIN_SQL}
             WHERE {_closed(archived)} AND f.branch_id IN ({','.join('?' * len(ids))})""",
        tuple(ids))
    out, seen = [], set()
    for r in rows:
        term = (r['ay'], r['semester'], r['phase'])
        if term in seen or (releases is not None
                            and not _released(releases, r['branch_id'], r['phase'], r['semester'])):
            continue
        seen.add(term)
        out.append({'key': f"{r['ay']}|{r['semester'] or 0}|{r['phase']}",
                    'ay': r['ay'], 'semester': r['semester'] or 0, 'phase': r['phase'],
                    'label': report_label(r['ay'], r['semester'], r['phase']) or 'All forms'})
    # A combined Phase-I & II report where a semester has closed forms in both phases.
    phases = {}
    for r in out:
        phases.setdefault((r['ay'], r['semester']), set()).add(r['phase'])
    for (ay, semester), found in list(phases.items()):
        if {'phase1', 'phase2'} <= found:
            out.append({'key': f'{ay}|{semester}|{_BOTH}', 'ay': ay, 'semester': semester,
                        'phase': _BOTH, 'label': report_label(ay, semester, _BOTH)})
    # Newest academic year first, then semester, then phase (Phase-I & II last).
    out.sort(key=lambda x: (x['semester'], x['phase'] == _BOTH, x['phase']))
    out.sort(key=lambda x: x['ay'], reverse=True)       # stable: newest academic year first
    return out


def _clean(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def summary_rows(branch_ids, report, categories=CATEGORY_KEYS, with_questions=False,
                 releases=None, archived=False):
    """{branch_id: [row, ...]} for one report (an item of :func:`available_reports`).

    A row is one teacher + subject + section: {teacher_id, teacher, emp_code,
    subject, semester, section, eligible, responded, percent}.  ``eligible`` is the
    number of active students enrolled in that teacher's classes of the section,
    ``responded`` the students who submitted.  ``percent`` is None when nobody
    answered (shown as '-').  ``type`` and ``subject_code`` feed the optional columns;
    ``questions`` is filled only when ``with_questions``.  Rows are ordered by teacher name, then subject, section.
    """
    ids = [int(b) for b in branch_ids]
    if not ids:
        return {}
    if report['phase'] == _BOTH:
        return (_combined_rows(ids, report, categories, archived=archived) if releases is None
                else _combined_rows(ids, report, categories, releases, archived))
    wanted = set(categories)
    pairs = db.query(
        f"""SELECT DISTINCT u.id AS teacher_id, u.name AS teacher, u.emp_code,
                   f.id AS form_id, f.branch_id, f.category, f.subject_name,
                   f.subject_code, f.snapshot_subject_code, f.title
              FROM feedback_forms f
              JOIN form_sessions fs ON fs.form_id=f.id
              JOIN class_sessions cs ON cs.id=fs.session_id
              {services.SFA_JOIN_SQL}
              {_JOIN_SQL}
              JOIN users u ON u.id={services.FACULTY_OF_FORM_SQL}
             WHERE u.role='teacher' AND {_closed(archived)}
               AND f.branch_id IN ({','.join('?' * len(ids))})
               AND {_AY_SQL}=? AND COALESCE({_SEM_SQL}, 0)=?
               AND COALESCE(f.phase, '')=?""",
        tuple(ids) + (report['ay'], int(report['semester']), report['phase']))
    by_branch = {}
    for p in pairs:
        if ((p['category'] or 'main') not in wanted
                or not _released(releases, p['branch_id'], report['phase'],
                                 int(report['semester']))):
            continue
        session_ids = services.teacher_form_session_ids(p['teacher_id'], p['form_id'])
        subject = _clean(p['subject_name'] or p['subject_code']
                         or p['snapshot_subject_code'] or p['title'])
        if (any(k in (p['category'] or '').lower() for k in ('second', 'lab'))
                and subject and not subject.rstrip().lower().endswith('lab')):
            subject += ' Lab'
        for sec in services.sessions_by_section(session_ids):
            responded = services.response_count(p['form_id'], session_ids=sec['session_ids'])
            # A student who answered and was deactivated later still counts, so the
            # responded number can never be larger than the eligible one.
            eligible = max(services.eligible_count_for_sessions(sec['session_ids']),
                           responded)
            percent = None
            if responded:
                marks = scoring.form_marks(p['form_id'], 0, session_ids=sec['session_ids'])
                percent = round(marks['score_pct'], 2)
            by_branch.setdefault(p['branch_id'], []).append({
                'teacher_id': p['teacher_id'], 'teacher': _clean(p['teacher']),
                'emp_code': p['emp_code'] or '', 'subject': subject,
                'semester': _roman(report['semester']),
                'section': f"{sec['branch']} - {sec['timetable']}",
                'eligible': eligible, 'responded': responded, 'percent': percent,
                'type': _CATEGORY[p['category'] or 'main'][1],
                'subject_code': _clean(p['subject_code'] or p['snapshot_subject_code']),
                'questions': (_question_scores(p['form_id'], sec['session_ids'])
                              if with_questions and responded else [])})
    for rows in by_branch.values():
        rows.sort(key=lambda r: (r['teacher'].lower(), r['teacher_id'],
                                 r['subject'].lower(), r['section']))
    return by_branch


def _mean2(values):
    """Mean of the numbers (None ignored) rounded half-up to 2 places; None if none."""
    nums = [Decimal(str(v)) for v in values if v is not None]
    if not nums:
        return None
    return float((sum(nums) / len(nums)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _combined_rows(ids, report, categories, releases=None, archived=False):
    """Rows of the Phase-I & II report: the Phase-I and Phase-II rows of the same teacher,
    feedback type, subject and section side by side.  ``p1`` / ``p2`` are the phase
    scores (None = no responses or no form in that phase) and ``percent`` the Subject
    Overall, so the band and the teacher's Overall Percentage work as before.
    ``eligible`` is the larger of the two; ``responded`` is Phase-I's (Phase-II's when
    only that phase has the row)."""
    slots = {}
    for phase in ('phase1', 'phase2'):
        extra = {} if releases is None else {'releases': releases}
        if archived:
            extra['archived'] = True
        found = summary_rows(ids, dict(report, phase=phase), categories, **extra)
        for branch_id, rows in found.items():
            for r in rows:
                key = (r['teacher_id'], r['type'], r['subject'].lower(), r['section'])
                slots.setdefault(branch_id, {}).setdefault(key, {})[phase] = r
    by_branch = {}
    for branch_id, keyed in slots.items():
        for parts in keyed.values():
            first, second = parts.get('phase1'), parts.get('phase2')
            base = first or second
            p1 = first['percent'] if first else None
            p2 = second['percent'] if second else None
            by_branch.setdefault(branch_id, []).append(dict(
                base, p1=p1, p2=p2, percent=_mean2((p1, p2)),
                eligible=max(r['eligible'] for r in parts.values()),
                responded=base['responded'], questions=[]))
    for rows in by_branch.values():
        rows.sort(key=lambda r: (r['teacher'].lower(), r['teacher_id'],
                                 r['subject'].lower(), r['section']))
    return by_branch


# --------------------------------------------------------------------------- #
# Workbook
# --------------------------------------------------------------------------- #
# (key, heading, width)
_COLUMNS = (('sno', 'S.no', 8), ('name', 'Staff Name', 30), ('emp_code', 'Employee ID', 14),
            ('subject', 'Subject Name', 52), ('section', 'Section', 24), ('eligible', 'Total Eligible Students', 16),
            ('responded', 'Responded Students', 16), ('percent', 'Total Percentage', 16),
            ('overall', 'Overall Percentage', 16))
# Optional, not ticked by default.  'questions' expands into one column per question.
_EXTRA_COLUMNS = (('semester', 'Semester', 11), ('phase', 'Phase', 14),
                  ('not_responded', 'Not Responded Students', 16),
                  ('response_rate', 'Response Rate %', 14), ('type', 'Feedback Type', 24),
                  ('subject_code', 'Subject Code', 16), ('department', 'Department', 14),
                  ('academic_year', 'Academic Year', 14),
                  ('band', 'Performance Band', 28),
                  ('questions', 'Question-wise Scores', 24))
_ALL_COLUMNS = _COLUMNS + _EXTRA_COLUMNS
# Same for every row of a sheet.
_SHEET_KEYS = ('semester', 'department', 'academic_year', 'phase')
_NUMBER_KEYS = ('percent', 'overall', 'response_rate', 'phase1', 'phase2', 'subject_overall')
# In the Phase-I & II report Total Percentage is replaced by these three columns.
_BOTH_COLUMNS = (('phase1', 'Phase-I %', 14), ('phase2', 'Phase-II %', 14),
                 ('subject_overall', 'Subject Overall', 16))
_BOTH_KEYS = tuple(c[0] for c in _BOTH_COLUMNS)
# Column list of the Phase-I & II report: the three phase columns stand where Total
# Percentage would be (Total Percentage itself is not offered there).
_ALL_COLUMNS_BOTH = tuple(
    col for c in _ALL_COLUMNS for col in (_BOTH_COLUMNS if c[0] == 'percent' else (c,)))
_COLUMNS_BOTH = tuple(
    col for c in _COLUMNS for col in (_BOTH_COLUMNS if c[0] == 'percent' else (c,)))
# One value per teacher: merged over the teacher's rows.
_TEACHER_KEYS = ('sno', 'name', 'emp_code', 'overall')
_MIN_WIDTH = 70      # narrower sheets are widened so the logo and titles still fit


def pick_columns(keys, both=False):
    """The chosen columns in request order; the standard ones if nothing valid was chosen.

    ``both`` is the Phase-I & II report: it offers Phase-I %, Phase-II % and Subject
    Overall as columns of their own instead of Total Percentage.  A request that still
    names ``percent`` (an older link) gets all three.  Outside that report the three
    have no data, so they are never picked."""
    available = {c[0]: c for c in (_ALL_COLUMNS_BOTH if both else _ALL_COLUMNS)}
    wanted = dict.fromkeys(
        column
        for key in (keys or ())
        for column in (_BOTH_KEYS if both and key == 'percent' else (key,))
    )
    return [available[key] for key in wanted if key in available] or list(
        _COLUMNS_BOTH if both else _COLUMNS)


def _question_scores(form_id, session_ids):
    """[(question text, percentage or None)] for one form and section."""
    texts = {q['id']: _clean(q['text']) for q in db.query(
        'SELECT id, text FROM form_questions WHERE form_id=?', (form_id,))}
    scores = scoring.compute_form_scores(form_id, min_responses=1, session_ids=session_ids)
    seen, out = {}, []
    for c in scores['criteria']:
        text = texts.get(c['question_id']) or 'Question'
        seen[text] = seen.get(text, 0) + 1
        if seen[text] > 1:      # the same wording twice in one form: keep both
            text = f'{text} ({seen[text]})'
        out.append((text, c['score']))
    return out


def section_label(text):
    """'MCA - Time Table-1' -> 'Time Table-1': the Section column shows the section only.

    The branch code stays in the row's ``section`` text (the department heading and the
    row keys read it); only the cell shows without it.  Several sections: 'A; B'."""
    labels = []
    for part in (text or '').split('; '):
        label = part.split(' - ', 1)[-1].strip()
        if label and label not in labels:
            labels.append(label)
    return '; '.join(labels)


def _dash(value):
    return '-' if value is None else value


def _lines(text, width):
    """Rough number of wrapped lines a text needs in a column ``width`` characters wide."""
    return max(1, -(-len(str(text or '')) // max(1, int(width * 0.9))))


def _sheet_title(code, used):
    base = re.sub(r'[\\/*?:\[\]]', '', code or 'Department').strip()[:31] or 'Department'
    title, n = base, 2
    while title.lower() in used:
        suffix = f' ({n})'
        title, n = base[:31 - len(suffix)] + suffix, n + 1
    used.add(title.lower())
    return title


def _add_logo(ws, widths):
    """Logo centred at the top of the sheet (skipped if it cannot load)."""
    try:
        from openpyxl.drawing.image import Image as XlImage
        from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
        from openpyxl.drawing.xdr import XDRPositiveSize2D
        from openpyxl.utils.units import pixels_to_EMU
        from PIL import Image as PilImage
        with PilImage.open(_LOGO) as im:
            ratio = im.height / im.width
        width = 250
        height = int(width * ratio)
        image = XlImage(_LOGO)
        total_px = sum(int(w * 7 + 5) for w in widths)
        left = max(0, (total_px - width) // 2)
        col, remaining = 0, left
        for w in widths:
            col_px = int(w * 7 + 5)
            if remaining < col_px:
                break
            remaining -= col_px
            col += 1
        image.anchor = OneCellAnchor(
            _from=AnchorMarker(col=col, colOff=pixels_to_EMU(remaining), row=0,
                               rowOff=pixels_to_EMU(6)),
            ext=XDRPositiveSize2D(pixels_to_EMU(width), pixels_to_EMU(height)))
        ws.add_image(image)
        return height
    except Exception:       # missing Pillow / image: the sheet is still fine without it
        return 0


def build_workbook(sheets, report, columns=None):
    """``sheets``: [(department code, department name, rows)] -> xlsx bytes.
    ``columns``: keys of the columns to include (default: the standard nine)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style='thin', color='000000')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill('solid', fgColor='D9E1F2')
    center = Alignment(horizontal='center', vertical='center', wrap_text=True)
    left = Alignment(horizontal='left', vertical='center', wrap_text=True)
    picked = pick_columns(columns, report['phase'] == _BOTH)
    if report['phase'] in ('phase1', 'phase2'):
        # One phase in the file: the percentage column says which phase it is.
        picked = [(k, f"{_phase_label(report['phase'])} %" if k == 'percent' else label, w)
                  for k, label, w in picked]
    # Only teacher-level columns chosen: one row per teacher is enough.
    per_teacher = {c[0] for c in picked} <= set(_TEACHER_KEYS + _SHEET_KEYS)
    sem_text = f'{_roman(report["semester"])} Sem' if report['semester'] else ''
    subtitle = ' '.join(p for p in (sem_text, _phase_label(report['phase'])) if p)
    subtitle = f'{subtitle} Feedback Summary Report'.strip()
    if report['ay']:
        subtitle += f'({report["ay"]})'

    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for code, _name, rows in sheets:
        ws = wb.create_sheet(_sheet_title(code, used))
        # Question columns differ between departments (and between forms).
        chosen = []
        for column in picked:
            if column[0] != 'questions':
                chosen.append(column)
                continue
            if report['phase'] == _BOTH:      # no question-wise scores for two phases
                continue
            texts = dict.fromkeys(t for r in rows for t, _s in r.get('questions') or ())
            chosen += [(('q', t), t, column[2]) for t in texts]
        chosen = chosen or [_COLUMNS[3]]     # only questions picked and none to show
        keys = [key for key, _label, _width in chosen]
        last = len(chosen)
        scale = max(1, _MIN_WIDTH / sum(width for _k, _l, width in chosen))
        widths = [round(width * scale) for _k, _l, width in chosen]
        width_of = dict(zip(keys, widths))
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        # Row 1: the logo only (the "Applicable for Students ..." line is gone).
        if last > 1:      # Excel rejects a one-cell merge
            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last)
        logo_h = _add_logo(ws, widths)
        ws.row_dimensions[1].height = (logo_h + 12) * 0.75 if logo_h else 6
        # Row 2: department + report title.
        if last > 1:
            ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=last)
        title = ws.cell(2, 1, f'DEPARTMENT OF  {(code or "").upper()}\n{subtitle}')
        title.font = Font(name='Times New Roman', bold=True, size=13)
        title.alignment = center
        ws.row_dimensions[2].height = 42
        # Row 3: column headings.
        for i, (_key, label, _w) in enumerate(chosen, 1):
            c = ws.cell(3, i, label)
            c.font = Font(name='Times New Roman', bold=True, size=11)
            c.fill, c.border, c.alignment = head_fill, border, center
        ws.row_dimensions[3].height = max(
            34, max(15 * _lines(label, width_of[key]) + 5 for key, label, _w in chosen))
        # Data: S.no / staff / employee id / overall are merged over a teacher's rows.
        row_no, serial = 4, 0
        groups = []
        for r in rows:
            if not groups or groups[-1][0] != r['teacher_id']:
                groups.append((r['teacher_id'], []))
            groups[-1][1].append(r)
        for _tid, items in groups:
            serial += 1
            start = row_no
            emp = items[0]['emp_code']
            overall = overall_average([{'average': r['percent']} for r in items])
            teacher_values = {
                'sno': serial, 'name': items[0]['teacher'],
                'emp_code': int(emp) if str(emp).isdigit() else emp,
                'overall': overall if overall is not None else '-'}
            for index, r in enumerate(items[:1] if per_teacher else items):
                band = band_for(r['percent'])
                values = dict(
                    r, section=section_label(r['section']),
                    percent=r['percent'] if r['percent'] is not None else '-',
                    not_responded=r['eligible'] - r['responded'],
                    response_rate=(round(r['responded'] * 100 / r['eligible'], 2)
                                   if r['eligible'] else '-'),
                    type=r.get('type') or '-', subject_code=r.get('subject_code') or '-',
                    department=code or '-', academic_year=report['ay'] or '-',
                    phase=_phase_label(report['phase']) or '-',
                    band=band['label'] if band else '-',
                    phase1=_dash(r.get('p1')), phase2=_dash(r.get('p2')),
                    subject_overall=_dash(r['percent']))
                for text, score in r.get('questions') or ():
                    values[('q', text)] = score
                for i, key in enumerate(keys, 1):
                    if key in _TEACHER_KEYS:
                        value = teacher_values[key] if index == 0 else None
                    else:
                        value = values.get(key)
                        if value is None:      # question not asked / not answered
                            value = '-'
                    c = ws.cell(row_no, i, value)
                    c.font = Font(name='Times New Roman', size=11,
                                  bold=key == 'overall' and index == 0)
                    c.border = border
                    c.alignment = left if key in ('name', 'subject') else center
                    if ((key in _NUMBER_KEYS or isinstance(key, tuple))
                            and isinstance(value, (int, float))):
                        c.number_format = '0.00'
                # Tall enough for a long subject or (single-row teacher) a long name.
                lines = max(
                    _lines(r['subject'], width_of['subject']) if 'subject' in width_of else 1,
                    _lines(items[0]['teacher'], width_of['name'])
                    if 'name' in width_of and (per_teacher or len(items) == 1) else 1)
                ws.row_dimensions[row_no].height = max(20, 15 * lines + 5)
                row_no += 1
            if row_no - 1 > start:
                for i, key in enumerate(keys, 1):
                    if key in _TEACHER_KEYS:
                        ws.merge_cells(start_row=start, start_column=i,
                                       end_row=row_no - 1, end_column=i)
        ws.freeze_panes = 'A4'
        ws.page_setup.orientation = 'portrait'
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_margins.left = ws.page_margins.right = 0.4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = '3:3'
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# Preview and PDF: both are read back from the workbook, so columns, order and
# values are always exactly those of the Excel file.
# --------------------------------------------------------------------------- #
_PREVIEW_ROWS = 8
_PDF_MAX_SPAN = 10      # a taller merged block could not be split over pages


def _text(cell):
    if cell.value is None:
        return ''
    if cell.number_format == '0.00' and isinstance(cell.value, (int, float)):
        return f'{cell.value:.2f}'
    return str(cell.value)


def _sheet_table(ws):
    """[heading row, data rows...] of one sheet, as text."""
    return [[_text(c) for c in row] for row in ws.iter_rows(min_row=3)]


def _cell_style(cell):
    """The formatting of one cell that the preview reproduces."""
    fill = cell.fill.fgColor.rgb if cell.fill and cell.fill.fill_type == 'solid' else None
    fill = fill[-6:] if isinstance(fill, str) else None
    return {
        'bold': bool(cell.font and cell.font.b),
        'size': float(cell.font.sz) if cell.font and cell.font.sz else 11.0,
        'fill': fill,
        'h': cell.alignment.horizontal if cell.alignment else None,
        'valign': cell.alignment.vertical if cell.alignment else None,
        'wrap': bool(cell.alignment and cell.alignment.wrap_text),
        'border': bool(cell.border and cell.border.left and cell.border.left.style),
    }


def _sheet_grid(ws, first_row, last_row):
    """Rows first_row..last_row of a sheet with merges, fills, fonts, borders and widths.

    Each cell carries its text and style; a merged block carries its row and column span,
    and the cells it covers are marked so the preview can leave them out, as Excel does.
    """
    from openpyxl.utils import get_column_letter
    spans, covered = {}, set()
    for rng in ws.merged_cells.ranges:
        if rng.min_row > last_row or rng.max_row < first_row:
            continue
        top, left = rng.min_row, rng.min_col
        spans[(top, left)] = (min(rng.max_row, last_row) - top + 1, rng.max_col - left + 1)
        for r in range(top, rng.max_row + 1):
            for c in range(left, rng.max_col + 1):
                if (r, c) != (top, left):
                    covered.add((r, c))
    widths = [ws.column_dimensions[get_column_letter(i)].width or 12
              for i in range(1, ws.max_column + 1)]
    rows = []
    for r in range(first_row, min(ws.max_row, last_row) + 1):
        cells = []
        for c in range(1, ws.max_column + 1):
            cell = ws.cell(r, c)
            rs, cs = spans.get((r, c), (1, 1))
            cells.append({'v': _text(cell), 'rs': rs, 'cs': cs, 'skip': (r, c) in covered,
                          **_cell_style(cell)})
        rows.append({'h': ws.row_dimensions[r].height or 15, 'cells': cells})
    return {'widths': widths, 'rows': rows}


def build_pdf(xlsx):
    """The workbook as an A4 portrait PDF, one department per page group.  The table text
    is the largest size (9 pt down to 5 pt) at which the columns fit the page width."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import (Image, PageBreak, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    wb = load_workbook(BytesIO(xlsx))
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=10 * mm, rightMargin=10 * mm,
                            topMargin=10 * mm, bottomMargin=12 * mm,
                            title='Feedback Summary Report')
    title = ParagraphStyle('t', fontName='Times-Bold', fontSize=12, leading=15, alignment=1)

    def para(text, style):
        return Paragraph(escape(text).replace('\n', '<br/>'), style)

    def column_widths(table, excel_widths, size):
        """Points per column: never narrower than the longest word (so nothing breaks
        mid-word); the rest of the page width is shared like the Excel column widths."""
        floor = []
        for i in range(len(excel_widths)):
            longest = 0
            for r, row in enumerate(table):
                font = 'Times-Bold' if r == 0 else 'Times-Roman'
                for word in row[i].split():
                    longest = max(longest, stringWidth(word, font, size))
            floor.append(min(longest, 110) + 6)
        spare = doc.width - sum(floor)
        if spare < 0:
            return None
        total = sum(excel_widths)
        return [f + spare * w / total for f, w in zip(floor, excel_widths)]

    story = []
    for ws in wb.worksheets:
        if story:
            story.append(PageBreak())
        if os.path.exists(_LOGO):
            w, h = ImageReader(_LOGO).getSize()
            story.append(Image(_LOGO, width=150, height=150 * h / w))
        story += [para(_text(ws['A2']), title), Spacer(1, 8)]
        table = _sheet_table(ws)
        excel_widths = [ws.column_dimensions[get_column_letter(i)].width or 12
                        for i in range(1, ws.max_column + 1)]
        size = 9
        widths = column_widths(table, excel_widths, size)
        while widths is None and size > 5:        # many columns: shrink until they fit
            size -= 0.5
            widths = column_widths(table, excel_widths, size)
        if widths is None:
            widths = [doc.width * w / sum(excel_widths) for w in excel_widths]
        base = ParagraphStyle('c', fontName='Times-Roman', fontSize=size,
                              leading=size * 1.25, alignment=1)
        head = ParagraphStyle('h', parent=base, fontName='Times-Bold')
        style = [('GRID', (0, 0), (-1, -1), .5, colors.black),
                 ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#D9E1F2')),
                 ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                 ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 2)]
        for m in ws.merged_cells.ranges:
            if m.min_row >= 4 and m.max_row - m.min_row < _PDF_MAX_SPAN:
                style.append(('SPAN', (m.min_col - 1, m.min_row - 3),
                              (m.max_col - 1, m.max_row - 3)))
        story.append(Table(
            [[para(v, head if i == 0 else base) for v in row] for i, row in enumerate(table)],
            colWidths=widths, repeatRows=1, style=TableStyle(style)))
    doc.build(story)
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# Pages (the same two views for the HOD and the Dean)
# --------------------------------------------------------------------------- #
def _insert_after(columns, key, extra):
    """``columns`` with the ``extra`` columns placed right after the one named ``key``."""
    return tuple(col for c in columns for col in ((c,) + tuple(extra) if c[0] == key else (c,)))


def _releases(role):
    return hod_release.released_phase_map() if role == 'hod' else None


def _archived():
    """True on the Archived view (``?data=archived``); the default is current semesters."""
    return request.args.get('data') == 'archived'


def _context(role):
    user = current_user()
    branches = [dict(b) for b in scoped_branches(user)]
    picked = pick_department(branches, request.args.get('branch_id'))
    scope = [b for b in branches if picked is None or b['id'] == picked]
    reports = available_reports([b['id'] for b in scope], _releases(role), _archived())
    return branches, picked, scope, reports


def _page(role, back_url):
    branches, picked, _scope, reports = _context(role)
    chosen = request.args.get('report', '')
    types = [t for t in request.args.getlist('types') if t in CATEGORY_KEYS] or list(CATEGORY_KEYS)
    return render_template(
        'summary_excel.html', role=role, back_url=back_url, branches=branches,
        branch_id=picked, reports=reports, chosen=chosen, types=types, archived=_archived(),
        categories=[(k, _CATEGORY[k][1]) for k in CATEGORY_KEYS],
        # (key, heading, which report it belongs to): '' = every report, 'both' = only the
        # Phase-I & II report, 'single' = every report except that one.  The three phase
        # columns follow Total Percentage in the box.
        columns=[(key, label, 'both' if key in _BOTH_KEYS else 'single' if key == 'percent' else '')
                 for key, label, _w in _insert_after(_ALL_COLUMNS, 'percent', _BOTH_COLUMNS)],
        default_columns=[key for key, _label, _w in _insert_after(_COLUMNS, 'percent', _BOTH_COLUMNS)],
        download_url=url_for(f'summary_excel.{role}_download'),
        pdf_url=url_for(f'summary_excel.{role}_pdf'),
        preview_url=url_for(f'summary_excel.{role}_preview'),
        page_url=url_for(f'summary_excel.{role}_page'))


def _preview(role):
    """First rows of the first department that has data, for the column box."""
    from openpyxl import load_workbook
    _branches, _picked, scope, reports = _context(role)
    report = next((r for r in reports if r['key'] == request.args.get('report', '')), None)
    types = [t for t in request.args.getlist('types') if t in CATEGORY_KEYS] or list(CATEGORY_KEYS)
    cols = request.args.getlist('cols')
    payload = {'widths': [], 'rows': [], 'department': '', 'total': 0, 'shown': 0}
    for b in scope if report and cols else ():
        rows = summary_rows([b['id']], report, types, with_questions='questions' in cols,
                            releases=_releases(role), archived=_archived()).get(b['id'])
        if rows:
            ws = load_workbook(BytesIO(
                build_workbook([(b['code'], b['name'], rows)], report, cols))).worksheets[0]
            # Row 1 is the logo; the preview starts at the title (row 2) and shows the
            # heading row (3) and the first data rows.
            grid = _sheet_grid(ws, 2, 3 + _PREVIEW_ROWS)
            total = ws.max_row - 3
            payload = dict(grid, department=b['code'], total=total,
                           shown=min(_PREVIEW_ROWS, total))
            break
    response = jsonify(payload)
    response.headers['Cache-Control'] = 'no-store'
    return response


def _download(role, kind='xlsx'):
    branches, picked, scope, reports = _context(role)
    page = url_for(f'summary_excel.{role}_page', **({'branch_id': picked} if picked else {}),
                   **({'data': 'archived'} if _archived() else {}))
    report = next((r for r in reports if r['key'] == request.args.get('report', '')), None)
    if not report:
        flash('Choose a semester and phase that has closed feedback forms'
              + (' in an archived semester.' if _archived() else '.'), 'error')
        return redirect(page)
    types = [t for t in request.args.getlist('types') if t in CATEGORY_KEYS] or list(CATEGORY_KEYS)
    cols = request.args.getlist('cols')
    rows = summary_rows([b['id'] for b in scope], report, types,
                        with_questions='questions' in cols, releases=_releases(role),
                        archived=_archived())
    sheets = [(b['code'], b['name'], rows[b['id']]) for b in scope if rows.get(b['id'])]
    if not sheets:
        flash('No feedback data to export for this choice.', 'error')
        return redirect(page)
    data = build_workbook(sheets, report, cols)
    if kind == 'pdf':
        data = build_pdf(data)
    audit(f'{role}.summary_excel', 'users', None,
          f"{role.upper()} downloaded the {'PDF' if kind == 'pdf' else 'Excel'} summary [{report['label']}] "
          f"for {len(sheets)} department(s)")
    scope_name = scope[0]['code'] if picked else 'ALL'
    name = re.sub(r'[^A-Za-z0-9_-]+', '_', f"summary_{scope_name}_{report['label']}{'_ARCHIVED' if _archived() else ''}").strip('_')
    return Response(data, mimetype='application/pdf' if kind == 'pdf' else _XLSX, headers={
        'Content-Disposition': f'attachment; filename={name}.{kind}',
        'Cache-Control': 'no-store'})


@bp.get('/hod/summary-excel')
@role_required('hod')
def hod_page():
    return _page('hod', url_for('hod.teacher_reports'))


@bp.get('/hod/summary-excel.xlsx')
@role_required('hod')
def hod_download():
    return _download('hod')


@bp.get('/dean/summary-excel')
@role_required('dean')
def dean_page():
    return _page('dean', url_for('dean.dashboard'))


@bp.get('/dean/summary-excel.xlsx')
@role_required('dean')
def dean_download():
    return _download('dean')


@bp.get('/hod/summary-excel.pdf')
@role_required('hod')
def hod_pdf():
    return _download('hod', 'pdf')


@bp.get('/hod/summary-excel.json')
@role_required('hod')
def hod_preview():
    return _preview('hod')


@bp.get('/dean/summary-excel.pdf')
@role_required('dean')
def dean_pdf():
    return _download('dean', 'pdf')


@bp.get('/dean/summary-excel.json')
@role_required('dean')
def dean_preview():
    return _preview('dean')
