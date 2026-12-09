"""The student dashboard shows a scrolling ticker of upcoming feedback deadlines."""
from datetime import datetime, timedelta

from feedback_system import student


def _iso(hours):
    return (datetime.utcnow() + timedelta(hours=hours)).isoformat(timespec='seconds')


def _form(fid, hours, **extra):
    return {'id': fid, 'deadline_at': _iso(hours) if hours is not None else None,
            'category_label': 'Main Faculty Feedback', 'subject_name': 'DBMS',
            'teacher_name': 'Dr. Rao', **extra}


def test_ticker_sorted_soonest_first_with_urgency():
    items = student._deadline_ticker([_form(1, 100), _form(2, 5), _form(3, 48)])
    assert [i['id'] for i in items] == [2, 3, 1]
    assert [i['level'] for i in items] == ['urgent', 'soon', 'ok']


def test_ticker_skips_missing_and_past_deadlines():
    items = student._deadline_ticker([_form(1, None), _form(2, -3), _form(3, 10)])
    assert [i['id'] for i in items] == [3]


def test_ticker_empty_when_nothing_pending():
    assert student._deadline_ticker([]) == []
