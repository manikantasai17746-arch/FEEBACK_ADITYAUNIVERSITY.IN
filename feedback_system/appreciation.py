"""Appreciation letters (preview, Word, PDF) for the "Above 90%" score band (Dean only).

``assets/appreciation_letter.docx`` is the college's letter with {{placeholders}}.
One letter per band row (teacher + form), each on its own page, in one file.
The preview and the PDF are laid out from the same filled template, so editing
the Word file changes all three.  No student identity is read.
"""
import base64
import re
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from . import db
from .band_excel import enrich_band_rows

TEMPLATE = Path(__file__).parent / 'assets' / 'appreciation_letter.docx'
MIMETYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
_PHASES = {'phase1': '(Phase – I) ', 'phase2': '(Phase – II) ', 'both': '(Phase – I & II) '}
_PAGE_BREAK = '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def _xml(value):
    return escape(re.sub(r'[\x00-\x1f]+', ' ', str(value or '')))


def _designations(ids):
    ids = sorted(set(ids))
    if not ids:
        return {}
    marks = ','.join('?' * len(ids))
    return {u['id']: u['designation'] for u in db.query(
        f'SELECT id, designation FROM users WHERE id IN ({marks})', tuple(ids))}


def _schools(rows):
    """{teacher-row branch_id: school code} from the departments' own school."""
    ids = sorted({r['branch_id'] for r in rows if r.get('branch_id')})
    if not ids:
        return {}
    marks = ','.join('?' * len(ids))
    return {b['id']: b['school_code'] for b in db.query(
        f'SELECT id, school_code FROM branches WHERE id IN ({marks})', tuple(ids))}


def _fields(row, designations, today, phase, school):
    course = row.get('subject_name') or row.get('subject_code') or row.get('title') or ''
    if row.get('category') in ('second', 'lab') and not course.lower().endswith('lab'):
        course = f'{course} Lab'
    year = str(row.get('academic_year') or '')
    short = re.fullmatch(r'(\d{4})\s*[-–]\s*(?:\d{2})?(\d{2})', year)
    sections = [s for s in (row.get('section') or '').split('; ') if s]
    return {
        'ay': f'{short[1]} – {short[2]}' if short else year,
        'date': today,
        'ref': f'{school} / ' if school else '',
        'dean': f'Dean – {school}' if school else 'Dean',
        'phase': _PHASES.get(phase or row.get('phase'), ''),
        'name': row.get('teacher_name') or 'Faculty',
        'designation': designations.get(row.get('teacher_user_id')) or '—',
        'department': row.get('branch_code') or ', '.join(sorted(
            {s.split(' - ')[0] for s in sections})) or '—',
        # Truncate, never round up: the letter must not overstate the score.
        'score': f"{int(float(row['overall_score']) * 100 + 1e-6) / 100:.2f}",
        'course': course,
        'semester': row.get('semester') or '',
        'section': ', '.join(sections),
    }


def _filled_pages(bands, phase, school):
    """(document.xml, [filled body XML, one per letter]); no pages when nobody is listed."""
    rows = [r for band in enrich_band_rows(bands) for r in band['rows']]
    if not rows:
        return '', []
    rows.sort(key=lambda r: ((r.get('teacher_name') or '').lower(),
                             (r.get('subject_name') or '').lower()))
    designations = _designations(r['teacher_user_id'] for r in rows if r.get('teacher_user_id'))
    schools = {} if school else _schools(rows)
    today = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%d-%m-%Y')   # IST

    with zipfile.ZipFile(TEMPLATE) as source:
        document = source.read('word/document.xml').decode('utf-8')
    letter = document[document.index('<w:body>') + len('<w:body>'):document.rindex('<w:sectPr')]
    pages = []
    for row in rows:
        page = letter
        code = school or schools.get(row.get('branch_id'))
        for key, value in _fields(row, designations, today, phase, code).items():
            page = page.replace('{{%s}}' % key, _xml(value))
        pages.append(page)
    return document, pages


def build_letters(bands, phase='', school=''):
    """The .docx bytes, or None when the bands hold no teacher."""
    document, pages = _filled_pages(bands, phase, school)
    if not pages:
        return None
    start = document.index('<w:body>') + len('<w:body>')
    end = document.rindex('<w:sectPr')
    body = _PAGE_BREAK.join(pages)
    # Word needs every picture id to be unique across the repeated pages.
    counter = iter(range(1, 10 ** 9))
    body = re.sub(r'(<wp:docPr\b[^>]*?\bid=")\d+(")',
                  lambda m: f'{m[1]}{next(counter)}{m[2]}', body)
    body = re.sub(r' w14:(?:paraId|textId)="[^"]*"', '', body)
    # titlePg would give only page 1 a different header/footer.
    tail = document[end:].replace('<w:titlePg/>', '')

    output = BytesIO()
    with zipfile.ZipFile(TEMPLATE) as source, \
            zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = ((document[:start] + body + tail).encode('utf-8')
                    if item.filename == 'word/document.xml' else source.read(item.filename))
            target.writestr(item.filename, data)
    return output.getvalue()


# --- the same letter for the on-screen preview and the PDF ---------------------------

_NS = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
       'wp': 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
       'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
       'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
_W = '{%s}' % _NS['w']


def _images():
    """{relationship id: image bytes} of the template."""
    with zipfile.ZipFile(TEMPLATE) as source:
        rels = ElementTree.fromstring(source.read('word/_rels/document.xml.rels'))
        return {r.get('Id'): source.read('word/' + r.get('Target'))
                for r in rels if r.get('Target', '').startswith('media/')}


def _blocks(page):
    """One filled letter as a list of simple blocks (sizes in points)."""
    declared = ' '.join(f'xmlns:{k}="{v}"' for k, v in _NS.items())
    declared += ''.join(f' xmlns:{p}="urn:{p}"' for p in set(re.findall(r'</?([\w]+):', page)
                        + re.findall(r'\s([\w]+):[\w]+=', page)) - set(_NS) - {'xml', 'xmlns'})
    blocks = []
    for para in ElementTree.fromstring(f'<root {declared}>{page}</root>').findall('w:p', _NS):
        drawing = para.find('.//wp:inline', _NS)
        if drawing is None:
            drawing = para.find('.//wp:anchor', _NS)    # a floating picture (the flower)
        if drawing is not None:
            x = drawing.findtext('wp:positionH/wp:posOffset', None, _NS)
            y = drawing.findtext('wp:positionV/wp:posOffset', None, _NS)
            extent = drawing.find('wp:extent', _NS)
            blocks.append({'type': 'image',
                           'id': drawing.find('.//a:blip', _NS).get('{%s}embed' % _NS['r']),
                           'width': int(extent.get('cx')) / 12700,
                           'height': int(extent.get('cy')) / 12700,
                           'x': int(x or 0) / 12700, 'y': int(y or 0) / 12700})
            continue
        parts = [[]]                                  # runs, split at every tab
        for run in para.findall('w:r', _NS):
            props = run.find('w:rPr', _NS)
            on = lambda tag: props is not None and props.find(f'w:{tag}', _NS) is not None
            size = props.find('w:sz', _NS) if props is not None else None
            style = (on('b'), on('u'), int(size.get(_W + 'val')) / 2 if size is not None else 12)
            for child in run:
                if child.tag == _W + 'tab':
                    parts.append([])
                elif child.tag == _W + 't' and child.text:
                    parts[-1].append((child.text, *style))
        filled = [p for p in parts if ''.join(r[0] for r in p).strip()]
        if not filled:
            blocks.append({'type': 'space'})
            continue
        align = para.find('w:pPr/w:jc', _NS)
        block = {'type': 'text', 'align': align.get(_W + 'val') if align is not None else 'left'}
        stop = para.find('w:pPr/w:tabs/w:tab', _NS)
        if len(filled) > 1:
            block.update(type='field' if stop is not None else 'split',
                         left=_trim(filled[0]),
                         right=_trim([r for p in filled[1:] for r in p]))
            if stop is not None:
                block['stop'] = int(stop.get(_W + 'pos')) / 20
        else:
            block['runs'] = filled[0]
        blocks.append(block)
    return blocks


def _trim(runs):
    """Drop the padding spaces Word used to push text apart."""
    runs = list(runs)
    while runs and not runs[0][0].strip():
        runs.pop(0)
    while runs and not runs[-1][0].strip():
        runs.pop()
    runs[0] = (runs[0][0].lstrip(), *runs[0][1:])
    runs[-1] = (runs[-1][0].rstrip(), *runs[-1][1:])
    return runs


def preview_letters(bands, phase='', school=''):
    """(letters as blocks, {image id: data URI}) for the preview page."""
    _, pages = _filled_pages(bands, phase, school)
    images = {key: 'data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')
              for key, data in _images().items()}
    return [_blocks(p) for p in pages], images


def build_letters_pdf(bands, phase='', school=''):
    """The PDF bytes (A4, one letter per page), or None when nobody is listed."""
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import (Image, Indenter, PageBreak, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    _, pages = _filled_pages(bands, phase, school)
    if not pages:
        return None
    images = _images()
    left, right = 1077 / 20 + 7, 1077 / 20 + 4.5          # template margins and indents
    width = A4[0] - left - right - 12                   # 12: the page frame's padding
    aligns = {'left': TA_LEFT, 'center': TA_CENTER, 'both': TA_JUSTIFY, 'right': TA_RIGHT}

    def para(runs, align='left'):
        markup = ''
        for text, bold, underline, size in runs:
            text = escape(text)
            text = f'<u>{text}</u>' if underline else text
            text = f'<b>{text}</b>' if bold else text
            markup += f'<font size="{size:g}">{text}</font>'
        size = max(r[3] for r in runs)
        return Paragraph(markup, ParagraphStyle(
            'letter', fontName='Times-Roman', fontSize=size, leading=size * 1.2,
            alignment=aligns.get(align, TA_LEFT)))

    def row(cells, widths):
        table = Table([cells], colWidths=widths)
        table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
                                   ('LEFTPADDING', (0, 0), (-1, -1), 0),
                                   ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                                   ('TOPPADDING', (0, 0), (-1, -1), 0),
                                   ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
        return table

    story = []
    for number, page in enumerate(pages):
        if number:
            story.append(PageBreak())
        for block in _blocks(page):
            kind = block['type']
            if kind == 'image':
                image = Image(BytesIO(images[block['id']]),
                              width=block['width'], height=block['height'])
                if block['x']:                          # floating: keep Word's offsets
                    story.append(Spacer(1, block['y']))
                    image = Table([[image]], colWidths=[block['width']], hAlign='LEFT',
                                  style=[('LEFTPADDING', (0, 0), (-1, -1), 0)])
                    story.append(Indenter(left=block['x']))
                    story.append(image)
                    story.append(Indenter(left=-block['x']))
                else:
                    story.append(image)
            elif kind == 'space':
                story.append(Spacer(1, 14))
                continue
            elif kind == 'text':
                story.append(para(block['runs'], block['align']))
            elif kind == 'field':
                stop = block['stop']
                story.append(row([para(block['left']), para(block['right'])], [stop, width - stop]))
            else:
                need = 2 + sum(stringWidth(text, 'Times-Bold' if bold else 'Times-Roman', size)
                               for text, bold, _, size in block['right'])
                story.append(row([para(block['left']), para(block['right'], 'right')],
                                 [width - need, need]))
            story.append(Spacer(1, 9))

    output = BytesIO()
    SimpleDocTemplate(output, pagesize=A4, leftMargin=left, rightMargin=right, topMargin=8,
                      bottomMargin=40, title='Appreciation Letters').build(story)
    return output.getvalue()
