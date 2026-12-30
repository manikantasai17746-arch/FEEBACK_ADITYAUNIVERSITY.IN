"""Admin Faculty Performance: the optional filters follow the upper filters."""
import re

import pytest

from feedback_system import db, services
from helpers import login
from test_semester_lifecycle import QUESTIONS, admin_user, app, load, session_of  # noqa: F401


def _open_form(app, sid, title):
    with app.app_context():
        admin = admin_user(app)
        ctx = db.get_db().execute(
            """SELECT t.academic_year_id, t.semester_id, t.branch_id, t.id, cs.subject_code, cs.subject_name
               FROM class_sessions cs JOIN timetables t ON t.id = cs.timetable_id WHERE cs.id = ?""",
            (sid,)).fetchone()
        fid = services.save_form(
            {'title': title, 'instructions': 'x', 'session_id': sid, 'scope': 'session', 'phase': 'phase1',
             'deadline_at': services.parse_deadline_input('2099-01-01T10:00'),
             'academic_year_id': ctx[0], 'semester_id': ctx[1], 'branch_id': ctx[2], 'timetable_id': ctx[3],
             'subject_code': ctx[4], 'subject_name': ctx[5]}, QUESTIONS, admin['id'], session_ids=[sid])
        services.set_form_status(fid, 'open', admin['id'])
    return fid


@pytest.fixture()
def seeded(app):
    """AAA has Semester 3 and 4; BBB has Semester 3. One open form per term."""
    plan = [('AAA', 3, 'TA3', 'SUBA3', 'TALPHA', 'R1'), ('AAA', 4, 'TA4', 'SUBA4', 'TBETA', 'R2'),
            ('BBB', 3, 'TB3', 'SUBB3', 'TGAMMA', 'R3')]
    for dept, sem, tt, subject, emp, roll in plan:
        load(app, sem, '2025-26', [(tt, subject, emp, roll)], dept=dept)
        _open_form(app, session_of(app, sem, '2025-26', emp), f'{dept} sem {sem}')
    with app.app_context():
        ids = {r['code']: r['id'] for r in db.query('SELECT id, code FROM branches')}
        sems = {r['number']: r['id'] for r in db.query('SELECT id, number FROM semesters')}
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    return client, ids, sems


def _select(page, name):
    return page.split(f'name="{name}"')[1].split('</select>')[0]


def _url(branch, semester='all', extra=''):
    return (f'/admin/results?dean_id=all&hod_id=all&branch_id={branch}&semester_id={semester}'
            f'&category=all&phase=all{extra}')


def test_optional_lists_follow_the_selected_department(seeded):
    client, ids, _ = seeded
    page = client.get(_url(ids['AAA'])).get_data(as_text=True)
    assert 'TA3' in _select(page, 'timetable_id') and 'TA4' in _select(page, 'timetable_id')
    assert 'TB3' not in _select(page, 'timetable_id')
    assert 'Teacher TALPHA' in _select(page, 'teacher_id') and 'Teacher TGAMMA' not in _select(page, 'teacher_id')
    assert 'SUBA3' in _select(page, 'subject_code') and 'SUBB3' not in _select(page, 'subject_code')

    everything = client.get(_url('all')).get_data(as_text=True)
    assert 'TB3' in _select(everything, 'timetable_id')
    assert 'SUBB3' in _select(everything, 'subject_code')


def test_optional_lists_follow_the_selected_semester(seeded):
    client, ids, sems = seeded
    page = client.get(_url(ids['AAA'], sems[3])).get_data(as_text=True)
    assert 'TA3' in _select(page, 'timetable_id') and 'TA4' not in _select(page, 'timetable_id')
    assert 'SUBA3' in _select(page, 'subject_code') and 'SUBA4' not in _select(page, 'subject_code')
    assert 'Teacher TBETA' not in _select(page, 'teacher_id')


def test_refresh_request_returns_options_without_scoring(seeded):
    client, ids, sems = seeded
    page = client.get(_url(ids['AAA'], sems[4], '&options_only=1')).get_data(as_text=True)
    assert 'data-performance-results' not in page
    assert 'TA4' in _select(page, 'timetable_id') and 'TA3' not in _select(page, 'timetable_id')


def test_a_picked_value_is_still_applied_and_shown(seeded):
    client, ids, _ = seeded
    other = client.get(_url('all')).get_data(as_text=True)
    tt_b = re.search(r'<option value="(\d+)"[^>]*>BBB[^<]*TB3', other).group(1)
    page = client.get(_url(ids['AAA'], extra=f'&timetable_id={tt_b}')).get_data(as_text=True)
    assert f'value="{tt_b}" selected' in _select(page, 'timetable_id')      # not silently dropped
    assert 'No published feedback forms for the selected filters yet' in page


def test_subject_list_shows_names_and_submits_codes(seeded):
    client, ids, _ = seeded
    with client.application.app_context():
        conn = db.get_db()
        conn.execute("UPDATE feedback_forms SET snapshot_subject_name='Operating Systems' "
                     "WHERE snapshot_subject_code='SUBA3'")
        conn.commit()
    options = _select(client.get(_url(ids['AAA'])).get_data(as_text=True), 'subject_code')
    assert re.search(r'value="SUBA3"\s*>Operating Systems</option>', options)
