"""Dean form management and department-scoped publication of results."""
from test_teacher_report import NEW, _form, _insert, _user, app, data  # noqa: F401

from feedback_system import db, services, summary_excel, teacher_report
from helpers import future_deadline, token_from


def _client(app, uid, role, token='workflow-test-csrf'):
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(uid=uid, role=role, token=token)
    return client


def _assign(user_id, branch_id):
    _insert('INSERT INTO user_department_scopes(user_id, branch_id, is_primary) '
            'VALUES(?,?,1)', (user_id, branch_id))


def test_publish_controls_all_hod_result_paths(app, data):
    with app.app_context():
        dean_id = _user('dean', 'DW')
        other_hod_id = _user('hod', 'HW2')
        for uid in (dean_id, data['hod']):
            _assign(uid, data['a'])
        _assign(other_hod_id, data['b'])
        rows = db.query('SELECT id, subject_name FROM feedback_forms')
        ids = {row['subject_name']: row['id'] for row in rows}
        # Main and lab fixtures share a subject name.
        fid = db.query("SELECT id FROM feedback_forms WHERE subject_name='Maths' AND category='main'",
                       one=True)['id']
        db.execute('UPDATE feedback_forms SET deadline_at=? WHERE id=?', (future_deadline(), fid))
        db.execute('INSERT INTO session_students(session_id, student_user_id) '
                   'SELECT session_id, student_user_id FROM submissions WHERE form_id=?', (fid,))
        public_code = teacher_report.teacher_code(data['t'], 'E100', [data['a']])
        teacher_report.set_download_enabled([data['a']], True, dean_id)
    dean = _client(app, dean_id, 'dean')
    hod = _client(app, data['hod'], 'hod')
    other = _client(app, other_hod_id, 'hod')
    dashboard = hod.get('/hod/').get_data(as_text=True)
    assert 'Create Feedback Form' not in dashboard and 'Form Management' not in dashboard
    assert 'Results are awaiting Dean approval' in dashboard
    assert b'Publish Results' in dean.get('/dean/').data
    assert dean.get('/dean/forms').status_code == 200
    assert dean.get('/dean/forms/new').status_code == 200
    assert dean.get('/dean/feedback/main/create').status_code == 200
    assert hod.get('/hod/forms/new').status_code == 404
    assert hod.get('/hod/feedback/main/create').status_code == 404
    headers = {'X-CSRF-Token': 'workflow-test-csrf'}
    assert hod.post('/dean/forms/save', json={}, headers=headers).status_code == 403
    assert hod.post(f'/dean/forms/{fid}/status', json={'status': 'open'}, headers=headers).status_code == 403
    assert hod.post('/dean/feedback/main/api/create', json={}, headers=headers).status_code == 403

    publication = dean.get('/dean/results/pending').get_data(as_text=True)
    assert 'Pending Results' in publication and 'Pending Publication' in publication
    assert 'dean_publish_results.js' in publication
    review = dean.get(f'/dean/results/{fid}/review')
    assert review.status_code == 200 and b'Nice classes' in review.data
    assert dean.post(f"/dean/results/{ids['OtherDeptSubject']}/publish", headers=headers).status_code == 404
    assert dean.post(f"/dean/results/{ids['OpenSubject']}/publish", headers=headers).status_code == 409
    assert dean.post(f'/dean/results/{fid}/publish').status_code == 400
    assert hod.post(f'/dean/results/{fid}/publish', headers=headers).status_code == 403
    assert hod.get(f'/dean/results/{fid}/review').status_code == 403
    assert hod.get('/hod/feedback/main').location.endswith('/hod/results?tab=main')
    public = app.test_client()
    credentials = {'emp_code': 'E100', 'access_code': public_code,
                   '_csrf': token_from(public, '/teacher-report')}
    assert public.post('/teacher-report', data=credentials).status_code == 403

    detail = f'/hod/results/{fid}/detail'
    pdf = f'/hod/performance/result/{fid}/pdf'
    band = '/hod/performance/bands/preview'
    teacher_pdf = f"/hod/teacher-reports/{data['t']}.pdf"
    assert hod.get(detail).status_code == 403
    assert hod.get(pdf).status_code == 404
    assert hod.get(teacher_pdf).status_code == 404
    assert b'Nice classes' not in hod.get('/hod/results').data
    assert hod.get(band).get_json()['total_teachers'] == 0

    payload = {'_csrf': token_from(dean, '/dean/results/pending')}
    assert dean.post(f'/dean/results/{fid}/publish', data=payload).status_code == 302
    assert dean.post(f'/dean/results/{fid}/publish', data=payload).status_code == 302
    with app.app_context():
        form = services.get_form(fid)
        assert form['results_published_at'] and form['results_published_by'] == dean_id
        assert db.query("SELECT COUNT(*) c FROM audit_log WHERE action='dean.results.publish'",
                        one=True)['c'] == 1
    assert b'Nice classes' in hod.get(detail).data
    assert hod.get(pdf).mimetype == 'application/pdf'
    assert hod.get(teacher_pdf).mimetype == 'application/pdf'
    assert hod.get(band).get_json()['total_teachers'] == 1
    with app.app_context():
        reports = summary_excel.available_reports([data['a']], dean_published_only=True)
    summary = hod.get('/hod/summary-excel.xlsx', query_string={'report': reports[0]['key']})
    assert summary.mimetype == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    assert public.post('/teacher-report', data=credentials).mimetype == 'application/pdf'
    assert other.get(detail).status_code == 403
    assert other.get(pdf).status_code == 404

    reopened = dean.post(f'/dean/forms/{fid}/status', json={'status': 'open'}, headers=headers)
    assert reopened.status_code == 200, reopened.get_json()
    assert hod.get(detail).status_code == 403
    with app.app_context():
        assert not services.get_form(fid)['results_published_at']
        assert db.query('SELECT COUNT(*) c FROM submissions WHERE form_id=?', (fid,), one=True)['c'] == 3


def test_dean_creates_targeted_form_and_selected_student_submits(app, data):
    with app.app_context():
        dean_id = _user('dean', 'DW')
        _assign(dean_id, data['a'])
        student = _user('student', 'ChosenStudent')
        excluded = _user('student', 'ExcludedStudent')
        fake_form = _form(data['a'], data['t'], 'main', NEW, [], status='draft', subject='Workflow subject')
        sid = services.get_form(fake_form)['session_id']
        db.execute('UPDATE feedback_forms SET is_deleted=1 WHERE id=?', (fake_form,))
        for uid in (student, excluded):
            db.execute('INSERT INTO session_students(session_id, student_user_id) VALUES(?,?)', (sid, uid))
        set_id = _insert('INSERT INTO question_sets(owner_user_id,name,is_common) VALUES(?,?,0)',
                         (dean_id, 'Workflow set'))
        _insert('INSERT INTO question_set_items(set_id,position,text,qtype,is_required,options_json) '
                'VALUES(?,0,?,\'rating\',1,?)', (set_id, 'Review question',
                                               '[{"label":"Good","value":3},{"label":"Poor","value":1}]'))
    dean = _client(app, dean_id, 'dean')
    path = '/dean/feedback/main/api/create'
    headers = {'X-CSRF-Token': 'workflow-test-csrf'}
    payload = {'session_ids': [sid], 'question_set_id': set_id, 'publish': False,
               'deadline_at': future_deadline(), 'auth_required': False, 'title': 'Workflow test'}
    invalid = dean.post(path, headers=headers, json=dict(payload, students_by_target={str(sid): [dean_id]}))
    assert invalid.status_code == 409
    created = dean.post(path, headers=headers, json=dict(payload, students_by_target={str(sid): [student]}))
    assert created.status_code == 200, created.get_json()
    fid = created.get_json()['created'][0]['form_id']
    assert b'Workflow test' in dean.get('/dean/forms').data
    assert dean.get(f'/dean/forms/{fid}/edit').status_code == 200
    edited = dean.post(f'/dean/forms/{fid}/edit', data={
        '_csrf': 'workflow-test-csrf', 'title': 'Updated workflow test',
        'instructions': 'Test instruction', 'deadline_at': future_deadline()})
    assert edited.status_code == 302
    opened = dean.post(f'/dean/forms/{fid}/status', json={'status': 'open'}, headers=headers)
    assert opened.status_code == 200, opened.get_json()
    with app.app_context():
        assert [r['student_user_id'] for r in db.query(
            'SELECT student_user_id FROM form_eligible_students WHERE form_id=?', (fid,))] == [student]
        assert services.eligible_counts_for_forms([fid]) == {fid: 1}
        assert services.get_form(fid)['title'] == 'Updated workflow test'
        question = services.form_questions(fid)[0]
    # A student's final submit now logs them out and revokes their session token, so the
    # student needs a token of their own or the Dean's session (same token) is revoked too.
    client = _client(app, student, 'student', token='workflow-student-csrf')
    assert client.get(f'/student/form/{fid}').status_code == 200
    assert _client(app, excluded, 'student', token='workflow-excluded-csrf').get(
        f'/student/form/{fid}').status_code == 302
    result = client.post(f'/student/form/{fid}/submit', data={
        '_csrf': 'workflow-student-csrf', f"q_{question['id']}": question['options'][0]['id']})
    assert result.status_code == 302
    with app.app_context():
        assert services.response_count(fid) == 1
    assert dean.post(f'/dean/forms/{fid}/status', json={'status': 'closed'}, headers=headers).status_code == 200


def test_workflow_migration_keeps_historical_results_private_and_preserves_submissions(tmp_path, monkeypatch):
    import sqlite3

    target = str(tmp_path / 'legacy.db')
    migrations = db.MIGRATIONS
    with monkeypatch.context() as old:
        old.setattr(db, 'MIGRATIONS', [m for m in migrations if m[0] <= 39])
        db.run_migrations(target)
    with sqlite3.connect(target) as conn:
        conn.execute("INSERT INTO users(id,role,username,name,password_hash) VALUES(1,'student','s','S','test')")
        conn.execute("INSERT INTO feedback_forms(id,title,status) VALUES(1,'Historical feedback','archived')")
        conn.execute('INSERT INTO submissions(id,form_id,student_user_id) VALUES(1,1,1)')
        conn.execute("INSERT INTO form_questions(id,form_id,text,qtype) VALUES(1,1,'Comment','text')")
        conn.execute("INSERT INTO answers(submission_id,question_id,text_value) VALUES(1,1,'Historical answer')")
    db.run_migrations(target)
    db.run_migrations(target)
    with sqlite3.connect(target) as conn:
        assert db.current_version(conn) == 40
        assert conn.execute('SELECT selected_student_ids, results_published_at, results_published_by '
                            'FROM feedback_forms WHERE id=1').fetchone() == (None, None, None)
        assert conn.execute('SELECT form_id FROM submissions WHERE id=1').fetchone() == (1,)
        assert conn.execute('SELECT text_value FROM answers WHERE submission_id=1').fetchone() == ('Historical answer',)
