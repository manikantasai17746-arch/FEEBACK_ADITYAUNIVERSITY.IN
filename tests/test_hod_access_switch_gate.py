"""The 'Allow teacher access' switch is a control, not results: an HOD can use it
before the Dean publishes the department. Results pages stay gated."""
from feedback_system import db as db_module
from helpers import get_csrf
from test_hod_department_selector import _client, app, world  # noqa: F401


def _csrf(client):
    return get_csrf(client.get('/hod/').get_data(as_text=True))


def test_access_switch_works_before_dean_publishes(app, world):
    with app.app_context():
        db_module.execute('DELETE FROM dean_hod_releases')   # nothing published yet
    c = _client(app, 'HODX')
    r = c.post('/hod/teacher-reports/access',
               data={'_csrf': _csrf(c), 'enabled': '1', 'back': 'pending'})
    assert r.status_code == 302
    assert 'Results not published' not in r.get_data(as_text=True)


def test_results_pages_are_still_gated_before_publish(app, world):
    from feedback_system import db as db_module
    with app.app_context():
        db_module.execute('DELETE FROM dean_hod_releases')   # nothing published yet
    c = _client(app, 'HODX')
    r = c.get('/hod/teacher-reports')
    assert r.status_code == 403
    assert 'Results not published yet' in r.get_data(as_text=True)


def test_pending_switch_is_separate_and_works_before_publish(app, world):
    from feedback_system import teacher_report
    with app.app_context():
        db_module.execute('DELETE FROM dean_hod_releases')
        before = teacher_report.enabled_branch_ids()
    c = _client(app, 'HODX')
    r = c.post('/hod/pending/access', data={'_csrf': _csrf(c), 'enabled': '1'})
    assert r.status_code == 302
    with app.app_context():
        assert teacher_report.pending_enabled_branch_ids()
        assert teacher_report.enabled_branch_ids() == before      # report switch unchanged
