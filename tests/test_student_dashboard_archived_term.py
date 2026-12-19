"""The student dashboard starts its counts afresh once the old semester is archived.

A student who submitted Semester 3 feedback and then moves to Semester 4 must not see
the Semester 3 submissions in the Pending / Submitted / Closed tiles.  Nothing is
deleted: the forms and submissions stay in the database for reports and history.

Uses synthetic rows only, in a throwaway database.
"""
import re

from feedback_system import db, services
from helpers import login_as_test_user

# Reuse the lifecycle test fixtures and helpers (the ``app`` fixture builds a clean database).
from test_semester_lifecycle import (  # noqa: F401  (``app`` is a pytest fixture)
    answer, app, archive, load, make_form, session_of)

SEM3 = [('TT1', 'CS301', 'T1', 'R1'), ('TT1', 'CS301', 'T1', 'R2')]
SEM4 = [('TT1', 'CS401', 'T2', 'R1'), ('TT1', 'CS401', 'T2', 'R2')]


def tiles(html):
    """{'Pending': 1, 'Submitted': 0, 'Closed': 0} read from the dashboard tiles."""
    found = re.findall(r'<div class="num">(\d+)</div><div class="lbl">(\w+)</div>', html)
    return {label: int(n) for n, label in found}


def sem3_submitted_then_archived_then_sem4(app):
    """R1 answers Semester 3, Semester 3 is archived, Semester 4 opens with a new form."""
    load(app, 3, '2025-26', SEM3)
    sid3 = session_of(app, 3, '2025-26', 'T1')
    old = make_form(app, sid3, 'open', title='Sem 3 Phase 1')
    ok, msg = answer(app, sid3, old, 'R1')
    assert ok, msg
    with app.app_context():
        admin_id = db.get_db().execute("SELECT id FROM users WHERE role='admin'").fetchone()[0]
        services.set_form_status(old, 'closed', admin_id)
    archive(app, 3, '2025-26')
    load(app, 4, '2026-27', SEM4)
    sid4 = session_of(app, 4, '2026-27', 'T2')
    new = make_form(app, sid4, 'open', title='Sem 4 Phase 1')
    return old, new


def test_dashboard_counts_start_afresh_after_semester_is_archived(app):
    old, new = sem3_submitted_then_archived_then_sem4(app)
    client = app.test_client()
    login_as_test_user(client, 'student', 'R1')
    html = client.get('/student/').get_data(as_text=True)
    assert tiles(html) == {'Pending': 1, 'Submitted': 0, 'Closed': 0}
    assert 'Sem 3 Phase 1' not in html


def test_progress_page_also_hides_the_archived_semester(app):
    old, new = sem3_submitted_then_archived_then_sem4(app)
    client = app.test_client()
    login_as_test_user(client, 'student', 'R1')
    with app.app_context():
        student = db.get_db().execute("SELECT id FROM users WHERE roll='R1'").fetchone()[0]
        current = services.student_forms(student, include_archived=False)
    assert [f['id'] for f in current] == [new]
    html = client.get('/student/progress').get_data(as_text=True)
    assert 'Sem 3 Phase 1' not in html


def test_nothing_is_deleted_and_default_lookup_is_unchanged(app):
    old, new = sem3_submitted_then_archived_then_sem4(app)
    with app.app_context():
        c = db.get_db()
        student = c.execute("SELECT id FROM users WHERE roll='R1'").fetchone()[0]
        # The submission is still stored, and the default lookup still includes it,
        # so every other caller (reports, direct links) behaves exactly as before.
        assert c.execute('SELECT COUNT(*) FROM submissions WHERE form_id=?',
                         (old,)).fetchone()[0] == 1
        everything = {f['id'] for f in services.student_forms(student)}
        assert everything == {old, new}
        assert {f['id'] for f in services.student_forms(student, include_archived=False)} == {new}


def test_dashboard_is_unchanged_while_the_semester_is_not_archived(app):
    load(app, 3, '2025-26', SEM3)
    sid3 = session_of(app, 3, '2025-26', 'T1')
    fid = make_form(app, sid3, 'open', title='Sem 3 Phase 1')
    ok, msg = answer(app, sid3, fid, 'R1')
    assert ok, msg
    client = app.test_client()
    login_as_test_user(client, 'student', 'R1')
    html = client.get('/student/').get_data(as_text=True)
    assert tiles(html) == {'Pending': 0, 'Submitted': 1, 'Closed': 0}


def test_academic_details_are_inside_closed_dialog(app):
    load(app, 3, '2025-26', SEM3)
    client = app.test_client()
    login_as_test_user(client, 'student', 'R1')
    html = client.get('/student/').get_data(as_text=True)
    header, dialog = html.split('<dialog class="stu-details"', 1)
    assert 'class="stu-chip roll">R1</span>' in header
    assert 'aria-controls="student-details">Details</button>' in header
    assert 'TT1' not in header and '2025-26' not in header
    assert ' open' not in dialog.split('>', 1)[0]
    contents = dialog.split('</dialog>', 1)[0]
    for text in ('Year and semester', 'Department', 'TT1', '2025-26', 'Close'):
        assert text in contents


def test_details_dialog_uses_the_sign_in_card_style(app):
    """Round close button, sun watermark and eyebrow like the login popup; every button closes it."""
    load(app, 3, '2025-26', SEM3)
    client = app.test_client()
    login_as_test_user(client, 'student', 'R1')
    html = client.get('/student/').get_data(as_text=True)
    dialog = html.split('<dialog class="stu-details"', 1)[1].split('</dialog>', 1)[0]
    assert 'class="stu-details-x"' in dialog and 'aria-label="Close"' in dialog
    assert 'class="stu-details-sun"' in dialog and 'lp-sun-body' in dialog
    assert 'class="stu-details-eyebrow">STUDENT<' in dialog and 'Student details' in dialog
    assert dialog.count('<button') == 2                     # round X + the full-width Close
    assert "details.querySelectorAll('button')" in html     # both of them close the dialog
    css = client.get('/static/css/student-theme.css').get_data(as_text=True)
    assert 'linear-gradient(90deg, var(--st-blue), var(--st-orange))' in css
