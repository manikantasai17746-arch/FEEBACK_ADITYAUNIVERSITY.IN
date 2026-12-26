"""PDF report generation for the admin dashboard.

Uses ReportLab (added to ``requirements.txt`` because the project had no PDF
library yet).  Two reports are produced from **real** SQLite records:

* students who *have submitted* a feedback form, and
* eligible students who *have not submitted* it.

Only completion data is ever rendered.  Anonymous response content and student
identity are never joined, so these reports cannot reveal who gave which answer.
"""
import os
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)

NAVY = colors.HexColor('#1f3a68')
NAVY_SOFT = colors.HexColor('#eef2f9')
LINE = colors.HexColor('#dfe5ef')
INK = colors.HexColor('#1f2733')
MUTED = colors.HexColor('#66738a')
OK = colors.HexColor('#1b7f3b')
WARN = colors.HexColor('#b7791f')


def _styles():
    ss = getSampleStyleSheet()
    return {
        'title': ParagraphStyle('RTitle', parent=ss['Title'], fontName='Helvetica-Bold',
                                fontSize=17, leading=21, textColor=NAVY, spaceAfter=2,
                                alignment=0),
        'subtitle': ParagraphStyle('RSub', parent=ss['Normal'], fontName='Helvetica',
                                   fontSize=10, leading=13, textColor=MUTED, spaceAfter=8),
        'meta': ParagraphStyle('RMeta', parent=ss['Normal'], fontName='Helvetica',
                               fontSize=8.5, leading=11.5, textColor=INK),
        'cell': ParagraphStyle('RCell', parent=ss['Normal'], fontName='Helvetica',
                               fontSize=7.6, leading=9.4, textColor=INK),
        'cellb': ParagraphStyle('RCellB', parent=ss['Normal'], fontName='Helvetica-Bold',
                                fontSize=7.6, leading=9.4, textColor=INK),
        'head': ParagraphStyle('RHead', parent=ss['Normal'], fontName='Helvetica-Bold',
                               fontSize=7.8, leading=9.6, textColor=colors.white),
        'empty': ParagraphStyle('REmpty', parent=ss['Normal'], fontName='Helvetica-Oblique',
                                fontSize=10, leading=14, textColor=MUTED, spaceBefore=10),
    }


def _numbered_canvas(footer_text, show_total=True):
    """Return a canvas class that stamps the footer and 'Page X of Y'."""
    class NumberedCanvas(pdfcanvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_states = []

        def showPage(self):
            self._saved_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved_states) or 1
            for state in self._saved_states:
                self.__dict__.update(state)
                self._draw_footer(total)
                super().showPage()
            pdfcanvas.Canvas.save(self)

        def _draw_footer(self, total):
            # Page number only: the descriptive footer text (``footer_text``) is no longer printed.
            self.setFont('Helvetica', 7.5)
            self.setFillColor(MUTED)
            self.drawRightString(self._pagesize[0] - 12 * mm, 8 * mm,
                                 f'Page {self._pageNumber} of {total}' if show_total
                                 else f'Page {self._pageNumber}')
    return NumberedCanvas


def _cell(text, style):
    return Paragraph('' if text is None else str(text), style)


def build_student_report(rows, meta_lines, title, subtitle=None, generated_at='',
                         footer=''):
    """Render a professional, multi-page student report and return PDF bytes."""
    styles = _styles()
    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=15 * mm,
        title=title, author='Faculty Feedback System')
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='main',
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='page', frames=[frame])])

    story = [Paragraph(title, styles['title'])]
    if subtitle:
        story.append(Paragraph(subtitle, styles['subtitle']))

    meta_html = ' &nbsp;&nbsp;|&nbsp;&nbsp; '.join(f'<b>{k}:</b> {v}' for k, v in meta_lines)
    if generated_at:
        meta_html += f' &nbsp;&nbsp;|&nbsp;&nbsp; <b>Generated:</b> {generated_at}'
    meta_html += f' &nbsp;&nbsp;|&nbsp;&nbsp; <b>Total students:</b> {len(rows)}'
    story.append(Paragraph(meta_html, styles['meta']))
    story.append(Spacer(1, 6))

    if not rows:
        story.append(Paragraph(
            'No students match the selected filters for this report. '
            'Adjust the academic configuration or feedback form and try again.',
            styles['empty']))
        doc.build(story, canvasmaker=_numbered_canvas(
            footer or 'Faculty Feedback System — administrator report'))
        return buffer.getvalue()

    is_submitted = rows[0]['status'] == 'Submitted'
    header = ['#', 'Roll Number', 'Student Name', 'Academic Year', 'Sem', 'Branch',
              'Timetable / Section', 'Subject', 'Feedback Form', 'Status']
    if is_submitted:
        header.append('Submitted On')

    data = [[_cell(h, styles['head']) for h in header]]
    for i, r in enumerate(rows, 1):
        subject = f"{r['subject_name'] or ''} ({r['subject_code'] or '—'})".strip()
        section = r['section'] or r['timetable'] or '—'
        row = [
            _cell(i, styles['cell']),
            _cell(r['roll'], styles['cellb']),
            _cell(r['name'] or '—', styles['cell']),
            _cell(r['academic_year'] or '—', styles['cell']),
            _cell(r['semester'] or '—', styles['cell']),
            _cell(r['branch'] or '—', styles['cell']),
            _cell(section, styles['cell']),
            _cell(subject or '—', styles['cell']),
            _cell(r['form_title'] or f"Form #{r['form_id']}", styles['cell']),
            _cell(r['status'], styles['cellb']),
        ]
        if is_submitted:
            row.append(_cell(r['submitted_at'] or '—', styles['cell']))
        data.append(row)

    weights = [8, 26, 44, 22, 12, 20, 40, 46, 44, 22]
    if is_submitted:
        weights.append(30)
    total = sum(weights)
    col_widths = [doc.width * (w / total) for w in weights]

    table = Table(data, colWidths=col_widths, repeatRows=1)
    style = [
        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.4, LINE),
        ('LINEBELOW', (0, 0), (-1, 0), 0.7, NAVY),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, NAVY_SOFT]),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
    ]
    status_col = header.index('Status')
    status_colour = OK if is_submitted else WARN
    for idx in range(1, len(data)):
        style.append(('TEXTCOLOR', (status_col, idx), (status_col, idx), status_colour))
    table.setStyle(TableStyle(style))
    story.append(table)

    doc.build(story, canvasmaker=_numbered_canvas(
        footer or 'Faculty Feedback System — administrator report'))
    return buffer.getvalue()


_PENDING_LOGO = os.path.join(os.path.dirname(__file__), 'static', 'img', 'aditya-logo.png')


_PENDING_STUDENT_NOTE = (
    'Note for students: if you have not created your anonymous ID and submitted your '
    'feedback for this teacher, your roll number is shown in this list. Your feedback '
    'is anonymous: the teacher cannot see which answers are yours.')


def build_pending_sections_pdf(blocks):
    return _pending_pages(None, None, blocks, section_report=True)


def _pending_pages(teacher_name, emp_code, blocks, generated_at='', hod_name='', *, section_report=False):
    """Shared layout of the pending-students PDFs.

    Same look as the faculty feedback report: the university logo, then a
    black-bordered table (Faculty Name / Subject / Section / Feedback / Deadline /
    Students pending) and the roll numbers in a bordered grid.  One page per
    form; a long roll list continues on the next page.  Roll numbers only - no
    names and no answers.  ``blocks``: dicts with ``feedback`` (text for the
    Feedback row), ``subjects``, ``sections``, ``deadline_text`` and ``rolls``.
    """
    from html import escape
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, PageBreak

    def style(name, bold=False, **kw):
        kw.setdefault('fontSize', 10.5)
        kw.setdefault('leading', kw['fontSize'] * 1.3)
        return ParagraphStyle(name, fontName='Times-Bold' if bold else 'Times-Roman', **kw)

    cell, bold = style('PCell'), style('PBold', bold=True)
    midb = style('PMidB', bold=True, alignment=1)
    title = style('PTitle', bold=True, alignment=1, fontSize=13, leading=17)
    small = style('PSmall', fontSize=9, textColor=colors.HexColor('#444444'))
    roll = style('PRoll', bold=True, alignment=1, fontSize=10.5, leading=13)
    plain = style('PPlain')

    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=16 * mm,
        title='Pending feedback submissions', author='Faculty Feedback System')
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='main',
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='page', frames=[frame])])
    width = doc.width
    grid = [('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]

    def p(text, st=cell):
        return Paragraph(escape(str(text)), st)

    logo_w, logo_h = ImageReader(_PENDING_LOGO).getSize()
    faculty = teacher_name or 'Faculty'     # name only: no Emp ID on this PDF
    story = []
    for block in blocks:
        rolls = block.get('rolls') or []
        if story:
            story.append(PageBreak())
        story += [Image(_PENDING_LOGO, width=62 * mm, height=62 * mm * logo_h / logo_w),
                  Spacer(1, 3 * mm),
                  Paragraph('Pending Feedback Submissions', title), Spacer(1, 2 * mm)]
        if section_report:
            fields = [('Department', block['department']), ('Semester', block['semester'] or '—'),
                      ('Section', block['section']), ('Phase', block['phase'])]
            heading = []
        else:
            fields = [
                ('Subject', ', '.join(block.get('subjects') or []) or '—'),
                ('Section', ', '.join(block.get('sections') or []) or '—'),
                ('Feedback', block.get('feedback') or 'Feedback form'),
            ]
            heading = [[p(f'Faculty Name: {faculty}', midb), '']]
        fields.extend([('Deadline', block.get('deadline_text') or 'No deadline'),
                       ('Students pending', len(rolls))])
        head = Table(heading + [[p(key, bold), p(value, bold)] for key, value in fields],
                     colWidths=[width * 0.4, width * 0.6])
        head.setStyle(TableStyle(grid + ([('SPAN', (0, 0), (-1, 0))] if heading else [])))
        story += [head, Spacer(1, 4 * mm)]
        if not rolls:
            story.append(p('No pending students - everyone has submitted.', plain))
        else:
            story += [p('Roll numbers who have not yet submitted:', bold), Spacer(1, 2 * mm)]
            cols = 5
            rows = [[p(r, roll) for r in rolls[i:i + cols]] + [''] * (cols - len(rolls[i:i + cols]))
                    for i in range(0, len(rolls), cols)]
            table = Table(rows, colWidths=[width / cols] * cols)
            # Borders only round real roll numbers: no empty boxes after the last one.
            used = len(rolls) % cols
            box = [c for c in grid if c[0] != 'GRID']
            if len(rolls) >= cols:
                box.append(('GRID', (0, 0), (-1, len(rolls) // cols - 1), 0.6, colors.black))
            if used:
                box.append(('GRID', (0, len(rows) - 1), (used - 1, len(rows) - 1), 0.6, colors.black))
            table.setStyle(TableStyle(box))
            story.append(table)
            if not section_report:
                story += [Spacer(1, 4 * mm), p(_PENDING_STUDENT_NOTE, bold)]
        if section_report:
            continue
        notes = [f'Sent by: {hod_name}' if hod_name else '',
                 f'Generated: {generated_at}' if generated_at else '']
        notes = '    '.join(n for n in notes if n)
        if notes:
            story += [Spacer(1, 4 * mm), p(notes, small)]
    if section_report:
        doc.build(story)
        return buffer.getvalue()
    doc.build(story, canvasmaker=_numbered_canvas(
        'Faculty Feedback System - roll numbers only; no answers or names are shown'))
    return buffer.getvalue()


def active_assignments_pdf(rows):
    """Expand each active teaching session once per assigned employee and role."""
    assignments = {}
    for r in rows:
        lab = {'available': 'YES', 'none': 'NO'}.get(r['lab_status'], 'Not configured')
        details = dict(subject=r['subject_code'], subjectName=r['subject_name'],
                       section=r['timetable'], room=r['room'], eligible=r['eligible'],
                       period=r['period_no'], course_type=r['course_type'], lab=lab,
                       term=f"{r['department']} · Semester {r['semester']} · {r['academic_year'] or '—'}")
        # A join to multiple Second Faculty repeats the primary teaching session.
        primary = 'Lab Faculty' if r['course_type'] == 'L' else 'Theory Faculty'
        assignments[r['id'], 'primary'] = dict(details, role=primary, emp=r['emp_code'],
                                                photo_code=r['emp_code'], faculty=r['teacher'])
        if r['second_code']:
            assignments[r['id'], 'second', r['second_code']] = dict(
                details, role='Second Faculty', emp=r['second_code'],
                photo_code=r['second_code'], faculty=r['second_name'])
    return _faculty_pdf([{'rows': list(assignments.values())}], assignments=True)


def batch_preview_pdf(groups):
    return _faculty_pdf(groups, assignments=False)


def _faculty_pdf(groups, *, assignments):
    """Shared A4 portrait layout for assignments and unpublished feedback forms."""
    from io import BytesIO
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle
    from reportlab.platypus import Image
    from PIL import Image as Raster
    from . import photos

    out = BytesIO()
    width, height = A4
    margin = 10 * mm
    heading = 'Active teacher assignments' if assignments else 'Feedback forms preview'
    unit = 'assignment' if assignments else 'form'
    doc = SimpleDocTemplate(out, pagesize=(width, height), title=heading,
                            leftMargin=margin, rightMargin=margin, topMargin=(30 if assignments else 10)*mm, bottomMargin=16*mm)
    total = sum(len(g['rows']) for g in groups)
    portraits = {}

    def thumbnail(source, bounds):
        # Preserve portrait colors and place transparent areas on white paper.
        with Raster.open(source) as original:
            original.thumbnail(bounds)
            rgba = original.convert('RGBA')
            rgb = Raster.new('RGB', rgba.size, 'white')
            rgb.paste(rgba, mask=rgba.getchannel('A'))
            stream = BytesIO()
            rgb.save(stream, format='PNG')
            return stream.getvalue()

    logo = ImageReader(_PENDING_LOGO)
    w, h = logo.getSize()

    def portrait(code):
        if not code:
            return None
        if code not in portraits:
            found = photos.get_photo(code)
            try:
                portraits[code] = thumbnail(BytesIO(found['data']), (140, 154)) if found else None
            except (OSError, ValueError, Raster.DecompressionBombError):
                portraits[code] = None
        data = portraits[code]
        return Image(BytesIO(data), width=10*mm, height=11*mm, kind='proportional') if data else None

    def header(canvas, doc):
        canvas.saveState()
        right = width - margin
        canvas.drawImage(logo, margin, height-23*mm, width=42*mm, height=42*mm*h/w, mask='auto')
        canvas.setFillGray(0)
        canvas.setStrokeGray(0)
        canvas.setFont('Helvetica-Bold', 17)
        canvas.drawCentredString(width/2, height-15*mm, heading)
        canvas.setFont('Helvetica', 10)
        canvas.drawCentredString(width/2, height-21*mm, f'{total} {unit}' + ('s' if total != 1 else ''))
        if assignments:
            canvas.rect(right-46*mm, height-21*mm, 46*mm, 10*mm, fill=0, stroke=1)
            canvas.setFont('Helvetica-Bold', 9)
            canvas.drawCentredString(right-23*mm, height-17*mm, 'ACTIVE SEMESTERS')
        canvas.setLineWidth(1.5)
        canvas.line(margin, height-27*mm, right, height-27*mm)
        canvas.restoreState()
        footer(canvas, doc)

    def footer(canvas, doc):
        canvas.saveState()
        right = width - margin
        canvas.setFont('Helvetica', 8)
        if assignments:
            canvas.drawString(margin, 9*mm, 'ADITYA UNIVERSITY   /   FACULTY FEEDBACK')
        canvas.drawRightString(right, 9*mm, f'Page {doc.page}')
        canvas.restoreState()

    def text(value, size=9, bold=False, center=False):
        style = ParagraphStyle('cell', fontName='Helvetica-Bold' if bold else 'Helvetica',
                               fontSize=size, leading=size+2, textColor=colors.black,
                               alignment=1 if center else 0)
        return Paragraph(escape(str(value if value not in (None, '') else '—')[:300]), style)

    from reportlab.platypus import KeepTogether, Spacer

    # Preserve the first appearance of each employee and every individual form.
    teachers = {}
    # Reserve the preview header space only on the first page.
    story = [] if assignments else [Spacer(1, 20*mm)]
    for group in groups:
        title = group.get('title')
        for row in group['rows']:
            code = str(row.get('emp') or '').strip().upper()
            key = code or ('uncoded', id(row))
            teachers.setdefault(key, []).append((title, row))

    number = 0
    for index, entries in enumerate(teachers.values()):
        first = entries[0][1]
        photo = portrait(first['photo_code'])
        identity = [text(first.get('faculty'), 11, True),
                    text('Emp. Code ' + str(first.get('emp') or '—'), 9)]
        count = len(entries)
        labels = ['S.No', 'Faculty role' if assignments else 'Feedback type', 'Subject', 'Section', 'Room No.', 'Eligible']
        data = [[photo or text(None, center=True), identity, '', '',
                 text(f'{count} {unit}' + ('s' if count != 1 else ''), 9, True, True), ''],
                [text(label, 8.5, True, i not in (1, 2)) for i, label in enumerate(labels)]]
        for title, row in entries:
            number += 1
            role = [text(row['role'] if assignments else title)]
            if row.get('lab_only'):
                role.append(text('Lab questions only (L)', 8))
            subject = [text(row.get('subject'), 9, True), text(row.get('subjectName'))]
            section = [text(row.get('section'), center=True)]
            if assignments:
                role.append(text('Lab ' + row['lab'], 8))
                if row['course_type']:
                    role.append(text('Course type ' + row['course_type'], 8))
                subject.append(text(row['term'], 8))
                if row['period'] is not None:
                    section.append(text(f"Period {row['period']}", 8, center=True))
            data.append([text(number, center=True), role, subject,
                         section, text(row.get('room'), center=True),
                         text(row.get('eligible'), center=True)])
        table = LongTable(data, colWidths=[n*mm for n in (15, 37, 67, 27, 22, 17)],
                          repeatRows=2, spaceBefore=8, spaceAfter=5)
        table.setStyle(TableStyle([
            ('SPAN', (1, 0), (3, 0)), ('SPAN', (4, 0), (5, 0)),
            ('ALIGN', (0, 0), (0, 0), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('LINEABOVE', (0, 0), (-1, 0), 1, colors.black),
            ('LINEBELOW', (0, 1), (-1, 1), .75, colors.black),
            ('LINEBELOW', (0, 2), (-1, -1), .25, colors.black)]))
        # If a teacher needs more than a page, repeat the identity and column headings.
        _, height_needed = table.wrap(doc.width, doc.height)
        fits_page = height_needed <= doc.height - 12  # default frame padding
        story.append(KeepTogether([table]) if fits_page and index else table)
    doc.build(story, onFirstPage=header, onLaterPages=header if assignments else footer)
    return out.getvalue()


def build_pending_rolls_pdf(teacher_name, emp_code, form_title, subjects, sections,
                            deadline_text, rolls, generated_at='', hod_name=''):
    """One teacher's pending list as a PDF: roll numbers ONLY (no names)."""
    return _pending_pages(
        teacher_name, emp_code,
        [{'feedback': form_title or 'Feedback form', 'subjects': subjects,
          'sections': sections, 'deadline_text': deadline_text, 'rolls': rolls}],
        generated_at=generated_at, hod_name=hod_name)


def build_pending_rolls_pdf_combined(teacher_name, emp_code, blocks, generated_at='',
                                     hod_name=''):
    """One teacher's pending lists across SEVERAL feedback forms in ONE PDF.

    Used so a teacher who is Main, Lab and/or Second faculty gets a single
    e-mail instead of one per form.  ``blocks`` is a list of dicts with the keys
    ``form_title``, ``category_label``, ``subjects``, ``sections``,
    ``deadline_text`` and ``rolls``.  Each form gets its own page (the same
    roll number can be pending in more than one form).  Roll numbers only - no
    names and no answers.
    """
    pages = [dict(b, feedback=f"{b.get('category_label') or 'Feedback form'} - "
                              f"{b.get('form_title') or 'Feedback form'}") for b in blocks]
    return _pending_pages(teacher_name, emp_code, pages,
                          generated_at=generated_at, hod_name=hod_name)


def build_access_code_pdf(teachers, public_url, hod_name='', generated_at=''):
    """Access-code slips: ONE PAGE PER TEACHER (name, Emp ID, code, link).

    Every page stands alone, so a page can be handed to - or the file split for -
    each teacher without showing them anyone else's code.  ``teachers`` is a list
    of dicts with ``name``, ``emp_code``, ``code`` and optional ``subjects``.
    """
    from html import escape
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, PageBreak

    def style(name, bold=False, **kw):
        kw.setdefault('fontSize', 10.5)
        kw.setdefault('leading', kw['fontSize'] * 1.3)
        return ParagraphStyle(name, fontName='Times-Bold' if bold else 'Times-Roman', **kw)

    cell, bold = style('ACell'), style('ABold', bold=True)
    midb = style('AMidB', bold=True, alignment=1)
    title = style('ATitle', bold=True, alignment=1, fontSize=13, leading=17)
    code_style = ParagraphStyle('ACode', fontName='Courier-Bold', fontSize=16, leading=20)
    small = style('ASmall', fontSize=9, textColor=colors.HexColor('#444444'))

    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=16 * mm,
        title='Faculty access codes', author='Faculty Feedback System')
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='main',
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='page', frames=[frame])])
    width = doc.width
    grid = [('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]

    def p(text, st=cell):
        return Paragraph(escape(str(text)), st)

    logo_w, logo_h = ImageReader(_PENDING_LOGO).getSize()
    story = []
    for t in teachers:
        if story:
            story.append(PageBreak())
        head = Table([
            [p(f"Faculty Name: {t.get('name') or 'Faculty'}", midb), ''],
            [p('Emp ID', bold), p(t.get('emp_code') or '—', bold)],
            [p('Access code', bold), p(t.get('code') or '—', code_style)],
            [p('Subject(s)', bold), p(', '.join(t.get('subjects') or []) or '—', bold)],
            [p('Website', bold), p(public_url, bold)],
        ], colWidths=[width * 0.4, width * 0.6])
        head.setStyle(TableStyle(grid + [('SPAN', (0, 0), (-1, 0))]))
        story += [Image(_PENDING_LOGO, width=62 * mm, height=62 * mm * logo_h / logo_w),
                  Spacer(1, 3 * mm),
                  Paragraph('Pending Students - Faculty Access Code', title), Spacer(1, 2 * mm),
                  head, Spacer(1, 5 * mm),
                  p('Open the website above, enter your Emp ID and this access code, and you '
                    'will see the roll numbers of your students who have not yet submitted '
                    'feedback. Please keep this code private - it is meant only for you.', cell)]
        notes = '    '.join(n for n in (f'Issued by: {hod_name}' if hod_name else '',
                                        f'Generated: {generated_at}' if generated_at else '') if n)
        if notes:
            story += [Spacer(1, 4 * mm), p(notes, small)]
    if not story:
        story.append(p('No faculty to list.', bold))
    doc.build(story, canvasmaker=_numbered_canvas(
        'Faculty Feedback System - confidential: this code is for the named faculty only'))
    return buffer.getvalue()


def build_access_code_sheet_pdf(teachers, public_url, hod_name='', generated_at=''):
    """Access-code slips, MANY PER PAGE (two columns), to print and cut apart.

    Each slip shows only that teacher's name, Emp ID, access code and subjects, so
    a slip can be handed over without showing anyone else's code.  ``teachers`` is
    the same list as for ``build_access_code_pdf``.
    """
    from html import escape
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image

    def style(name, bold=False, **kw):
        kw.setdefault('fontSize', 10)
        kw.setdefault('leading', kw['fontSize'] * 1.3)
        return ParagraphStyle(name, fontName='Times-Bold' if bold else 'Times-Roman', **kw)

    name_style = style('SName', bold=True, fontSize=10.5)
    cell = style('SCell')
    code_style = ParagraphStyle('SCode', fontName='Courier-Bold', fontSize=13.5, leading=17)
    small = style('SSmall', fontSize=8, textColor=colors.HexColor('#444444'))
    title = style('STitle', bold=True, alignment=1, fontSize=13, leading=17)
    intro = style('SIntro', alignment=1, fontSize=9.5)

    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer, pagesize=A4,
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=10 * mm, bottomMargin=14 * mm,
        title='Faculty access codes', author='Faculty Feedback System')
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='main',
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='page', frames=[frame])])

    def p(text, st=cell):
        return Paragraph(escape(str(text)), st)

    def slip(t):
        subjects = ', '.join(t.get('subjects') or [])
        parts = [p(t.get('name') or 'Faculty', name_style),
                 p(f"Emp ID: {t.get('emp_code') or '—'}"),
                 p(f"Access code: {t.get('code') or '—'}", code_style)]
        if subjects:
            parts.append(p(subjects, small))
        return parts

    logo_w, logo_h = ImageReader(_PENDING_LOGO).getSize()
    story = [Image(_PENDING_LOGO, width=40 * mm, height=40 * mm * logo_h / logo_w),
             Spacer(1, 2 * mm),
             Paragraph('Pending Students - Faculty Access Codes', title), Spacer(1, 1 * mm),
             Paragraph(f'Website: <b>{escape(public_url)}</b><br/>Enter your Emp ID and your '
                       'access code to see which of your students have not yet submitted '
                       'feedback. Keep your code private.', intro)]
    notes = '    '.join(n for n in (f'Issued by: {hod_name}' if hod_name else '',
                                    f'Generated: {generated_at}' if generated_at else '') if n)
    if notes:
        story += [Spacer(1, 1 * mm), Paragraph(escape(notes), ParagraphStyle(
            'SNotes', parent=small, alignment=1))]
    story.append(Spacer(1, 3 * mm))
    if not teachers:
        story.append(p('No faculty to list.', name_style))
    else:
        cols = 2
        rows = [[slip(t) for t in teachers[i:i + cols]]
                + [''] * (cols - len(teachers[i:i + cols]))
                for i in range(0, len(teachers), cols)]
        table = Table(rows, colWidths=[doc.width / cols] * cols, rowHeights=[36 * mm] * len(rows))
        table.setStyle(TableStyle([
            ('GRID', (0, 0), (-1, -1), 0.7, colors.black, None, (3, 3)),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 6), ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(table)
    doc.build(story, canvasmaker=_numbered_canvas(
        'Faculty Feedback System - confidential: cut along the dashed lines and give each '
        'faculty member only their own slip'))
    return buffer.getvalue()


def build_comparison_pdf(profiles, title, subtitle=None, generated_at='', footer=''):
    """Subject-wise multi-round comparison PDF (one block per teacher subject).

    Same look as the faculty feedback report: the university logo, a centred title and
    black-bordered tables in a serif face.  ``profiles`` is the list produced by
    ``analytics.build_teacher_profiles``.  Each subject keeps its own rounds and average
    and subjects are never combined; Theory faculty come first, then Lab, then Second.
    """
    from html import escape
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, PageBreak

    def style(name, bold=False, **kw):
        kw.setdefault('fontSize', 10)
        kw.setdefault('leading', kw['fontSize'] * 1.3)
        return ParagraphStyle(name, fontName='Times-Bold' if bold else 'Times-Roman', **kw)

    cell, bold = style('CCell', fontSize=9.5), style('CBold', bold=True, fontSize=9.5)
    cellc, boldc = style('CCellC', fontSize=9.5, alignment=1), style('CBoldC', bold=True, fontSize=9.5, alignment=1)
    head = style('CHead', bold=True, fontSize=9.5, alignment=1)
    ttl = style('CTitle', bold=True, alignment=1, fontSize=14, leading=18)
    sub = style('CSub', alignment=1, fontSize=9.5, textColor=colors.HexColor('#444444'))
    teacher_st = style('CTeacher', bold=True, fontSize=11.5, leading=15)
    plain = style('CPlain')
    note = style('CNote', fontSize=8.5, textColor=colors.HexColor('#444444'))

    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=16 * mm,
        title=title, author='Faculty Feedback System')
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='main',
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='page', frames=[frame])])
    width = doc.width
    grid = [('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]
    grey = colors.HexColor('#e9e9e9')

    def p(text, st=cell):
        return Paragraph(escape(str(text)), st)

    def signed(v):
        return '\u2014' if v is None else f'{v:+.1f}'

    role_order = {'main': 0, 'lab': 1, 'second': 2}

    def ordered(subjects):
        return sorted(subjects, key=lambda x: (
            role_order.get((x.get('role_label') or '').lower().replace(' faculty', ''), 3),
            x.get('subject_name') or '', str(x.get('subject_code') or ''), x.get('section') or ''))

    logo_w, logo_h = ImageReader(_PENDING_LOGO).getSize()

    def page_head():
        """Logo, title and subtitle: every teacher's page starts like the single-teacher PDF."""
        out = [Image(_PENDING_LOGO, width=62 * mm, height=62 * mm * logo_h / logo_w),
               Spacer(1, 3 * mm), Paragraph(escape(title), ttl)]
        if subtitle:
            out.append(Paragraph(escape(subtitle), sub))
        out.append(Spacer(1, 3 * mm))
        return out

    # Teacher photos (same source as the faculty report); a teacher without one prints none.
    from .teacher_report import _PhotoCache
    photos = _PhotoCache()

    def teacher_box(prof):
        """The bordered name box, with the photo inside its border when there is one."""
        name = prof.get('teacher_name') or 'Teacher'
        code = prof.get('teacher_emp_code')
        photo = photos.get(code)
        label, value = 'Faculty Name', f'{name} ({code})' if code else name
        if photo:
            box = Table([[p(label, bold), p(value, bold), photo]],
                        colWidths=[width * 0.3, width * 0.5, width * 0.2])
            box.setStyle(TableStyle(grid + [('ALIGN', (2, 0), (2, 0), 'CENTER')]))
        else:
            box = Table([[p(label, bold), p(value, bold)]], colWidths=[width * 0.3, width * 0.7])
            box.setStyle(TableStyle(grid))
        return box

    headers = ['#', 'Form', 'Date', 'Responses', 'Score (%)', 'Step change', 'Trend']
    weights = [7, 56, 24, 21, 21, 22, 24]
    col_w = [width * (w / sum(weights)) for w in weights]
    story = []
    if not profiles:
        story += page_head() + [p('No closed feedback rounds with scores were found.', plain)]
    for index, prof in enumerate(profiles):
        if index:
            story.append(PageBreak())                    # one teacher on each page
        story += page_head() + [teacher_box(prof), Spacer(1, 5 * mm)]
        for s in ordered(prof['subjects']):
            band = (s.get('band') or {}).get('label') or '\u2014'
            role = s.get('role_label') or '\u2014'
            trend = (f"{signed(s['net_change'])} pp ({s['net_trend']})"
                     if s.get('net_change') is not None else 'Single round')
            subject = ' \u2014 '.join(x for x in (str(s['subject_code'] or ''), s['subject_name'] or '') if x)
            story.append(CondPageBreak(55 * mm))
            summary = Table([
                [p(subject + (f" \u00b7 {s['section']}" if s.get('section') else ''), boldc), '', '', ''],
                [p('Faculty role', bold), p(role, bold), p('Closed rounds', bold), p(s['round_count'])],
                [p('Average score', bold), p(f"{s['average_score']:.1f}%", bold), p('Net change', bold), p(trend)],
                [p('Score band', bold), p(band), p('Latest round', bold), p(s.get('latest_date') or '\u2014')],
            ], colWidths=[width * 0.2, width * 0.3, width * 0.2, width * 0.3])
            summary.setStyle(TableStyle(grid + [
                ('SPAN', (0, 0), (-1, 0)), ('BACKGROUND', (0, 0), (-1, 0), grey),
                ('BACKGROUND', (0, 1), (0, -1), colors.HexColor('#f4f4f4')),
                ('BACKGROUND', (2, 1), (2, -1), colors.HexColor('#f4f4f4'))]))
            data = [[p(h, head) for h in headers]]
            for i, r in enumerate(s['rounds'], 1):
                data.append([p(i, cellc), p(r['title']), p(r['round_date'] or '\u2014', cellc),
                             p(r['responses'], cellc), p(f"{r['score']:.1f}", boldc),
                             p(signed(r['step_change']), cellc), p(r['step_trend'], cellc)])
            rounds = Table(data, colWidths=col_w, repeatRows=1)
            rounds.setStyle(TableStyle(grid + [('BACKGROUND', (0, 0), (-1, 0), grey)]))
            story += [summary, rounds, Spacer(1, 5 * mm)]
    doc.build(story, canvasmaker=_numbered_canvas(
        footer or 'Faculty Feedback System \u2014 subject-wise comparison', show_total=False))
    return buffer.getvalue()


def build_category_results_pdf(entries, category, title=None, subtitle=None,
                               generated_at='', footer='', filter_lines=None):
    """PDF for one feedback category (main / second / lab).

    ``entries`` is a list of dicts with at least:
      faculty_name, faculty_emp, subject_code_display, subject_display,
      section_code, room, eligible, submitted, pending, completion_pct,
      obtained, maximum, answer_count, students_count, question_stats (optional list),
      rating_breakdown (optional), photo_bytes (optional JPEG/PNG bytes).

    Never includes student identity. Returns PDF bytes.
    """
    from xml.sax.saxutils import escape
    from reportlab.platypus import Image, KeepTogether, HRFlowable

    styles = _styles()
    styles['h2'] = ParagraphStyle(
        'RH2', parent=styles['subtitle'], fontName='Helvetica-Bold',
        fontSize=11, textColor=NAVY, spaceBefore=8, spaceAfter=3)
    styles['q'] = ParagraphStyle(
        'RQ', parent=styles['meta'], fontName='Helvetica-Bold', fontSize=9, spaceBefore=4)
    buffer = BytesIO()
    cat_label = {
        'main': 'Theory Faculty Feedback',
        'second': 'Second Faculty Feedback',
        'lab': 'Lab Faculty Feedback',
    }.get(category, category or 'Feedback')
    title = title or f'{cat_label} — Results Report'
    doc = BaseDocTemplate(
        buffer, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
        title=title, author='Faculty Feedback System')
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='main',
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='page', frames=[frame])])

    story = [Paragraph(escape(title), styles['title'])]
    if subtitle:
        story.append(Paragraph(escape(subtitle), styles['subtitle']))
    if generated_at:
        story.append(Paragraph(f'Generated: {escape(str(generated_at))}', styles['meta']))
    if filter_lines:
        for line in filter_lines:
            story.append(Paragraph(escape(str(line)), styles['meta']))
    story.append(Paragraph(
        f'Category: <b>{escape(cat_label)}</b> · {len(entries)} form(s). '
        'Student identities are never included.', styles['meta']))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width='100%', thickness=0.6, color=LINE, spaceAfter=8))

    if not entries:
        story.append(Paragraph('No forms match the current filters in this category.',
                               styles['empty']))
    else:
        for i, e in enumerate(entries, 1):
            block = []
            name = escape(str(e.get('faculty_name') or 'Faculty'))
            emp = escape(str(e.get('faculty_emp') or '—'))
            subj = escape(str(e.get('subject_code_display') or ''))
            subjn = escape(str(e.get('subject_display') or ''))
            sec = escape(str(e.get('section_code') or '—'))
            room = escape(str(e.get('room') or '—'))
            head = f'<b>{i}. {name}</b> ({emp}) · {subj} {subjn} · Section {sec} · Room {room}'
            block.append(Paragraph(head, styles['h2']))

            photo = e.get('photo_bytes')
            if photo:
                try:
                    img_buf = BytesIO(photo)
                    img = Image(img_buf, width=18 * mm, height=18 * mm)
                    block.append(img)
                    block.append(Spacer(1, 2))
                except Exception:
                    pass

            elig = int(e.get('eligible') or 0)
            sub = int(e.get('submitted') or 0)
            pending = int(e.get('pending') or max(0, elig - sub))
            pct = e.get('completion_pct')
            if pct is None:
                pct = round(100.0 * sub / elig, 2) if elig else 0.0
            obtained = e.get('obtained', 0)
            maximum = e.get('maximum', 0)
            answers = e.get('answer_count', 0)
            students = e.get('students_count', sub)
            block.append(Paragraph(
                f'Eligible: {elig} · Submitted: {sub} · Pending: {pending} · '
                f'Completion: {pct}% · Marks: {obtained} / {maximum} · '
                f'{answers} answers from {students} students',
                styles['meta']))

            breakdown = e.get('rating_breakdown') or []
            if breakdown:
                bits = [f"{escape(str(b.get('label') or ''))}: {b.get('count', 0)}"
                        for b in breakdown]
                block.append(Paragraph('Ratings — ' + ' · '.join(bits), styles['meta']))

            qstats = e.get('question_stats') or []
            for q in qstats:
                qtext = escape(str(q.get('text') or ''))
                qtype = escape(str(q.get('qtype') or ''))
                block.append(Paragraph(f'Q: {qtext} <font color="#66738a">({qtype})</font>',
                                       styles['q']))
                opts = q.get('options') or []
                if opts:
                    rows = [[_cell(h, styles['head']) for h in ('Option', 'Count', '%')]]
                    for o in opts:
                        rows.append([
                            _cell(escape(str(o.get('label') or '')), styles['cell']),
                            _cell(o.get('count', 0), styles['cell']),
                            _cell(f"{o.get('pct', 0)}%", styles['cell']),
                        ])
                    t = Table(rows, colWidths=[doc.width * 0.6, doc.width * 0.2, doc.width * 0.2])
                    t.setStyle(TableStyle([
                        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
                        ('GRID', (0, 0), (-1, -1), 0.3, LINE),
                        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, NAVY_SOFT]),
                        ('LEFTPADDING', (0, 0), (-1, -1), 3),
                        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
                        ('TOPPADDING', (0, 0), (-1, -1), 2),
                        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
                    ]))
                    block.append(t)
                # Anonymous text only — never names/rolls
                suggestions = q.get('suggestions') or []
                if suggestions:
                    block.append(Paragraph(
                        'Anonymous comments (not linked to students):', styles['meta']))
                    for c in suggestions[:20]:
                        block.append(Paragraph(f'• {escape(str(c)[:400])}', styles['cell']))
            block.append(Spacer(1, 6))
            block.append(HRFlowable(width='100%', thickness=0.4, color=LINE, spaceAfter=4))
            story.append(KeepTogether(block))

    doc.build(story, canvasmaker=_numbered_canvas(
        footer or f'Faculty Feedback System — {cat_label} results (no student identities)'))
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# HOD "Teachers by Score Band" downloads (PDF + Excel)
# ---------------------------------------------------------------------------
BAND_LIST_HEADERS = ['#', 'Teacher', 'Emp code', 'Subject code', 'Subject',
                     'Category', 'Responses', 'Score (%)', 'Email']


def band_list_rows(bands):
    """Flatten ``[{'label', 'rows'}]`` into ``[(band_label, [cell, ...]), ...]``.

    One entry per teacher card shown on screen (one teacher x one subject),
    lowest score first within each band. Anonymous answers are never touched.
    """
    cat = {'main': 'Theory Faculty', 'second': 'Second Faculty', 'lab': 'Lab Faculty'}
    out = []
    for b in bands:
        for i, r in enumerate(b['rows'], 1):
            out.append((b['label'], [
                i,
                r.get('teacher_name') or 'Faculty',
                r.get('teacher_emp_code') or '',
                r.get('subject_code') or '',
                r.get('subject_name') or '',
                cat.get(r.get('category'), ''),
                r.get('valid_responses') or r.get('response_count') or 0,
                round(float(r['overall_score']), 2),
                r.get('teacher_email') or '',
            ]))
    return out


def build_band_list_pdf(bands, title, subtitle=None, generated_at='', footer='',
                        filter_lines=None, notice=None):
    """PDF listing the teachers of each given score band.

    Same look as the pending-submissions PDF: the university logo, a centred title and
    black-bordered tables in a serif face.  ``filter_lines`` ("Label: value") and the
    ``subtitle`` ("Prepared for NAME") become rows of the details table.  ``notice`` is an
    optional free-text message from the HOD, printed in a bordered box under it (plain
    text only; it is escaped)."""
    import re
    from html import escape
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image

    def style(name, bold=False, **kw):
        kw.setdefault('fontSize', 10.5)
        kw.setdefault('leading', kw['fontSize'] * 1.3)
        return ParagraphStyle(name, fontName='Times-Bold' if bold else 'Times-Roman', **kw)

    cell, bold = style('BCell', fontSize=9.5), style('BBold', bold=True, fontSize=9.5)
    head = style('BHead', bold=True, fontSize=9.5, alignment=1)
    cellc, boldc = style('BCellC', fontSize=9.5, alignment=1), style('BBoldC', bold=True, fontSize=9.5, alignment=1)
    midb = style('BMidB', bold=True, alignment=1)
    ttl = style('BTitle', bold=True, alignment=1, fontSize=13, leading=17)
    band_h = style('BBand', bold=True, fontSize=11.5, leading=15)
    plain = style('BPlain')
    mail = style('BMail', fontSize=8, textColor=colors.HexColor('#444444'), leading=10)
    note_st = style('BNote', fontSize=10, leading=13.5)

    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=16 * mm,
        title=title, author='Faculty Feedback System')
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='main',
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='page', frames=[frame])])
    width = doc.width
    grid = [('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)]

    def p(text, st=cell):
        return Paragraph(escape(str(text)), st)

    total = sum(len(b['rows']) for b in bands)
    # Details table: no "Prepared for" (``subtitle`` is no longer printed), no "Score band"
    # and no "Category" row; the HOD / Dean scope line is shown as "Department" (a Dean
    # page that already has its own Department filter row keeps that one instead).
    lines = []
    for line in (filter_lines or []):
        k, sep, v = str(line).partition(': ')
        lines.append((k, v) if sep else (str(line), ''))
    has_department = any(k == 'Department' for k, _v in lines)
    pairs = []
    for k, v in lines:
        if k in ('Score band', 'Category'):
            continue
        if k in ('HOD scope', 'Dean scope'):
            if has_department:
                continue
            k = 'Department'
        pairs.append((k, v))
    if generated_at:
        pairs.append(('Generated', str(generated_at)))
    pairs.append(('Total teacher cards', str(total)))

    logo_w, logo_h = ImageReader(_PENDING_LOGO).getSize()
    # The "Teachers by Score Band - ..." title is not printed on the page any more
    # (it stays in the file properties and the page footer).
    story = [Image(_PENDING_LOGO, width=62 * mm, height=62 * mm * logo_h / logo_w),
             Spacer(1, 6 * mm)]
    details = Table([[p(k, bold), p(v, bold)] for k, v in pairs],
                    colWidths=[width * 0.3, width * 0.7])
    details.setStyle(TableStyle(grid))
    story += [details, Spacer(1, 4 * mm)]

    notice = (notice or '').strip()
    if notice:
        box = Table([[p('Notice to the teachers', midb)],
                     [Paragraph(escape(notice).replace('\n', '<br/>'), note_st)]],
                    colWidths=[width])
        box.setStyle(TableStyle(grid + [('ALIGN', (0, 1), (-1, 1), 'LEFT')]))
        story += [box, Spacer(1, 4 * mm)]

    # No Category column: like the Excel, Second / Lab rows say so after the subject.
    headers = ['#', 'Teacher', 'Emp code', 'Subject', 'Responses', 'Score (%)']
    widths = [8, 52, 18, 78, 20, 18]                      # mm
    scale = width / (sum(widths) * mm)
    col_w = [w * mm * scale for w in widths]
    for b in bands:
        story.append(CondPageBreak(40 * mm))
        band_name = re.sub(r'\s*\([^)]*\)\s*$', '', b['label'])      # "Below 90% (74.6 - 89.5%)" -> "Below 90%"
        story += [Paragraph(f"{escape(band_name)} \u2014 {len(b['rows'])} teacher(s)", band_h),
                  Spacer(1, 1.5 * mm)]
        if not b['rows']:
            story += [p('No teachers in this score band.', plain), Spacer(1, 3 * mm)]
            continue
        data = [[p(h, head) for h in headers]]
        for _label, c in band_list_rows([b]):
            idx, name, emp, code, subj, cat, resp, score, email = c
            teacher = escape(str(name)) + (f'<br/><font size="8">{escape(str(email))}</font>' if email else '')
            subject = ' \u2014 '.join(x for x in (code, subj) if x)
            if (cat in ('Second Faculty', 'Lab Faculty')       # same wording as the Excel
                    and not subject.rstrip().lower().endswith('lab')):
                subject = f'{subject} Lab'.strip()
            data.append([p(idx, cellc), Paragraph(teacher, bold), p(emp or '\u2014'),
                         p(subject or '\u2014'), p(resp, cellc), p(f'{score:.2f}', boldc)])
        t = Table(data, colWidths=col_w, repeatRows=1)
        t.setStyle(TableStyle(grid + [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e9e9e9'))]))
        story += [t, Spacer(1, 4 * mm)]
    doc.build(story, canvasmaker=_numbered_canvas(footer or title))
    return buffer.getvalue()


def build_band_list_xlsx(bands, title, filter_lines=None, columns=None, context=None):
    """Excel workbook for the score-band lists, in the college's Feedback Summary
    Report layout (logo banner, merged per-teacher Overall Percentage).  A single
    'All bands' sheet.  See
    ``band_excel.build_band_workbook``; ``columns`` picks which columns to write."""
    from .band_excel import build_band_workbook
    return build_band_workbook(bands, title, filter_lines, columns, context)
