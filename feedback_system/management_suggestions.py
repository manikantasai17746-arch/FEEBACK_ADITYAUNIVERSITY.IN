"""'Suggestions to Management' PDF.

Branch-wise, overall (not per teacher) written comments, laid out like the
III_Sem_mgmt.xlsx sheet: logo, two centred title lines, then for every branch a
yellow centred band with the branch name followed by that branch's comments,
one per line.  No teacher names, ratings or numbering, so students stay anonymous.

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
from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

TITLE_TOP = 'Applicable for Students of {institution}'
TITLE_MAIN = 'Suggestions to Management'
BAND_YELLOW = colors.HexColor('#FFFF00')       # same yellow as the Excel branch rows

_title = ParagraphStyle('ms_title', fontName='Times-Roman', fontSize=14, leading=19,
                        alignment=TA_CENTER)
_band = ParagraphStyle('ms_band', fontName='Times-Roman', fontSize=12, leading=16,
                       alignment=TA_CENTER)
_line = ParagraphStyle('ms_line', fontName='Times-Roman', fontSize=12, leading=16,
                       alignment=TA_LEFT, spaceAfter=1)


def _clean(text):
    """One line of plain text the built-in Times font can print."""
    text = ' '.join(str(text or '').split())
    return text.encode('cp1252', 'ignore').decode('cp1252')


def _collapse(comments):
    """The same comment from several students becomes one line with a count,
    e.g. 'Good (4)'.  Case, spaces and a trailing '.' are ignored when matching;
    the most common comment comes first, ties keep their original order."""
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
    ranked = sorted(seen.values(), key=lambda t: -t[1])      # stable sort
    return [f'{text} ({n})' if n > 1 else text for text, n in ranked]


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
    story = []
    if logo is not None:
        story += [Image(logo, width=62 * mm, height=62 * mm * logo_ratio),
                  Spacer(1, 4 * mm)]
    story.append(Paragraph(escape(TITLE_TOP.format(institution=institution)), _title))
    main = TITLE_MAIN + (f' ({_clean(semester)})' if _clean(semester) else '')
    story += [Paragraph(escape(main), _title), Spacer(1, 4 * mm)]

    printed = 0
    for name, comments in branches:
        lines = _collapse(comments or [])
        if not lines:
            continue
        printed += 1
        paras = [Paragraph(escape(c), _line) for c in lines]
        # band + first comment never split across pages; the rest flows on
        story.append(KeepTogether([_band_table(name, width), Spacer(1, 1.5 * mm), paras[0]]))
        story += paras[1:]
        story.append(Spacer(1, 3 * mm))
    if not printed:
        story.append(Paragraph('No written comments yet.', _line))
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
