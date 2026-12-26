"""The HOD can download the unpublished preview as a PDF."""
from io import BytesIO
from pathlib import Path

import openpyxl
from pypdf import PdfReader

from feedback_system import db, photos
from helpers import get_csrf
from test_hod_semester_import import app, _hod, _send  # noqa: F401


def test_preview_pdf(app):  # noqa: F811
    _, c = _hod(app)
    token = get_csrf(c.get('/hod/import').text)
    row = {'faculty': 'A <B>', 'emp': '1', 'subject': 'CS01', 'subjectName': 'Maths',
           'section': 'Time Table-1', 'eligible': 53}
    res = c.post('/hod/feedback/batch/api/preview-pdf', headers={'X-CSRF-Token': token},
                 json={'groups': [{'title': 'Theory Faculty', 'info': 'Phase 1', 'rows': [row] * 40}]})
    assert res.status_code == 200 and res.data.startswith(b'%PDF')
    assert c.post('/hod/feedback/batch/api/preview-pdf', headers={'X-CSRF-Token': token},
                  json={}).status_code == 400


def test_preview_rooms_and_photos(app, monkeypatch):
    _, client = _hod(app)
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'CSE'
    sheet.append(['Time Table', 'Course Code', 'Course Name', 'Emp.Code', 'Emp.Name',
                  'Roll.No', 'Lab', 'Second Emp.Code', 'Second Emp.Name', 'Room No'])
    sheet.append(['T1', 'CS01', 'Maths', '9001', 'Teacher', '26A001', 'YES', '9002', 'Helper', 'B-102'])
    buf = BytesIO()
    book.save(buf)
    assert b'Import complete' in _send(client, buf.getvalue()).data
    with app.app_context():
        a = db.query('SELECT id, session_id FROM second_faculty_assignments', one=True)
    seen = []
    def photo(code):
        seen.append(code)
        if code == '9002':
            return {'data': (Path(photos.__file__).parent / 'static/img/aditya-emblem.png').read_bytes()}
    monkeypatch.setattr(photos, 'get_photo', photo)
    groups = []
    for title in ('Theory Faculty', 'Lab Faculty', 'Second Faculty'):
        second = title == 'Second Faculty'
        row = dict(id=a['id' if second else 'session_id'], emp='9002' if second else '9001',
                   faculty='Helper' if second else 'Teacher', section='T1', subject='CS01',
                   subjectName='Maths', eligible=1, room='wrong')
        groups.append(dict(title=title, info='Phase 1', rows=[row]*12))
    url = '/hod/feedback/batch/api/preview-pdf'
    headers = {'X-CSRF-Token': get_csrf(client.get('/hod/import').text)}
    response = client.post(url, headers=headers, json={'groups': groups})
    assert response.status_code == 200 and response.cache_control.no_store
    assert seen == ['9001', '9002']
    pages = PdfReader(BytesIO(response.data)).pages
    assert len(pages) > 1
    assert '36 forms' in pages[0].extract_text()
    assert any(page.images for page in list(pages)[1:])
    for number, page in enumerate(pages, 1):
        content = page.extract_text()
        assert ('Feedback forms preview' in content) == (number == 1)
        assert 'NOT YET PUBLISHED' not in content and 'Phase 1' not in content
        assert f'Page {number}' in content
        assert abs(float(page.mediabox.width) - 595.28) < 0.1
        assert abs(float(page.mediabox.height) - 841.89) < 0.1
        assert 'Emp. Code' in page.extract_text()
        images = [item.image for item in page.images]
        assert any(img.width > img.height for img in images) == (number == 1)
        for img in images:
            assert any(r != g or g != b for r, g, b in img.convert('RGB').getdata())
    text = ' '.join(page.extract_text() for page in pages)
    assert 'Room No.' in text and text.count('B-102') == 36 and 'wrong' not in text
    groups[0]['rows'][0]['emp'] = '9002'
    assert client.post(url, headers=headers, json={'groups': groups}).status_code == 409


def test_preview_groups_across_roles_by_employee_code():
    from feedback_system.reports import batch_preview_pdf

    def row(code, subject):
        return dict(emp=code, faculty='Same Name', photo_code=None, subject=subject,
                    subjectName='Course', section='A', room='101', eligible=32)

    data = batch_preview_pdf([
        dict(title='Theory Faculty', info='Phase 1', rows=[row('001', 'CS01'), row('002', 'CS02')]),
        dict(title='Lab Faculty', info='Phase 1', rows=[row('001', 'CS03')]),
        dict(title='Second Faculty', info='Phase 1', rows=[row('001', 'CS04')]),
    ])
    text = PdfReader(BytesIO(data)).pages[0].extract_text()
    assert text.count('Same Name') == 2
    assert text.count('Emp. Code 001') == 1
    assert text.index('CS01') < text.index('CS03') < text.index('CS04') < text.index('CS02')
    assert '3 forms' in text and '4 forms' in text
