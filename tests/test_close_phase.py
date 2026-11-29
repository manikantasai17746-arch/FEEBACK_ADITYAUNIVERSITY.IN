"""HOD "close all Phase N forms": stand-in data, the route's own queries are stubbed."""
from flask import get_flashed_messages
import pytest
from werkzeug.exceptions import BadRequest

from feedback_system import hod
from feedback_system.feedback_categories import ScopeError

OPEN = [{'id': 1, 'deadline_at': None}, {'id': 2, 'deadline_at': None},
        {'id': 3, 'deadline_at': 'PAST'}, {'id': 4, 'deadline_at': None}]


@pytest.fixture()
def close_phase(app, monkeypatch):
    calls = {'closed': [], 'sql': None}

    def query(sql, params=()):
        calls['sql'] = (sql, params)
        return [dict(r) for r in OPEN]

    def change_status(user, fid, status):
        if fid == 4:
            raise ScopeError('invalid_transition', 'nope', 409)
        calls['closed'].append((fid, status))

    monkeypatch.setattr(hod, 'scoped_branch_ids_or_none', lambda u: [7, 8])
    monkeypatch.setattr(hod, 'current_user', lambda: {'id': 1, 'role': 'hod', 'name': 'HOD'})
    monkeypatch.setattr(hod.db, 'query', query)
    monkeypatch.setattr(hod.services, 'deadline_passed', lambda f: f['deadline_at'] == 'PAST')
    monkeypatch.setattr(hod.category_forms, 'change_status', change_status)
    monkeypatch.setattr(hod, 'audit', lambda *a, **k: None)

    def post(data):
        with app.test_request_context('/hod/forms/close-phase', method='POST', data=data):
            resp = hod.form_close_phase.__wrapped__()
            return resp, [m for _c, m in get_flashed_messages(with_categories=True)]
    return post, calls


def test_closes_open_forms_before_deadline_and_reports_the_rest(close_phase):
    post, calls = close_phase
    resp, msgs = post({'phase': 'phase1', 'next': '/hod/'})
    assert resp.status_code == 302 and resp.location.endswith('/hod/')
    assert calls['closed'] == [(1, 'closed'), (2, 'closed')]         # not the late one, not the failing one
    text = ' '.join(msgs)
    assert 'Closed 2 Phase 1 form' in text and '1 Phase 1 form(s) are past their deadline' in text
    assert '1 Phase 1 form(s) could not be closed' in text


def test_query_is_limited_to_open_forms_of_that_phase_in_the_hods_departments(close_phase):
    post, calls = close_phase
    post({'phase': 'phase2'})
    sql, params = calls['sql']
    assert "status='open'" in sql and 'phase=?' in sql and 'branch_id IN (?,?)' in sql
    assert params == (7, 8, 'phase2')


def test_unknown_phase_is_rejected(close_phase):
    post, calls = close_phase
    with pytest.raises(BadRequest):
        post({'phase': 'phase9'})
    assert calls['closed'] == []


CLOSED = [{'id': 10, 'deadline_at': None}, {'id': 11, 'deadline_at': None},
          {'id': 12, 'deadline_at': 'PAST'}, {'id': 13, 'deadline_at': None},
          {'id': 14, 'deadline_at': None}]


@pytest.fixture()
def reopen_phase(app, monkeypatch):
    calls = {'opened': [], 'sql': None}

    def query(sql, params=()):
        calls['sql'] = (sql, params)
        return [dict(r) for r in CLOSED]

    def change_status(user, fid, status):
        if fid == 14:
            raise ScopeError('invalid_transition', 'nope', 409)
        calls['opened'].append((fid, status))

    monkeypatch.setattr(hod, 'scoped_branch_ids_or_none', lambda u: [7])
    monkeypatch.setattr(hod, 'current_user', lambda: {'id': 1, 'role': 'hod', 'name': 'HOD'})
    monkeypatch.setattr(hod.db, 'query', query)
    monkeypatch.setattr(hod.services, 'deadline_passed', lambda f: f['deadline_at'] == 'PAST')
    monkeypatch.setattr(hod.services, 'validate_form_for_publish',
                        lambda fid: ['clash'] if fid == 13 else [])
    monkeypatch.setattr(hod.category_forms, 'change_status', change_status)
    monkeypatch.setattr(hod, 'audit', lambda *a, **k: None)

    def post(data):
        with app.test_request_context('/hod/forms/reopen-phase', method='POST', data=data):
            resp = hod.form_reopen_phase.__wrapped__()
            return resp, [m for _c, m in get_flashed_messages(with_categories=True)]
    return post, calls


def test_reopens_closed_forms_and_reports_the_rest(reopen_phase):
    post, calls = reopen_phase
    resp, msgs = post({'phase': 'phase1', 'next': '/hod/'})
    assert resp.status_code == 302 and resp.location.endswith('/hod/')
    assert calls['opened'] == [(10, 'open'), (11, 'open')]   # not late, not invalid, not failing
    text = ' '.join(msgs)
    assert 'Reopened 2 Phase 1 form' in text and 'past their deadline' in text
    assert '2 closed Phase 1 form(s) could not be reopened' in text


def test_reopen_query_is_limited_to_closed_forms_of_that_phase(reopen_phase):
    post, calls = reopen_phase
    post({'phase': 'phase2'})
    sql, params = calls['sql']
    assert "status='closed'" in sql and 'phase=?' in sql and 'branch_id IN (?)' in sql
    assert params == (7, 'phase2')


def test_reopen_unknown_phase_is_rejected(reopen_phase):
    post, calls = reopen_phase
    with pytest.raises(BadRequest):
        post({'phase': 'phase9'})
    assert calls['opened'] == []
