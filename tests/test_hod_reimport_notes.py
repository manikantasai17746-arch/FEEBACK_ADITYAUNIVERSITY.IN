"""The check step says how many students are new and warns about mismatched rolls."""
from test_hod_semester_import import _book, _hod, _send, app  # noqa: F401


def _rows(*rolls):
    return _book({'CSE': [('T1', '9001', r) for r in rolls]})


def test_check_reports_new_and_saved_students(app):  # noqa: F811
    _, client = _hod(app)
    assert _send(client, _rows('26A001', '26A002')).status_code == 200
    more = _send(client, _rows('26A001', '26A002', '26A003'), action='check').text
    assert 'will be skipped): 2. New students to be added: 1.' in more
    assert 'may double' not in more
    other = _send(client, _rows('26B001', '26B002'), action='check').text
    assert 'may double' in other
