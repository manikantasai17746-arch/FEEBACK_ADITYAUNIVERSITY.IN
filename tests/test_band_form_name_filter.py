"""HOD 'Teachers by Score Band': phase selection and legacy form-name filtering."""
import os
import tempfile

import pytest

from feedback_system import create_app, db, hod
from feedback_system.security import hash_password
from helpers import login

PW = 'hodpass123'


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-band-formname-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-band-formname', 'AUTO_IMPORT': True,
        'ADMIN_EMAIL': 'admin@college.edu', 'ADMIN_PASSWORD': 'admin123',
        'DEFAULT_TEACHER_PASSWORD': 'teacher@123', 'DEFAULT_STUDENT_PASSWORD': 'student@123',
        'LOGIN_MAX_ATTEMPTS': 50, 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _row(form_id, title, score):
    return {'form_id': form_id, 'title': title, 'teacher_user_id': form_id,
            'teacher_name': f'T{form_id}', 'teacher_emp_code': f'E{form_id}',
            'subject_code': 'CS1', 'subject_name': 'DS', 'category': 'main',
            'valid_responses': 4, 'overall_score': score}


ROWS = [_row(1, 'Phase 1', 70.0), _row(2, 'Phase 1', 90.0), _row(3, 'Phase 2', 80.0)]


@pytest.fixture()
def patched(monkeypatch):
    # Synthetic active rows have no matching feedback_forms records.
    monkeypatch.setattr(hod, '_hod_active_scores', lambda *a, **k: [dict(r) for r in ROWS])
    monkeypatch.setattr(hod, '_form_name_options', lambda *a, **k: ['Phase 1', 'Phase 2'])


def _forms(bands):
    return sorted(r['form_id'] for b in bands for r in b['rows'])


def test_band_data_filters_by_form_name(app, patched):
    with app.app_context():
        assert _forms(hod._band_data([1], None, None, None, None)) == [1, 2, 3]
        assert _forms(hod._band_data([1], None, None, None, None, form_name='Phase 1')) == [1, 2]
        assert _forms(hod._band_data([1], None, None, None, None, form_name='Phase 2')) == [3]


def _hod(app, client):
    with app.app_context():
        branch = db.query("SELECT id FROM branches WHERE code='CSE'", one=True)
        if not branch:
            db.execute("INSERT INTO branches(code, name) VALUES('CSE','CSE')")
            branch = db.query("SELECT id FROM branches WHERE code='CSE'", one=True)
        if not db.query('SELECT branch_id FROM dean_hod_releases WHERE branch_id=?',
                        (branch['id'],), one=True):
            db.execute(
                'INSERT INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
                'VALUES(?,CURRENT_TIMESTAMP,0)',
                (branch['id'],))
        if not db.query("SELECT id FROM users WHERE username='HODFN1'", one=True):
            db.execute("""INSERT INTO users(role, username, emp_code, name, email, password_hash,
                                            is_active, onboarding_complete)
                          VALUES('hod','HODFN1','HODFN1','FN HOD','hodfn@test.edu',?,1,1)""",
                       (hash_password(PW),))
            u = db.query("SELECT id FROM users WHERE username='HODFN1'", one=True)
            db.execute("INSERT INTO user_department_scopes(user_id, branch_id, is_primary) "
                       "VALUES(?,?,1)", (u['id'], branch['id']))
    assert login(client, '/hod/login', {'emp_code': 'HODFN1', 'password': PW}).status_code == 302


def test_dashboard_shows_dropdown_and_filters(app, patched):
    client = app.test_client()
    _hod(app, client)
    html = client.get('/hod/').get_data(as_text=True)
    assert 'id="bandPhase"' in html and '>Form phase' in html and 'All form names' not in html
    assert '>Phase 1<' in html and '>Both phases<' in html
    filters = html.split('class="bf-card js-band-filter">')[1].split('</form>')[0]
    for field in ('category', 'semester_id', 'phase'):
        assert f'name="{field}"' in filters
    assert filters.count('<select') == 3
    heading = html.split('class="band-heading">')[1].split('</div>')[0]
    assert 'Teachers by Score Band' in heading and 'Download all bands' in heading
    assert 'band=all' in heading and 'js-band-xlsx' in heading
    selected = client.get('/hod/?category=lab').get_data(as_text=True)
    assert '<option value="lab" selected>Lab Faculty</option>' in selected
    html = client.get('/hod/?phase=both').get_data(as_text=True)
    assert '<option value="both" selected>' in html
    assert 'phase=both' in html                             # chips / downloads keep the filter
    html = client.get('/hod/?phase=nope').get_data(as_text=True)
    assert '<option value="" selected>' in html             # unknown value is ignored


def test_band_data_filters_and_combines_phases(app, monkeypatch):
    rows = [dict(_row(i, 't', score), phase=phase, teacher_user_id=7, timetable_id=1)
            for i, phase, score in ((1, 'phase1', 70.0), (2, 'phase2', 90.0))]
    monkeypatch.setattr(hod, '_hod_active_scores', lambda *a, **k: [dict(r) for r in rows])
    with app.app_context():
        def data(phase):
            return [r for b in hod._band_data([1], None, None, None, None, phase=phase) for r in b['rows']]

        assert _forms(hod._band_data([1], None, None, None, None, phase='phase1')) == [1]
        assert _forms(hod._band_data([1], None, None, None, None, phase='phase2')) == [2]
        combined = data('both')
        assert [(r['overall_score'], r['phase_count']) for r in combined] == [(80.0, 2)]
        assert len(data('')) == 2


def test_pdf_download_lists_form_name(app, patched):
    client = app.test_client()
    _hod(app, client)
    r = client.get('/hod/performance/bands/download.pdf?band=all&form_name=Phase+1')
    assert r.status_code == 200 and r.data[:4] == b'%PDF'
    try:
        from pypdf import PdfReader
        from io import BytesIO
    except ImportError:
        return
    text = ''.join(p.extract_text() for p in PdfReader(BytesIO(r.data)).pages)
    assert 'Form name' in text and 'Phase 1' in text
