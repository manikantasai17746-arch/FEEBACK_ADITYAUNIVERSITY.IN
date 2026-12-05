"""Teacher detail: Phase 1 completion per assignment (synthetic data only)."""
import pytest

from feedback_system import create_app, db, services
from feedback_system.import_data import ensure_admin, import_timetable

RAW = [('CSE', 'CSE-1', 'S1', 'Maths', 'T1', 'Teacher One', roll) for roll in ('R1', 'R2', 'R3')]
DATA = (RAW, {'CSE': 'Computer Science'})


@pytest.fixture()
def env(tmp_path):
    app = create_app({'TESTING': True, 'DATABASE': str(tmp_path / 'p1.db'), 'DATABASE_URL': None,
                      'SECRET_KEY': 'k', 'AUTO_IMPORT': False,
                      'ADMIN_EMAIL': 'a@x.edu', 'ADMIN_PASSWORD': 'admin-pass-123',
                      'DEFAULT_TEACHER_PASSWORD': 'teacher@123',
                      'DEFAULT_STUDENT_PASSWORD': 'student@123'})
    with app.app_context():
        ensure_admin(db.get_db(), 'a@x.edu', 'admin-pass-123')
        import_timetable(app, raw_data=DATA, progress=lambda *_: None)
        yield app


def _session_id():
    return db.query('SELECT id FROM class_sessions WHERE is_deleted=0 ORDER BY id',
                    one=True)['id']


def _form(session_id, phase='phase1', deleted=0):
    cur = db.execute("INSERT INTO feedback_forms(title, phase, status, is_deleted) "
                     "VALUES('Form', ?, 'open', ?)", (phase, deleted))
    fid = cur.lastrowid
    db.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid, session_id))
    return fid


def _submit(form_id, roll):
    sid = db.query('SELECT id FROM users WHERE roll=?', (roll,), one=True)['id']
    db.execute('INSERT INTO submissions(form_id, student_user_id) VALUES(?,?)', (form_id, sid))


def test_no_phase1_form_and_completion(env):
    with env.app_context():
        sess = _session_id()
        eligible = services.eligible_counts([sess])[sess]
        assert eligible == 3
        assert services.phase1_completion([sess])[sess] == \
            {'has_form': False, 'submitted': 0, 'eligible': 3}

        fid = _form(sess)
        _submit(fid, 'R1')
        _submit(fid, 'R2')
        p = services.phase1_completion([sess])[sess]
        assert p == {'has_form': True, 'submitted': 2, 'eligible': 3}

        _submit(fid, 'R3')
        p = services.phase1_completion([sess])[sess]
        assert p['submitted'] >= p['eligible']


def test_phase2_and_deleted_forms_are_ignored(env):
    with env.app_context():
        sess = _session_id()
        _form(sess, phase='phase2')
        _form(sess, deleted=1)
        assert services.phase1_completion([sess])[sess]['has_form'] is False
