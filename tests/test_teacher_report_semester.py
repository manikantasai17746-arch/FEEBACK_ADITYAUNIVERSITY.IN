"""Semester filter of the HOD Teacher Reports downloads."""
from werkzeug.datastructures import MultiDict

from feedback_system import db, teacher_report
from test_teacher_report import (  # noqa: F401  (pytest fixtures + helpers)
    NEW, _form, _hod_client, _pdf_text, app, data)

ALL = '/hod/teacher-reports/all.pdf'
# What the page's filter form sends: every type and phase ticked, plus the semester ticks.
SEM = ('filtered=1&types=main&types=second&types=lab&phase_filtered=1'
       '&phases=phase1&phases=phase2&semester_filtered=1')


def _with_semester_3(data):
    """The fixture's forms are all Semester 1; add one Semester 3 form."""
    fid = _form(data['a'], data['t'], 'main', NEW, ['Excellent', 'Good'],
                subject='SemThreeSubject')
    sem = db.query('SELECT id FROM semesters WHERE number=3', one=True)
    sem = sem['id'] if sem else db.insert_id(
        'INSERT INTO semesters(number, label) VALUES(?,?)', (3, 'Semester 3'))
    db.execute('UPDATE feedback_forms SET semester_id=? WHERE id=?', (sem, fid))


def _get(app, data, monkeypatch, query):
    client = _hod_client(app, data, monkeypatch)
    return client, client.get(f'{ALL}?{query}')


def test_request_semesters_parsing():
    parse = teacher_report.request_semesters
    assert parse(MultiDict([])) == (None, None)                       # plain link
    assert parse(MultiDict([('semesters', '3')])) == ([3], None)
    assert parse(MultiDict([('semesters', '4'), ('semesters', '3')])) == ([3, 4], None)
    assert parse(MultiDict([('semesters', 'x'), ('semesters', '3')])) == ([3], None)
    # every available semester ticked = no restriction
    assert parse(MultiDict([('semesters', '1'), ('semesters', '3')]), [1, 3]) == (None, None)
    assert parse(MultiDict([('semesters', '3')]), [1, 3]) == ([3], None)
    # the form sends semester_filtered=1, so ticking nothing is an error
    sems, error = parse(MultiDict([('semester_filtered', '1')]))
    assert sems is None and 'semester' in error
    assert teacher_report.semesters_label([3, 4]) == '_sem3_sem4'
    assert teacher_report.semesters_label(None) == ''


def test_page_lists_only_semesters_that_have_closed_forms(app, data, monkeypatch):
    with app.app_context():
        _with_semester_3(data)
    client = _hod_client(app, data, monkeypatch)
    page = client.get('/hod/teacher-reports').get_data(as_text=True)
    assert 'name="semesters" value="1"' in page and 'name="semesters" value="3"' in page
    assert 'name="semesters" value="2"' not in page
    assert 'name="semester_filtered"' in page


def test_download_keeps_only_the_ticked_semester(app, data, monkeypatch):
    with app.app_context():
        _with_semester_3(data)
    _, three = _get(app, data, monkeypatch, f'{SEM}&semesters=3')
    text = _pdf_text(three.data)
    assert three.status_code == 200
    assert 'SemThreeSubject' in text and 'Maths' not in text
    assert '_sem3' in three.headers['Content-Disposition']
    _, one = _get(app, data, monkeypatch, f'{SEM}&semesters=1')
    text = _pdf_text(one.data)
    assert 'Maths' in text and 'SemThreeSubject' not in text


def test_all_semesters_ticked_is_unrestricted(app, data, monkeypatch):
    with app.app_context():
        _with_semester_3(data)
    _, both = _get(app, data, monkeypatch, f'{SEM}&semesters=1&semesters=3')
    text = _pdf_text(both.data)
    assert 'Maths' in text and 'SemThreeSubject' in text
    assert '_sem' not in both.headers['Content-Disposition']
    _, plain = _get(app, data, monkeypatch, '')                      # old link, no filter
    assert 'SemThreeSubject' in _pdf_text(plain.data)


def test_no_semester_ticked_or_no_match_is_refused(app, data, monkeypatch):
    with app.app_context():
        _with_semester_3(data)
    client, none = _get(app, data, monkeypatch, SEM)                 # nothing ticked
    assert none.status_code == 302
    page = client.get('/hod/teacher-reports').get_data(as_text=True)
    assert 'Tick at least one semester before downloading.' in page
    client, empty = _get(app, data, monkeypatch, f'{SEM}&semesters=7')   # no such semester
    assert empty.status_code == 302
    assert 'in Semester 7' in client.get('/hod/teacher-reports').get_data(as_text=True)


def test_semester_filter_applies_to_the_other_all_teacher_downloads(app, data, monkeypatch):
    with app.app_context():
        _with_semester_3(data)
    for route in ('all-averages.pdf', 'all-with-average.pdf'):
        client = _hod_client(app, data, monkeypatch)
        r = client.get(f'/hod/teacher-reports/{route}?{SEM}&semesters=3')
        text = _pdf_text(r.data)
        assert r.status_code == 200 and 'SemThreeSubject' in text and 'Maths' not in text, route
