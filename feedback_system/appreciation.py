"""Score-band letters (preview, Word, PDF).

"Above 90%": the appreciation letter (Dean).  "Below 75%": the need-improvement
letter (HOD).  Both are the college's own Word files with {{placeholders}}.
One letter per band row (teacher + form), each on its own page, in one file.
The preview and the PDF are laid out from the same filled template, so editing
the Word file changes all three.  No student identity is read.
"""
import base64
import hashlib
import re
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from flask import Response, abort, make_response, render_template, request, url_for

from . import db
from .band_excel import enrich_band_rows
from .security import audit

_ASSETS = Path(__file__).parent / 'assets'
TEMPLATES = {'high': _ASSETS / 'appreciation_letter.docx',      # by score-band key
             'low': _ASSETS / 'improvement_letter.docx'}
_NAMES = {'high': 'Appreciation_Letters', 'low': 'Improvement_Letters'}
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


def _portrait(code):
    """Make a small print-quality copy for the scoped teacher, if available."""
    from PIL import Image, ImageOps
    from . import photos
    stored = photos.get_photo(code)
    try:
        source = BytesIO(stored['data']) if stored else photos._legacy_static_path(code)
        if not source:
            return None
        with Image.open(source) as original:
            picture = ImageOps.exif_transpose(original).convert('RGB')
            # Fit small originals too, without cropping or stretching the face.
            frame = ImageOps.pad(picture, (420, 540), color='white')
            buf = BytesIO()
            frame.save(buf, 'JPEG', quality=90)
            return buf.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _filled_pages(bands, phase, school, suggestions=None, keys=None):
    """Return template, document, (body XML, portrait ID) pairs and unique portraits."""
    from .photos import normalize_emp
    template = TEMPLATES[bands[0]['key']]
    rows = [r for band in enrich_band_rows(bands) for r in band['rows']]
    if not rows:
        return template, '', [], {}
    rows.sort(key=lambda r: ((r.get('teacher_name') or '').lower(),
                             (r.get('subject_name') or '').lower()))
    designations = _designations(r['teacher_user_id'] for r in rows if r.get('teacher_user_id'))
    schools = {} if school else _schools(rows)
    today = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%d-%m-%Y')   # IST

    with zipfile.ZipFile(template) as source:
        document = source.read('word/document.xml').decode('utf-8')
    letter = document[document.index('<w:body>') + len('<w:body>'):document.rindex('<w:sectPr')]
    pages, cache, portraits = [], {}, {}
    for row in rows:
        photo_id = None
        emp = normalize_emp(row.get('teacher_emp_code'))
        if emp:
            if emp not in cache:
                picture = _portrait(emp)
                cache[emp] = None
                if picture:
                    cache[emp] = f'portrait{len(portraits)+1}'
                    portraits[cache[emp]] = picture
            photo_id = cache[emp]
        page = letter
        code = school or schools.get(row.get('branch_id'))
        fields = _fields(row, designations, today, phase, code)
        for key, value in fields.items():
            page = page.replace('{{%s}}' % key, _xml(value))
        # Names this letter's typing boxes; stable while its wording stays the same.
        letter_key = hashlib.sha1('|'.join(str(fields.get(k, '')) for k in (
            'name', 'course', 'semester', 'section')).encode('utf-8')).hexdigest()[:16]
        if keys is not None:
            keys.append(letter_key)
        for number, text in enumerate((suggestions or {}).get(letter_key, ()), 1):
            if text:
                page = page.replace(f'<w:t>{number}.</w:t>',
                                    f'<w:t xml:space="preserve">{number}. {_xml(text)}</w:t>', 1)
        pages.append((page, photo_id))
    return template, document, pages, portraits


def _word_letter(page, photo_id):
    """Keep the portrait beside the three existing Word fields and reserve signing space."""
    paragraphs = list(re.finditer(r'<w:p[ >].*?</w:p>', page, re.S))
    if len(paragraphs) >= 3 and 'HoD' in paragraphs[-1][0]:
        if all('<w:t ' not in p[0] and '<w:t>' not in p[0] for p in paragraphs[-3:-1]):
            gap = ('<w:p><w:pPr><w:keepNext/><w:spacing w:before="0" w:after="0" '
                   'w:line="1440" w:lineRule="exact"/></w:pPr></w:p>')
            page = page[:paragraphs[-3].start()] + gap + page[paragraphs[-1].start():]
    if not photo_id:
        return page
    fields = [p for p in paragraphs if '<w:tabs>' in p[0] and '<w:tab/>' in p[0]][:3]
    if not fields:
        return page
    start, end = fields[0].start(), fields[-1].end()
    details = page[start:end].replace('w:pos="3600"', 'w:pos="2700"')
    picture = f"""<w:r><w:drawing><wp:inline xmlns:a="{_NS['a']}"
        xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
        <wp:extent cx="1134000" cy="1458000"/><wp:docPr id="1" name="Faculty photo"/>
        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
        <pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="Faculty photo"/><pic:cNvPicPr/></pic:nvPicPr>
        <pic:blipFill><a:blip r:embed="{photo_id}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
        <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1134000" cy="1458000"/></a:xfrm>
        <a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>
        </a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"""
    table = f"""<w:tbl><w:tblPr><w:tblW w:w="9200" w:type="dxa"/></w:tblPr>
        <w:tblGrid><w:gridCol w:w="6900"/><w:gridCol w:w="2300"/></w:tblGrid>
        <w:tr><w:trPr><w:cantSplit/></w:trPr><w:tc><w:tcPr><w:tcW w:w="6900" w:type="dxa"/>
        </w:tcPr>{details}</w:tc><w:tc><w:tcPr><w:tcW w:w="2300" w:type="dxa"/>
        <w:vAlign w:val="center"/></w:tcPr><w:p>{picture}</w:p></w:tc></w:tr></w:tbl>"""
    return page[:start] + table + page[end:]


def build_letters(bands, phase='', school='', suggestions=None):
    """The .docx bytes, or None when the bands hold no teacher."""
    template, document, pages, portraits = _filled_pages(bands, phase, school, suggestions)
    if not pages:
        return None
    start = document.index('<w:body>') + len('<w:body>')
    end = document.rindex('<w:sectPr')
    body = _PAGE_BREAK.join(_word_letter(page, photo) for page, photo in pages)
    # Word needs every picture id to be unique across the repeated pages.
    counter = iter(range(1, 10 ** 9))
    body = re.sub(r'(<wp:docPr\b[^>]*?\bid=")\d+(")',
                  lambda m: f'{m[1]}{next(counter)}{m[2]}', body)
    body = re.sub(r' w14:(?:paraId|textId)="[^"]*"', '', body)
    # titlePg would give only page 1 a different header/footer.
    tail = document[end:].replace('<w:titlePg/>', '')

    output = BytesIO()
    with zipfile.ZipFile(template) as source, \
            zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = ((document[:start] + body + tail).encode('utf-8')
                    if item.filename == 'word/document.xml' else source.read(item.filename))
            if item.filename == 'word/_rels/document.xml.rels' and portraits:
                links = ''.join(f'<Relationship Id="{key}" Type="{_NS["r"]}/image" '
                                f'Target="media/{key}.jpeg"/>' for key in portraits)
                data = data.replace(b'</Relationships>', links.encode() + b'</Relationships>')
            target.writestr(item.filename, data)
        for key, picture in portraits.items():
            target.writestr(f'word/media/{key}.jpeg', picture)
    return output.getvalue()


# --- the same letter for the on-screen preview and the PDF ---------------------------

_NS = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
       'wp': 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
       'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
       'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
_W = '{%s}' % _NS['w']


def _images(template):
    """{relationship id: image bytes} of the template."""
    with zipfile.ZipFile(template) as source:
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
        spacing = para.find('w:pPr/w:spacing', _NS)
        block['loose'] = spacing is not None and int(spacing.get(_W + 'line') or 0) >= 360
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


def _letter_blocks(page, photo_id, improvement):
    blocks = _blocks(page)
    if improvement or photo_id:
        fields = [b for b in blocks if b['type'] == 'field']
        if fields:
            start = blocks.index(fields[0])
            blocks[start:start+len(fields)] = [dict(type='identity', fields=fields, photo=photo_id)]
        if improvement and blocks[-1]['type'] == 'split':
            while len(blocks) > 1 and blocks[-2]['type'] == 'space':
                blocks.pop(-2)
            blocks[-1]['type'] = 'signatures'
    return blocks


def typed_suggestions(form):
    """{letter key: [three lines]} from the HOD's typing boxes (fields s-<key>-<1..3>)."""
    found = {}
    for name, value in form.items():
        match = re.fullmatch(r's-([0-9a-f]{16})-([123])', name)
        if match:
            text = ''.join(c for c in ' '.join(value.split()) if c.isprintable())
            found.setdefault(match[1], ['', '', ''])[int(match[2]) - 1] = text[:200]
    return found


def preview_letters(bands, phase='', school='', keys=None):
    """(letters as blocks, {image id: data URI}) for the preview page."""
    template, _, pages, portraits = _filled_pages(bands, phase, school, keys=keys)
    images = {key: 'data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')
              for key, data in {**_images(template), **portraits}.items()}
    return [_letter_blocks(page, photo, bands[0]['key'] == 'low') for page, photo in pages], images


def build_letters_pdf(bands, phase='', school='', suggestions=None):
    """The PDF bytes (A4, one letter per page), or None when nobody is listed."""
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import (Image, Indenter, KeepInFrame, PageBreak, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    template, _, pages, portraits = _filled_pages(bands, phase, school, suggestions)
    if not pages:
        return None
    images = _images(template)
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
    improvement = bands[0]['key'] == 'low'
    for number, (page, photo_id) in enumerate(pages):
        if number:
            story.append(PageBreak())
        start = len(story)
        for block in _letter_blocks(page, photo_id, improvement):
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
            elif kind == 'identity':
                stop = 135
                photo_width = 31.5 * mm if photo_id else 0
                details = Table([[para(f['left']), para(f['right'])] for f in block['fields']],
                                colWidths=[stop, width - stop - photo_width],
                                style=[('VALIGN', (0, 0), (-1, -1), 'TOP'),
                                       ('LEFTPADDING', (0, 0), (-1, -1), 0),
                                       ('BOTTOMPADDING', (0, 0), (-1, -1), 6)])
                if photo_id:
                    photo = Image(BytesIO(portraits[photo_id]), width=photo_width, height=40.5 * mm)
                    story.append(row([details, photo], [width - photo_width, photo_width]))
                else:
                    story.append(details)
            elif kind == 'signatures':
                story.append(Spacer(1, 72))
                story.append(row([para(block['left']), para(block['right'], 'right')],
                                 [width / 2, width / 2]))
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
            story.append(Spacer(1, 17 if block.get('loose') else 9))
        if improvement or photo_id:
            story[start:] = [KeepInFrame(width, A4[1] - 62, story[start:], mode='shrink')]

    output = BytesIO()
    SimpleDocTemplate(output, pagesize=A4, leftMargin=left, rightMargin=right, topMargin=8,
                      bottomMargin=40, title=_NAMES[bands[0]['key']].replace('_', ' ')).build(story)
    return output.getvalue()


def respond(fmt, bands, phase, school, role, back_endpoint, *, all_bands):
    """The preview page, PDF or Word answer of a Dean or HOD letter request.

    ``bands`` must already be limited to the caller's own scope.  ``fmt`` is
    "letters" (preview), "letterspdf" or "docx".
    """
    keys = [b['key'] for b in bands]
    mine, other = ('high', 'low') if role == 'dean' else ('low', 'high')
    if keys == [other]:             # appreciation: Dean only; need-improvement: HOD only
        abort(404)
    if keys != [mine] or phase not in ('phase1', 'phase2'):
        abort(400)
    name = _NAMES[keys[0]]
    if not bands[0]['rows']:
        response = make_response(render_template(
            'band_letters_empty.html', heading=name.replace('_', ' '),
            phase_number=phase[-1], band_label=bands[0]['label'],
            has_results=any(b['rows'] for b in all_bands),
            back_url=url_for(back_endpoint, **request.args.to_dict())))
        response.headers['Cache-Control'] = 'no-store'
        return response
    if fmt == 'letters':
        keys = []
        letters, images = preview_letters(bands, phase, school, keys)
        editable = role == 'hod'
        if editable:                    # the empty 1. 2. 3. lines become typing boxes
            for letter in letters:
                for block in letter:
                    line = ''.join(r[0] for r in block.get('runs', ())).strip()
                    if block['type'] == 'text' and line in ('1.', '2.', '3.'):
                        block.update(type='suggest', number=line[0])
        query = request.args.to_dict()
        response = make_response(render_template(
            'band_letters_preview.html', letters=letters, images=images,
            keys=keys, editable=editable,
            heading=name.replace('_', ' '),
            word_url=url_for('.performance_bands_download', fmt='docx', **query),
            pdf_url=url_for('.performance_bands_download', fmt='letterspdf', **query),
            back_url=url_for(back_endpoint, **query)))
        response.headers['Cache-Control'] = 'no-store'
        return response
    pdf = fmt == 'letterspdf'
    typed = typed_suggestions(request.form) if role == 'hod' else None
    data = (build_letters_pdf if pdf else build_letters)(bands, phase, school, typed)
    audit(f'{role}.band.letters', 'users', 0,
          f'{name} ({"PDF" if pdf else "Word"}): {bands[0]["count"]} row(s)')
    return Response(data, mimetype='application/pdf' if pdf else MIMETYPE, headers={
        'Content-Disposition': f'attachment; filename="{name}.{"pdf" if pdf else "docx"}"',
        'Content-Length': str(len(data)),
        'Cache-Control': 'no-store',
    })
