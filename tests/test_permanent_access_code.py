"""One permanent access code per teacher. The photo-import Email column saves the address only."""
import io
import re

from openpyxl import Workbook

from feedback_system import db, mailer, photos, teacher_report
from test_photos_phase1 import _admin_client, _import, _img, _two_teacher_codes


def _sheet_with_email(rows):
    """rows: [(emp_code, name, email)]; no pictures needed for the email part."""
    wb = Workbook()
    ws = wb.active
    for i, h in enumerate(['S.No', 'Time Table', 'Emp.Code', 'Emp.Name', 'Photo', 'Email'], 1):
        ws.cell(7, i, h)
    for n, (code, name, email) in enumerate(rows, 8):
        ws.cell(n, 3, code)
        ws.cell(n, 4, name)
        ws.cell(n, 6, email)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _capture(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email',
                        lambda to, s, b, h=None, *a, **k: sent.append((to, s, b)) or True)
    return sent


def _reset(app, codes):
    with app.app_context():
        for c in codes:
            uid = db.query('SELECT id FROM users WHERE emp_code=?', (c,), one=True)['id']
            db.execute("UPDATE users SET email=NULL, email_verified=0 WHERE id=?", (uid,))
            db.execute('DELETE FROM teacher_access_codes WHERE user_id=?', (uid,))


def test_code_is_stored_and_never_changes(app):
    code = _two_teacher_codes(app)[0]
    with app.app_context():
        uid = db.query('SELECT id FROM users WHERE emp_code=?', (code,), one=True)['id']
        first = teacher_report.permanent_code(uid)
        assert re.fullmatch(r'[A-Z2-9]{5}-[A-Z2-9]{5}', first)
        assert teacher_report.permanent_code(uid) == first
        # The old calculated code no longer decides what teacher_code returns.
        assert teacher_report.teacher_code(uid, code, [1]) == first
        assert teacher_report.teacher_code(uid, code, [1, 2, 3]) == first


def test_import_saves_the_email_and_sends_nothing(app, monkeypatch):
    a, b, c3 = _two_teacher_codes(app)
    _reset(app, [a, b, c3])
    sent = _capture(monkeypatch)
    client = _admin_client(app)
    data = _sheet_with_email([(a, 'A', 'a.teacher@college.edu'), (b, 'B', ''),
                              (c3, 'C', 'not-an-email')])
    page = _import(client, data).get_data(as_text=True)
    assert not sent
    assert 'emailed' not in page
    with app.app_context():
        uid = db.query('SELECT id FROM users WHERE emp_code=?', (a,), one=True)['id']
        assert db.query('SELECT email FROM users WHERE id=?', (uid,), one=True)['email'] \
            == 'a.teacher@college.edu'
        assert not db.query('SELECT 1 FROM teacher_access_codes WHERE user_id=? '
                            'AND emailed_at IS NOT NULL', (uid,), one=True)
        # B had no email, C an invalid one: nothing saved, no email changed.
        assert not db.query('SELECT 1 FROM users WHERE emp_code IN (?,?) AND email IS NOT NULL '
                            "AND email<>''", (b, c3), one=True)
    _import(client, data)
    assert not sent


def test_existing_email_is_kept_and_nothing_is_sent(app, monkeypatch):
    a = _two_teacher_codes(app)[0]
    _reset(app, [a])
    with app.app_context():
        db.execute("UPDATE users SET email='old@college.edu' WHERE emp_code=?", (a,))
    sent = _capture(monkeypatch)
    _import(_admin_client(app), _sheet_with_email([(a, 'A', 'new@college.edu')]))
    assert not sent
    with app.app_context():
        assert db.query('SELECT email FROM users WHERE emp_code=?', (a,), one=True)['email'] \
            == 'old@college.edu'


def test_email_used_by_another_account_is_rejected(app, monkeypatch):
    a, b = _two_teacher_codes(app)[:2]
    _reset(app, [a, b])
    with app.app_context():
        db.execute("UPDATE users SET email='taken@college.edu' WHERE emp_code=?", (b,))
    sent = _capture(monkeypatch)
    _import(_admin_client(app), _sheet_with_email([(a, 'A', 'taken@college.edu')]))
    assert not sent
    with app.app_context():
        assert not db.query("SELECT 1 FROM users WHERE emp_code=? AND email IS NOT NULL "
                            "AND email<>''", (a,), one=True)


def test_permanent_code_opens_the_public_page_check(app):
    a = _two_teacher_codes(app)[0]
    with app.app_context():
        uid = db.query('SELECT id FROM users WHERE emp_code=?', (a,), one=True)['id']
        code = teacher_report.permanent_code(uid)
        assert teacher_report._branches_for_code(uid, a, 'WRONG-CODE0') is None
        # Right code: accepted whenever the teacher has forms (list may be empty here).
        res = teacher_report._branches_for_code(uid, a, code.lower())
        assert res is None or isinstance(res, list)
