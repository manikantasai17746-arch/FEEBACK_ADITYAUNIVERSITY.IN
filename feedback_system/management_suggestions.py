"""'Suggestions to Management' PDF.

Branch-wise, overall (not per teacher) written comments, laid out like the
III_Sem_mgmt.xlsx sheet: logo, two centred title lines, then for every branch a
yellow centred band with the branch name followed by that branch's comments,
as a numbered S.No / Comment / Count table, each branch on its own page under the logo and titles.  No teacher names or ratings, so students stay anonymous.

Pure builder: the caller collects the data and passes it in.

    build_pdf([('MCA', ['Good teaching', 'Need more labs']), ...],
              semester='I Semester', logo=teacher_report._LOGO,
              logo_ratio=teacher_report._logo_ratio())
"""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

TITLE_TOP = 'Applicable for Students of {institution}'
TITLE_MAIN = 'Suggestions to Management'
BAND_YELLOW = colors.HexColor('#FFFF00')       # same yellow as the Excel branch rows

_title = ParagraphStyle('ms_title', fontName='Times-Roman', fontSize=14, leading=19,
                        alignment=TA_CENTER)
_band = ParagraphStyle('ms_band', fontName='Times-Roman', fontSize=12, leading=16,
                       alignment=TA_CENTER)
_cell = ParagraphStyle('ms_cell', fontName='Times-Roman', fontSize=11, leading=14,
                       alignment=TA_LEFT)
_cell_c = ParagraphStyle('ms_cell_c', parent=_cell, alignment=TA_CENTER)
_cell_h = ParagraphStyle('ms_cell_h', parent=_cell, alignment=TA_CENTER)
_line = ParagraphStyle('ms_line', fontName='Times-Roman', fontSize=12, leading=16,
                       alignment=TA_LEFT, spaceAfter=1)


def _clean(text):
    """One line of plain text the built-in Times font can print."""
    text = ' '.join(str(text or '').split())
    return text.encode('cp1252', 'ignore').decode('cp1252')


def _collapse_counts(comments):
    """The same comment from several students becomes one row with a count.
    Case, spaces and a trailing '.' are ignored when matching; the most common
    comment comes first, ties keep their original order.  -> [(text, count), ...]"""
    seen = {}
    for c in comments:
        text = _clean(c)
        key = text.lower().rstrip(' .!')
        if not key:
            continue
        if key in seen:
            seen[key][1] += 1
        else:
            seen[key] = [text.rstrip(' .'), 1]
    return [(t, n) for t, n in sorted(seen.values(), key=lambda t: -t[1])]    # stable sort


def _collapse(comments):
    """Same as _collapse_counts but as lines like 'Good (4)'."""
    return [f'{t} ({n})' if n > 1 else t for t, n in _collapse_counts(comments)]


def _comments_table(name, rows, width):
    """Yellow branch band + S.No / Comment / Count grid; both header rows repeat
    on every page the branch runs onto."""
    data = [[Paragraph(escape(_clean(name)), _band), '', ''],
            [Paragraph('S.No', _cell_c), Paragraph('Comment', _cell_h),
             Paragraph('Count', _cell_c)]]
    for i, (text, n) in enumerate(rows, 1):
        data.append([Paragraph(str(i), _cell_c), Paragraph(escape(text), _cell),
                     Paragraph(str(n), _cell_c)])
    t = Table(data, colWidths=[16 * mm, width - 16 * mm - 18 * mm, 18 * mm], repeatRows=2)
    t.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
        ('SPAN', (0, 0), (-1, 0)),
        ('BACKGROUND', (0, 0), (-1, 0), BAND_YELLOW),
        ('BACKGROUND', (0, 1), (-1, 1), colors.HexColor('#F2F2F2')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5)]))
    return t


def _band_table(name, width):
    t = Table([[Paragraph(escape(_clean(name)), _band)]], colWidths=[width])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), BAND_YELLOW),
                           ('TOPPADDING', (0, 0), (-1, -1), 2),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]))
    return t


def build_pdf(branches, semester='', institution='Aditya University',
              logo=None, logo_ratio=1.0):
    """``branches``: iterable of (branch name, [comment, ...]) in the order to print.
    Branches without any comment are skipped.  Returns the PDF as bytes."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title=TITLE_MAIN, author='Faculty Feedback System')
    width = doc.width
    main = TITLE_MAIN + (f' ({_clean(semester)})' if _clean(semester) else '')

    def header():
        """Logo + the two title lines: printed at the top of every department's page."""
        out = []
        if logo is not None:
            out += [Image(logo, width=62 * mm, height=62 * mm * logo_ratio),
                    Spacer(1, 4 * mm)]
        out += [Paragraph(escape(TITLE_TOP.format(institution=institution)), _title),
                Paragraph(escape(main), _title), Spacer(1, 4 * mm)]
        return out

    story = []
    for name, comments in branches:
        rows = _collapse_counts(comments or [])
        if not rows:
            continue
        if story:
            story.append(PageBreak())          # every department starts on a new page
        story += header()
        story.append(_comments_table(name, rows, width))
    if not story:
        story += header() + [Paragraph('No written comments yet.', _line)]
    doc.build(story)
    return buf.getvalue()


def branches_from_reports(reports):
    """Teacher-report dicts ({'name', 'emp_code', 'entries': [...]}) -> [(branch, [comments])].

    Comments of every teacher / subject / section are pooled per branch (the entry's
    department), so no teacher or subject is identifiable.  Branches are alphabetical."""
    by_branch = {}
    for rep in reports:
        for e in rep['entries']:
            name = (e.get('department') or '').strip() or 'Other'
            by_branch.setdefault(name, []).extend(
                c for c in (e.get('comments') or []) if c and str(c).strip())
    return sorted(by_branch.items(), key=lambda kv: kv[0].lower())


def build_from_reports(reports, semester=''):
    """The 'Suggestions to Management' PDF straight from the HOD / Dean report list."""
    from . import teacher_report
    return build_pdf(branches_from_reports(reports), semester=semester,
                     logo=teacher_report._LOGO, logo_ratio=teacher_report._logo_ratio())


# --------------------------------------------------------------------------- #
# Excel version (column picker + preview + one sheet per branch)
# --------------------------------------------------------------------------- #
# Deliberately no teacher / subject columns: the sheet stays anonymous like the PDF.
COLUMNS = [('sno', 'S.No', True), ('branch', 'Branch', True),
           ('comment', 'Comment', True), ('count', 'Count', True)]
COLUMN_KEYS = [c[0] for c in COLUMNS]
STANDARD_KEYS = [c[0] for c in COLUMNS if c[2]]
TITLE_EXCEL = 'Suggestions to Management'


def pick_columns(raw):
    """Comma separated keys -> list of (key, label) in request order; unknown keys ignored,
    nothing valid -> the standard columns."""
    labels = {key: label for key, label, _ in COLUMNS}
    wanted = dict.fromkeys(key.strip() for key in (raw or '').split(','))
    cols = [(key, labels[key]) for key in wanted if key in labels]
    return cols or [(k, l) for k, l, std in COLUMNS if std]


def sheet_rows(branches):
    """[(branch, [comment, ...])] -> [(branch, [{'sno','branch','comment','count'}, ...])].
    Same collapsing as the PDF ('Good' x4 -> one row, Count 4), most common first."""
    out = []
    for name, comments in branches:
        seen = {}
        for c in comments or []:
            text = _clean(c)
            key = text.lower().rstrip(' .!')
            if not key:
                continue
            if key in seen:
                seen[key][1] += 1
            else:
                seen[key] = [text.rstrip(' .'), 1]
        ranked = sorted(seen.values(), key=lambda t: -t[1])
        if ranked:
            out.append((name, [{'sno': i, 'branch': name, 'comment': t, 'count': n}
                               for i, (t, n) in enumerate(ranked, 1)]))
    return out


def preview_data(branches, cols):
    return {'title': TITLE_EXCEL,
            'columns': [{'key': k, 'label': l} for k, l in cols],
            'branches': [{'name': n, 'rows': rows} for n, rows in sheet_rows(branches)]}


def build_xlsx(branches, cols, semester='', institution='Aditya University'):
    """One sheet per branch (S.No restarts on each), yellow branch band like the PDF.
    Returns the workbook as bytes."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style='thin', color='000000')
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    widths = {'sno': 7, 'branch': 14, 'comment': 90, 'count': 8}
    used = set()
    data = sheet_rows(branches)
    for name, rows in data:
        title = (''.join(ch for ch in name if ch not in '[]:*?/\\')[:31] or 'Other')
        base, n = title, 2
        while title.lower() in used:
            title = f'{base[:28]} {n}'
            n += 1
        used.add(title.lower())
        ws = wb.create_sheet(title)
        last = len(cols)
        main = TITLE_EXCEL + (f' ({_clean(semester)})' if _clean(semester) else '')
        for r, (text, bold) in enumerate([(TITLE_TOP.format(institution=institution), False),
                                          (main, False), (name, True)], 1):
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=last)
            c = ws.cell(r, 1, _clean(text))
            c.font = Font(name='Times New Roman', size=13 if r < 3 else 12, bold=bold)
            c.alignment = Alignment(horizontal='center')
            if bold:
                c.fill = PatternFill('solid', fgColor='FFFF00')
        for i, (k, label) in enumerate(cols, 1):
            c = ws.cell(5, i, label)
            c.font = Font(name='Times New Roman', bold=True)
            c.fill = PatternFill('solid', fgColor='D9E1F2')
            c.alignment = Alignment(horizontal='center')
            c.border = box
            ws.column_dimensions[get_column_letter(i)].width = widths.get(k, 14)
        for r, row in enumerate(rows, 6):
            for i, (k, _l) in enumerate(cols, 1):
                c = ws.cell(r, i, row[k])
                c.font = Font(name='Times New Roman', size=11)
                c.border = box
                c.alignment = Alignment(wrap_text=(k == 'comment'), vertical='top',
                                        horizontal='left' if k in ('comment', 'branch') else 'center')
        ws.freeze_panes = 'A6'
    if not data:
        ws = wb.create_sheet('Suggestions')
        ws['A1'] = 'No written comments yet.'
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def xlsx_response(data, name):
    import re
    from flask import Response
    safe = re.sub(r'[^A-Za-z0-9_-]+', '_', name) or 'suggestions'
    return Response(data, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename=feedback_{safe}.xlsx',
                             'Cache-Control': 'no-store'})
