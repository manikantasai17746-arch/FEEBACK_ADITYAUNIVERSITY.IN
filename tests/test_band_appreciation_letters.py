"""Appreciation letters for the "Above 90%" band. Synthetic data only."""
import zipfile
from io import BytesIO
from xml.dom import minidom

from test_dean_performance_interactions import _login, app, world  # noqa: F401

BASE = '/dean/performance/bands/download.docx'


def test_only_one_letter_band_at_a_time(app, world):
    c = _login(app, 'PDEAN1')
    for band in ('all', 'mid', 'low,high'):
        assert c.get(f'{BASE}?band={band}&phase=phase1').status_code == 400


def test_one_phase_is_required(app, world):
    c = _login(app, 'PDEAN1')
    for query in ('band=high', 'band=high&phase=both'):
        assert c.get(f'{BASE}?{query}').status_code == 400


def test_letters_are_a_filled_word_file(app, world):
    r = _login(app, 'PDEAN1').get(f'{BASE}?band=high&phase=phase1')
    assert r.status_code == 200
    if r.mimetype == 'text/html':
        assert b'Back to filters' in r.data
    else:
        xml = zipfile.ZipFile(BytesIO(r.get_data())).read('word/document.xml')
        minidom.parseString(xml)
        assert b'{{' not in xml and b'APPRECIATION LETTER' in xml


def test_builder_fills_one_page_per_row(app):
    from feedback_system.appreciation import build_letters
    row = {'teacher_name': 'Test & <Faculty>', 'overall_score': 90.919, 'subject_name': 'C++',
           'category': 'lab', 'branch_code': 'BCA', 'phase': 'phase1'}
    with app.test_request_context():
        data = build_letters([{'key': 'high', 'rows': [row, dict(row, teacher_name='Second')]}], 'phase2', 'SoE')
        assert build_letters([{'key': 'high', 'rows': []}]) is None
    xml = zipfile.ZipFile(BytesIO(data)).read('word/document.xml').decode()
    minidom.parseString(xml.encode())
    assert '{{' not in xml and xml.count('APPRECIATION LETTER') == 2
    assert 'Test &amp; &lt;Faculty&gt;' in xml and '90.91' in xml and 'C++ Lab' in xml
    assert 'Dean – SoE' in xml and 'Phase – II' in xml and 'w:w="11906" w:h="16838"' in xml


def test_hod_cannot_download_letters(app, world):
    from helpers import login
    from feedback_system import db
    with app.app_context():       # publish results, so the HOD is not stopped by that gate instead
        for b in db.query('SELECT id FROM branches'):
            db.execute('INSERT OR REPLACE INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
                       'VALUES(?,CURRENT_TIMESTAMP,0)', (b['id'],))
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': 'PHODA', 'password': 'pass12345'}).status_code == 302
    assert c.get('/hod/performance/bands/download.docx?band=high&phase=phase1').status_code == 404
    assert c.get(f'{BASE}?band=high&phase=phase1').status_code in (302, 401, 403)


def _letters(response):
    """[(faculty name, phase heading)] of every letter in a downloaded file."""
    assert response.status_code == 200, response.status_code
    xml = zipfile.ZipFile(BytesIO(response.get_data())).read('word/document.xml')
    doc = minidom.parseString(xml)
    lines = [''.join(t.firstChild.data for t in p.getElementsByTagName('w:t') if t.firstChild)
             for p in doc.getElementsByTagName('w:p')]
    names = [x.split(':', 1)[1].strip() for x in lines if x.startswith('Name of the Faculty')]
    heads = [x.split('(')[1].split(')')[0] for x in lines if x.startswith('STUDENTS FEEDBACK')]
    return list(zip(names, heads))


def test_each_phase_downloads_only_its_own_letters(app, world, monkeypatch):
    from feedback_system import db, hod
    # everyone counts as "above 90" so the phase filter is what is tested
    monkeypatch.setattr(hod, 'SCORE_BANDS', [('high', 'Above 90%', None, None)])
    forms = world['forms']
    with app.app_context():
        old = {c: db.query('SELECT phase FROM feedback_forms WHERE id=?', (forms[c],), one=True)['phase']
               for c in ('TA1', 'TA3', 'TB1')}
        for code, phase in (('TA1', 'phase1'), ('TA3', 'phase1'), ('TB1', 'phase2')):
            db.execute('UPDATE feedback_forms SET phase=? WHERE id=?', (phase, forms[code]))
    try:
        c = _login(app, 'PDEAN1')
        one = _letters(c.get(f'{BASE}?band=high&phase=phase1'))
        two = _letters(c.get(f'{BASE}?band=high&phase=phase2'))
        print('\nPhase 1 file:', one, '\nPhase 2 file:', two)
        assert {h for _, h in one} == {'Phase – I'} and {h for _, h in two} == {'Phase – II'}
        assert {n for n, _ in one} == {'Teacher TA1', 'Teacher TA3'}
        assert {n for n, _ in two} == {'Teacher TB1'}
    finally:
        with app.app_context():
            for code, phase in old.items():
                db.execute('UPDATE feedback_forms SET phase=? WHERE id=?', (phase, forms[code]))


def test_preview_and_pdf_match_the_word_letters(app):
    from pypdf import PdfReader
    from feedback_system.appreciation import build_letters_pdf, preview_letters
    row = {'teacher_name': 'Test & <Faculty>', 'overall_score': 90.919, 'subject_name': 'C++',
           'category': 'lab', 'branch_code': 'BCA', 'phase': 'phase1'}
    bands = [{'key': 'high', 'rows': [row, dict(row, teacher_name='Second')]}]
    with app.test_request_context():
        data = build_letters_pdf(bands, 'phase1', 'SoE')
        letters, images = preview_letters(bands, 'phase1', 'SoE')
    pages = PdfReader(BytesIO(data)).pages
    assert len(pages) == len(letters) == 2 and len(images) == 2
    text = pages[1].extract_text()
    assert 'Test & <Faculty>' in text and '90.91' in text and 'APPRECIATION LETTER' in text
    assert '{{' not in str(letters)


def test_preview_page_offers_both_downloads(app, world, monkeypatch):
    from pathlib import Path
    from pypdf import PdfReader
    from feedback_system import db, hod, photos
    image = (Path(photos.__file__).parent / 'static/img/aditya-emblem.png').read_bytes()
    monkeypatch.setattr(photos, 'get_photo', lambda code: {'data': image} if code == 'TA1' else None)
    monkeypatch.setattr(hod, 'SCORE_BANDS', [('high', 'Above 90%', None, None)])
    with app.app_context():
        form = world['forms']['TA1']
        old = db.query('SELECT phase FROM feedback_forms WHERE id=?', (form,), one=True)['phase']
        db.execute("UPDATE feedback_forms SET phase='phase1' WHERE id=?", (form,))
    c = _login(app, 'PDEAN1')
    query = 'band=high&phase=phase1'
    page = c.get(f'/dean/performance/bands/letters?{query}')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'Download PDF' in html and 'Download Word' in html
    assert 'class="portrait"' in html and 'class="row signatures"' not in html
    word = c.get(f'{BASE}?{query}')
    with zipfile.ZipFile(BytesIO(word.data)) as doc:
        xml = doc.read('word/document.xml')
        minidom.parseString(xml)
        assert b'portrait1' in xml and b'APPRECIATION LETTER' in xml
    pdf = c.get(f'/dean/performance/bands/letters.pdf?{query}')
    assert pdf.status_code == 200 and pdf.get_data().startswith(b'%PDF')
    pages = PdfReader(BytesIO(pdf.data)).pages
    assert len(pages) == html.count('class="sheet"')
    assert any(img.image.size == (420, 540) for img in pages[0].images)
    assert 'Teacher TA1' in pages[0].extract_text()
    monkeypatch.setattr(hod, 'SCORE_BANDS', [('high', 'Above 90%', 100, None), ('mid', 'Others', None, 100)])
    empty = c.get(f'/dean/performance/bands/letters?{query}')
    assert b'No matching letters for Phase 1' in empty.data
    with app.app_context():
        db.execute('UPDATE feedback_forms SET phase=? WHERE id=?', (old, form))


def test_below_75_letter_is_hod_only(app, world, monkeypatch):
    from helpers import login
    from pypdf import PdfReader
    from feedback_system import db, hod
    from pathlib import Path
    from feedback_system import photos
    image = (Path(photos.__file__).parent / 'static/img/aditya-emblem.png').read_bytes()
    monkeypatch.setattr(photos, 'get_photo', lambda code: {'data': image} if code == 'TA1' else None)
    # everyone counts as "below 75" so that there is someone to write to
    monkeypatch.setattr(hod, 'SCORE_BANDS', [('low', 'Below 75%', None, None)])
    with app.app_context():
        for b in db.query('SELECT id FROM branches'):
            db.execute('INSERT OR REPLACE INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
                       'VALUES(?,CURRENT_TIMESTAMP,0)', (b['id'],))
        form = world['forms']['TA1']
        old = db.query('SELECT phase FROM feedback_forms WHERE id=?', (form,), one=True)['phase']
        db.execute("UPDATE feedback_forms SET phase='phase1' WHERE id=?", (form,))
    head = app.test_client()
    assert login(head, '/hod/login', {'emp_code': 'PHODA', 'password': 'pass12345'}).status_code == 302
    try:
        dean = _login(app, 'PDEAN1')
        for url in ('letters', 'letters.pdf', 'download.docx'):
            assert dean.get(f'/dean/performance/bands/{url}?band=low&phase=phase1').status_code == 404
        for client, role in ((head, 'hod'),):
            base = f'/{role}/performance/bands'
            query = 'band=low&phase=phase1'
            page = client.get(f'{base}/letters?{query}')
            assert page.status_code == 200 and 'ACTION TAKEN REPORT' in page.get_data(as_text=True)
            assert b'class="portrait"' in page.data and b'class="row signatures"' in page.data
            word = client.get(f'{base}/download.docx?{query}')
            xml = zipfile.ZipFile(BytesIO(word.get_data())).read('word/document.xml')
            minidom.parseString(xml)
            assert b'{{' not in xml and b'Teacher TA1' in xml
            assert b'portrait1' in xml and b'w:line="1440"' in xml
            assert xml.count(b'cx="1134000" cy="1458000"') >= 2
            pdf = client.get(f'{base}/letters.pdf?{query}')
            reader = PdfReader(BytesIO(pdf.get_data()))
            assert len(reader.pages) == page.get_data(as_text=True).count('class="sheet"')
            assert any(img.image.size == (420, 540) for img in reader.pages[0].images)
            assert 'Teacher TA1' in reader.pages[0].extract_text()
    finally:
        with app.app_context():
            db.execute('UPDATE feedback_forms SET phase=? WHERE id=?', (old, form))


def test_unavailable_phase_shows_guidance_for_both_roles(app, world):
    from helpers import login
    from feedback_system import db
    with app.app_context():
        semester = db.query('SELECT id FROM semesters', one=True)['id']
    head = app.test_client()
    assert login(head, '/hod/login', {'emp_code': 'PHODA', 'password': 'pass12345'}).status_code == 302
    for client, role, band in ((head, 'hod', 'low'), (_login(app, 'PDEAN1'), 'dean', 'high')):
        for fmt in ('letters', 'letters.pdf', 'download.docx'):
            response = client.get(f'/{role}/performance/bands/{fmt}?band={band}&semester_id={semester}&phase=phase2')
            assert response.status_code == 200 and response.mimetype == 'text/html'
            assert b'Phase 2 results unavailable' in response.data
            assert b'Back to filters' in response.data and f'semester_id={semester}'.encode() in response.data
            assert 'Content-Disposition' not in response.headers


def test_hod_typed_suggestions_reach_word_and_pdf(app, world, monkeypatch):
    import re
    from helpers import login
    from feedback_system import db, hod
    monkeypatch.setattr(hod, 'SCORE_BANDS', [('low', 'Below 75%', None, None)])
    with app.app_context():
        for b in db.query('SELECT id FROM branches'):
            db.execute('INSERT OR REPLACE INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
                       'VALUES(?,CURRENT_TIMESTAMP,0)', (b['id'],))
        for code in ('TA1', 'TA3', 'TB1'):
            db.execute("UPDATE feedback_forms SET phase='phase1' WHERE id=?", (world['forms'][code],))
    c = app.test_client()
    login(c, '/hod/login', {'emp_code': 'PHODA', 'password': 'pass12345'})
    base, query = '/hod/performance/bands', '?band=low&phase=phase1'
    page = c.get(f'{base}/letters{query}').get_data(as_text=True)
    boxes = re.findall(r'name="(s-[0-9a-f]{16}-[123])"', page)
    assert boxes and len(boxes) % 3 == 0 and len(set(boxes)) == len(boxes)
    token = re.search(r'name="_csrf" value="([^"]+)"', page)[1]
    form = {'_csrf': token, boxes[0]: 'Use <more> examples & revise', boxes[1]: 'Share notes early'}
    r = c.post(f'{base}/download.docx{query}', data=form)
    assert r.status_code == 200, r.status_code
    xml = zipfile.ZipFile(BytesIO(r.get_data())).read('word/document.xml').decode()
    minidom.parseString(xml.encode())
    assert '1. Use &lt;more&gt; examples &amp; revise' in xml and '2. Share notes early' in xml
    pdf = c.post(f'{base}/letters.pdf{query}', data=form)
    assert pdf.status_code == 200 and pdf.data.startswith(b'%PDF')
    pypdf = __import__('pytest').importorskip('pypdf')
    text = pypdf.PdfReader(BytesIO(pdf.data)).pages[0].extract_text()
    assert 'Use <more> examples & revise' in text and 'Share notes early' in text
