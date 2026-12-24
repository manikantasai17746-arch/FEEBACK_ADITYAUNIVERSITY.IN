"""Per-teacher feedback report (Main + Second + Lab in one PDF).

The HOD prints it and hands it over.  The teacher can also download it from a
public page with Emp ID + access code (faculty sign-in does not exist).

Only closed / archived forms are included.  Everything is aggregated from the
anonymous answers; no student identity is ever read.
"""
import base64
import hashlib
import hmac
import secrets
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

from . import db, hod_release, scoring, services
from . import semester_lifecycle as lifecycle
from .security import (audit, clear_login_failures, login_locked,
                       register_login_failure)

bp = Blueprint('teacher_report', __name__)

_CATEGORY = {'main': (0, 'Theory Faculty Feedback'),
             'second': (1, 'Second Faculty Feedback'),
             'lab': (2, 'Lab Faculty Feedback')}
CATEGORY_KEYS = tuple(_CATEGORY)          # ('main', 'second', 'lab')
PHASE_NAMES = {'phase1': 'Phase 1', 'phase2': 'Phase 2'}
PHASE_KEYS = tuple(PHASE_NAMES)           # ('phase1', 'phase2')
_ROMAN = ('', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X')
_LOGO = os.path.join(os.path.dirname(__file__), 'static', 'img', 'aditya-logo.png')


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #
def request_phases(args):
    """Phase ticks of the download filter -> (phases, error).

    ``phases`` is ``None`` when no phase restriction applies (both ticked, or a plain
    link, or an older page that sends no phase info), else the list of ticked phase
    keys.  The filter form also sends ``phase_filtered=1``, so ticking no phase at all
    is an error there while older links keep working."""
    picked = {(v or '').strip().lower() for v in args.getlist('phases')}
    phases = [k for k in PHASE_KEYS if k in picked]
    if args.get('phase_filtered') == '1' and not phases:
        return None, 'Tick at least one of Phase 1 or Phase 2 before downloading.'
    if not phases or len(phases) == len(PHASE_KEYS):
        return None, None
    return phases, None


def phases_label(phases):
    """File-name / audit suffix for a phase restriction ('' when unrestricted)."""
    return ('_' + '_'.join(phases)) if phases else ''


def request_semesters(args, available=None):
    """Semester ticks of the download filter -> (semesters, error).

    ``semesters`` is the list of ticked semester numbers, or ``None`` when no semester
    restriction applies (a plain link, an older page that sends no semester info, or
    every semester in ``available`` ticked).  The filter form also sends
    ``semester_filtered=1``, so ticking no semester at all is an error there."""
    picked = set()
    for v in args.getlist('semesters'):
        try:
            picked.add(int(v))
        except (TypeError, ValueError):
            pass
    if args.get('semester_filtered') == '1' and not picked:
        return None, 'Tick at least one semester before downloading.'
    if not picked or (available is not None and picked >= set(available)):
        return None, None
    return sorted(picked), None


def request_branches(args, available):
    """Department ticks of the download filter -> (branch ids, error).

    Only ids inside ``available`` (the HOD's own departments) are ever honoured, so a
    hand-edited link cannot reach another department.  ``None`` means no restriction
    (a plain link, an older page, or every available department ticked).  The filter
    form sends ``branch_filtered=1`` when it has department chips, so ticking none is
    an error there."""
    allowed = {int(b) for b in available}
    picked = set()
    for v in args.getlist('branches'):
        try:
            picked.add(int(v))
        except (TypeError, ValueError):
            pass
    picked &= allowed
    if args.get('branch_filtered') == '1' and not picked:
        return None, 'Tick at least one department before downloading.'
    if not picked or picked >= allowed:
        return None, None
    return sorted(picked), None


def semesters_label(semesters):
    """File-name / audit suffix for a semester restriction ('' when unrestricted)."""
    return ''.join(f'_sem{n}' for n in semesters) if semesters else ''


def report_forms(teacher_id, branch_ids=None, categories=None, phases=None,
                 phase_releases=None, exclude_archived=False, semesters=None):
    """Closed / archived forms about this teacher.  ``branch_ids`` (an HOD's
    departments, or the branches an access code covers) limits them.
    ``categories`` (a subset of main / second / lab) keeps only those feedback types.
    ``phases`` (a subset of phase1 / phase2) keeps only forms of those phases.
    ``semesters`` (semester numbers) keeps only forms of those semesters."""
    sql = f"""SELECT DISTINCT f.id, f.category, f.subject_code, f.subject_name,
                     f.snapshot_subject_code, f.title, f.phase, f.branch_id,
                     COALESCE(sm.number, f.snapshot_semester) AS semester_number
                FROM feedback_forms f
                LEFT JOIN semesters sm ON sm.id=f.semester_id
                JOIN form_sessions fs ON fs.form_id=f.id
                JOIN class_sessions cs ON cs.id=fs.session_id
                {services.SFA_JOIN_SQL}
               WHERE {services.FACULTY_OF_FORM_SQL}=? AND f.is_deleted=0
                 AND f.status IN ('closed','archived')"""
    args = [teacher_id]
    if exclude_archived:
        sql += f" AND NOT {lifecycle.archived_form_clause('f')}"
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
    if phases is not None:
        wanted_phases = set(phases)
        forms = [f for f in forms if f['phase'] in wanted_phases]
    if semesters is not None:
        wanted_semesters = {int(n) for n in semesters}
        forms = [f for f in forms if f['semester_number'] in wanted_semesters]
    if phase_releases is not None:
        forms = [f for f in forms
                 if hod_release.form_released(
                     phase_releases.get(f['branch_id'], ()), f['phase'],
                     f['semester_number'])]
    forms.sort(key=lambda f: (_CATEGORY.get(f['category'] or 'main', (9, ''))[0],
                              f['subject_name'] or '', f['id']))
    return forms


def teachers_with_reports(branch_ids, phase_releases=None, *, exclude_archived=False):
    """[{id, name, emp_code, forms, branches}] for faculty with a closed or
    archived form in these departments (one query)."""
    ids = [int(b) for b in branch_ids]
    if not ids:
        return []
    archive_filter = (f" AND NOT {lifecycle.archived_form_clause('f')}"
                      if exclude_archived else '')
    rows = db.query(
        f"""SELECT DISTINCT u.id, u.name, u.emp_code, f.id AS form_id, f.branch_id, f.phase,
                     COALESCE(sm.number, f.snapshot_semester) AS semester_number
              FROM feedback_forms f
              LEFT JOIN semesters sm ON sm.id=f.semester_id
              JOIN form_sessions fs ON fs.form_id=f.id
              JOIN class_sessions cs ON cs.id=fs.session_id
              {services.SFA_JOIN_SQL}
              JOIN users u ON u.id={services.FACULTY_OF_FORM_SQL}
             WHERE u.role='teacher' AND f.is_deleted=0
               AND f.status IN ('closed','archived')
               AND f.branch_id IN ({','.join('?' * len(ids))}){archive_filter}
             ORDER BY u.name, u.id""", tuple(ids))
    teachers = {}
    for r in rows:
        if (phase_releases is not None
                and not hod_release.form_released(
                    phase_releases.get(r['branch_id'], ()), r['phase'], r['semester_number'])):
            continue
        t = teachers.setdefault(r['id'], {
            'id': r['id'], 'name': r['name'], 'emp_code': r['emp_code'],
            'form_ids': set(), 'branches': set(), 'semesters': set()})
        t['form_ids'].add(r['form_id'])
        t['branches'].add(r['branch_id'])
        if r['semester_number']:
            t['semesters'].add(r['semester_number'])
    for t in teachers.values():
        t['forms'] = len(t.pop('form_ids'))
    return list(teachers.values())


def _section_label(session_id, phase):
    row = db.query("""SELECT t.code, s.number FROM class_sessions cs
        JOIN timetables t ON t.id=cs.timetable_id
        JOIN semesters s ON s.id=t.semester_id WHERE cs.id=?""", (session_id,), one=True)
    number = row['number'] or 0
    semester = _ROMAN[number] if 0 < number < len(_ROMAN) else str(number)
    phase_text = {'phase1': 'Phase-I', 'phase2': 'Phase-II'}.get(phase)
    return '_'.join(p for p in (f'{semester} SEM', phase_text, row['code']) if p)


def _department_name(form):
    """Department (branch) the form belongs to, e.g. 'Computer Science and Engineering'."""
    try:                       # dict rows (PostgreSQL) and sqlite3.Row both support form[...]
        branch_id = form['branch_id']
    except (KeyError, IndexError):
        branch_id = None
    if not branch_id:
        return ''
    row = db.query('SELECT name FROM branches WHERE id=?', (branch_id,), one=True)
    return (row['name'] if row else '') or ''


def _form_entry(form, section, session_ids):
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
    return {
        'department': _department_name(form),
        'category': _CATEGORY.get(form['category'] or 'main', (0, 'Feedback'))[1],
        'subject': (lambda s, c: s + ' Lab' if any(k in c for k in ('second', 'lab'))
                    and s and not s.rstrip().lower().endswith('lab') else s)(
                    (form['subject_name'] or form['subject_code']
                     or form['snapshot_subject_code'] or form['title'] or ''),
                    (form['category'] or '').lower()),
        'section': section,
        'tables': list(tables.items()),
        'students': students,
        'average': marks['score_pct'] if students else None,
        'comments': comments,
    }


def report_entries(teacher_id, branch_ids=None, categories=None, phases=None,
                   phase_releases=None, exclude_archived=False, semesters=None):
    entries = []
    for form in report_forms(teacher_id, branch_ids, categories, phases, phase_releases,
                             exclude_archived, semesters):
        session_ids = services.teacher_form_session_ids(teacher_id, form['id'])
        for sec in services.sessions_by_section(session_ids):
            entries.append(_form_entry(
                form, _section_label(sec['session_ids'][0], form['phase']),
                sec['session_ids']))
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


def pending_enabled_branch_ids():
    """Departments whose HOD has switched the pending-students link ON.  Off by default."""
    return {r['branch_id'] for r in db.query(
        'SELECT branch_id FROM teacher_pending_access WHERE enabled=1')}


def set_pending_enabled(branch_ids, enabled, user_id=None):
    """Switch the pending-students link on / off (separate from the report link)."""
    for bid in branch_ids:
        db.execute(
            """INSERT INTO teacher_pending_access(branch_id, enabled, changed_by, changed_at)
               VALUES(?,?,?,CURRENT_TIMESTAMP)
               ON CONFLICT(branch_id) DO UPDATE SET enabled=excluded.enabled,
                   changed_by=excluded.changed_by, changed_at=excluded.changed_at""",
            (int(bid), 1 if enabled else 0, user_id))


def switch_off_if_all_closed(form_id):
    """Call after a form closes: once its department has no open form left, turn the
    pending-students link OFF (the report link is not touched).  The HOD can switch them on again."""
    row = db.query(
        """SELECT a.branch_id FROM feedback_forms f
             JOIN teacher_pending_access a ON a.branch_id=f.branch_id AND a.enabled=1
            WHERE f.id=? AND NOT EXISTS (SELECT 1 FROM feedback_forms o
                  WHERE o.branch_id=f.branch_id AND o.status='open' AND o.is_deleted=0)""",
        (form_id,), one=True)
    if row:
        set_pending_enabled([row['branch_id']], False)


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


_CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'      # no 0/O, 1/I


def _new_permanent_code():
    text = ''.join(secrets.choice(_CODE_ALPHABET) for _ in range(10))
    return f'{text[:5]}-{text[5:]}'


def permanent_code(teacher_id):
    """The teacher's ONE permanent access code (random, stored, never recalculated).

    Created the first time it is asked for.  It does not change when the teacher gets
    forms in another department; what the code can open is still limited by the HOD's
    download switch and the Dean's publishing, exactly as before."""
    for _ in range(5):
        row = db.query('SELECT code FROM teacher_access_codes WHERE user_id=?',
                       (teacher_id,), one=True)
        if row:
            return row['code']
        db.execute('INSERT INTO teacher_access_codes(user_id, code) VALUES(?,?) '
                   'ON CONFLICT DO NOTHING', (teacher_id, _new_permanent_code()))
    raise RuntimeError('Could not create the access code.')


def teacher_code(teacher_id, emp_code, scope=None):
    """THE teacher's access code: one permanent code for the public report page AND the
    public pending-students page.  (``emp_code`` and ``scope`` are kept so existing callers
    work; the code no longer depends on them.)"""
    return permanent_code(teacher_id)


def _branches_for_code(teacher_id, emp_code, code):
    """The departments ``code`` was issued for, or None if it is wrong."""
    given = re.sub(r'[^A-Z0-9]', '', (code or '').upper())
    stored = db.query('SELECT code FROM teacher_access_codes WHERE user_id=?',
                      (teacher_id,), one=True)
    if stored and given and hmac.compare_digest(
            given.encode(), stored['code'].replace('-', '').encode()):
        return teacher_branches(teacher_id) or None       # the permanent code
    # Older codes that were already handed out (calculated from the departments).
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
# Master switch for the two PUBLIC teacher pages (/teacher-report and /teacher-pending).
# OFF by default: both pages refuse everyone, whatever the HOD switches say, and the
# HOD "Teacher report link" card is hidden. Set TEACHER_PUBLIC_PAGES=1 to bring them back;
# the stored HOD switches and permanent codes are untouched.
PUBLIC_PAGES_ENABLED = os.environ.get('TEACHER_PUBLIC_PAGES', '').strip() == '1'
_UNAVAILABLE = 'This page is no longer available.'

_CLOSED = ('Teacher report downloads are not open right now. '
           'Please ask your HOD to enable them.')


_PENDING_CLOSED = ('The pending students page is not open right now. '
                   'Please ask your HOD to enable it.')


@bp.route('/teacher-report', methods=['GET', 'POST'])
def download():
    if not PUBLIC_PAGES_ENABLED:
        flash(_UNAVAILABLE, 'error')
        return _page(403, closed=True)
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
            # Only phases the Dean has published to the department.
            from . import hod_release
            entries = report_entries(user['id'], branches,
                                     phase_releases=hod_release.released_phase_map())
            if not entries:
                flash('Your results are not published yet. Please try again after the '
                      'Dean publishes them.', 'error')
                return _page(403)
            data = build_pdf([{'name': user['name'], 'emp_code': user['emp_code'],
                               'entries': entries}])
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
    if not PUBLIC_PAGES_ENABLED:
        flash(_UNAVAILABLE, 'error')
        return _pending_page(403, closed=True)
    # Its own HOD switch: off (the default) means nobody can use it.
    enabled = pending_enabled_branch_ids()
    if not enabled:
        flash(_PENDING_CLOSED, 'error')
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
        flash(_PENDING_CLOSED, 'error')          # right code, department switched off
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
