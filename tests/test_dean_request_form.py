"""Dean asks HODs by e-mail to create a Phase-I / Phase-II feedback form."""
import pytest

from feedback_system import db, mailer
from test_dean_band_downloads import _login, app, world  # noqa: F401

URL = '/dean/actions/request-form'


@pytest.fixture()
def dated_timetables(app, world):
    """The shared world's timetables have no academic year, so no term is offered.
    Give them the world's year for this test only, then restore them."""
    with app.app_context():
        db.execute('UPDATE timetables SET academic_year_id=? WHERE academic_year_id IS NULL', (world['ay'],))
    yield
    with app.app_context():
        db.execute('UPDATE timetables SET academic_year_id=NULL WHERE academic_year_id=?', (world['ay'],))


def test_request_goes_only_to_this_deans_hods(app, world, dated_timetables, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, subject, *a, **k: sent.append((to, subject, a)) or True)
    with app.app_context():
        db.execute('UPDATE users SET email=? WHERE id=?', ('a@example.com', world['hodA']))
        db.execute('UPDATE users SET email=? WHERE id=?', ('m@example.com', world['hodM']))
    c = _login(app, 'PDEAN1')
    assert 'Request feedback form' in c.get('/dean/actions').get_data(as_text=True)
    page = c.get(URL).get_data(as_text=True)
    assert 'Select all HODs' in page and 'Students give feedback by' in page
    with c.session_transaction() as s:
        token = s.get('token')
    r = c.post(URL, data={'_csrf': token, 'phase': 'phase2', 'term': f"{world['ay']}-{world['sem']}",
                          'due_date': '2027-01-10', 'student_due_date': '2027-01-20',
                          'hod_id': [world['hodA'], world['hodM']]})
    assert r.status_code == 302
    assert [(t, sub) for t, sub, _ in sent] == [('a@example.com', 'Request: create the Phase-II feedback form')]
    body = sent[0][2][0]
    assert 'by 10 Jan 2027' in body
    assert 'Students must submit their feedback by 20 Jan 2027.' in body
