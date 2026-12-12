"""The Overview's "Apply filter" semester applies to every HOD page."""
from feedback_system import db, hod
from test_semester_lifecycle import SEM3, app, load, make_form, session_of  # noqa: F401
from test_hod_hides_archived_terms import SEM4, _hod_client


def _setup(app, monkeypatch):
    load(app, 3, '2025-26', SEM3)
    load(app, 4, '2025-26', SEM4)
    client, branch = _hod_client(app, monkeypatch)
    monkeypatch.setattr(hod, 'scoped_branches',
                        lambda user: [{'id': branch, 'code': 'CSE', 'name': 'CSE'}])
    with app.app_context():
        sems = {r['number']: r['id'] for r in db.query('SELECT id, number FROM semesters')}
    return client, branch, sems


def _codes(client, branch):
    data = client.get(f'/hod/api/timetables?branch_id={branch}').get_json()
    return {t['code'] for t in data['timetables']}


def test_overview_offers_semesters_before_any_form_exists(app, monkeypatch):
    client, _branch, sems = _setup(app, monkeypatch)
    page = client.get('/hod/').get_data(as_text=True)
    for number in (3, 4):
        assert f'<option value="{sems[number]}"' in page


def test_selected_semester_sticks_across_hod_pages_and_clears(app, monkeypatch):
    client, branch, sems = _setup(app, monkeypatch)
    assert _codes(client, branch) == {'TT1', 'TT4'}

    page = client.get(f'/hod/?semester_id={sems[4]}').get_data(as_text=True)
    assert 'show all semesters' in page
    assert _codes(client, branch) == {'TT4'}                     # another page, no query arg
    main = client.get(f'/hod/feedback/main/api/sessions?branch_id={branch}').get_json()
    assert {s['subject_code'] for s in main['subjects']} <= {'CS401'}
    for path in ('/hod/forms', '/hod/pending', '/hod/actions', '/hod/second-faculty',
                 '/hod/import', '/hod/teacher-reports', '/hod/performance'):
        assert client.get(path).status_code in (200, 302, 403), path

    client.get('/hod/?semester_id=')                             # Reset
    assert _codes(client, branch) == {'TT1', 'TT4'}


def test_forms_results_and_bulk_close_stay_inside_the_semester(app, monkeypatch):
    client, branch, sems = _setup(app, monkeypatch)
    with app.app_context():                     # a real department scope for the bulk action
        db.execute("""INSERT INTO user_department_scopes(user_id, branch_id)
                      SELECT id, ? FROM users WHERE username='h1'""", (branch,))
    old = make_form(app, session_of(app, 3, '2025-26'), title='Sem3 form')
    new = make_form(app, session_of(app, 4, '2025-26'), title='Sem4 form')
    client.get(f'/hod/?semester_id={sems[4]}')

    for path in ('/hod/forms', '/hod/pending'):
        page = client.get(path).get_data(as_text=True)
        assert 'Sem4 form' in page and 'Sem3 form' not in page, path

    with client.session_transaction() as sess:
        sess['token'] = 't'
    client.post('/hod/forms/close-phase', data={'_csrf': 't', 'phase': 'phase1'})
    with app.app_context():
        status = {r['id']: r['status'] for r in db.query('SELECT id, status FROM feedback_forms')}
    assert status[old] == 'open' and status[new] == 'closed'
