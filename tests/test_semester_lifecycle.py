"""Semester lifecycle: archive / restore, new-semester import, history, safety.

Each test gets its own SQLite file or opt-in PostgreSQL database and builds only the
handful of rows it needs through the real import and form code.  It does not use the
shared session database, the timetable workbook, or any production data.
"""
import io
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from queue import Queue
from threading import Event
from time import monotonic
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import pytest

from feedback_system import category_forms, create_app, db, services
from feedback_system import import_data as imp
from feedback_system import semester_lifecycle as lc
from feedback_system.feedback_categories import ScopeError
from helpers import get_csrf, login

QUESTIONS = [{'text': 'Rate the teaching', 'qtype': 'rating', 'is_required': True,
              'options': [{'label': 'Good', 'value': 5}, {'label': 'Poor', 'value': 1}]}]


@contextmanager
def lifecycle_database_url():
    """Opt in using a disposable cluster whose test role may create databases."""
    url = os.environ.get('FFS_TEST_PG_ADMIN_URL')
    if not url:
        yield None
        return
    import psycopg
    from psycopg import sql
    name = 'ffs_lifecycle_' + uuid4().hex
    identifier = sql.Identifier(name)
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(identifier))
        try:
            parts = urlsplit(url)
            yield urlunsplit(parts._replace(path='/' + name))
        finally:
            admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(identifier))


@pytest.fixture()
def app(tmp_path):
    with lifecycle_database_url() as url:
        application = create_app({
            'TESTING': True, 'DATABASE': str(tmp_path / 't.db'), 'DATABASE_URL': url,
            'SECRET_KEY': 'k', 'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
            'ADMIN_PASSWORD': 'admin123', 'DEFAULT_TEACHER_PASSWORD': 'teacher@123',
            'DEFAULT_STUDENT_PASSWORD': 'student@123', 'LOGIN_MAX_ATTEMPTS': 50,
            'REQUIRE_ACCOUNT_SETUP': False,
            'TOTP_ENCRYPTION_KEY': 'slFqyvDkoDYXvVZAqiTyPsKcY1ekJ684A0nVc5i4JME='})
        with application.app_context():
            imp.ensure_admin(db.get_db(), 'admin@college.edu', 'admin123')
            db.get_db().commit()
        yield application


def load(app, sem, year, rows, dept='CSE'):
    """Import ``rows`` = [(timetable, course, emp, roll), ...] as one term."""
    raw = [(dept, tt, cc, cc, emp, f'Teacher {emp}', roll) for tt, cc, emp, roll in rows]
    with app.app_context():
        return imp.import_timetable(app, sem, year, progress=lambda m: None,
                                    raw_data=(raw, {dept: dept}, {}))


def term(app, sem, year, dept='CSE'):
    with app.app_context():
        row = db.get_db().execute(
            """SELECT t.academic_year_id, t.semester_id, t.branch_id FROM timetables t
               JOIN academic_years ay ON ay.id = t.academic_year_id
               JOIN semesters s ON s.id = t.semester_id
               JOIN branches b ON b.id = t.branch_id
               WHERE s.number=? AND ay.name=? AND b.code=? LIMIT 1""",
            (sem, year, dept)).fetchone()
        return lc.term_token(*row)


def admin_user(app):
    with app.app_context():
        return dict(db.get_db().execute("SELECT * FROM users WHERE role='admin'").fetchone())


def session_of(app, sem, year, emp='T1'):
    with app.app_context():
        return db.get_db().execute(
            """SELECT cs.id FROM class_sessions cs JOIN timetables t ON t.id=cs.timetable_id
               JOIN academic_years ay ON ay.id=t.academic_year_id JOIN semesters s ON s.id=t.semester_id
               JOIN users u ON u.id=cs.teacher_user_id
               WHERE s.number=? AND ay.name=? AND u.emp_code=? LIMIT 1""",
            (sem, year, emp)).fetchone()[0]


def make_form(app, sid, status='open', title='Round 1', phase='phase1'):
    """A form in the given status, via the real save / status code."""
    with app.app_context():
        admin = admin_user(app)
        ctx = db.get_db().execute(
            """SELECT t.academic_year_id, t.semester_id, t.branch_id, t.id FROM class_sessions cs
               JOIN timetables t ON t.id = cs.timetable_id WHERE cs.id = ?""", (sid,)).fetchone()
        fid = services.save_form(
            {'title': title, 'instructions': 'x', 'session_id': sid, 'scope': 'session',
             'phase': phase, 'deadline_at': services.parse_deadline_input('2099-01-01T10:00'),
             'academic_year_id': ctx[0], 'semester_id': ctx[1], 'branch_id': ctx[2],
             'timetable_id': ctx[3]},
            QUESTIONS, admin['id'], session_ids=[sid])
        if status in ('open', 'closed'):
            services.set_form_status(fid, 'open', admin['id'])
        if status == 'closed':
            services.set_form_status(fid, 'closed', admin['id'])
        return fid


def answer(app, sid, fid, roll):
    with app.app_context():
        student = db.get_db().execute('SELECT id FROM users WHERE roll=?', (roll,)).fetchone()[0]
        q = services.form_questions(fid)[0]
        return services.submit_feedback(student, fid, {f'q_{q["id"]}': str(q['options'][0]['id'])})


def snapshot(app):
    with app.app_context():
        c = db.get_db()
        return {t: c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in (
            'feedback_forms', 'submissions', 'feedback_responses', 'class_sessions',
            'session_students', 'enrollments', 'users', 'timetables')}


SEM3 = [('TT1', 'CS301', 'T1', 'R1'), ('TT1', 'CS301', 'T1', 'R2')]


# --------------------------------------------------------------------------- #
# Migration
# --------------------------------------------------------------------------- #
def test_migration_adds_table_and_existing_terms_stay_active(app):
    load(app, 3, '2025-26', SEM3)
    with app.app_context():
        if db.using_postgres():
            cols = [r[0] for r in db.query(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name='semester_lifecycle'")]
        else:
            cols = [r[1] for r in db.get_db().execute('PRAGMA table_info(semester_lifecycle)')]
        assert {'status', 'archived_at', 'archived_by', 'restored_at'} <= set(cols)
        terms = lc.list_terms(db.get_db())
        assert [t['status'] for t in terms] == ['active']      # no row == active
        assert not lc.any_archived(db.get_db())


def test_migration_is_repeatable(app):
    from feedback_system import schema
    with app.app_context():
        conn = db.get_db()
        for version, _desc, stmts in schema.MIGRATIONS:
            if version == 35:
                for s in stmts:               # re-running must be harmless
                    conn.execute(s)
        conn.commit()


# --------------------------------------------------------------------------- #
# Archive
# --------------------------------------------------------------------------- #
def test_open_or_draft_forms_block_archive(app):
    load(app, 3, '2025-26', SEM3)
    sid = session_of(app, 3, '2025-26')
    make_form(app, sid, 'open')
    tok = term(app, 3, '2025-26')
    with app.app_context(), pytest.raises(lc.LifecycleError) as exc:
        lc.archive_terms(db.get_db(), [tok], admin_user(app))
    assert 'still open' in ' '.join(exc.value.problems)
    with app.app_context():
        assert not lc.any_archived(db.get_db())


def test_archive_keeps_every_record_and_form_statuses(app):
    load(app, 3, '2025-26', SEM3)
    sid = session_of(app, 3, '2025-26')
    fid = make_form(app, sid, 'open')
    ok, _ = answer(app, sid, fid, 'R1')
    assert ok
    with app.app_context():
        services.set_form_status(fid, 'closed', admin_user(app)['id'])
    before = snapshot(app)
    with app.app_context():
        done = lc.archive_terms(db.get_db(), [term(app, 3, '2025-26')], admin_user(app),
                                note='end of semester', acknowledge_warnings=True)
        assert done[0]['summary']['submissions'] == 1
        row = db.get_db().execute('SELECT status, archived_by, archive_note '
                                  'FROM semester_lifecycle').fetchone()
        assert (row[0], row[2]) == ('archived', 'end of semester')
        assert services.get_form(fid)['status'] == 'closed'     # reports keep counting it
        assert db.get_db().execute(
            "SELECT COUNT(*) FROM audit_log WHERE action='semester.archive'").fetchone()[0] == 1
    assert snapshot(app) == before


def _add_suggestion(app, sem, year, text, status='pending'):
    """A Suggestions to Management row for the term, as a student would file it."""
    with app.app_context():
        c = db.get_db()
        t = c.execute(
            """SELECT t.id, t.branch_id, t.semester_id, t.academic_year_id FROM timetables t
               JOIN academic_years ay ON ay.id=t.academic_year_id
               JOIN semesters s ON s.id=t.semester_id
               WHERE s.number=? AND ay.name=? LIMIT 1""", (sem, year)).fetchone()
        student = c.execute("SELECT id FROM users WHERE role='student' LIMIT 1").fetchone()[0]
        c.execute(
            'INSERT INTO student_complaints(student_user_id, branch_id, semester_id, timetable_id, '
            'academic_year_id, submission_key, category, description, status) '
            "VALUES(?,?,?,?,?,?,'lighting',?,?)",
            (student, t['branch_id'], t['semester_id'], t['id'], t['academic_year_id'],
             uuid4().hex, text, status))
        c.commit()


def _suggestions(app):
    with app.app_context():
        return {r[0]: r[1] for r in db.get_db().execute(
            'SELECT description, archived_at FROM student_complaints').fetchall()}


def test_archiving_a_term_preserves_suggestion_archive_dates(app):
    load(app, 3, '2025-26', SEM3)
    load(app, 1, '2025-26', [('TT9', 'CS101', 'T3', 'N1')])          # a different cohort
    _add_suggestion(app, 3, '2025-26', 'Sem 3 pending')
    _add_suggestion(app, 3, '2025-26', 'Sem 3 resolved earlier', status='resolved')
    _add_suggestion(app, 1, '2025-26', 'Sem 1 pending')
    with app.app_context():
        db.get_db().execute("UPDATE student_complaints SET archived_at='2026-01-01T00:00:00' "
                            "WHERE description='Sem 3 resolved earlier'")
        db.get_db().commit()
    assert _suggestions(app)['Sem 3 pending'] is None
    with app.app_context():
        done = lc.archive_terms(db.get_db(), [term(app, 3, '2025-26')], admin_user(app),
                                acknowledge_warnings=True)
        assert done[0]['suggestions_archived'] == 1
    after = _suggestions(app)
    assert after['Sem 3 pending'] is None                            # no manual resolution date
    assert after['Sem 3 resolved earlier'] == '2026-01-01T00:00:00'  # keeps its own date
    assert after['Sem 1 pending'] is None                            # other term untouched
    assert len(after) == 3                                           # nothing deleted


def test_failed_archive_leaves_suggestions_active(app):
    load(app, 3, '2025-26', SEM3)
    _add_suggestion(app, 3, '2025-26', 'Stays active')
    fid = make_form(app, session_of(app, 3, '2025-26'), 'open')      # an open form blocks archive
    assert fid
    with app.app_context():
        with pytest.raises(lc.LifecycleError):
            lc.archive_terms(db.get_db(), [term(app, 3, '2025-26')], admin_user(app))
    assert _suggestions(app)['Stays active'] is None


def test_archive_is_all_or_nothing(app):
    load(app, 3, '2025-26', SEM3)
    load(app, 5, '2025-26', [('TT1', 'CS501', 'T2', 'R9')])
    make_form(app, session_of(app, 5, '2025-26', 'T2'), 'open')      # blocks sem 5 only
    good, bad = term(app, 3, '2025-26'), term(app, 5, '2025-26')
    with app.app_context(), pytest.raises(lc.LifecycleError):
        lc.archive_terms(db.get_db(), [good, bad], admin_user(app), acknowledge_warnings=True)
    with app.app_context():
        assert not lc.any_archived(db.get_db())            # the good one was not archived either


def test_warning_needs_acknowledgement(app):
    load(app, 3, '2025-26', SEM3)                          # no feedback collected at all
    with app.app_context():
        with pytest.raises(lc.LifecycleError) as exc:
            lc.archive_terms(db.get_db(), [term(app, 3, '2025-26')], admin_user(app))
        assert 'acknowledgement' in ' '.join(exc.value.problems)
        lc.archive_terms(db.get_db(), [term(app, 3, '2025-26')], admin_user(app),
                         acknowledge_warnings=True)
        assert lc.any_archived(db.get_db())


def test_cannot_archive_twice_or_unknown_term(app):
    load(app, 3, '2025-26', SEM3)
    tok = term(app, 3, '2025-26')
    with app.app_context():
        lc.archive_terms(db.get_db(), [tok], admin_user(app), acknowledge_warnings=True)
        for bad in (tok, '99-99-99', 'garbage'):
            with pytest.raises(lc.LifecycleError):
                lc.archive_terms(db.get_db(), [bad], admin_user(app), acknowledge_warnings=True)


# --------------------------------------------------------------------------- #
# Archived semesters accept no feedback work
# --------------------------------------------------------------------------- #
def archive(app, sem, year):
    with app.app_context():
        lc.archive_terms(db.get_db(), [term(app, sem, year)], admin_user(app),
                         acknowledge_warnings=True)


def test_archived_term_refuses_new_forms_opening_and_answers(app):
    load(app, 3, '2025-26', SEM3)
    sid = session_of(app, 3, '2025-26')
    draft = make_form(app, sid, 'draft', title='Draft')
    # a form that is open when the term gets archived (forced, to prove the answer guard)
    open_fid = make_form(app, sid, 'open', title='Open', phase='phase2')
    with app.app_context():
        db.get_db().execute(
            "INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, status) "
            "SELECT t.academic_year_id, t.semester_id, t.branch_id, 'archived' "
            "FROM timetables t LIMIT 1")
        db.get_db().commit()
        admin = admin_user(app)
        with pytest.raises(ScopeError):
            category_forms.change_status(admin, draft, 'open')
        assert services.validate_form_for_publish(draft)       # publish validation refuses
        with pytest.raises(lc.SemesterArchived):
            services.set_form_status(draft, 'open', admin['id'])
        with pytest.raises(lc.SemesterArchived):
            services.save_form({'title': 'New', 'session_id': sid, 'scope': 'session'},
                               QUESTIONS, admin['id'], session_ids=[sid])
        assert services.sessions_for_bulk({'semester_id': None}) == []
    ok, msg = answer(app, sid, open_fid, 'R1')
    assert not ok and 'archived' in msg
    with app.app_context():
        assert db.get_db().execute('SELECT COUNT(*) FROM submissions').fetchone()[0] == 0


def test_restore_reopens_the_term_and_needs_a_reason(app):
    load(app, 3, '2025-26', SEM3)
    tok = term(app, 3, '2025-26')
    archive(app, 3, '2025-26')
    with app.app_context():
        with pytest.raises(lc.LifecycleError):
            lc.restore_term(db.get_db(), tok, admin_user(app), '  ')
        lc.restore_term(db.get_db(), tok, admin_user(app), 'archived by mistake')
        assert not lc.any_archived(db.get_db())
        assert db.get_db().execute(
            "SELECT COUNT(*) FROM audit_log WHERE action='semester.restore'").fetchone()[0] == 1
        with pytest.raises(lc.LifecycleError):
            lc.restore_term(db.get_db(), tok, admin_user(app), 'again, not archived')


def test_other_cohorts_stay_active(app):
    load(app, 3, '2025-26', SEM3)
    load(app, 1, '2025-26', [('TT9', 'CS101', 'T3', 'N1')])          # a different cohort
    archive(app, 3, '2025-26')
    sid = session_of(app, 1, '2025-26', 'T3')
    fid = make_form(app, sid, 'open')
    ok, msg = answer(app, sid, fid, 'N1')
    assert ok, msg
    with app.app_context():
        statuses = {t['label']: t['status'] for t in lc.list_terms(db.get_db())}
        assert statuses == {'Semester 3, 2025-26, CSE': 'archived',
                            'Semester 1, 2025-26, CSE': 'active'}


# --------------------------------------------------------------------------- #
# New semester import
# --------------------------------------------------------------------------- #
def test_reimport_creates_no_duplicates(app):
    load(app, 3, '2025-26', SEM3)
    first = snapshot(app)
    load(app, 3, '2025-26', SEM3)
    assert snapshot(app) == first


def test_import_into_archived_term_is_refused(app):
    load(app, 3, '2025-26', SEM3)
    archive(app, 3, '2025-26')
    before = snapshot(app)
    with pytest.raises(imp.ImportErrorReport) as exc:
        load(app, 3, '2025-26', SEM3 + [('TT1', 'CS301', 'T1', 'R3')])
    assert 'archived' in ' '.join(exc.value.problems)
    assert snapshot(app) == before


def test_promotion_before_archive_is_only_a_warning_by_default(app):
    load(app, 3, '2025-26', SEM3)
    seen = []
    raw = [('CSE', 'TT1', 'CS401', 'CS401', 'T2', 'Teacher T2', 'R1')]
    with app.app_context():
        imp.import_timetable(app, 4, '2025-26', progress=seen.append,
                             raw_data=(raw, {'CSE': 'CSE'}, {}))
    assert any('still active in Semester 3' in m for m in seen)


def test_promotion_requires_previous_semester_archived(app):
    app.config['ENFORCE_ARCHIVE_BEFORE_PROMOTION'] = True
    load(app, 3, '2025-26', SEM3)
    nxt = [('TT1', 'CS401', 'T2', 'R1'), ('TT1', 'CS401', 'T2', 'R2')]
    with pytest.raises(imp.ImportErrorReport) as exc:
        load(app, 4, '2025-26', nxt)
    assert 'Archive that semester' in ' '.join(exc.value.problems)
    with app.app_context():
        ids_before = {r[0]: r[1] for r in db.get_db().execute(
            "SELECT roll, id FROM users WHERE role='student'")}
    archive(app, 3, '2025-26')
    load(app, 4, '2025-26', nxt)
    with app.app_context():
        c = db.get_db()
        ids_after = {r[0]: r[1] for r in c.execute("SELECT roll, id FROM users WHERE role='student'")}
        assert ids_after == ids_before                      # same permanent identities
        assert c.execute("SELECT COUNT(*) FROM enrollments WHERE student_user_id=?",
                         (ids_before['R1'],)).fetchone()[0] == 2      # old and new term


def test_faculty_changes_do_not_touch_history(app):
    load(app, 3, '2025-26', [('TT1', 'CS301', 'T1', 'R1')])
    old_sid = session_of(app, 3, '2025-26')
    archive(app, 3, '2025-26')
    with app.app_context():
        teacher_id = db.get_db().execute("SELECT id FROM users WHERE emp_code='T1'").fetchone()[0]
    # same employee now teaches another subject, in another department, to the next semester
    load(app, 4, '2025-26', [('TX', 'EC401', 'T1', 'R1')], dept='ECE')
    with app.app_context():
        c = db.get_db()
        assert c.execute("SELECT COUNT(*) FROM users WHERE emp_code='T1'").fetchone()[0] == 1
        rows = c.execute("SELECT subject_code, teacher_user_id FROM class_sessions "
                         "ORDER BY id").fetchall()
        assert [tuple(r) for r in rows] == [('CS301', teacher_id), ('EC401', teacher_id)]
        assert c.execute('SELECT subject_code FROM class_sessions WHERE id=?',
                         (old_sid,)).fetchone()[0] == 'CS301'


def test_reused_timetable_code_never_leaks_between_terms(app):
    """Same timetable code, subject and teacher in two terms: each import stays in its term."""
    load(app, 3, '2025-26', [('TT1', 'CS301', 'T1', 'R1')])
    load(app, 5, '2025-26', [('TT1', 'CS301', 'T1', 'R2')])          # reuses code/subject/teacher
    load(app, 3, '2025-26', [('TT1', 'CS301', 'T1', 'R1'), ('TT1', 'CS301', 'T1', 'R3')])
    with app.app_context():
        got = {}
        for sem, roll in db.get_db().execute(
                """SELECT s.number, u.roll FROM session_students ss
                   JOIN class_sessions cs ON cs.id = ss.session_id
                   JOIN timetables t ON t.id = cs.timetable_id
                   JOIN semesters s ON s.id = t.semester_id
                   JOIN users u ON u.id = ss.student_user_id"""):
            got.setdefault(sem, set()).add(roll)
        assert got == {3: {'R1', 'R3'}, 5: {'R2'}}


def test_failed_import_rolls_back_completely(app):
    before = snapshot(app)
    raw = [('CSE', 'TT1', 'CS301', 'CS301', 'T1', 'Teacher T1', 'R1')]
    extras = {('CSE', 'TT1', 'CS301', 'T1'): {'lab': True, 'second_code': 'T9',
                                              'second_name': 'X', 'room': '1'}}

    def fail_after_writes(message):
        if message.startswith('Session eligibility rows:'):
            assert db.query('SELECT 1 FROM enrollments')
            raise RuntimeError('simulated failure part-way through the import')

    with app.app_context(), pytest.raises(RuntimeError, match='simulated failure'):
        imp.import_timetable(app, 3, '2025-26', progress=fail_after_writes,
                             raw_data=(raw, {'CSE': 'CSE'}, extras))
    with app.app_context():
        c = db.get_db()
        assert c.execute('SELECT COUNT(*) FROM assignments').fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM users WHERE role IN ('student','teacher')"
                         ).fetchone()[0] == 0
    assert snapshot(app) == before


def test_student_in_two_timetables_is_rejected(app):
    with pytest.raises(imp.ImportErrorReport) as exc:
        load(app, 3, '2025-26', [('TT1', 'CS301', 'T1', 'R1'), ('TT2', 'CS302', 'T1', 'R1')])
    assert 'more than one timetable' in ' '.join(exc.value.problems)
    assert snapshot(app)['users'] == 1                      # only the admin exists


@pytest.mark.parametrize('dept, timetable', [('CSE', 'TT2'), ('ECE', 'TT1')])
def test_separate_import_cannot_add_a_second_timetable(app, dept, timetable):
    load(app, 3, '2025-26', SEM3)
    before = snapshot(app)
    with pytest.raises(imp.ImportErrorReport, match='R1.*TT1'):
        load(app, 3, '2025-26', [(timetable, 'NEW', 'T2', 'R1')], dept)
    assert snapshot(app) == before
    load(app, 3, '2026-27', [(timetable, 'NEW', 'T2', 'R1')], dept)
    assert snapshot(app)['enrollments'] == before['enrollments'] + 1


@pytest.mark.parametrize('roll, second', [('NEW', 'R1'), ('NEW', 'NEW'), ('T1', 'T9')])
def test_second_faculty_identity_conflict_rejects_whole_import(app, roll, second):
    load(app, 3, '2025-26', SEM3)
    before = snapshot(app)
    raw = [('CSE', 'TT2', 'CS401', 'Algorithms', 'T2', 'Teacher Two', roll)]
    extras = {('CSE', 'TT2', 'CS401', 'T2'): {
        'lab': True, 'second_code': 'T3;' + second, 'second_name': 'Three;Other', 'room': 'L1'}}
    with app.app_context():
        identities = [tuple(r) for r in db.query('SELECT * FROM users ORDER BY id')]
        with pytest.raises(imp.ImportErrorReport, match='Identity conflict') as err:
            imp.import_timetable(app, 4, '2025-26', raw_data=(raw, {'CSE': 'CSE'}, extras))
        assert (second if roll == 'NEW' else roll) in str(err.value)
        assert identities == [tuple(r) for r in db.query('SELECT * FROM users ORDER BY id')]
        assert not db.query('SELECT 1 FROM second_faculty_assignments')
    assert snapshot(app) == before


def test_archive_year_actor_and_audit_are_distinct(app):
    load(app, 3, '2025-26', SEM3)
    token = term(app, 3, '2025-26')
    actor = admin_user(app)
    with app.app_context():
        conn = db.get_db()
        db.execute("UPDATE branches SET name='Computer Science'")
        lc.archive_terms(conn, [token], actor, acknowledge_warnings=True)
        row = lc.list_terms(conn)[0]
        assert (row['academic_year'], row['branch_name']) == ('2025-26', 'Computer Science')
        assert row['archived_by'] == actor['name']
        audit = db.query("SELECT actor_user_id, detail FROM audit_log WHERE action='semester.archive'", one=True)
        assert audit[0] == actor['id']
        assert audit[1].startswith('Semester 3, 2025-26, CSE archived')
        lc.restore_term(conn, token, actor, 'Check actor')
        assert lc.list_terms(conn)[0]['restored_by'] == actor['name']


def test_staff_username_with_different_employee_code_is_rejected(app):
    with app.app_context():
        db.get_db().execute("INSERT INTO users(role, username, name, emp_code, password_hash) "
                            "VALUES('hod','E77','Head','OTHER','x')")
        db.get_db().commit()
    with pytest.raises(imp.ImportErrorReport) as exc:
        load(app, 3, '2025-26', [('TT1', 'CS301', 'E77', 'R1')])
    assert 'Identity conflict' in ' '.join(exc.value.problems)


def test_archived_import_cannot_be_deleted(app):
    load(app, 3, '2025-26', SEM3)
    archive(app, 3, '2025-26')
    with app.app_context():
        blockers = imp.timetable_import_blockers(db.get_db(), 3, '2025-26')
    assert any('archived' in str(b) for b in blockers)


# --------------------------------------------------------------------------- #
# History for HOD / Dean
# --------------------------------------------------------------------------- #
def _closed_scored_form(app, sem, year, rolls, emp='T1'):
    sid = session_of(app, sem, year, emp)
    fid = make_form(app, sid, 'open', title=f'S{sem} {year}')
    for r in rolls:
        ok, msg = answer(app, sid, fid, r)
        assert ok, msg
    with app.app_context():
        services.set_form_status(fid, 'closed', admin_user(app)['id'])
    return fid


def test_history_is_term_labelled_and_includes_archived(app):
    from feedback_system import analytics
    load(app, 3, '2025-26', SEM3)
    _closed_scored_form(app, 3, '2025-26', ['R1', 'R2'])
    archive(app, 3, '2025-26')
    load(app, 4, '2025-26', [('TT1', 'CS401', 'T1', 'R1'), ('TT1', 'CS401', 'T1', 'R2')])
    _closed_scored_form(app, 4, '2025-26', ['R1'])
    with app.app_context():
        branch = db.get_db().execute('SELECT id FROM branches').fetchone()[0]
        hist = analytics.term_history([branch], category=None)
        assert len(hist) == 1 and hist[0]['teacher_emp_code'] == 'T1'
        assert [(t['label'], t['status']) for t in hist[0]['terms']] == [
            ('Semester 3, 2025-26, CSE', 'archived'), ('Semester 4, 2025-26, CSE', 'active')]
        assert hist[0]['terms'][1]['change'] is not None
        only = analytics.term_history([branch], term_status='archived', category=None)
        assert [t['status'] for t in only[0]['terms']] == ['archived']
        assert analytics.term_history([branch], subject_code='NOPE', category=None) == []
        assert analytics.term_history([], category=None) == []      # scope is respected


def test_history_pages_respect_role_scope(app):
    load(app, 3, '2025-26', SEM3)
    _closed_scored_form(app, 3, '2025-26', ['R1'])
    client = app.test_client()
    assert client.get('/hod/history').status_code in (302, 401, 403)
    assert client.get('/dean/historical').status_code in (302, 401, 403)


# --------------------------------------------------------------------------- #
# Admin pages
# --------------------------------------------------------------------------- #
def admin_client(app):
    client = app.test_client()
    r = login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    assert r.status_code == 302
    return client


def test_admin_archive_and_restore_through_the_pages(app):
    load(app, 3, '2025-26', SEM3)
    c = admin_client(app)
    page = c.get('/admin/semesters')
    assert page.status_code == 200 and 'Semester 3, 2025-26, CSE' in page.get_data(as_text=True)
    tok = get_csrf(page.get_data(as_text=True))
    r = c.post('/admin/semesters/archive', data={
        '_csrf': tok, 'term': term(app, 3, '2025-26'), 'acknowledge': '1', 'note': 'done'})
    assert r.status_code == 302
    html = c.get('/admin/semesters?status=archived').get_data(as_text=True)
    assert 'Archived' in html and 'Restore' in html
    tok = get_csrf(html)
    r = c.post('/admin/semesters/restore', data={
        '_csrf': tok, 'term': term(app, 3, '2025-26'), 'reason': 'needed again'})
    assert r.status_code == 302
    with app.app_context():
        assert not lc.any_archived(db.get_db())


def test_semester_pages_are_admin_only(app):
    c = app.test_client()
    for path in ('/admin/semesters',):
        assert c.get(path).status_code in (302, 401, 403)
    assert c.post('/admin/semesters/archive', data={'term': '1-1-1'}).status_code in (
        302, 400, 401, 403)


def test_import_page_reports_validation_problems_cleanly(app):
    import openpyxl
    app.config['ENFORCE_ARCHIVE_BEFORE_PROMOTION'] = True
    load(app, 3, '2025-26', SEM3)
    c = admin_client(app)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'CSE'
    ws.append(['U'])
    ws.append(['T'])
    ws.append(['IV Semester, Computer Science'])
    ws.append(['Time Table', 'Course Code', 'Course Name', 'Emp.Code', 'Emp.Name', 'Roll.No'])
    ws.append(['TT1', 'CS401', 'Algo', 'T2', 'Teacher T2', 'R1'])      # R1 still active in Sem 3
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    tok = get_csrf(c.get('/admin/import').get_data(as_text=True))
    r = c.post('/admin/import', data={'_csrf': tok, 'semester': '4', 'academic_year': '2025-26',
                                      'action': 'import',
                                      'workbook': (buf, 'sem4.xlsx')},
               content_type='multipart/form-data')
    text = r.get_data(as_text=True)
    assert r.status_code == 422, text[:500]
    assert 'Archive that semester' in text and 'Nothing was imported' in text


def _portal_user(app, role, username, branch_code):
    from feedback_system.security import hash_password
    with app.app_context():
        c = db.get_db()
        branch = c.execute('SELECT id FROM branches WHERE code=?', (branch_code,)).fetchone()[0]
        uid = db.insert_id(
            """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                                 is_active, onboarding_complete)
               VALUES(?,?,?,?,?,?,1,1)""",
            (role, username, username, f'{role} {username}', f'{username}@t.edu',
             hash_password('pw-12345')))
        c.execute('INSERT INTO user_department_scopes(user_id, branch_id, is_primary) '
                  'VALUES(?,?,1)', (uid, branch))
        c.commit()


def test_hod_and_dean_history_pages_are_scoped_to_their_departments(app):
    load(app, 3, '2025-26', SEM3, dept='CSE')
    load(app, 3, '2025-26', [('TX', 'EC301', 'OUTSIDE_SCOPE_TEACHER', 'E1')], dept='OUTSIDE_SCOPE_BRANCH')
    _closed_scored_form(app, 3, '2025-26', ['R1'], emp='T1')
    ece_sid = session_of(app, 3, '2025-26', 'OUTSIDE_SCOPE_TEACHER')
    fid = make_form(app, ece_sid, 'open', title='OUTSIDE_SCOPE_BRANCH round')
    assert answer(app, ece_sid, fid, 'E1')[0]
    with app.app_context():
        services.set_form_status(fid, 'closed', admin_user(app)['id'])
        ece_id = db.get_db().execute("SELECT id FROM branches WHERE code='OUTSIDE_SCOPE_BRANCH'").fetchone()[0]
    with app.app_context():
        lc.archive_terms(db.get_db(), [term(app, 3, '2025-26', 'CSE')], admin_user(app),
                         acknowledge_warnings=True)
    with app.app_context():       # the HOD only sees results the Dean has published
        c = db.get_db()
        cse = c.execute("SELECT id FROM branches WHERE code='CSE'").fetchone()[0]
        c.execute("INSERT OR IGNORE INTO dean_hod_phase_releases(branch_id, phase, published_at) "
                  "VALUES(?, 'phase1', CURRENT_TIMESTAMP)", (cse,))
        c.commit()
    for role, login_path, page in (('hod', '/hod/login', '/hod/history'),
                                   ('dean', '/dean/login', '/dean/historical')):
        _portal_user(app, role, f'{role.upper()}CSE', 'CSE')
        c = app.test_client()
        r = login(c, login_path, {'emp_code': f'{role.upper()}CSE', 'password': 'pw-12345'})
        assert r.status_code == 302, role
        html = c.get(page).get_data(as_text=True)
        # Archived semesters are hidden from HOD and Dean history pages (data stays stored).
        assert 'Semester 3, 2025-26, CSE' not in html
        assert 'OUTSIDE_SCOPE_TEACHER' not in html and 'OUTSIDE_SCOPE_BRANCH' not in html
        forged = c.get(f'{page}?branch_id={ece_id}')        # a department they do not own
        assert forged.status_code == 200 and 'OUTSIDE_SCOPE_TEACHER' not in forged.get_data(as_text=True)
        assert c.get(f'{page}?term_status=active').status_code == 200
        assert 'No closed feedback' in c.get(f'{page}?term_status=active').get_data(as_text=True)


@pytest.mark.parametrize("operation", ["archive", "restore"])
def test_required_audit_failure_rolls_back(app, monkeypatch, operation):
    load(app, 3, '2025-26', SEM3)
    actor = admin_user(app)
    tokens = [term(app, 3, '2025-26')]
    if operation == 'restore':
        archive(app, 3, '2025-26')
    else:
        load(app, 5, '2025-26', [('TT5', 'CS501', 'T2', 'R9')])
        tokens.append(term(app, 5, '2025-26'))
    original = lc.insert_audit
    writes = []

    def failing_writer(conn, *args, **kwargs):
        writes.append(args[0])
        if operation == 'archive' and len(writes) == 1:
            return original(conn, *args, **kwargs)
        # Real NOT NULL violation inside the new caller-owned transaction.
        return original(conn, None, actor=actor)

    monkeypatch.setattr(lc, 'insert_audit', failing_writer)
    with app.app_context():
        conn = db.get_db()
        def snapshot_state():
            return ([tuple(r) for r in conn.execute('SELECT * FROM semester_lifecycle ORDER BY id')],
                    [tuple(r) for r in conn.execute('SELECT * FROM audit_log ORDER BY id')])
        before = snapshot_state()
        with pytest.raises(Exception, match='(?i)null'):
            if operation == 'archive':
                lc.archive_terms(conn, tokens, actor, acknowledge_warnings=True)
            else:
                lc.restore_term(conn, tokens[0], actor, 'Restore for review')
        assert snapshot_state() == before
        assert len(writes) == len(tokens)


def assert_waits_for_commit(app, monkeypatch, holder, waiter, *, advisory=False):
    """Wait for PostgreSQL to identify the actual blocking backend before releasing."""
    import psycopg
    release = Event()
    pids = Queue()

    def worker(fn, pause):
        with app.app_context():
            conn = db.get_db()
            pid = conn.execute('SELECT pg_backend_pid()').fetchone()[0]
            conn.execute("SET lock_timeout = '15s'")
            if pause:
                commit = conn.commit
                def gated_commit():
                    if not release.is_set():
                        pids.put(pid)
                        assert release.wait(15)
                    commit()
                monkeypatch.setattr(conn, 'commit', gated_commit)
            else:
                pids.put(pid)
            return fn()

    with psycopg.connect(app.config['DATABASE_URL'], autocommit=True) as observer, ThreadPoolExecutor(2) as pool:
        first = pool.submit(worker, holder, True)
        try:
            blocker = pids.get(timeout=15)
            second = pool.submit(worker, waiter, False)
            waiting = pids.get(timeout=15)
            assert blocker != waiting
            deadline = monotonic() + 10
            while blocker not in observer.execute('SELECT pg_blocking_pids(%s)', (waiting,)).fetchone()[0]:
                if second.done():
                    second.result()
                    pytest.fail('Operation completed without waiting for its lock')
                assert monotonic() < deadline, 'Expected lock dependency was never observed'
                release.wait(0.02)
            if advisory:
                assert observer.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE pid=%s "
                    "AND locktype='advisory' AND NOT granted)", (waiting,)).fetchone()[0]
        finally:
            release.set()
        return first.result(), second.result()


@pytest.mark.parametrize("operation", ["close", "archive_summary", "strict_promotion", "target_import", "create_form"])
def test_postgres_lifecycle_lock_order(app, monkeypatch, operation):
    if not app.config['DATABASE_URL']:
        pytest.skip('Requires isolated PostgreSQL (FFS_TEST_PG_ADMIN_URL)')
    load(app, 3, '2025-26', SEM3)
    token = term(app, 3, '2025-26')
    actor = admin_user(app)
    def archive_target():
        return lc.archive_terms(db.get_db(), [token], actor, acknowledge_warnings=True)

    if operation in ('close', 'archive_summary'):
        sid = session_of(app, 3, '2025-26')
        fid = make_form(app, sid)
        def close():
            services.set_form_status(fid, 'closed', actor['id'])
        def wait_for_submission():
            if operation == 'archive_summary':
                with pytest.raises(lc.LifecycleError) as refused:
                    archive_target()
                assert 'still open' in ' '.join(refused.value.problems)
            close()
        submitted, _ = assert_waits_for_commit(
            app, monkeypatch, lambda: answer(app, sid, fid, 'R1'), wait_for_submission)
        assert submitted[0]
        with app.app_context():
            assert archive_target()[0]['summary']['submissions'] == 1
        assert not answer(app, sid, fid, 'R2')[0]
    elif operation == 'strict_promotion':
        app.config['ENFORCE_ARCHIVE_BEFORE_PROMOTION'] = True
        archive(app, 3, '2025-26')
        result, _ = assert_waits_for_commit(
            app, monkeypatch,
            lambda: load(app, 4, '2025-26', [('TT4', 'CS401', 'T2', 'R1')]),
            lambda: lc.restore_term(db.get_db(), token, actor, 'Restore for review'), advisory=True)
        assert result['enrollments'] == 1
        with app.app_context():
            assert not lc.is_term_archived(db.get_db(), *lc.parse_term(token))
    elif operation == 'create_form':
        sid = session_of(app, 3, '2025-26')

        def create_draft():
            with pytest.raises(lc.SemesterArchived):
                make_form(app, sid, 'draft')

        assert_waits_for_commit(app, monkeypatch, archive_target, create_draft, advisory=True)
        assert snapshot(app)['feedback_forms'] == 0
    else:
        _, archived = assert_waits_for_commit(
            app, monkeypatch, lambda: load(app, 3, '2025-26', SEM3 + [('TT1', 'CS301', 'T1', 'R3')]),
            archive_target, advisory=True)
        assert archived[0]['summary']['students'] == 3


@pytest.mark.parametrize('role, username, active, teacher, roll', [
    ('dean', 'E77', 0, 'E77', 'R1'),
    ('admin', 'E77', 1, 'E77', 'R1'),
    ('hod', 'hod:faculty:7', 1, 'T1', 'E77'),
    ('dean', 'E77', 1, 'E77', 'E77'),
])
def test_staff_teaching_exception_rejects_other_conflicts(app, role, username, active, teacher, roll):
    with app.app_context():
        db.execute("""INSERT INTO users(role, username, name, emp_code, password_hash, is_active)
                      VALUES(?, ?, 'Staff', 'E77', 'x', ?)""", (role, username, active))
    before = snapshot(app)
    with pytest.raises(imp.ImportErrorReport, match='Identity conflict'):
        load(app, 3, '2025-26', [('TT1', 'CS301', teacher, roll)])
    assert snapshot(app) == before
