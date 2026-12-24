"""The student dashboard shows a scrolling ticker of upcoming feedback deadlines."""
from datetime import datetime, timedelta

from feedback_system import student


def _iso(hours):
    return (datetime.utcnow() + timedelta(hours=hours)).isoformat(timespec='seconds')


def _form(fid, hours, **extra):
    return {'id': fid, 'deadline_at': _iso(hours) if hours is not None else None,
            'category_label': 'Theory Faculty Feedback', 'subject_name': 'DBMS',
            'teacher_name': 'Dr. Rao', **extra}


def test_ticker_shows_only_the_soonest_deadline_per_phase():
    items = student._deadline_ticker([
        _form(1, 100, phase='phase2'), _form(2, 5, phase='phase1'),
        _form(3, 48, phase='phase1'), _form(4, 60, phase='phase2')])
    assert [i['phase'] for i in items] == ['phase1', 'phase2']
    assert [i['title'] for i in items] == ['Phase 1 feedback', 'Phase 2 feedback']
    assert [i['level'] for i in items] == ['urgent', 'soon']


def test_ticker_skips_missing_and_past_deadlines():
    items = student._deadline_ticker([
        _form(1, None, phase='phase1'), _form(2, -3, phase='phase1'),
        _form(3, 10, phase='phase1')])
    assert len(items) == 1 and 9 * 3600 < items[0]['left'] <= 10 * 3600


def test_ticker_empty_when_nothing_pending():
    assert student._deadline_ticker([]) == []
