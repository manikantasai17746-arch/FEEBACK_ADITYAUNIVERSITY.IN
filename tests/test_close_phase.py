"""Form lifecycle permissions on the Dean and HOD dashboards."""
import pytest

from helpers import token_from
from test_deadline_and_pending import _row, _sql, pending_setup  # noqa: F401
from test_form_deadline_change import manager, _phase_forms  # noqa: F401


@pytest.mark.parametrize('scope', ['current', 'phase'])
def test_dean_closes_and_reopens(app, pending_setup, manager, scope):
    fid = pending_setup['fid']
    if scope == 'phase':
        _sql(app, "UPDATE feedback_forms SET phase='phase1' WHERE id=?", (fid,))
    page = manager.get('/dean/recent-forms').get_data(as_text=True)
    assert 'Recent Forms' in page and f'/dean/forms/{fid}/closed' in page
    token = token_from(manager, '/dean/recent-forms')
    for target in ('closed', 'open'):
        r = manager.post(f'/dean/forms/{fid}/{target}', data={'_csrf': token, 'scope': scope})
        assert r.status_code == 302
        assert _row(app, fid)['status'] == target
    _sql(app, 'UPDATE feedback_forms SET phase=NULL WHERE id=?', (fid,))


def test_other_department_is_off_limits(app, admin, pending_setup, manager):
    ids = _phase_forms(app, admin, pending_setup)
    token = token_from(manager, '/dean/recent-forms')
    for action in ('deadline', 'open', 'closed'):
        r = manager.post(f"/dean/forms/{ids['other']}/{action}", data={'_csrf': token})
        assert r.status_code == 403


def test_hod_actions_forbidden(app, pending_setup):
    hod, fid = pending_setup['hod'], pending_setup['fid']
    token = token_from(hod, '/hod/')
    before = _row(app, fid)
    for path in ('close-phase', 'reopen-phase', 'deadline-phase', f'{fid}/deadline', f'{fid}/status'):
        r = hod.post('/hod/forms/' + path, data={'_csrf': token, 'phase': 'phase1',
                     'status': 'closed', 'deadline_at': '2099-01-01T12:00'})
        assert r.status_code == 403
    assert _row(app, fid) == before
