"""Appreciation letters (Word) for the "Above 90%" score band (Dean only).

``assets/appreciation_letter.docx`` is the college's letter with {{placeholders}}.
One letter per band row (teacher + form), each on its own page, in one file.
No student identity is read.
"""
import re
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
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


def build_letters(bands, phase='', school=''):
    """The .docx bytes, or None when the bands hold no teacher."""
    rows = [r for band in enrich_band_rows(bands) for r in band['rows']]
    if not rows:
        return None
    rows.sort(key=lambda r: ((r.get('teacher_name') or '').lower(),
                             (r.get('subject_name') or '').lower()))
    designations = _designations(r['teacher_user_id'] for r in rows if r.get('teacher_user_id'))
    schools = {} if school else _schools(rows)
    today = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%d-%m-%Y')   # IST

    with zipfile.ZipFile(TEMPLATE) as source:
        document = source.read('word/document.xml').decode('utf-8')
        start = document.index('<w:body>') + len('<w:body>')
        end = document.rindex('<w:sectPr')
        letter = document[start:end]
        pages = []
        for row in rows:
            page = letter
            code = school or schools.get(row.get('branch_id'))
            for key, value in _fields(row, designations, today, phase, code).items():
                page = page.replace('{{%s}}' % key, _xml(value))
            pages.append(page)
        body = _PAGE_BREAK.join(pages)
        # Word needs every picture id to be unique across the repeated pages.
        counter = iter(range(1, 10 ** 9))
        body = re.sub(r'(<wp:docPr\b[^>]*?\bid=")\d+(")',
                      lambda m: f'{m[1]}{next(counter)}{m[2]}', body)
        body = re.sub(r' w14:(?:paraId|textId)="[^"]*"', '', body)
        # titlePg would give only page 1 a different header/footer.
        tail = document[end:].replace('<w:titlePg/>', '')

        output = BytesIO()
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                data = ((document[:start] + body + tail).encode('utf-8')
                        if item.filename == 'word/document.xml' else source.read(item.filename))
                target.writestr(item.filename, data)
    return output.getvalue()
