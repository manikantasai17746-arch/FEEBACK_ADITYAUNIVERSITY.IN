"""HOD can check and import semester data, but only for their own department."""
import io
import os
import tempfile

import openpyxl
import pytest

from feedback_system import create_app, db
from feedback_system.import_data import (delete_timetable_import, ensure_admin,
                                         timetable_import_blockers)
from feedback_system.security import hash_password, scoped_timetable_ids
from helpers import login, token_from

PW = 'hodpass123'
YEAR = '2026-27'


@pytest.fixture()
def app():
    application = create_app({
        'TESTING': True,
        'DATABASE': os.path.join(tempfile.mkdtemp(prefix='ffs-hod-import-'), 't.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'k', 'AUTO_IMPORT': False,
        'ADMIN_EMAIL': 'admin@college.edu', 'ADMIN_PASSWORD': 'admin123',
        'DEFAULT_TEACHER_PASSWORD': 'teacher@123', 'DEFAULT_STUDENT_PASSWORD': 'student@123',
        'LOGIN_MAX_ATTEMPTS': 50, 'REQUIRE_ACCOUNT_SETUP': False,
        'TOTP_ENCRYPTION_KEY': 'slFqyvDkoDYXvVZAqiTyPsKcY1ekJ684A0nVc5i4JME=',
    })
    with application.app_context():
        ensure_admin(db.get_db(), 'admin@college.edu', 'admin123')
        for code in ('CSE', 'ECE'):
            db.get_db().execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code))
        db.get_db().commit()
    return application


def _hod(app, code='HOD1', dept='CSE'):
    with app.app_context():
        uid = db.insert_id(
            """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                                 is_active, onboarding_complete)
               VALUES('hod',?,?,?,?,?,1,1)""",
            (code, code, code, f'{code}@test.edu', hash_password(PW)))
        branch = db.query('SELECT id FROM branches WHERE code=?', (dept,), one=True)['id']
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                   (uid, branch))
        db.get_db().commit()
    client = app.test_client()
    assert login(client, '/hod/login', {'emp_code': code, 'password': PW}).status_code == 302
    return uid, client


def _book(sheets, course='C1'):
    """{sheet name: [(timetable, emp_code, roll), ...]}"""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        ws.append(['Time Table', 'Course Code', 'Course Name', 'Emp.Code', 'Emp.Name', 'Roll.No'])
        for tt, emp, roll in rows:
            ws.append([tt, course, 'Course', emp, 'Teacher', roll])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _send(client, data, action='import', semester='4', name='sem.xlsx'):
    return client.post('/hod/import', data={
        '_csrf': token_from(client, '/hod/import'), 'action': action,
        'semester': semester, 'academic_year': YEAR, 'workbook': (io.BytesIO(data), name)})


def _count(app, table):
    with app.app_context():
        return db.query(f'SELECT COUNT(*) AS c FROM {table}', one=True)['c']


CSE = {'CSE': [('T1', '9001', '26A001'), ('T1', '9001', '26A002')]}


def test_blank_template_is_scoped_and_can_be_filled_and_checked(app):
    _, client = _hod(app)
    with app.app_context():
        urls = {b['code']: f"/hod/import/template/{b['id']}.xlsx"
                for b in db.query("SELECT id, code FROM branches")}
    page = client.get('/hod/import').text
    assert urls['CSE'] in page and urls['ECE'] not in page
    assert client.get(urls['ECE']).status_code == 403
    assert app.test_client().get(urls['CSE']).status_code != 200
    response = client.get(urls['CSE'])
    assert 'attachment' in response.headers['Content-Disposition']
    book = openpyxl.load_workbook(io.BytesIO(response.data))
    assert book.sheetnames == ['CSE', 'CSE Second Faculty']
    sheet = book['CSE']
    assert sheet.max_row == 4 and sheet.max_column == 8
    assert book['CSE Second Faculty'].max_column == 10
    sheet.append([1, 'T1', 'C1', 'Course', '001', 'Teacher', '26A001', 'R1'])
    book['CSE Second Faculty'].append([1, 'T1', 'C1', 'Course', '001', 'YES', '002', 'Helper', 'R1'])
    output = io.BytesIO()
    book.save(output)
    checked = _send(client, output.getvalue(), action='check')
    assert checked.status_code == 200 and b'nothing saved yet' in checked.data
    assert _count(app, 'timetables') == 0


def test_check_saves_nothing_and_import_saves(app):
    _uid, client = _hod(app)
    r = _send(client, _book(CSE), action='check')
    assert r.status_code == 200 and b'nothing saved yet' in r.data
    assert _count(app, 'timetables') == 0 and _count(app, 'timetable_imports') == 0

    r = _send(client, _book(CSE))
    assert r.status_code == 200 and b'Import complete' in r.data
    assert _count(app, 'timetables') == 1 and _count(app, 'enrollments') == 2
    # A department-scope HOD already sees everything, so no allocation is created.
    assert _count(app, 'hod_allocations') == 0
    with app.app_context():
        assert db.query("SELECT 1 FROM audit_log WHERE action='hod.import_timetable'")
    assert _send(client, _book(CSE)).status_code == 409


@pytest.mark.parametrize('sheets', [
    {'ECE': [('T1', '9001', '26E001')]},
    dict(CSE, ECE=[('T1', '9002', '26E001')]),          # one bad sheet rejects the file
    {'NEWDEPT': [('T1', '9001', '26N001')]},
])
@pytest.mark.parametrize('action', ['check', 'import'])
def test_other_departments_are_refused(app, sheets, action):
    _uid, client = _hod(app)
    r = _send(client, _book(sheets), action=action)
    assert r.status_code == 403 and b'not in your department' in r.data
    for table in ('timetables', 'enrollments', 'assignments', 'timetable_imports'):
        assert _count(app, table) == 0
    assert _count(app, 'branches') == 2


def test_allocated_hod_gets_new_timetables_and_admin_can_still_delete(app):
    uid, client = _hod(app)
    assert _send(client, _book(CSE), semester='3').status_code == 200
    with app.app_context():
        t = db.query('SELECT * FROM timetables', one=True)
        db.execute(
            """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                   semester_id, timetable_id) VALUES(?,?,?,?,?)""",
            (uid, t['academic_year_id'], t['branch_id'], t['semester_id'], t['id']))
        db.get_db().commit()

    r = _send(client, _book({'CSE': [('T1', '9001', '26A001')]}))
    assert r.status_code == 200 and b'Added to your allocations: CSE / T1' in r.data
    with app.test_request_context():
        assert len(scoped_timetable_ids({'id': uid, 'role': 'hod'})) == 2
    with app.app_context():
        conn = db.get_db()
        assert timetable_import_blockers(conn, 4, YEAR) == []
        assert dict(timetable_import_blockers(conn, 3, YEAR)) == {'HOD allocation(s)': 1}
        delete_timetable_import(conn, 4, YEAR)
        conn.commit()
    assert _count(app, 'hod_allocations') == 1 and _count(app, 'timetables') == 1


def test_timetable_owned_by_another_hod_is_refused(app):
    first, first_client = _hod(app)
    assert _send(first_client, _book(CSE)).status_code == 200
    with app.app_context():
        t = db.query('SELECT * FROM timetables', one=True)
        db.execute(
            """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                   semester_id, timetable_id) VALUES(?,?,?,?,?)""",
            (first, t['academic_year_id'], t['branch_id'], t['semester_id'], t['id']))
        db.get_db().commit()
    _uid, other = _hod(app, 'HOD2')
    book = _book({'CSE': [('T1', '9005', '26A009'), ('T2', '9005', '26A010')]})
    for action in ('check', 'import'):
        r = _send(other, book, action=action)
        assert r.status_code == 403 and b'belongs to another HOD' in r.data
    assert _count(app, 'enrollments') == 2 and _count(app, 'timetables') == 1


def test_ownership_is_rechecked_inside_the_import_transaction(app, monkeypatch):
    from feedback_system import hod
    first, first_client = _hod(app)
    assert _send(first_client, _book(CSE)).status_code == 200
    with app.app_context():
        t = db.query('SELECT * FROM timetables', one=True)
        db.execute(
            """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                   semester_id, timetable_id) VALUES(?,?,?,?,?)""",
            (first, t['academic_year_id'], t['branch_id'], t['semester_id'], t['id']))
        db.get_db().commit()
    _uid, other = _hod(app, 'HOD2')
    monkeypatch.setattr(hod, '_import_scope_problems', lambda *a: [])   # simulate a race
    r = _send(other, _book({'CSE': [('T1', '9005', '26A009')]}))
    assert r.status_code == 422 and b'belongs to another HOD' in r.data
    assert _count(app, 'enrollments') == 2 and _count(app, 'timetable_imports') == 1


def test_only_hods_and_csrf_is_required(app):
    assert app.test_client().get('/hod/import').status_code == 302
    admin = app.test_client()
    login(admin, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    assert admin.get('/hod/import').status_code == 403
    _uid, client = _hod(app)
    r = client.post('/hod/import', data={'action': 'import', 'semester': '4',
                                         'academic_year': YEAR,
                                         'workbook': (io.BytesIO(_book(CSE)), 's.xlsx')})
    assert r.status_code in (400, 403)
    assert _count(app, 'timetables') == 0


def test_empty_extra_sheet_cannot_create_a_department(app):
    _uid, client = _hod(app)
    r = _send(client, _book(dict(CSE, ZZZ=[])))
    assert r.status_code == 403
    assert _count(app, 'branches') == 2 and _count(app, 'timetables') == 0


def test_students_of_another_department_are_refused(app):
    _e, ece = _hod(app, 'HODE', 'ECE')
    assert _send(ece, _book({'ECE': [('T1', '9002', '26E001')]}), semester='3').status_code == 200
    _uid, client = _hod(app)
    r = _send(client, _book({'CSE': [('T1', '9001', '26E001')]}))
    assert r.status_code == 403 and b'belong to another department' in r.data
    assert _count(app, 'enrollments') == 1


def test_unexpected_errors_do_not_leak_details(app, monkeypatch):
    from feedback_system import import_data
    _uid, client = _hod(app)

    def boom(*_a, **_k):
        raise RuntimeError('secret_table constraint')
    monkeypatch.setattr(import_data, 'import_timetable', boom)
    r = _send(client, _book(CSE))
    assert r.status_code == 500 and b'secret_table' not in r.data
    assert _count(app, 'timetable_imports') == 0


def test_check_result_sits_in_replaceable_area_and_page_auto_checks(app):
    """The page checks a picked file by itself and keeps it, so Import needs no re-choosing."""
    _uid, client = _hod(app)
    page = client.get('/hod/import').data.decode()
    assert 'id="check-area"' in page and "addEventListener('change', runCheck)" in page
    r = _send(client, _book(CSE), action='check')
    body = r.data.decode()
    # the fetch-based check reads this block out of the normal response
    assert 'id="check-area"' in body and 'nothing saved yet' in body
    assert _count(app, 'timetables') == 0
    bad = _send(client, _book({'ECE': [('T1', '9001', '26E001')]}), action='check').data.decode()
    assert 'id="check-area"' in bad and 'Cannot import this file' in bad
    assert 'table class="data"' not in bad.split('id="check-area"')[1].split('id="import-form"')[0]


def test_continue_archived_class(app):
    from feedback_system import semester_lifecycle as lc
    _, client = _hod(app)
    assert _send(client, _book(CSE), semester='1').status_code == 200
    with app.app_context():
        conn = db.get_db()
        source = lc.list_terms(conn)[0]['token']

    def advance(rows, year=YEAR, action='import'):
        return client.post('/hod/import', data={
            '_csrf': token_from(client, '/hod/import'), 'action': action,
            'promote_from': source, 'semester': '2', 'academic_year': year,
            'workbook': (io.BytesIO(_book({'CSE': rows}, 'C2')), 'second.xlsx')})

    rows = [('T1', '9002', '26A001'), ('T1', '9002', '26A002')]
    assert advance(rows).status_code == 422
    with app.app_context():
        lc.archive_terms(db.get_db(), [source], None, 'done', True)
    page = client.get('/hod/import').data
    assert b'Continue a B.Tech batch' in page and b'promote_from' in page
    assert b'data-sem="2" data-year="2026-27"' in page
    assert b'name="semester"' in page and b'name="academic_year"' in page
    assert b'name="workbook"' in page and b'Archived' in page
    assert advance(rows, '2027-28').status_code == 422
    assert b'1 missing' in advance(rows[:1], action='check').data
    assert advance(rows[:1]).status_code == 422
    assert _count(app, 'enrollments') == 2
    assert advance(rows, action='check').status_code == 200
    response = advance(rows)
    assert response.status_code == 200 and b'Import complete' in response.data
    assert b'data-sem="2"' not in response.data
    with app.app_context():
        assert len(db.query('SELECT student_user_id FROM enrollments '
                            'GROUP BY student_user_id HAVING COUNT(*)=2')) == 2
        assert lc.is_term_archived(db.get_db(), *lc.parse_term(source))
        assert db.query("SELECT id FROM users WHERE emp_code='9002'")
        assert {r['subject_code'] for r in db.query('SELECT subject_code FROM class_sessions')} == {'C1', 'C2'}


def test_progression_ends_after_fourth_year():
    from feedback_system.hod import _next_term
    for n in range(1, 8):
        assert _next_term(n, '2027-28') == (n + 1, '2027-28' if n % 2 else '2028-29')
    assert _next_term(8, '2027-28') is None


def test_student_fresh_phase_after_promotion(app):
    from feedback_system import semester_lifecycle as lc, services
    from test_semester_lifecycle import answer, make_form, session_of, admin_user
    from helpers import login_student
    _, client = _hod(app)
    _send(client, _book(CSE), semester='1')
    student = app.test_client()
    login_student(student, '26A001')
    for n, year, label in [(1, YEAR, 'Semester 1'), (2, YEAR, 'Semester II (1-2)'),
                           (3, '2027-28', 'Semester III (2-1)'), (4, '2027-28', 'Semester IV (2-2)')]:
        if n > 1:
            response = client.post('/hod/import', data={
                '_csrf': token_from(client, '/hod/import'), 'action': 'import',
                'promote_from': source, 'semester': str(n), 'academic_year': year,
                'workbook': (io.BytesIO(_book(CSE, f'C{n}')), 'next.xlsx')})
            assert b'Import complete' in response.data
        sid = session_of(app, n, year, '9001')
        fid = make_form(app, sid, title=f'Semester {n} Phase 1')
        html = student.get('/student/').get_data(as_text=True)
        assert label in html and f'Academic year {year}' in html
        assert 'Give Phase 1 feedback' in html
        assert '<div class="num">0</div><div class="lbl">Submitted</div>' in html
        assert '<div class="num">1</div><div class="lbl">Pending</div>' in html
        assert 'aria-label="0 of 1 submitted"' in student.get('/student/progress').text
        if n > 1:
            assert 'Batch 2026–2030' in html
        answer(app, sid, fid, '26A001')
        assert b'Give Phase 1 feedback' not in student.get('/student/').data
        assert 'aria-label="1 of 1 submitted"' in student.get('/student/progress').text
        with app.app_context():
            services.set_form_status(fid, 'closed', admin_user(app)['id'])
            conn = db.get_db()
            source = next(t['token'] for t in lc.list_terms(conn) if t['semester'] == n)
            lc.archive_terms(conn, [source], None, 'done', True)
        assert b'Awaiting next timetable' in student.get('/student/').data
        assert 'aria-label="0 of 0 submitted"' in student.get('/student/progress').text
        assert _count(app, 'submissions') == n


@pytest.mark.parametrize('semester', [7, 8])
def test_graduation_requires_final_semester(app, semester):
    from feedback_system import semester_lifecycle as lc
    _, client = _hod(app)
    _send(client, _book(CSE), semester=str(semester))
    with app.app_context():
        conn = db.get_db()
        source = lc.list_terms(conn)[0]['token']
        if semester == 7:
            with pytest.raises(lc.LifecycleError):
                lc.archive_terms(conn, [source], None, 'done', True, graduate=True)
            return
        lc.archive_terms(conn, [source], None, 'done', True, graduate=True)
        assert lc.list_terms(conn)[0]['graduated']
        lc.restore_term(conn, source, None, 'restore for correction')
        assert not lc.list_terms(conn)[0]['graduated']


@pytest.mark.parametrize('state', ['open', 'closed', 'expired'])
def test_late_registration_only_extends_open_feedback(app, monkeypatch, state):
    from feedback_system import mailer, feedback_categories as fc
    from test_semester_lifecycle import answer, make_form, session_of

    sent = []
    monkeypatch.delenv('MAIL_USER', raising=False)
    monkeypatch.setattr(mailer, 'send_email',
                        lambda to, *args, **kwargs: sent.append(to) or True)
    _, client = _hod(app)
    assert b'Import complete' in _send(client, _book(CSE)).data
    sid = session_of(app, 4, YEAR, '9001')
    fid = make_form(app, sid, status='closed' if state == 'closed' else 'open')
    with app.app_context():
        assert fc.has_snapshot(fid)
        if state == 'expired':
            db.execute("UPDATE feedback_forms SET deadline_at='2000-01-01T00:00:00' WHERE id=?", (fid,))
    sent.clear()
    updated = _book({'CSE': CSE['CSE'] + [('T1', '9001', '26A003'), ('T2', '9002', '26A004')]})
    assert _send(client, updated, action='preview').status_code == 200
    assert not sent
    result = _send(client, updated)
    assert b'Import complete' in result.data
    with app.app_context():
        uid = db.query("SELECT id FROM users WHERE roll='26A003'", one=True)['id']
        assert fc.student_in_snapshot(uid, fid) == (state == 'open')
        assert db.query('SELECT eligible_count_at_publish AS n FROM feedback_forms WHERE id=?',
                        (fid,), one=True)['n'] == (3 if state == 'open' else 2)
    if state == 'open':
        assert len(sent) == 1 and sent[0].upper().startswith('26A003@')
        assert b'Opening emails sent: 1' in result.data
        answer(app, sid, fid, '26A003')
        assert _count(app, 'submissions') == 1
    else:
        assert not sent
    assert _send(client, updated).status_code == 409
    assert len(sent) == (1 if state == 'open' else 0)


def test_existing_student_gets_new_subject_without_repeat_phase_mail(app, monkeypatch):
    from feedback_system import feedback_categories as fc, form_open_mail, mailer
    from test_semester_lifecycle import make_form, session_of

    sent = []
    monkeypatch.delenv('MAIL_USER', raising=False)
    monkeypatch.setattr(mailer, 'send_email', lambda to, *a, **kw: sent.append(to) or True)
    _, client = _hod(app)
    _send(client, _book(CSE))
    _send(client, _book({'CSE': [('T1', '9002', '26A001')]}, 'C2'))
    first = make_form(app, session_of(app, 4, YEAR, '9001'))
    second = make_form(app, session_of(app, 4, YEAR, '9002'))
    with app.test_request_context('/'):
        assert form_open_mail.notify_opened([first])['sent'] == 2
    sent.clear()
    result = _send(client, _book({'CSE': [('T1', '9002', '26A001'),
                                           ('T1', '9002', '26A002')]}, 'C2'))
    assert b'Import complete' in result.data
    with app.app_context():
        uid = db.query("SELECT id FROM users WHERE roll='26A002'", one=True)['id']
        assert fc.student_in_snapshot(uid, second)
        assert fc.student_in_snapshot(uid, first)
    assert not sent


def test_closed_phase_roster_after_late_import(app):
    from feedback_system import dean, hod, services
    from test_semester_lifecycle import answer, make_form, session_of, admin_user

    owner, client = _hod(app)
    rows = [('T1', '9001', f'26A{i:03d}') for i in range(1, 108)]
    assert b'Import complete' in _send(client, _book({'CSE': rows[:106]})).data
    sid = session_of(app, 4, YEAR, '9001')
    first = make_form(app, sid, title='Phase 1')
    for roll in ('26A001', '26A002'):
        answer(app, sid, first, roll)
    with app.app_context():
        services.set_form_status(first, 'closed', admin_user(app)['id'])
    assert b'Import complete' in _send(client, _book({'CSE': rows})).data
    second = make_form(app, sid, title='Phase 2', phase='phase2')
    with app.test_request_context():
        user = db.query('SELECT * FROM users WHERE id=?', (owner,), one=True)
        branches = [dict(db.query("SELECT * FROM branches WHERE code='CSE'", one=True))]
        progress = hod._department_progress(user, branches, None, None, phase='phase1')
        bar = progress['chart'][0]
        assert (bar['eligible'], bar['submitted'], bar['pending'], bar['pct']) == (106, 2, 104, 1.9)
        data = dean._dashboard_data({'id': 0}, branches, None, None, first)
        assert (data['eligible'], data['submitted'], data['pending']) == (106, 2, 104)
        assert services.eligible_counts_for_forms([first, second]) == {first: 106, second: 107}
        assert len(services.eligible_student_ids_for_form(first)) == 106
        assert len(services.eligible_students_for_form(first)) == 106
        assert len(services.not_submitted_students_for_form(first)) == 104
        assert '26A107' not in {r['roll'] for r in services.not_submitted_rolls(first)}
        assert '26A107' in {r['roll'] for r in services.not_submitted_rolls(second)}


def test_hod_deletes_stuck_import_and_admin_assigns_term(app):
    uid, hod = _hod(app)
    data = _book({'CSE': [('T1', 'E1', 'R1')]})
    assert _send(hod, data).status_code == 200
    with app.app_context():
        conn = db.get_db()
        iid = conn.execute('SELECT id FROM timetable_imports').fetchone()[0]
        conn.execute("UPDATE timetable_imports SET status='importing', started_ts=started_ts-7200")
        conn.commit()
    assert b'Delete unfinished import' in hod.get('/hod/import').data
    hod.post(f'/hod/import/clear-stuck/{iid}', data={'_csrf': token_from(hod, '/hod/import')})
    assert _count(app, 'timetable_imports') == 0
    assert _send(hod, data).status_code == 200                # can be imported again

    with app.app_context():
        conn = db.get_db()
        first = conn.execute('SELECT id FROM timetables').fetchone()[0]
        # The HOD works from assignments (semester 4); semester 6 arrives unassigned.
        conn.execute("""INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                          semester_id, timetable_id)
                        SELECT ?, academic_year_id, branch_id, semester_id, id
                        FROM timetables WHERE id=?""", (uid, first))
        sem6 = conn.execute('SELECT id FROM semesters WHERE number=6').fetchone()[0]
        conn.execute("""INSERT INTO timetables(branch_id, semester_id, academic_year_id, code, name)
                        SELECT branch_id, ?, academic_year_id, 'T6', 'T6' FROM timetables""", (sem6,))
        conn.commit()
        new = conn.execute("SELECT academic_year_id, branch_id, semester_id, id "
                           "FROM timetables WHERE code='T6'").fetchone()
        key = f'{new[0]}:{new[1]}:{new[2]}'
    admin = app.test_client()
    assert login(admin, '/admin/login',
                 {'email': 'admin@college.edu', 'password': 'admin123'}).status_code == 302
    assert b'Assign to HOD' in admin.get('/admin/import').data
    admin.post('/admin/import/assign-hod', data={
        '_csrf': token_from(admin, '/admin/import'), 'term': key, 'hod_id': uid})
    with app.app_context():
        ids = {r[0] for r in db.get_db().execute(
            'SELECT timetable_id FROM hod_allocations WHERE hod_user_id=?', (uid,)).fetchall()}
    assert ids == {first, new[3]}
    assert b'Assign to HOD' not in admin.get('/admin/import').data
