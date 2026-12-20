"""Dean -> HOD scoping, synthetic data only (no timetable workbook needed).

Two HODs share ONE department and semester but own different timetables.
Each Dashboard "View" link must open exactly that HOD's teachers, the score-band
cards must name the right HOD, and records outside the Dean's scope must stay
inaccessible.  A third HOD/department belongs to another Dean.
"""
from helpers import performance_url
import os
import re
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password
from helpers import get_csrf, login

SCALE = [('Excellent', 5), ('Very Good', 4), ('Good', 3), ('Average', 2), ('Poor', 1)]


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-deanhod-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-dean-hod',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
        'LOGIN_MAX_ATTEMPTS': 50,
    })


def _user(role, code, name=None):
    db_module.execute(
        """INSERT INTO users(role, username, emp_code, roll, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,?,1,1)""",
        (role, code, code, code if role == 'student' else None, name or code,
         f'{code.lower()}@t.edu', hash_password('pass12345')))
    return db_module.query('SELECT id FROM users WHERE username=?', (code,), one=True)['id']


def _form(branch, ay, sem, tt, teacher, students, rating, subj):
    sid = db_module.insert_id(
        """INSERT INTO class_sessions(timetable_id, subject_code, subject_name,
               teacher_user_id, period_no) VALUES(?,?,?,?,?)""",
        (tt, subj, f'Subject {subj}', teacher, 1))
    fid = db_module.insert_id(
        """INSERT INTO feedback_forms(title, academic_year_id, semester_id, branch_id,
               timetable_id, session_id, status, snapshot_subject_code, snapshot_subject_name,
               category) VALUES(?,?,?,?,?,?, 'open', ?, ?, 'main')""",
        (f'Form {subj}', ay, sem, branch, tt, sid, subj, f'Subject {subj}'))
    db_module.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid, sid))
    qid = db_module.insert_id(
        "INSERT INTO form_questions(form_id, position, text, qtype) VALUES(?,?,?,'rating')",
        (fid, 1, 'Q1'))
    opt = {}
    for k, (label, val) in enumerate(SCALE):
        opt[label] = db_module.insert_id(
            'INSERT INTO question_options(question_id, position, label, value) VALUES(?,?,?,?)',
            (qid, k, label, val))
    for stu in students:
        db_module.execute(
            'INSERT INTO session_students(session_id, student_user_id) VALUES(?,?)', (sid, stu))
        sub = db_module.insert_id(
            'INSERT INTO submissions(form_id, session_id, student_user_id) VALUES(?,?,?)',
            (fid, sid, stu))
        db_module.execute(
            'INSERT INTO answers(submission_id, question_id, option_id) VALUES(?,?,?)',
            (sub, qid, opt[rating]))
    return fid


@pytest.fixture(scope='module')
def world(app):
    with app.app_context():
        db_module.execute("INSERT INTO academic_years(name, is_active) VALUES('2026-27', 1)")
        ay = db_module.query("SELECT id FROM academic_years WHERE name='2026-27'", one=True)['id']
        db_module.execute("INSERT INTO semesters(number, label) VALUES(3, 'Semester 3')")
        sem = db_module.query('SELECT id FROM semesters WHERE number=3', one=True)['id']
        w = {'ay': ay, 'sem': sem}
        for code in ('CSE', 'MECH'):
            db_module.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code + ' Dept'))
            w[code] = db_module.query('SELECT id FROM branches WHERE code=?', (code,), one=True)['id']
        tt = {}
        for code, br in (('CSE-A', 'CSE'), ('CSE-B', 'CSE'), ('MECH-A', 'MECH')):
            tt[code] = db_module.insert_id(
                'INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)',
                (w[br], sem, code, code))
        w['tt'] = tt
        studs = [_user('student', f'ST{i}') for i in range(3)]
        # teachers: two on CSE-A (HOD A), three on CSE-B (HOD B), one on MECH (other Dean)
        w['teachers'] = {}
        plan = [('TA1', 'CSE', 'CSE-A', 'Excellent'), ('TA2', 'CSE', 'CSE-A', 'Good'),
                ('TB1', 'CSE', 'CSE-B', 'Excellent'), ('TB2', 'CSE', 'CSE-B', 'Average'),
                ('TB3', 'CSE', 'CSE-B', 'Very Good'), ('TM1', 'MECH', 'MECH-A', 'Excellent')]
        w['forms'] = {}
        for code, br, tcode, rating in plan:
            tid = _user('teacher', code, f'Teacher {code}')
            w['teachers'][code] = tid
            w['forms'][code] = _form(w[br], ay, sem, tt[tcode], tid, studs, rating, f'S-{code}')
        w['hodA'] = _user('hod', 'HODA', 'Dr. Alpha')
        w['hodB'] = _user('hod', 'HODB', 'Dr. Beta')
        w['hodM'] = _user('hod', 'HODM', 'Dr. Mech')
        for hid, br, t in ((w['hodA'], 'CSE', 'CSE-A'), (w['hodB'], 'CSE', 'CSE-B'),
                           (w['hodM'], 'MECH', 'MECH-A')):
            db_module.execute(
                """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                       semester_id, timetable_id) VALUES(?,?,?,?,?)""",
                (hid, ay, w[br], sem, tt[t]))
        w['dean'] = _user('dean', 'DEAN1', 'Dean One')
        w['dean2'] = _user('dean', 'DEAN2', 'Dean Two')
        for hid in (w['hodA'], w['hodB']):
            db_module.execute(
                'INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES(?,?)',
                (w['dean'], hid))
        db_module.execute(
            'INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES(?,?)',
            (w['dean2'], w['hodM']))
        return w


def _login(app, code):
    c = app.test_client()
    assert login(c, '/dean/login', {'emp_code': code, 'password': 'pass12345'}).status_code == 302
    return c


def _teacher_ids_in(html):
    return set(map(int, re.findall(r'/dean/performance/faculty/(\d+)', html)))


def _view_links(html):
    return re.findall(r'href="(/dean/performance\?[^"]*)"[^>]*>\s*View', html)


def test_dashboard_has_one_view_link_per_hod_with_teachers_anchor(app, world):
    c = _login(app, 'DEAN1')
    html = c.get('/dean/').get_data(as_text=True)
    links = [h.replace('&amp;', '&') for h in _view_links(html)]
    assert len(links) == 2
    for link in links:
        assert link.endswith('#teachers')
        assert f"branch_id={world['CSE']}" in link
    assert {int(re.search(r'hod_id=(\d+)', l).group(1)) for l in links} \
        == {world['hodA'], world['hodB']}


def _teachers_across_bands(client, url):
    from feedback_system.hod import SCORE_BANDS
    ids = set()
    for key, *_ in SCORE_BANDS:
        ids.update(_teacher_ids_in(client.get(url + '&band=' + key).text))
    return ids


def test_only_selected_hods_teachers_appear_after_selecting_bands(app, world):
    c = _login(app, 'DEAN1')
    t = world['teachers']
    expect = {world['hodA']: {t['TA1'], t['TA2']},
              world['hodB']: {t['TB1'], t['TB2'], t['TB3']}}
    for hid in expect:
        page = c.get(performance_url(hod_id=hid, branch_id=world['CSE']))
        assert page.status_code == 200
        body = page.get_data(as_text=True)
        assert 'id="teachers"' in body                       # anchor target exists
        assert not _teacher_ids_in(body)
        assert _teachers_across_bands(c, page.request.full_path) == expect[hid]
        assert t['TM1'] not in _teacher_ids_in(body)         # other Dean's teacher


def test_score_band_cards_name_the_correct_hod(app, world):
    c = _login(app, 'DEAN1')
    t = world['teachers']
    seen = {}
    from feedback_system.hod import SCORE_BANDS
    for key, *_ in SCORE_BANDS:
        body = c.get(performance_url(branch_id=world['CSE'], band=key)).get_data(as_text=True)
        # split into cards and read teacher + HOD line of each
        for card in body.split('class="band-card"')[1:]:
            tid = int(re.search(r'/dean/performance/faculty/(\d+)', card).group(1))
            hod = re.search(r'HOD: <strong>([^<]*)</strong>', card).group(1)
            seen[tid] = hod
    assert seen == {t['TA1']: 'Dr. Alpha', t['TA2']: 'Dr. Alpha',
                    t['TB1']: 'Dr. Beta', t['TB2']: 'Dr. Beta', t['TB3']: 'Dr. Beta'}


def test_band_cards_respect_the_hod_filter(app, world):
    c = _login(app, 'DEAN1')
    t = world['teachers']
    from feedback_system.hod import SCORE_BANDS
    ids = set()
    for key, *_ in SCORE_BANDS:
        body = c.get(performance_url(hod_id=world['hodB'], band=key)).get_data(as_text=True)
        ids |= _teacher_ids_in(body)
    assert ids == {t['TB1'], t['TB2'], t['TB3']}


def test_publication_page_has_no_summary_or_requirements(app, world):
    c = _login(app, 'DEAN1')
    for suffix in ('', '?hod_id=invalid', f"?hod_id={world['hodM']}"):
        page = c.get('/dean/publication' + suffix).get_data(as_text=True)
        assert 'Select HOD' in page and 'Dr. Mech' not in page
        assert 'Department publication summary' not in page
        assert 'dz-pub-heading' not in page and 'Feedback requirements' not in page
    for hid in (world['hodA'], world['hodB']):
        html = c.get(f'/dean/publication?hod_id={hid}').get_data(as_text=True)
        assert 'dz-pub-heading' in html                              # the publish cards stay
        # the summary table (and its View links) and the requirements card are gone
        assert 'Department publication summary' not in html and 'Feedback requirements' not in html
        assert _view_links(html) == []


def test_out_of_scope_records_are_not_reachable(app, world):
    c = _login(app, 'DEAN1')
    t = world['teachers']
    # a department outside the Dean's scope is ignored: result shows only own scope
    body = c.get(f"/dean/performance?branch_id={world['MECH']}").get_data(as_text=True)
    assert t['TM1'] not in _teacher_ids_in(body)
    # a HOD that belongs to another Dean is ignored too (no leak, no error)
    body = c.get(f"/dean/performance?hod_id={world['hodM']}").get_data(as_text=True)
    assert t['TM1'] not in _teacher_ids_in(body)
    # the other Dean's teacher shows no results for this Dean
    detail = c.get(f"/dean/performance/faculty/{t['TM1']}")
    assert detail.status_code in (200, 403, 404)
    assert 'Subject S-TM1' not in detail.get_data(as_text=True)
    # the other Dean sees only the MECH teacher
    c2 = _login(app, 'DEAN2')
    assert _teachers_across_bands(c2, performance_url()) == {t['TM1']}


def test_non_dean_roles_are_refused(app, world):
    c = app.test_client()
    assert c.get('/dean/performance', follow_redirects=False).status_code in (302, 401, 403)
    hod = app.test_client()
    login(hod, '/hod/login', {'emp_code': 'HODA', 'password': 'pass12345'})
    assert hod.get('/dean/performance').status_code in (302, 401, 403)
    assert hod.get('/dean/student-complaints').status_code in (302, 401, 403)


def test_phase_publications_are_independent_and_gate_hod_results(app, world):
    from feedback_system.hod_release import released_phase_map

    phase1_form = world['forms']['TA1']
    phase2_form = world['forms']['TA2']
    with app.app_context():
        db_module.execute('DELETE FROM dean_hod_semester_releases WHERE branch_id=?',
                          (world['CSE'],))
        db_module.execute('DELETE FROM dean_hod_releases WHERE branch_id=?',
                          (world['CSE'],))
        db_module.execute("UPDATE feedback_forms SET status='closed', phase='phase1' WHERE id=?",
                          (phase1_form,))
        db_module.execute("UPDATE feedback_forms SET status='closed', phase='phase2' WHERE id=?",
                          (phase2_form,))

    dean = _login(app, 'DEAN1')
    publication = dean.get(f"/dean/publication?hod_id={world['hodA']}")
    assert 'Publish Phase 1' in publication.get_data(as_text=True)
    assert 'Publish Phase 2' in publication.get_data(as_text=True)
    csrf = get_csrf(publication.get_data(as_text=True))
    publish1 = dean.post(
        f"/dean/publication/{world['CSE']}/phase1/semester/3/release", data={'_csrf': csrf})
    assert publish1.status_code == 302
    with app.app_context():
        assert released_phase_map()[world['CSE']] == {'phase1@3'}

    hod = app.test_client()
    assert login(hod, '/hod/login', {
        'emp_code': 'HODA', 'password': 'pass12345'}).status_code == 302
    results = hod.get(f"/hod/results?tab=main&branch_id={world['CSE']}")
    body = results.get_data(as_text=True)
    assert results.status_code == 200
    assert f"/hod/results/{phase1_form}/detail" in body
    assert f"/hod/results/{phase2_form}/detail" not in body
    assert hod.get(f'/hod/results/{phase2_form}/detail').status_code == 403
    assert 'CSE (Phase 2)' in hod.get('/hod/').get_data(as_text=True)
    performance = hod.get(f"/hod/performance?branch_id={world['CSE']}")
    performance_rows = (
        performance.get_data(as_text=True).split('<tbody>', 1)[1].split('</tbody>', 1)[0])
    assert 'Teacher TA1' in performance_rows
    assert 'Teacher TA2' not in performance_rows

    publish2 = dean.post(
        f"/dean/publication/{world['CSE']}/phase2/semester/3/release", data={'_csrf': csrf})
    assert publish2.status_code == 302
    results = hod.get(f"/hod/results?tab=main&branch_id={world['CSE']}")
    assert f"/hod/results/{phase1_form}/detail" in results.get_data(as_text=True)
    assert f"/hod/results/{phase2_form}/detail" in results.get_data(as_text=True)

    unpublish1 = dean.post(
        f"/dean/publication/{world['CSE']}/phase1/semester/3/unrelease", data={'_csrf': csrf})
    assert unpublish1.status_code == 302
    results = hod.get(f"/hod/results?tab=main&branch_id={world['CSE']}")
    body = results.get_data(as_text=True)
    assert f"/hod/results/{phase1_form}/detail" not in body
    assert f"/hod/results/{phase2_form}/detail" in body
    assert hod.get(f'/hod/results/{phase1_form}/detail').status_code == 403
    assert 'CSE (Phase 1)' in hod.get('/hod/').get_data(as_text=True)
    performance = hod.get(f"/hod/performance?branch_id={world['CSE']}")
    performance_rows = (
        performance.get_data(as_text=True).split('<tbody>', 1)[1].split('</tbody>', 1)[0])
    assert 'Teacher TA1' not in performance_rows
    assert 'Teacher TA2' in performance_rows

    with app.app_context():
        db_module.execute('DELETE FROM dean_hod_semester_releases WHERE branch_id=?',
                          (world['CSE'],))
        db_module.execute("UPDATE feedback_forms SET status='open', phase=NULL WHERE id IN (?,?)",
                          (phase1_form, phase2_form))


def test_publishing_phase_emails_its_hods_once(app, world, monkeypatch):
    from feedback_system import mailer
    import segno

    sent = []
    qr_targets = []
    make_qr = segno.make

    def record_qr_target(value, *args, **kwargs):
        qr_targets.append(value)
        return make_qr(value, *args, **kwargs)

    monkeypatch.setattr(segno, 'make', record_qr_target)
    monkeypatch.setattr(
        mailer, 'send_email',
        lambda to, subject, text, html=None, attachments=None, inline_images=None: sent.append(
            {'to': to, 'subject': subject, 'text': text, 'html': html,
             'inline_images': inline_images}) or True)
    with app.app_context():
        db_module.execute(
            'DELETE FROM dean_hod_semester_releases WHERE branch_id=?', (world['CSE'],))

        db_module.execute("UPDATE feedback_forms SET status='closed', phase='phase1' WHERE id=?",
                          (world['forms']['TA1'],))

    dean = _login(app, 'DEAN1')
    publication = dean.get(f"/dean/publication?hod_id={world['hodA']}")
    csrf = get_csrf(publication.get_data(as_text=True))
    path = f"/dean/publication/{world['CSE']}/phase1/semester/3/release"
    first = dean.post(path, data={'_csrf': csrf}, follow_redirects=True)

    assert first.status_code == 200
    assert {message['to'] for message in sent} == {'hoda@t.edu', 'hodb@t.edu'}
    assert all('Phase 1' in message['subject'] for message in sent)
    assert all(f'/hod/results?branch_id={world["CSE"]}' in message['text']
               for message in sent)
    assert all('Dean One' in message['html'] for message in sent)
    assert all('dean1@t.edu' in message['html'] for message in sent)
    assert all('Dean-Student Activities' in message['html'] for message in sent)
    assert all('Dr. D. Kishore' not in message['html'] for message in sent)
    assert all('src="cid:website-qr"' in message['html'] for message in sent)
    assert all('href="https://www.adityauniversity.in"' in message['html']
               for message in sent)
    assert all('src="cid:aditya-accreditations"' in message['html']
               for message in sent)
    assert all([image[0] for image in message['inline_images']] ==
               ['website-qr', 'aditya-university-logo', 'aditya-accreditations']
               for message in sent)
    assert qr_targets == ['https://www.adityauniversity.in']
    assert 'Automatic result notice emailed to 2 HOD(s).' in first.get_data(as_text=True)

    repeated = dean.post(path, data={'_csrf': csrf}, follow_redirects=True)
    assert 'already published' in repeated.get_data(as_text=True)
    assert len(sent) == 2
    with app.app_context():
        db_module.execute("UPDATE feedback_forms SET status='open', phase=NULL WHERE id=?",
                          (world['forms']['TA1'],))
        db_module.execute(
            'DELETE FROM dean_hod_semester_releases WHERE branch_id=?', (world['CSE'],))


def test_phase_release_reports_hod_email_failure(app, world, monkeypatch):
    from feedback_system import mailer

    sent = []

    def fake_send(to, subject, text, html=None, attachments=None, inline_images=None):
        if to == 'hoda@t.edu':
            return False
        sent.append(to)
        return True

    monkeypatch.setattr(mailer, 'send_email', fake_send)
    with app.app_context():
        db_module.execute(
            'DELETE FROM dean_hod_semester_releases WHERE branch_id=?', (world['CSE'],))

        db_module.execute("UPDATE feedback_forms SET status='closed', phase='phase2' WHERE id=?",
                          (world['forms']['TA1'],))

    dean = _login(app, 'DEAN1')
    publication = dean.get(f"/dean/publication?hod_id={world['hodA']}")
    csrf = get_csrf(publication.get_data(as_text=True))
    response = dean.post(
        f"/dean/publication/{world['CSE']}/phase2/semester/3/release",
        data={'_csrf': csrf}, follow_redirects=True)

    assert response.status_code == 200
    assert sent == ['hodb@t.edu']
    assert 'Could not email these HODs' in response.get_data(as_text=True)
    with app.app_context():

        db_module.execute("UPDATE feedback_forms SET status='open', phase=NULL WHERE id=?",
                          (world['forms']['TA1'],))
        assert db_module.query(
            'SELECT 1 FROM dean_hod_semester_releases WHERE branch_id=? AND phase=?',
            (world['CSE'], 'phase2'), one=True)
        db_module.execute(
            'DELETE FROM dean_hod_semester_releases WHERE branch_id=?', (world['CSE'],))


@pytest.mark.parametrize('path', ['/dean/', '/dean/performance', '/dean/comparison',
                                  '/dean/actions', '/dean/publication', '/dean/hods',
                                  '/dean/analytics', '/dean/historical'])
def test_dean_nav_omits_quick_actions_on_all_eight_pages(app, world, path):
    c = _login(app, 'DEAN1')
    body = c.get(path).get_data(as_text=True)
    nav = body.split('id="portal-navigation"', 1)[1].split('</nav>', 1)[0]
    for route in ('performance', 'teacher-reports', 'publication', 'student-complaints'):
        assert f'href="/dean/{route}"' not in nav
    for route in ('', 'comparison', 'actions', 'hods'):
        assert f'href="/dean/{route}"' in nav
    assert 'id="btnDarkMode"' in body and 'btnLargeText' in body
    assert 'Logout' in body and 'Security' in body and 'Profile' in body


def test_review_request_goes_to_the_hod_who_owns_the_timetable(app, world):
    """Bulk 'review request' must create the action for the right HOD, even though
    both HODs cover the same department and semester."""
    c = _login(app, 'DEAN1')
    t = world['teachers']
    page = c.get(f"/dean/actions/bulk?branch_id={world['CSE']}").get_data(as_text=True)
    tok = get_csrf(page)
    picks = [f"{t['TA1']}:{world['forms']['TA1']}", f"{t['TB1']}:{world['forms']['TB1']}"]
    r = c.post('/dean/actions/bulk/create', data={
        '_csrf': tok, 'branch_id': world['CSE'], 'band': '', 'pick': picks,
        'message': 'Please review {name} {score}', 'priority': 'high'})
    assert r.status_code == 302
    with app.app_context():
        owner = {row['teacher_user_id']: row['owner_user_id'] for row in db_module.query(
            'SELECT teacher_user_id, owner_user_id FROM improvement_actions '
            'WHERE teacher_user_id IS NOT NULL')}
    assert owner[t['TA1']] == world['hodA']
    assert owner[t['TB1']] == world['hodB']


def test_performance_links_to_review_requests(app, world):
    c = _login(app, 'DEAN1')
    from feedback_system.hod import SCORE_BANDS
    key = SCORE_BANDS[-1][0]
    body = c.get(performance_url(branch_id=world['CSE'], band=key)).get_data(as_text=True)
    assert '/dean/actions/bulk?' in body and f'band={key}' in body


def test_same_department_and_semester_rows_are_told_apart(app, world):
    c = _login(app, 'DEAN1')
    html = c.get('/dean/').get_data(as_text=True)
    assert 'CSE · Sem 3 · CSE-A' in html and 'CSE · Sem 3 · CSE-B' in html


def test_overview_prefills_quick_action_filters(app, world, monkeypatch):
    # The report download filter only appears when closed reports exist.
    monkeypatch.setattr("feedback_system.dean._report_teachers", lambda user: [
        dict(id=1, name="Test Teacher", emp_code="T1", forms=1, dept="CSE")])
    c = _login(app, 'DEAN1')
    token = get_csrf(c.get('/dean/').get_data(as_text=True))
    picks = dict(hod_id=world['hodA'], branch_id=world['CSE'], semester_id=world['sem'])
    html = c.post('/dean/department', data=dict(_csrf=token, **picks),
                  follow_redirects=True).get_data(as_text=True)
    nav = re.search(r'<nav class="dd-shortcuts"[^>]*>(.*?)</nav>', html, re.S)[1]
    expected = {
        'performance': picks,
        'teacher-reports': dict(branch_id=world['CSE']),
        'publication': dict(hod_id=world['hodA']),
        'student-complaints': dict(department=world['CSE'], semester=world['sem']),
    }
    for path, fields in expected.items():
        link = re.search(rf'href="(/dean/{path}[^"]*)"', nav)[1].replace('&amp;', '&')
        response = c.get(link)
        assert response.status_code == 200
        for name, value in fields.items():
            options = re.search(rf'<select[^>]*name="{name}"[^>]*>(.*?)</select>',
                                response.get_data(as_text=True), re.S)[1]
            assert f'value="{value}" selected' in options, (path, name, options)


def test_comparison_hod_options_and_results(app, world, monkeypatch):
    from feedback_system import analytics, scoring
    c = _login(app, 'DEAN1')
    path = '/dean/comparison'
    for owner, table in [('hodA', 'CSE-A'), ('hodB', 'CSE-B')]:
        r = c.get(path, query_string={'options_only': 1, 'hod_id': world[owner]})
        assert r.status_code == 200
        assert [b['code'] for b in r.json['departments']] == ['CSE']
        assert r.json['branch_id'] == world['CSE']
        assert r.json['semester_id'] == world['sem']
        assert [s['number'] for s in r.json['semesters']] == [3]
        assert r.json['timetables'] == [table]
    assert c.get(path, query_string={'options_only': 1, 'hod_id': world['hodM']}).status_code == 403
    args = {'hod_id': world['hodA'], 'timetable': 'CSE-B'}
    for suffix in ('', '/pdf/all', '/teacher/' + str(world['teachers']['TB1'])):
        assert c.get(path + suffix, query_string=args).status_code == 400
    rows = [dict(form_id=world['forms'][code], branch_id=world['CSE'], timetable_id=world['tt'][table],
                 teacher_user_id=world['teachers'][code], teacher_name=code, status='closed', category='main',
                 subject_code='SUB', subject_name='Test subject', overall_score=81, valid_responses=3)
            for code, table in [('TA1', 'CSE-A'), ('TB1', 'CSE-B')]]
    monkeypatch.setattr(scoring, 'faculty_scores_for_branches', lambda *args, **kw: rows)
    monkeypatch.setattr(analytics, '_without_archived_scores', lambda rows: rows)
    html = c.get(path, query_string={'hod_id': world['hodA']}).get_data(as_text=True)
    assert 'TA1' in html and 'TB1' not in html
