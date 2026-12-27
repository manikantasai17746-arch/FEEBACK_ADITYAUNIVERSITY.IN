"""Business logic for the feedback system.

All functions are additive to the existing schema and operate on real data.
Anonymity is enforced here: every teacher-facing query reads from the
``anonymous_answers`` view (which has no student linkage) or aggregates
without ever selecting student identity.
"""
import csv
import json
import io
import os
from datetime import datetime, timedelta, timezone

from flask import flash, g, has_request_context

from . import db, scoring
from . import semester_lifecycle as lifecycle
from .security import audit


# --------------------------------------------------------------------------- #
# Reference / option lists
# --------------------------------------------------------------------------- #
def academic_years():
    return db.query('SELECT * FROM academic_years ORDER BY name DESC')


def semesters():
    return db.query('SELECT * FROM semesters ORDER BY number')


def branches():
    return db.query('''SELECT l.id, l.code, l.name, b.school_code FROM department_labels l
                       JOIN branches b ON b.id=l.id ORDER BY l.code, l.id''')


def timetables(include_deleted=False):
    sql = """SELECT t.*, b.code AS branch, s.number AS semester, ay.name AS academic_year
             FROM timetables t JOIN department_labels b ON b.id=t.branch_id
             JOIN semesters s ON s.id=t.semester_id
             LEFT JOIN academic_years ay ON ay.id=t.academic_year_id"""
    if not include_deleted:
        sql += ' WHERE t.is_deleted=0'
    return db.query(sql + ' ORDER BY b.code, t.code')


def subjects_list(search=None, branch_id=None):
    sql = """SELECT course_code, course_name, COUNT(DISTINCT emp_code) AS teachers,
                    COUNT(DISTINCT dept) AS branches
             FROM assignments {where}
             GROUP BY course_code, course_name ORDER BY course_code"""
    args = []
    conds = []
    if search:
        conds.append('(course_code LIKE ? OR course_name LIKE ?)')
        args += [f'%{search}%', f'%{search}%']
    if branch_id:       # assignments.dept holds the branch code
        conds.append('dept IN (SELECT code FROM branches WHERE id=?)')
        args.append(branch_id)
    where = ('WHERE ' + ' AND '.join(conds)) if conds else ''
    return db.query(sql.format(where=where), tuple(args))


# Admin display only. As in the HOD lab list, an explicit lab instructor
# takes precedence over the main instructor. Feedback ownership stays unchanged.
_ADMIN_TEACHING_ROLES = """
    SELECT id AS session_id, teacher_user_id AS faculty_id, 'Main' AS duty, NULL AS assignment_room
    FROM class_sessions
    UNION ALL
    SELECT cs.id, COALESCE(l.lab_teacher_user_id, cs.teacher_user_id), 'Lab', l.room
    FROM class_sessions cs
    JOIN teacher_subject_settings ts ON ts.session_id=cs.id AND ts.lab_status='available'
    LEFT JOIN lab_faculty_assignments l ON l.session_id=cs.id AND l.status='confirmed'
        AND l.main_teacher_user_id=cs.teacher_user_id
    UNION ALL
    SELECT a.session_id, a.second_teacher_user_id, 'Second Faculty', a.room
    FROM second_faculty_assignments a
    JOIN class_sessions cs ON cs.id=a.session_id
    WHERE a.status='confirmed' AND a.removed_at IS NULL
      AND (a.main_teacher_user_id IS NULL OR a.main_teacher_user_id=cs.teacher_user_id)
      AND a.second_teacher_user_id<>cs.teacher_user_id
"""


def admin_teacher_sessions(uid):
    """One row per class with all this teacher's roles; archived semesters are hidden."""
    rows = db.query(f"""SELECT session_info.*, r.duty,
               COALESCE(NULLIF(TRIM(r.assignment_room), ''), TRIM(ts.room)) AS room_no
        FROM ({SESSION_SELECT} WHERE cs.is_deleted=0 AND t.is_deleted=0
              AND NOT {lifecycle.archived_term_clause('t')}) session_info
        JOIN ({_ADMIN_TEACHING_ROLES}) r ON r.session_id=session_info.id
        LEFT JOIN teacher_subject_settings ts ON ts.session_id=session_info.id
        WHERE r.faculty_id=?
        ORDER BY session_info.subject_code, session_info.branch, session_info.period_no,
                 session_info.id""", (uid,))
    sessions = {}
    for row in rows:
        if row['id'] not in sessions:
            sessions[row['id']] = dict(row, roles=set(), rooms=set())
        entry = sessions[row['id']]
        entry['roles'].add(row['duty'])
        if row['room_no']:
            entry['rooms'].add(row['room_no'])
    return list(sessions.values())


def teachers_list(search=None, limit=None, offset=0, branch_id=None):
    where = "WHERE u.role='teacher'"
    args = []
    join_extra = ''
    if branch_id:       # only teachers teaching in the department, counting its sessions only
        join_extra = ' AND t.branch_id=?'
        args.append(branch_id)
        where += ' AND cs.session_id IS NOT NULL'
    if search:
        where += ' AND (u.name LIKE ? OR u.emp_code LIKE ?)'
        args += [f'%{search}%', f'%{search}%']
    sql = f"""SELECT u.id, u.name, u.emp_code, u.status, u.is_active, u.email, u.designation,
                     COUNT(DISTINCT cs.session_id) AS sessions,
                     COUNT(DISTINCT cs.subject_code) AS subjects
              FROM users u LEFT JOIN (
                  SELECT r.faculty_id, r.session_id, c.subject_code
                  FROM ({_ADMIN_TEACHING_ROLES}) r
                  JOIN class_sessions c ON c.id=r.session_id AND c.is_deleted=0
                  JOIN timetables t ON t.id=c.timetable_id AND t.is_deleted=0{join_extra}
                      AND NOT {lifecycle.archived_term_clause('t')}
              ) cs ON cs.faculty_id=u.id
              {where} GROUP BY u.id ORDER BY u.name"""
    if limit:
        sql += f' LIMIT {int(limit)} OFFSET {int(offset)}'
    return db.query(sql, tuple(args))


def teachers_count(search=None):
    where, args = "role='teacher'", ()
    if search:
        where += ' AND (name LIKE ? OR emp_code LIKE ?)'
        args = (f'%{search}%', f'%{search}%')
    return db.query(f'SELECT COUNT(*) c FROM users WHERE {where}', args, one=True)['c']


def _student_directory(search=None, branch=None, *, uid=None, count=False):
    """Use the same enrollment order for directory rows and the semester picker."""
    from .semester_lifecycle import archived_term_clause
    filters = ["u.role='student'"]
    args = []
    if search:
        filters.append('UPPER(u.roll) LIKE UPPER(?)')
        args.append(f'%{search}%')
    if uid is not None:
        filters.append('u.id=?')
        args.append(uid)
    # Preserve accounts with no enrollment. A deleted timetable cannot be current.
    sql = f"""
        WITH history AS (
            SELECT u.id, u.roll, u.status, u.is_active, t.id AS timetable_id,
                   t.code AS timetable, t.branch_id, b.code AS branch,
                   s.number AS semester, ay.name AS academic_year,
                   CASE WHEN {archived_term_clause('t')} THEN 1 ELSE 0 END AS archived
            FROM users u
            LEFT JOIN (enrollments e JOIN timetables t
                       ON t.id=e.timetable_id AND t.is_deleted=0)
              ON e.student_user_id=u.id AND e.is_deleted=0
            LEFT JOIN department_labels b ON b.id=t.branch_id
            LEFT JOIN semesters s ON s.id=t.semester_id
            LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
            WHERE {' AND '.join(filters)}
        ), ranked AS (
            SELECT history.*, ROW_NUMBER() OVER (
                PARTITION BY id ORDER BY archived, COALESCE(academic_year,'') DESC,
                                         semester DESC, timetable_id DESC
            ) AS term_rank FROM history
        )
        SELECT {'COUNT(*) AS c' if count else '*'} FROM ranked
        WHERE {'term_rank=1' if uid is None else 'timetable_id IS NOT NULL'}"""
    if branch:
        sql += ' AND branch_id=?'
        args.append(branch)
    if not count:
        sql += ' ORDER BY roll, id, term_rank'
    return sql, args


def student_terms(uid):
    sql, args = _student_directory(uid=uid)
    return db.query(sql, tuple(args))


def students_list(search=None, branch=None, limit=None, offset=0):
    sql, args = _student_directory(search, branch)
    if limit:
        sql += f' LIMIT {int(limit)} OFFSET {int(offset)}'
    return db.query(sql, tuple(args))


def students_count(search=None, branch=None):
    sql, args = _student_directory(search, branch, count=True)
    return db.query(sql, tuple(args), one=True)['c']


# --------------------------------------------------------------------------- #
# Sessions and eligibility
# --------------------------------------------------------------------------- #
SESSION_SELECT = """SELECT cs.*, t.code AS timetable, t.name AS timetable_name,
    t.id AS tt_id, b.id AS branch_id, b.code AS branch, b.name AS branch_name,
    s.id AS semester_id, s.number AS semester, ay.id AS year_id, ay.name AS academic_year,
    u.name AS teacher_name, u.emp_code AS teacher_emp
    FROM class_sessions cs
    JOIN timetables t ON t.id=cs.timetable_id
    JOIN department_labels b ON b.id=t.branch_id
    JOIN semesters s ON s.id=t.semester_id
    LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
    LEFT JOIN users u ON u.id=cs.teacher_user_id"""


def session(session_id):
    return db.query(SESSION_SELECT + ' WHERE cs.id=?', (session_id,), one=True)


def sessions_for_timetable(timetable_id, include_deleted=False):
    sql = SESSION_SELECT + ' WHERE cs.timetable_id=?'
    if not include_deleted:
        sql += ' AND cs.is_deleted=0'
    return db.query(sql + ' ORDER BY cs.period_no, cs.subject_code', (timetable_id,))


# A removed / TC student (is_active=0) is no longer expected to answer anything.
_STUDENT_ACTIVE = ('EXISTS (SELECT 1 FROM users au WHERE au.id={col} '
                   'AND au.is_active=1)')
# ...but on a form they already answered they stay counted, so completion never exceeds 100%.
_ACTIVE_OR_SUBMITTED = ('(' + _STUDENT_ACTIVE + ' OR EXISTS (SELECT 1 FROM submissions sx '
                        'WHERE sx.form_id={form} AND sx.student_user_id={col}))')
# A class its teacher was replaced on is closed to everyone who has not already answered.
_NOT_REPLACED = ('NOT EXISTS (SELECT 1 FROM class_replacements cr '
                 'WHERE cr.old_session_id={col} AND cr.ended_at IS NULL)')


def eligible_students(session_id):
    return db.query("""SELECT u.id, u.roll FROM session_students ss
        JOIN users u ON u.id=ss.student_user_id
        WHERE ss.session_id=? AND u.is_active=1 ORDER BY u.roll""",
        (session_id,))


def eligible_counts(session_ids):
    """{session_id: eligible students} in ONE query (avoids N round trips)."""
    ids = [int(i) for i in session_ids]
    if not ids:
        return {}
    marks = ','.join('?' * len(ids))
    out = {i: 0 for i in ids}
    for r in db.query('SELECT session_id, COUNT(*) c FROM session_students ss '
                      f'WHERE session_id IN ({marks}) AND '
                      + _STUDENT_ACTIVE.format(col='ss.student_user_id')
                      + ' GROUP BY session_id', ids):
        out[r['session_id']] = r['c']
    return out


def eligible_count(session_id):
    return db.query('SELECT COUNT(*) c FROM session_students ss WHERE session_id=? AND '
                    + _STUDENT_ACTIVE.format(col='ss.student_user_id'),
                    (session_id,), one=True)['c']


def student_sessions(student_user_id, *, timetable_id=None):
    sql = SESSION_SELECT + """ JOIN session_students ss ON ss.session_id=cs.id
        WHERE ss.student_user_id=? AND cs.is_deleted=0"""
    args = (student_user_id,)
    if timetable_id is not None:
        sql += ' AND t.id=?'
        args += (timetable_id,)
    return db.query(sql + ' ORDER BY cs.period_no, cs.subject_code', args)


def student_is_eligible(student_user_id, session_id):
    return db.query('SELECT 1 FROM session_students WHERE session_id=? AND student_user_id=?',
                    (session_id, student_user_id), one=True) is not None


# --------------------------------------------------------------------------- #
# Form scope: the teaching sessions a form covers (migration v5)
# --------------------------------------------------------------------------- #
def form_session_ids(form_id):
    """Ordered session ids this form is distributed to."""
    return [r['session_id'] for r in db.query(
        'SELECT session_id FROM form_sessions WHERE form_id=? ORDER BY session_id', (form_id,))]


def form_teachers_map(form_ids):
    """{form_id: ["NAME (emp_code)", ...]} - faculty identity for each form.

    Category-aware (Phase 5B / Phase 1 correctness):
    * ``second`` forms -> Second Faculty from ``second_faculty_assignments``
    * ``main`` / ``lab`` / legacy forms -> Theory Faculty from ``class_sessions``
    """
    ids = [i for i in dict.fromkeys(form_ids or []) if i]
    out = {i: [] for i in ids}
    if not ids:
        return out
    ph = ','.join('?' * len(ids))
    # One query: Main/Lab via session teacher; Second via SFA second teacher.
    rows = db.query(
        f"""SELECT DISTINCT f.id AS form_id, u.name, u.emp_code
            FROM feedback_forms f
            LEFT JOIN second_faculty_assignments sfa
                   ON sfa.id = f.second_faculty_assignment_id
                  AND COALESCE(f.category, 'main') = 'second'
            LEFT JOIN form_sessions fs ON fs.form_id = f.id
            LEFT JOIN class_sessions cs ON cs.id = fs.session_id
            JOIN users u ON u.id = CASE
                WHEN COALESCE(f.category, 'main') = 'second'
                     THEN sfa.second_teacher_user_id
                ELSE cs.teacher_user_id
            END
            WHERE f.id IN ({ph})
            ORDER BY u.name""", tuple(ids))
    for r in rows:
        if r['name']:
            label = (f"{r['name']} ({r['emp_code']})" if r['emp_code'] else r['name'])
            if label not in out[r['form_id']]:
                out[r['form_id']].append(label)
    return out


def form_sessions_rows(form_id):
    """Full teaching-session rows covered by a form."""
    sql = SESSION_SELECT + """ JOIN form_sessions fs ON fs.session_id=cs.id
        WHERE fs.form_id=? ORDER BY b.code, t.code, cs.period_no, cs.subject_code"""
    return db.query(sql, (form_id,))


def form_is_subject_scoped(form):
    return bool(form) and (form['scope'] or 'session') == 'subject'


# Keep timetable attribution, but exclude registrations made after the form
# closed. Legacy forms without a saved list still use session membership.
FORM_STUDENT_JOIN = """JOIN session_students ss ON ss.session_id=fs.session_id
    AND (EXISTS (SELECT 1 FROM form_eligible_students e
                 WHERE e.form_id=fs.form_id AND e.student_user_id=ss.student_user_id)
         OR NOT EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=fs.form_id))"""


def eligible_student_ids_for_form(form_id):
    return {r['student_user_id'] for r in db.query(
        f"""SELECT DISTINCT ss.student_user_id FROM form_sessions fs
            {FORM_STUDENT_JOIN}
            WHERE fs.form_id=? AND
            {_ACTIVE_OR_SUBMITTED.format(col='ss.student_user_id', form='fs.form_id')}""",
        (form_id,))}


def eligible_count_for_form(form_id):
    return eligible_counts_for_forms([form_id]).get(int(form_id), 0) if form_id else 0


def eligible_counts_for_forms(form_ids):
    """{form_id: eligible student count} for many forms in one query.

    Same numbers as calling :func:`eligible_count_for_form` per form (distinct
    students across every session the form covers); forms with none map to 0.
    """
    ids = list(dict.fromkeys(int(i) for i in form_ids if i))
    out = {i: 0 for i in ids}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        ph = ','.join('?' * len(chunk))
        for r in db.query(
                f"""SELECT fs.form_id, COUNT(DISTINCT ss.student_user_id) AS c
                    FROM form_sessions fs
                    {FORM_STUDENT_JOIN}
                    WHERE fs.form_id IN ({ph}) AND
                    {_ACTIVE_OR_SUBMITTED.format(col='ss.student_user_id', form='fs.form_id')}
                    GROUP BY fs.form_id""", tuple(chunk)):
            out[r['form_id']] = r['c']
    return out


def response_counts_for_forms(form_ids):
    """{form_id: submission count} for many forms in one query (missing -> 0)."""
    ids = list(dict.fromkeys(int(i) for i in form_ids if i))
    out = {i: 0 for i in ids}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        ph = ','.join('?' * len(chunk))
        for r in db.query(
                f'SELECT form_id, COUNT(*) AS c FROM submissions '
                f'WHERE form_id IN ({ph}) GROUP BY form_id', tuple(chunk)):
            out[r['form_id']] = r['c']
    return out


def publication_infos(pairs):
    """{(form_id, session_id): publication row} for many forms in one query."""
    pairs = [(int(f), int(s)) for f, s in pairs if f and s]
    out = {}
    fids = list(dict.fromkeys(f for f, _ in pairs))
    wanted = set(pairs)
    for start in range(0, len(fids), 400):
        chunk = fids[start:start + 400]
        ph = ','.join('?' * len(chunk))
        for r in db.query(
                f"""SELECT rp.*, u.name AS published_by_name
                    FROM result_publications rp LEFT JOIN users u ON u.id=rp.published_by
                    WHERE rp.form_id IN ({ph})""", tuple(chunk)):
            key = (r['form_id'], r['session_id'])
            if key in wanted:
                out[key] = r
    return out


def eligible_count_for_sessions(session_ids):
    """Distinct ACTIVE students enrolled in any of the given sessions.

    Used for teacher-scoped numbers: a teacher's eligible population is only
    the students of the sessions they teach, never the whole form's audience.
    """
    ids = [int(i) for i in (session_ids or [])]
    if not ids:
        return 0
    ph = ','.join('?' * len(ids))
    return db.query(
        f"""SELECT COUNT(DISTINCT ss.student_user_id) c FROM session_students ss
            JOIN users u ON u.id=ss.student_user_id
            WHERE ss.session_id IN ({ph}) AND u.is_active=1""",
        tuple(ids), one=True)['c']


_ELIGIBLE_SELECT = f"""SELECT DISTINCT u.id, u.roll, u.name,
        t.code AS timetable, t.name AS timetable_name, b.code AS branch,
        b.name AS branch_name, s.number AS semester, ay.name AS academic_year
    FROM form_sessions fs
    {FORM_STUDENT_JOIN}
    JOIN users u ON u.id=ss.student_user_id
    JOIN class_sessions cs ON cs.id=fs.session_id
    JOIN timetables t ON t.id=cs.timetable_id
    JOIN department_labels b ON b.id=t.branch_id
    JOIN semesters s ON s.id=t.semester_id
    LEFT JOIN academic_years ay ON ay.id=t.academic_year_id"""


def eligible_students_for_form(form_id):
    """Every distinct, active student eligible for a form, with academic detail.

    A student must be on the saved eligibility list when present and
    on one of the covered sessions in ``session_students``
    (i.e. the timetable assigns that subject/teacher to them).  DISTINCT keeps a
    student from appearing twice when they are in several covered sessions.
    """
    return db.query(_ELIGIBLE_SELECT + """
        WHERE fs.form_id=? AND u.is_active=1
        ORDER BY u.roll""", (form_id,))


def not_submitted_students_for_form(form_id):
    """Eligible students who have not submitted this form yet."""
    return db.query(_ELIGIBLE_SELECT + """
        WHERE fs.form_id=? AND u.is_active=1
          AND u.id NOT IN (SELECT student_user_id FROM submissions WHERE form_id=?)
        ORDER BY u.roll""", (form_id, form_id))


def pending_by_teacher(form_id):
    """Pending (not yet submitted) eligible students of a form, grouped by teacher.

    Read-only: it never writes to ``submissions`` or ``answers``, and it only
    exposes roll numbers plus counts - no names and no answer content.

    A student is pending for a teacher when the student sits in one of that
    teacher's covered sessions and has no submission for the form.  For
    second-faculty forms the teacher is the confirmed second faculty member.
    Returns a list of dicts sorted by teacher name.
    """
    form = get_form(form_id)
    if not form:
        return []
    second = (form['category'] or 'main') == 'second'
    rows = db.query(f"""SELECT cs.id AS session_id, cs.subject_code, cs.subject_name,
            cs.teacher_user_id AS t1, sfa.second_teacher_user_id AS t2, sfa.id AS sfa_id,
            u.id AS student_id, u.roll AS roll, t.code AS timetable,
            CASE WHEN sb.id IS NULL THEN 0 ELSE 1 END AS done
        FROM form_sessions fs
        JOIN class_sessions cs ON cs.id=fs.session_id AND cs.is_deleted=0
        JOIN timetables t ON t.id=cs.timetable_id
        {FORM_STUDENT_JOIN}
        JOIN users u ON u.id=ss.student_user_id AND u.is_active=1
        LEFT JOIN submissions sb ON sb.form_id=fs.form_id AND sb.student_user_id=u.id
        LEFT JOIN second_faculty_assignments sfa
               ON sfa.session_id=cs.id AND sfa.status='confirmed'
        WHERE fs.form_id=?""", (form_id,))
    # A second-faculty form belongs to ONE assignment: a session with several
    # confirmed second faculty must not show them all under every second form.
    own_sfa = form['second_faculty_assignment_id'] if second else None
    groups = {}
    for r in rows:
        if own_sfa and r['sfa_id'] != own_sfa:
            continue
        tid = r['t2'] if second else r['t1']
        if not tid:
            continue
        g = groups.setdefault(tid, {'teacher_user_id': tid, 'eligible': set(),
                                    'submitted': set(), 'pending': {},
                                    'subjects': {}, 'sections': set()})
        g['eligible'].add(r['student_id'])
        g['sections'].add(r['timetable'])
        if r['subject_code']:
            g['subjects'][r['subject_code']] = r['subject_name'] or r['subject_code']
        if r['done']:
            g['submitted'].add(r['student_id'])
        else:
            g['pending'][r['student_id']] = r['roll']
    if not groups:
        return []
    ids = list(groups)
    ph = ','.join('?' * len(ids))
    info = {t['id']: t for t in db.query(
        f'SELECT id, name, emp_code, email FROM users WHERE id IN ({ph})', tuple(ids))}
    out = []
    for tid, g in groups.items():
        t = info.get(tid)
        out.append({
            'teacher_user_id': tid,
            'teacher_name': (t['name'] if t else None) or 'Unknown faculty',
            'emp_code': t['emp_code'] if t else None,
            'email': ((t['email'] if t else None) or '').strip(),
            'eligible': len(g['eligible']),
            'submitted': len(g['submitted']),
            'pending': len(g['pending']),
            'pending_rolls': sorted(r for r in g['pending'].values() if r),
            'subjects': sorted(g['subjects'].values()),
            'sections': sorted(x for x in g['sections'] if x),
        })
    out.sort(key=lambda x: (x['teacher_name'] or '').lower())
    return out


def submitted_students_for_form(form_id):
    """Students (with academic detail) whose submission was recorded for a form.

    Only completion data is read here — the submitted answers are never joined,
    so the anonymity of the response content is preserved.
    """
    return db.query("""SELECT u.id, u.roll, u.name, sb.submitted_at,
            t.code AS timetable, t.name AS timetable_name, b.code AS branch,
            b.name AS branch_name, s.number AS semester, ay.name AS academic_year
        FROM submissions sb
        JOIN users u ON u.id=sb.student_user_id
        LEFT JOIN class_sessions cs ON cs.id=sb.session_id
        LEFT JOIN timetables t ON t.id=cs.timetable_id
        LEFT JOIN department_labels b ON b.id=t.branch_id
        LEFT JOIN semesters s ON s.id=t.semester_id
        LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
        WHERE sb.form_id=? ORDER BY u.roll""", (form_id,))


def student_form_session(student_user_id, form_id):
    """The covered session through which this student reaches the form."""
    return db.query("""SELECT fs.session_id FROM form_sessions fs
        JOIN session_students ss ON ss.session_id=fs.session_id
        WHERE fs.form_id=? AND ss.student_user_id=?
          AND """ + _NOT_REPLACED.format(col='fs.session_id') + """
        ORDER BY fs.session_id LIMIT 1""",
        (form_id, student_user_id), one=True)


def student_eligible_for_form(student_user_id, form_id):
    return db.query("""SELECT 1 FROM form_sessions fs
        JOIN session_students ss ON ss.session_id=fs.session_id
        JOIN users u ON u.id=ss.student_user_id AND u.is_active=1
        WHERE fs.form_id=? AND ss.student_user_id=?
          AND """ + _NOT_REPLACED.format(col='fs.session_id') + """ LIMIT 1""",
        (form_id, student_user_id), one=True) is not None


# --------------------------------------------------------------------------- #
# Forms
# --------------------------------------------------------------------------- #
FORM_SELECT = """SELECT f.*, cs.period_no,
    t.code AS timetable, b.code AS branch, b.name AS branch_name,
    s.number AS semester, ay.name AS academic_year,
    u.name AS teacher_name, u.emp_code AS teacher_emp, u.designation AS teacher_designation
    FROM feedback_forms f
    LEFT JOIN class_sessions cs ON cs.id=f.session_id
    LEFT JOIN timetables t ON t.id=f.timetable_id
    LEFT JOIN department_labels b ON b.id=f.branch_id
    LEFT JOIN semesters s ON s.id=f.semester_id
    LEFT JOIN academic_years ay ON ay.id=f.academic_year_id
    LEFT JOIN second_faculty_assignments sfa
           ON sfa.id=f.second_faculty_assignment_id AND f.category='second'
    LEFT JOIN users u ON u.id=(CASE WHEN f.category='second'
                                    THEN sfa.second_teacher_user_id
                                    ELSE cs.teacher_user_id END)"""


def get_form(form_id, include_deleted=False):
    sql = FORM_SELECT + ' WHERE f.id=?'
    if not include_deleted:
        sql += ' AND f.is_deleted=0'
    return db.query(sql, (form_id,), one=True)


def form_questions(form_id):
    questions = db.query('SELECT * FROM form_questions WHERE form_id=? ORDER BY position, id',
                         (form_id,))
    if not questions:
        return []
    # One query for every option of the form (was: one query per question).
    by_q = {}
    for o in db.query(
            'SELECT * FROM question_options WHERE question_id IN '
            '(SELECT id FROM form_questions WHERE form_id=?) ORDER BY position, id',
            (form_id,)):
        o = dict(o)
        by_q.setdefault(o['question_id'], []).append(o)
    out = []
    for q in questions:
        q = dict(q)
        q['options'] = by_q.get(q['id'], [])
        out.append(q)
    return out


DEFAULT_INSTRUCTIONS = (
    "Please answer every question honestly and thoughtfully. Your responses are "
    "anonymous and will not be shared with the faculty member in a way that "
    "identifies you. The feedback is used only to improve teaching and learning. "
    "You can submit this form only once.")


class AuthSettingLocked(Exception):
    """'Authentication Required' cannot change once a form has been published."""


def parse_auth_required(value):
    """Normalise the form's auth setting. None means "not specified".

    Strict: any other value raises ValueError, so a typo can never silently
    turn protection off.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return 1 if value else 0
    text = str(value).strip().lower()
    if text in ('1', 'true', 'on', 'yes'):
        return 1
    if text in ('0', 'false', 'off', 'no'):
        return 0
    raise ValueError('auth_required must be 0 or 1')


def auth_setting_problem(form_id, value):
    """An error message if saving ``value`` would change a locked setting, else None.

    Raises ValueError for an unrecognised value. A new form (no id) is never locked.
    """
    parsed = parse_auth_required(value)
    if parsed is None or not form_id:
        return None
    row = db.query('SELECT status, auth_required, published_at FROM feedback_forms WHERE id=?',
                   (form_id,), one=True)
    if row is None or int(row['auth_required'] or 0) == parsed:
        return None
    if row['status'] != 'draft' or row['published_at']:
        return 'Authentication Required is locked because this form has been published.'
    return None


def save_form(payload, questions, admin_id, form_id=None, session_ids=None):
    """Create or update a form and replace its questions.

    ``payload`` holds the form-level configuration; ``questions`` is a list of
    dicts each with text/qtype/is_required/options[{label,value}].
    ``session_ids`` is the set of teaching sessions the form is distributed to.
    When it is omitted the form covers exactly its own ``session_id`` (the
    historical, session-scoped behaviour).
    """
    conn = db.get_db()
    try:
        lifecycle.lock_lifecycle(conn)
        saved_id = _write_form(conn, payload, questions, admin_id, form_id, session_ids)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    # A new Phase 1 / Phase 2 form switches the department's teacher report link OFF.
    phase = payload.get('phase') or phase_from_title(payload.get('title'))
    if not form_id and phase in PHASE_LABELS and payload.get('branch_id'):
        from . import teacher_report
        teacher_report.set_download_enabled([payload['branch_id']], False)
    return saved_id


def _write_form(conn, payload, questions, admin_id, form_id, session_ids):
    now = datetime.utcnow().isoformat(timespec='seconds')
    if session_ids is None:
        session_ids = [payload.get('session_id')] if payload.get('session_id') else []
    session_ids = list(dict.fromkeys(sid for sid in session_ids if sid))
    # Backstop: no form may be created for, or moved into, an archived semester.
    lifecycle.assert_sessions_not_archived(conn, session_ids + [payload.get("session_id")])
    if lifecycle.is_term_archived(conn, payload.get("academic_year_id"), payload.get("semester_id"),
                                  payload.get("branch_id")):
        raise lifecycle.SemesterArchived(lifecycle.ARCHIVED_MESSAGE)
    if form_id:
        lifecycle.assert_form_not_archived(conn, form_id)
    fields = dict(
        title=(payload.get('title') or 'Untitled feedback form').strip()[:200],
        instructions=((payload.get('instructions') or '').strip() or DEFAULT_INSTRUCTIONS)[:2000],
        academic_year_id=payload.get('academic_year_id'),
        semester_id=payload.get('semester_id'),
        branch_id=payload.get('branch_id'),
        timetable_id=payload.get('timetable_id'),
        session_id=payload.get('session_id'),
        scope=payload.get('scope') or 'session',
        subject_code=payload.get('subject_code'),
        subject_name=payload.get('subject_name'),
    )
    if 'deadline_at' in payload:
        fields['deadline_at'] = payload.get('deadline_at')
    if 'phase' in payload:
        fields['phase'] = payload.get('phase') if payload.get('phase') in PHASE_LABELS else None
    # Optional category / second-faculty linkage (HOD or admin). Defaults keep
    # existing behaviour: category='main', no second_faculty_assignment_id.
    category = (payload.get('category') or 'main').strip().lower()
    if category not in ('main', 'second', 'lab', 'subject_only', 'any'):
        category = 'main'
    fields['category'] = category
    # Phase 5A: a lab form carries its lab_faculty_assignment_id (None otherwise).
    if 'lab_faculty_assignment_id' in payload:
        try:
            lfa = payload.get('lab_faculty_assignment_id')
            fields['lab_faculty_assignment_id'] = int(lfa) if lfa else None
        except (TypeError, ValueError):
            fields['lab_faculty_assignment_id'] = None
    if 'category_basis' in payload:
        fields['category_basis'] = payload.get('category_basis')
    sfa_id = payload.get('second_faculty_assignment_id')
    if sfa_id is not None:
        try:
            fields['second_faculty_assignment_id'] = int(sfa_id) if sfa_id else None
        except (TypeError, ValueError):
            fields['second_faculty_assignment_id'] = None
    # Authentication Required (student authenticator).  Set explicitly here on
    # every creation path, so the rule does not depend on the column default.
    # New forms default to ON; an explicit OFF must be chosen by Admin/HOD.
    requested_auth = parse_auth_required(payload.get('auth_required'))
    if form_id:
        if requested_auth is not None:
            current = db.query('SELECT auth_required FROM feedback_forms WHERE id=?',
                               (form_id,), one=True)
            if current is not None and requested_auth != int(current['auth_required'] or 0):
                # Lock (H1 + M3).  The change is written only while the form has never
                # been published.  ``published_at`` is sticky: it survives a revert to
                # draft, so a form that was ever published keeps its setting.  The
                # check and the write are one UPDATE, so a publish that commits first
                # makes rowcount 0 and the change is refused.
                cur = conn.execute(
                    'UPDATE feedback_forms SET auth_required=?, updated_at=? '
                    "WHERE id=? AND status='draft' AND published_at IS NULL",
                    (requested_auth, now, form_id))
                if cur.rowcount != 1:
                    conn.rollback()
                    raise AuthSettingLocked(
                        'Authentication Required is locked because this form has been published.')
        sets = ', '.join(f'{k}=?' for k in fields)
        conn.execute(f'UPDATE feedback_forms SET {sets}, updated_at=? WHERE id=?',
                     (*fields.values(), now, form_id))
    else:
        fields['auth_required'] = 1 if requested_auth is None else requested_auth
        cols = ', '.join(fields)
        qs = ', '.join('?' for _ in fields)
        form_id = db.insert_id(
            f'INSERT INTO feedback_forms({cols}, status, created_by, created_at, updated_at) '
            f"VALUES({qs}, 'draft', ?, ?, ?)",
            (*fields.values(), admin_id, now, now))

    # Record exactly which teaching sessions this form is distributed to.  This
    # is the single source of truth for eligibility and for the student list.
    conn.execute('DELETE FROM form_sessions WHERE form_id=?', (form_id,))
    if session_ids:
        # one multi-row INSERT instead of one statement per session
        conn.execute(
            'INSERT OR IGNORE INTO form_sessions(form_id, session_id) VALUES '
            + ','.join('(?,?)' for _ in session_ids),
            [v for sid in session_ids for v in (form_id, sid)])

    # replace questions (answers reference questions; only safe before publish).
    # Batched: each statement is a network round trip on the hosted database,
    # so questions and their options go in as two multi-row INSERTs.
    conn.execute('DELETE FROM form_questions WHERE form_id=?', (form_id,))
    if questions:
        q_args = []
        for pos, q in enumerate(questions):
            q_args += [form_id, pos, (q['text'] or '').strip()[:1000],
                       q.get('qtype', 'rating'), 1 if q.get('is_required') else 0]
        conn.execute(
            'INSERT INTO form_questions(form_id, position, text, qtype, is_required) VALUES '
            + ','.join('(?,?,?,?,?)' for _ in questions), q_args)
        o_rows, o_args = [], []
        for pos, q in enumerate(questions):
            for opos, opt in enumerate(q.get('options') or []):
                o_rows.append('((SELECT id FROM form_questions WHERE form_id=? AND position=?),?,?,?)')
                o_args += [form_id, pos, opos, (opt.get('label') or '').strip()[:200], opt.get('value')]
        if o_rows:
            conn.execute(
                'INSERT INTO question_options(question_id, position, label, value) VALUES '
                + ','.join(o_rows), o_args)
    return form_id


def _category_publish_errors(form, sc=None):
    """Phase 5B rules for the three categories, from the database only:
    the assignment must resolve (Theory Faculty active / Second Faculty confirmed /
    subject is Lab Available), there must be eligible students and no other live
    form may cover the same category + assignment + phase.

    ``sc`` may be a pre-resolved scope (avoids a second ``scope_for_form`` call).
    """
    from . import feedback_categories as fc
    cat = form['category'] if isinstance(form, dict) else form['category']
    if cat not in fc.CATEGORIES:
        return []
    if not fc.is_session_scoped(form):
        return []                      # legacy subject-scoped main form: unchanged
    if sc is None:
        try:
            sc = fc.scope_for_form(form)
        except fc.ScopeError as exc:
            return [exc.message]
    errs = []
    if form['status'] != 'open' and fc.eligible_count(sc) == 0:
        errs.append('No eligible students exist for this assignment, so the form cannot '
                    'be published.')
    # Main forms keep the historical behaviour (several forms/rounds per period are
    # allowed); the new Lab and Second Faculty forms allow one live form per
    # assignment and phase.
    for c in ([] if cat == fc.MAIN else
              fc.conflicting_forms(cat, sc['assignment_id'], exclude_form_id=form['id'],
                                   phase=form['phase'])):
        errs.append(f'Another {c["status"]} {fc.canonical_name(cat).replace("_", " ")} form '
                    f'(#{c["id"]}) already covers this assignment.')
    return errs


def validate_form_for_publish(form_id, form=None, skip_category_checks=False,
                              session_ids=None, scope=None):
    """Validate that a form is ready to publish.

    All existing rules remain. Optional args avoid repeated work when the caller
    has already loaded the form / session ids / category scope checks:

    * ``form`` – already-loaded form row (dict or Row); skips ``get_form``
    * ``session_ids`` – already-known form session ids; skips ``form_session_ids``
    * ``scope`` – pre-resolved category scope; passed to ``_category_publish_errors``
    * ``skip_category_checks`` – when True, omit ``_category_publish_errors``
      (caller already ran eligible_count + conflicting_forms + scope resolution)
    """
    errors = []
    if form is None:
        form = get_form(form_id)
    if not form:
        return ['Form not found.']
    form = dict(form)  # sqlite3.Row has no .get; normalize for safe access
    if form_id and lifecycle.form_is_archived(db.get_db(), form_id):
        errors.append(lifecycle.ARCHIVED_MESSAGE)
    if not form['session_id']:
        errors.append('Select a subject / teacher / period (a teaching session), '
                      'or choose a subject to reach every matching timetable.')
    sess_ids = session_ids if session_ids is not None else form_session_ids(form_id)
    if not sess_ids:
        errors.append('This form is not linked to any eligible students '
                      '(no matching teaching sessions were found).')
    if form_is_subject_scoped(form) and eligible_count_for_form(form_id) == 0:
        errors.append('No students are enrolled in this subject for the selected '
                      'academic configuration, so the form cannot be published.')
    if not form['title'] or not form['title'].strip():
        errors.append('A form title is required.')
    err = deadline_error(form['deadline_at'])
    if err:
        errors.append(err + ' (Use "Change deadline" on the forms list.)')
    # Phase 5B: phase uniqueness is WITHIN category (and for second, within the
    # Second Faculty assignment). Passing category here matches create-time
    # checks in hod.py and allows Main / Second / Lab of the same phase to coexist.
    cat = (form.get('category') or 'main').strip().lower()
    errors.extend(phase_rule_errors(
        form['phase'], sess_ids, exclude_form_id=form_id,
        category=cat if cat in ('main', 'second', 'lab') else None,
        second_assignment_id=form.get('second_faculty_assignment_id')))
    if not skip_category_checks:
        errors.extend(_category_publish_errors(form, sc=scope))
    questions = form_questions(form_id)
    if not questions:
        errors.append('Add at least one question.')
    for i, q in enumerate(questions, 1):
        if not q['text'] or not q['text'].strip():
            errors.append(f'Question {i} has no text.')
        if q['qtype'] in ('rating', 'single_choice', 'multiple_choice'):
            if len(q['options']) < 2:
                errors.append(f'Question {i} needs at least two answer options.')
            for o in q['options']:
                if not o['label'].strip():
                    errors.append(f'Question {i} has an empty option label.')
    return errors


def _snapshot(form_id, conn=None):
    """Persist human-readable snapshots so history survives later edits."""
    f = get_form(form_id)
    execute = conn.execute if conn is not None else db.execute
    execute("""UPDATE feedback_forms SET
        snapshot_academic_year=?, snapshot_semester=?, snapshot_branch=?,
        snapshot_timetable=?, snapshot_subject_code=?, snapshot_subject_name=?,
        snapshot_teacher=?, snapshot_period=? WHERE id=?""",
        (f['academic_year'], f['semester'], f['branch'], f['timetable'],
         f['subject_code'], f['subject_name'], f['teacher_name'], f['period_no'], form_id))


# --------------------------------------------------------------------------- #
# Form deadlines (migration v16)
# --------------------------------------------------------------------------- #
# Deadlines are typed in local (college) time and stored as naive UTC ISO text,
# the same convention as every other timestamp in this database.  India has no
# daylight saving, so a fixed offset (default +05:30) is exact; override with
# APP_UTC_OFFSET_MINUTES for another zone.
def _local_tz():
    try:
        minutes = int(os.environ.get('APP_UTC_OFFSET_MINUTES', '330'))
    except ValueError:
        minutes = 330
    return timezone(timedelta(minutes=minutes))


def _utc_now_iso():
    return datetime.utcnow().isoformat(timespec='seconds')


def parse_deadline_input(value):
    """Local ``YYYY-MM-DDTHH:MM`` (datetime-local) -> UTC ISO text, or None."""
    value = (value or '').strip()
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_local_tz())
    return dt.astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec='seconds')


def _deadline_local(iso):
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso)).replace(tzinfo=timezone.utc).astimezone(_local_tz())
    except ValueError:
        return None


def deadline_input_value(iso):
    """UTC ISO text -> value for an ``<input type=datetime-local>``."""
    dt = _deadline_local(iso)
    return dt.strftime('%Y-%m-%dT%H:%M') if dt else ''


def format_deadline(iso):
    dt = _deadline_local(iso)
    return dt.strftime('%d %b %Y, %I:%M %p') if dt else 'No deadline'


def format_deadline_date(iso):
    """Just the local date of a deadline (``30 Dec 2026``), or '' when there is none."""
    dt = _deadline_local(iso)
    return dt.strftime('%d %b %Y') if dt else ''


def deadline_error(deadline_iso):
    """Message when a deadline is missing/invalid/already past, else None."""
    if not deadline_iso:
        return 'Set a feedback deadline (date and time).'
    if deadline_iso <= _utc_now_iso():
        return 'The deadline must be in the future.'
    return None


def deadline_passed(form):
    """True when the form has a deadline and it has already passed."""
    try:
        dl = form['deadline_at']
    except (KeyError, IndexError, TypeError):
        dl = None
    return bool(dl) and str(dl) <= _utc_now_iso()


_last_expiry_sweep = 0.0


def close_expired_forms(force=False):
    """Close every open form whose deadline has passed. Returns how many.

    Serverless hosting has no background worker, so this runs lazily on web
    requests (at most every 30 s per process unless ``force``) and the
    submission path additionally refuses late answers on its own.
    """
    import time
    global _last_expiry_sweep
    now_ts = time.monotonic()
    if not force and now_ts - _last_expiry_sweep < 30:
        return 0
    _last_expiry_sweep = now_ts
    now = _utc_now_iso()
    due = db.query("""SELECT id FROM feedback_forms
        WHERE status='open' AND deadline_at IS NOT NULL AND deadline_at<=?""", (now,))
    for r in due:
        db.execute("""UPDATE feedback_forms SET status='closed', closed_at=?, updated_at=?
            WHERE id=? AND status='open'""", (now, now, r['id']))
        audit('form.auto_closed', 'feedback_forms', r['id'],
              'Closed automatically: deadline reached', actor={'id': None, 'name': 'system',
                                                               'username': 'system'})
        from . import teacher_report
        teacher_report.switch_off_if_all_closed(r['id'])
    return len(due)


def resolve_deadline_for_save(raw_value, existing_form=None):
    """Validate the deadline posted with a form. Returns (utc_iso, error).

    A deadline is required for every new form. When editing, keeping the stored
    value is always accepted; a changed value must lie in the future.
    """
    iso = parse_deadline_input(raw_value)
    if not iso:
        return None, 'Set a feedback deadline (date and time).'
    stored = None
    if existing_form:
        try:
            stored = existing_form['deadline_at']
        except (KeyError, IndexError, TypeError):
            stored = None
    if stored and iso == stored:
        return iso, None
    err = deadline_error(iso)
    return (None, err) if err else (iso, None)


def set_form_deadline(form_id, deadline_iso):
    """Change a form's deadline; reopen a closed form when moved into the future."""
    now = _utc_now_iso()
    db.execute('UPDATE feedback_forms SET deadline_at=?, updated_at=? WHERE id=?',
               (deadline_iso, now, form_id))
    audit('form.deadline', 'feedback_forms', form_id, f'Deadline set to {deadline_iso} UTC')


def set_form_status(form_id, status, admin_id=None, *, preserve_snapshot=False):
    conn = db.get_db()
    try:
        write_form_status(conn, form_id, status, preserve_snapshot=preserve_snapshot)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    after_form_status(form_id, status, preserve_snapshot=preserve_snapshot)


def write_form_status(conn, form_id, status, *, preserve_snapshot=False):
    """Apply one status change inside the caller's transaction."""
    assert status in ('draft', 'open', 'closed', 'archived')
    if status == 'draft' and form_has_submissions(form_id):
        # Fail closed for every caller: a form students have answered can never
        # disappear back into draft (see category_forms.change_status).
        raise ValueError('A form with submissions cannot be returned to draft.')
    now = datetime.utcnow().isoformat(timespec='seconds')
    extra, args = '', []
    if status == 'open':
        extra = ', published_at=COALESCE(published_at, ?)'
        args.append(now)
    elif status == 'closed':
        extra = ', closed_at=?'
        args.append(now)
    elif status == 'archived':
        extra = ', archived_at=?'
        args.append(now)
    if status in ('open', 'draft'):
        lifecycle.lock_lifecycle(conn)
        lifecycle.assert_form_not_archived(conn, form_id)
    if status == 'open' and not preserve_snapshot:
        _snapshot(form_id, conn)
    if status == 'open':
        previous = conn.execute('SELECT status FROM feedback_forms WHERE id=?',
                                (form_id,)).fetchone()
        if previous and previous['status'] == 'closed':
            from .hod_release import unrelease_for_reopen
            if unrelease_for_reopen(conn, form_id) and has_request_context():
                g.results_unreleased = True
    conn.execute(f'UPDATE feedback_forms SET status=?, updated_at=?{extra} WHERE id=?',
                 (status, now, *args, form_id))
    if status == 'open':
        notify_form_published(conn, form_id)


def after_form_status(form_id, status, *, preserve_snapshot=False):
    """Run existing status hooks after all changes are committed."""
    audit(f'form.{status}', 'feedback_forms', form_id, f'Status set to {status}')
    if status == 'open' and has_request_context() and g.pop('results_unreleased', False):
        audit('results.unrelease_on_reopen', 'feedback_forms', form_id,
              'Results withdrawn from the HOD because a form was reopened')
        flash('Results were unpublished from the HOD because feedback is open again. '
              'Publish them again after the forms close.', 'warning')
    if status in ('closed', 'archived'):
        from . import teacher_report
        teacher_report.switch_off_if_all_closed(form_id)
    if status == 'open':
        if not preserve_snapshot:
            _freeze_category_eligibility(form_id)
        link_form_to_requirement(form_id)


def _freeze_category_eligibility(form_id):
    """Phase 5B: the first time a category form opens, freeze WHO is eligible
    (``form_eligible_students``).  Re-opening a closed form keeps the frozen list.
    Legacy subject-scoped forms are not frozen (they keep the session rule)."""
    from . import feedback_categories as fc
    form = get_form(form_id)
    if not form or form['category'] not in fc.CATEGORIES or not fc.is_session_scoped(form):
        return
    try:
        sc = fc.scope_for_form(form)
    except fc.ScopeError:
        return
    if form['category'] == 'second':          # history shows the faculty the form is ABOUT
        db.execute('UPDATE feedback_forms SET snapshot_teacher=? WHERE id=?',
                   (sc['faculty_name'], form_id))
    if fc.has_snapshot(form_id):
        return
    conn = db.get_db()
    try:
        n = fc.snapshot_eligibility(conn, form_id, sc)
        conn.execute('UPDATE feedback_forms SET eligible_count_at_publish=?, '
                     'eligibility_snapshot_at=?, category_basis=? WHERE id=?',
                     (n, datetime.utcnow().isoformat(timespec='seconds'), 'declared', form_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _requirement_matches_form(req, form):
    """True when a published form satisfies a feedback requirement.

    Branch must match. Academic year / semester / subject code are only
    compared when the requirement specifies them. Category must match unless
    the requirement is 'any'; 'subject_only' requirements need a subject code.
    """
    if req['branch_id'] != form['branch_id']:
        return False
    for key in ('academic_year_id', 'semester_id'):
        if req[key] and req[key] != form[key]:
            return False
    rc = req['category'] or 'main'
    fc = form['category'] or 'main'
    if rc == 'subject_only':
        if not form['subject_code']:
            return False
    elif rc != 'any' and rc != fc:
        return False
    if req['subject_code'] and (req['subject_code'] or '').strip().lower() != \
            (form['subject_code'] or '').strip().lower():
        return False
    return True


def link_form_to_requirement(form_id):
    """Attach a just-published form to the best unmatched requirement.

    Returns the requirement id, or None. Earliest deadline wins; a requirement
    with a subject code is preferred over a generic one.
    """
    form = db.query(
        """SELECT id, branch_id, academic_year_id, semester_id, category,
                  subject_code FROM feedback_forms
           WHERE id=? AND is_deleted=0""", (form_id,), one=True)
    if not form or not form['branch_id']:
        return None
    if db.query('SELECT 1 FROM feedback_requirements WHERE matched_form_id=?',
                (form_id,), one=True):
        return None
    cands = [r for r in db.query(
        """SELECT * FROM feedback_requirements
           WHERE branch_id=? AND matched_form_id IS NULL
             AND status != 'cancelled'""", (form['branch_id'],))
        if _requirement_matches_form(r, form)]
    if not cands:
        return None
    cands.sort(key=lambda r: (0 if r['subject_code'] else 1,
                              str(r['deadline'] or '9999'), r['id']))
    rid = cands[0]['id']
    now = datetime.utcnow().isoformat(timespec='seconds')
    db.execute('UPDATE feedback_requirements SET matched_form_id=?, updated_at=? WHERE id=?',
               (form_id, now, rid))
    audit('requirement.matched', 'feedback_requirements', rid,
          f'Linked to form {form_id}')
    return rid


def rematch_requirements():
    """Link already-published forms to unmatched requirements (backfill)."""
    forms = db.query(
        """SELECT id FROM feedback_forms
           WHERE is_deleted=0 AND status IN ('open','closed','archived')
           ORDER BY published_at, id""")
    return sum(1 for f in forms if link_form_to_requirement(f['id']))


def soft_delete_form(form_id):
    db.execute('UPDATE feedback_forms SET is_deleted=1, deleted_at=?, updated_at=? WHERE id=?',
               (datetime.utcnow().isoformat(timespec='seconds'),) * 2 + (form_id,))
    audit('form.delete', 'feedback_forms', form_id, 'Soft deleted')


def bulk_soft_delete_forms(form_ids):
    """Soft-delete the requested live forms and return the number changed."""
    ids = sorted({int(form_id) for form_id in form_ids})
    if not ids:
        return 0
    placeholders = ','.join('?' for _ in ids)
    now = datetime.utcnow().isoformat(timespec='seconds')
    cur = db.execute(
        f'UPDATE feedback_forms SET is_deleted=1, deleted_at=?, updated_at=? '
        f'WHERE is_deleted=0 AND id IN ({placeholders})',
        (now, now, *ids))
    changed = cur.rowcount
    for form_id in ids:
        audit('form.delete', 'feedback_forms', form_id, 'Soft deleted in bulk')
    return changed


def deleted_forms_review(ids, *, lock=False):
    """Bind approval to the exact deleted rows and their submission counts."""
    import hashlib
    ids = sorted(set(ids))
    if not ids:
        return None
    if lock:
        lifecycle.lock_lifecycle(db.get_db())
    suffix = ' FOR UPDATE' if lock and db.using_postgres() else ''
    marks = ','.join('?' for _ in ids)
    rows = db.query(f'SELECT id, title, deleted_at, updated_at FROM feedback_forms '
                    f'WHERE id IN ({marks}) AND is_deleted=1 ORDER BY id' + suffix, tuple(ids))
    if len(rows) != len(ids):
        return None
    counts = {r['form_id']: r['n'] for r in db.query(
        f'SELECT form_id, COUNT(*) AS n FROM submissions WHERE form_id IN ({marks}) GROUP BY form_id',
        tuple(ids))}
    forms = [dict(r, submissions=counts.get(r['id'], 0)) for r in rows]
    digest = hashlib.sha256(json.dumps(forms, sort_keys=True, default=str).encode()).hexdigest()
    return dict(forms=forms, submissions=sum(counts.values()), digest=digest)


def deleted_form_review(fid, *, lock=False):
    state = deleted_forms_review([fid], lock=lock)
    return dict(state['forms'][0], digest=state['digest']) if state else None


def purge_deleted_form(fid, digest, admin):
    purge_deleted_forms([fid], digest, admin)


def purge_deleted_forms(ids, digest, admin):
    from .security import insert_audit
    conn = db.get_db()
    try:
        review = deleted_forms_review(ids, lock=True)
        if not review or review['digest'] != digest:
            raise lifecycle.LifecycleError('The selection changed. Review it again before deleting.')
        for state in review['forms']:
            fid = state['id']
            conn.execute('UPDATE feedback_requirements SET matched_form_id=NULL WHERE matched_form_id=?', (fid,))
            conn.execute('UPDATE improvement_actions SET form_id=NULL WHERE form_id=?', (fid,))
            # Answers cascade with submissions. Remove responses before their questions.
            for table in ('feedback_responses', 'submissions', 'result_publications', 'form_drafts',
                          'form_eligible_students', 'form_sessions'):
                conn.execute(f'DELETE FROM {table} WHERE form_id=?', (fid,))
            if conn.execute('DELETE FROM feedback_forms WHERE id=? AND is_deleted=1', (fid,)).rowcount != 1:
                raise lifecycle.LifecycleError('Form is no longer in the deleted list.')
            insert_audit(conn, 'admin.form_purged', 'feedback_forms', fid,
                         f"Permanently deleted with {state['submissions']} submissions", actor=admin)
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def restore_form(form_id):
    db.execute('UPDATE feedback_forms SET is_deleted=0, deleted_at=NULL WHERE id=?', (form_id,))
    audit('form.restore', 'feedback_forms', form_id, 'Restored')


def list_forms(filters=None, limit=None, offset=0):
    filters = filters or {}
    where, args = ['1=1'], []
    if filters.get('deleted_only'):
        where.append('f.is_deleted=1')
    elif not filters.get('include_deleted'):
        where.append('f.is_deleted=0')
    for key, col in (('status', 'f.status'), ('branch_id', 'f.branch_id'),
                     ('semester_id', 'f.semester_id'), ('academic_year_id', 'f.academic_year_id'),
                     ('timetable_id', 'f.timetable_id'), ('session_id', 'f.session_id')):
        if filters.get(key):
            where.append(f'{col}=?')
            args.append(filters[key])
    if filters.get('branch_ids') is not None:
        ids = list(filters['branch_ids']) or [-1]
        where.append(f"f.branch_id IN ({','.join('?' * len(ids))})")
        args += ids
    if filters.get('teacher_id'):
        where.append('cs.teacher_user_id=?')
        args.append(filters['teacher_id'])
    if filters.get('subject_code'):
        where.append('COALESCE(f.subject_code, cs.subject_code)=?')
        args.append(filters['subject_code'])
    if filters.get('q'):
        where.append('(f.title LIKE ? OR COALESCE(f.subject_name, cs.subject_name) LIKE ? '
                     'OR COALESCE(f.subject_code, cs.subject_code) LIKE ?)')
        args += [f"%{filters['q']}%"] * 3
    sql = FORM_SELECT + ' WHERE ' + ' AND '.join(where) + ' ORDER BY f.id DESC'
    if limit:
        sql += f' LIMIT {int(limit)} OFFSET {int(offset)}'
    return db.query(sql, tuple(args))


def forms_count(filters=None):
    rows = list_forms(filters)
    return len(rows)


# --------------------------------------------------------------------------- #
# Student side
# --------------------------------------------------------------------------- #
_STUDENT_FORM_SELECT = """SELECT f.*, MIN(cs.course_type) AS course_type,
        MIN(cs.period_no) AS period_no,
        MIN(t.code) AS timetable, MIN(b.code) AS branch, MIN(b.name) AS branch_name,
        MIN(s.number) AS semester, MIN(ay.name) AS academic_year,
        MIN(u.name) AS teacher_name, MIN(u.designation) AS teacher_designation,
        MIN(u.emp_code) AS teacher_emp,
        (SELECT s2.id FROM submissions s2 WHERE s2.form_id=f.id AND s2.student_user_id=?)
            AS submission_id,
        (SELECT s2.submitted_at FROM submissions s2
            WHERE s2.form_id=f.id AND s2.student_user_id=?) AS submitted_at
    FROM feedback_forms f
    JOIN form_sessions fs ON fs.form_id=f.id
    JOIN session_students ss ON ss.session_id=fs.session_id AND ss.student_user_id=?
    JOIN class_sessions cs ON cs.id=fs.session_id
    JOIN timetables t ON t.id=cs.timetable_id
    JOIN department_labels b ON b.id=t.branch_id
    JOIN semesters s ON s.id=t.semester_id
    LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
    LEFT JOIN users u ON u.id=cs.teacher_user_id"""
# Hide a replaced teacher's class (see class_replacements) unless already answered.
_STUDENT_OPEN_SESSIONS = """ AND (NOT EXISTS (SELECT 1 FROM class_replacements cr
        WHERE cr.old_session_id=fs.session_id AND cr.ended_at IS NULL)
    OR EXISTS (SELECT 1 FROM submissions sr WHERE sr.form_id=f.id
        AND sr.student_user_id=ss.student_user_id))"""


CATEGORY_LABELS = {
    'main': 'Theory Faculty Feedback',
    'second': 'Second Faculty Feedback',
    'lab': 'Lab Feedback',
}
CATEGORY_HINTS = {
    'main': "Regular course teaching by the Theory Faculty",
    'second': "Lab assistance by the Second Faculty: observing, checking practical work, "
              "coding help and clearing doubts",
    'lab': "Lab / practical teaching by the Theory Faculty",
}
CATEGORY_ORDER = ('main', 'second', 'lab')


_CHAIN_BEFORE = {'second': ('main',), 'lab': ('main', 'second')}


def feedback_locked(student_user_id, form):
    """True while an EARLIER feedback of the same class session is still waiting.

    Order is Theory Faculty, then Second Faculty, then Lab.  A form is locked while
    a form earlier in that chain, for the same session and this student, is open
    and not yet submitted.  A forgotten form that has since closed does not block
    the student forever."""
    before = _CHAIN_BEFORE.get(form.get('category'))
    if not before or not form.get('session_id'):
        return False
    ph = ','.join('?' * len(before))
    rows = db.query(
        f"""SELECT f.id FROM feedback_forms f
            WHERE f.session_id=? AND f.category IN ({ph}) AND f.id<>?
              AND f.is_deleted=0 AND f.status='open'
              AND NOT EXISTS (SELECT 1 FROM submissions s
                              WHERE s.form_id=f.id AND s.student_user_id=?)
              AND (NOT EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=f.id)
                   OR EXISTS (SELECT 1 FROM form_eligible_students e
                              WHERE e.form_id=f.id AND e.student_user_id=?))""",
        (form['session_id'], *before, form['id'], student_user_id, student_user_id))
    return bool(rows)


def annotate_student_forms(student_user_id, rows):
    """Turn student form rows into dicts for the portal.

    * hides forms whose frozen eligibility snapshot does not contain the student;
    * hides unanswered forms whose live scope became invalid (Second Faculty
      removed, lab switched to No Lab, ...) - answered forms always stay visible;
    * shows the faculty the form is ABOUT (the Second Faculty for a second form,
      not the session's main teacher) and a category label.
    """
    from . import feedback_categories as fc
    rows = [dict(r) for r in rows]
    if not rows:
        return rows
    ids = [r['id'] for r in rows]
    ph = ','.join('?' * len(ids))
    snap_forms = {r['form_id'] for r in db.query(
        f'SELECT DISTINCT form_id FROM form_eligible_students WHERE form_id IN ({ph})',
        tuple(ids))}
    mine = {r['form_id'] for r in db.query(
        f'SELECT form_id FROM form_eligible_students WHERE student_user_id=? '
        f'AND form_id IN ({ph})', (student_user_id, *ids))}
    sfa_ids = [r['second_faculty_assignment_id'] for r in rows
               if r.get('category') == 'second' and r.get('second_faculty_assignment_id')]
    second = {}
    if sfa_ids:
        ph2 = ','.join('?' * len(set(sfa_ids)))
        for r in db.query(
                f"""SELECT sfa.id, u.name, u.emp_code, u.designation
                    FROM second_faculty_assignments sfa
                    JOIN users u ON u.id = sfa.second_teacher_user_id
                    WHERE sfa.id IN ({ph2})""", tuple(set(sfa_ids))):
            second[r['id']] = r
    out = []
    for r in rows:
        cat = r.get('category')
        if cat in fc.CATEGORIES:
            if r['id'] in snap_forms and r['id'] not in mine:
                continue
            if not r.get('submission_id') and r['status'] == 'open':
                ok, _c, _m = fc.access_check(student_user_id, r)
                if not ok:
                    continue
            r['locked'] = (not r.get('submission_id') and r['status'] == 'open'
                           and feedback_locked(student_user_id, r))
            r['category_key'] = cat
            r['category_label'] = CATEGORY_LABELS[cat]
            r['category_hint'] = CATEGORY_HINTS[cat]
            if r.get('course_type') == 'L' and cat in ('lab', 'second'):
                role = 'Second Faculty' if cat == 'second' else 'Theory Faculty'
                r['category_label'] = 'Lab Feedback - ' + role
                r['category_hint'] = 'Lab teaching by the ' + role
            if cat == 'second' and r.get('second_faculty_assignment_id') in second:
                f = second[r['second_faculty_assignment_id']]
                r['teacher_name'], r['teacher_emp'] = f['name'], f['emp_code']
                r['teacher_designation'] = f['designation']
        else:
            r['category_key'] = 'other'
            r['category_label'] = 'Feedback'
            r['category_hint'] = ''
        out.append(r)
    return out


def student_forms(student_user_id, *, deadline_window=None, include_archived=True, timetable_id=None):
    """All non-draft, non-deleted forms the student is eligible to answer.

    ``include_archived=False`` leaves out forms of archived semesters, so the student
    dashboard starts its counts afresh for the current semester.  Nothing is deleted:
    the forms and submissions stay in the database and in every report.

    Eligibility is resolved through ``form_sessions`` so a subject-scoped form
    reaches every student group that studies the subject.  ``GROUP BY f.id``
    guarantees a single row per form even when a student matches several of the
    covered sessions.  Phase 5B then applies the per-category rules
    (:func:`annotate_student_forms`).
    """
    where = "WHERE f.is_deleted=0 AND f.status<>'draft'" + _STUDENT_OPEN_SESSIONS
    args = (student_user_id, student_user_id, student_user_id)
    if timetable_id is not None:
        where += ' AND t.id=?'
        args += (timetable_id,)
    if not include_archived:
        from . import semester_lifecycle   # local import: it imports security
        where += f" AND NOT {semester_lifecycle.archived_term_clause('t')}"
    if deadline_window is not None:
        where += " AND f.status='open' AND f.deadline_at>? AND f.deadline_at<=?"
        args += deadline_window
    rows = db.query(_STUDENT_FORM_SELECT + '\n' + where + """
        GROUP BY f.id
        ORDER BY (f.status='open') DESC, period_no, f.subject_code""",
        args)
    return annotate_student_forms(student_user_id, rows)


def student_form(student_user_id, form_id):
    row = db.query(_STUDENT_FORM_SELECT + """
        WHERE f.id=? AND f.is_deleted=0 AND f.status<>'draft'""" + _STUDENT_OPEN_SESSIONS + """
        GROUP BY f.id""",
        (student_user_id, student_user_id, student_user_id, form_id), one=True)
    if not row:
        return None
    rows = annotate_student_forms(student_user_id, [row])
    return rows[0] if rows else None


def notify_form_published(conn, form_id):
    """Write notices in the caller's publication transaction."""
    form = conn.execute('SELECT title, category FROM feedback_forms WHERE id=?',
                        (form_id,)).fetchone()
    if not form or form['category'] not in CATEGORY_LABELS:
        return
    label = CATEGORY_LABELS[form['category']]
    conn.execute("""
        INSERT INTO notifications(user_id, form_id, kind, title, body)
        SELECT DISTINCT ss.student_user_id, fs.form_id, 'published', ?, ?
        FROM form_sessions fs
        JOIN session_students ss ON ss.session_id=fs.session_id
        JOIN users u ON u.id=ss.student_user_id
        WHERE fs.form_id=? AND u.role='student' AND u.is_active=1
          AND (NOT EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=fs.form_id)
               OR EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=fs.form_id
                          AND e.student_user_id=ss.student_user_id))
          AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.form_id=fs.form_id
                          AND s.student_user_id=ss.student_user_id)
        ON CONFLICT(user_id, form_id, kind) DO NOTHING
    """, (f'New {label}', form['title'], form_id))


def notify_batch_published(conn, form_ids):
    """One in-app notice per student for a batch of forms published together.

    Same audience as ``notify_form_published`` (active students of the form's sessions,
    the frozen eligible list, never a student who already submitted that form).  The notice
    links to the first form the student is eligible for; the body gives the count.
    """
    ids = sorted({int(i) for i in form_ids})
    if not ids:
        return
    ph = ','.join('?' * len(ids))
    n = conn.execute(f"SELECT COUNT(*) AS c FROM feedback_forms WHERE id IN ({ph})",
                     ids).fetchone()['c']
    if not n:
        return
    conn.execute(f"""
        INSERT INTO notifications(user_id, form_id, kind, title, body)
        SELECT u.id, MIN(f.id), 'published', ?, ?
        FROM feedback_forms f
        JOIN form_sessions fs ON fs.form_id=f.id
        JOIN session_students ss ON ss.session_id=fs.session_id
        JOIN users u ON u.id=ss.student_user_id
        WHERE f.id IN ({ph}) AND f.is_deleted=0 AND u.role='student' AND u.is_active=1
          AND (NOT EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=f.id)
               OR EXISTS (SELECT 1 FROM form_eligible_students e WHERE e.form_id=f.id
                          AND e.student_user_id=ss.student_user_id))
          AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.form_id=f.id
                          AND s.student_user_id=ss.student_user_id)
        GROUP BY u.id
        ON CONFLICT(user_id, form_id, kind) DO NOTHING
    """, ('New feedback forms',
          f'{n} feedback forms are open now. Open Feedback to complete them.', *ids))


def mark_submitted_notices_read(conn, student_user_id):
    """Clear only feedback notices backed by this student's completion records."""
    conn.execute("""
        UPDATE notifications SET is_read=1
        WHERE user_id=? AND is_read=0 AND kind IN ('published', 'deadline')
          AND EXISTS (SELECT 1 FROM submissions s
                      WHERE s.student_user_id=notifications.user_id
                        AND s.form_id=notifications.form_id)
    """, (student_user_id,))


def add_student_feedback_reminders(student_user_id, forms=None):
    """Record a single in-app reminder for each outstanding form due within 24 hours."""
    now = _utc_now_iso()
    cutoff = (datetime.fromisoformat(now) + timedelta(days=1)).isoformat(timespec='seconds')
    if forms is None:
        forms = student_forms(student_user_id, deadline_window=(now, cutoff))
    due = [f for f in forms if f['category_key'] in CATEGORY_LABELS
           and f['status'] == 'open' and not f['submission_id']
           and f['deadline_at'] and now < f['deadline_at'] <= cutoff]
    if not due:
        return
    reminded = {r['form_id'] for r in db.query("""
        SELECT form_id FROM notifications WHERE user_id=? AND kind='deadline'
    """, (student_user_id,))}
    notices = [(student_user_id, f"{f['category_label']} due soon", f['title'],
                f['id'], now, cutoff, student_user_id)
               for f in due if f['id'] not in reminded]
    if not notices:
        return
    db.executemany("""
        INSERT INTO notifications(user_id, form_id, kind, title, body)
        SELECT ?, f.id, 'deadline', ?, ? FROM feedback_forms f
        WHERE f.id=? AND f.status='open' AND f.is_deleted=0
          AND f.deadline_at>? AND f.deadline_at<=?
          AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.form_id=f.id AND s.student_user_id=?)
        ON CONFLICT(user_id, form_id, kind) DO NOTHING
    """, notices)


def _parse_answers(questions, form_payload):
    """Validate the posted answers against the form's OWN questions/options.

    Returns ``(prepared, error)`` with ``prepared = [(question_id, option_id,
    text)]``.  Only the form's questions are read, so unknown/foreign question
    ids in the payload are ignored, an option that does not belong to its
    question is rejected, and any number of questions is supported."""
    getlist = form_payload.getlist if hasattr(form_payload, 'getlist') else None
    prepared = []
    for q in questions:
        key = f'q_{q["id"]}'
        if q['qtype'] == 'text':
            text = (form_payload.get(key) or '').strip()[:2000]
            if q['is_required'] and not text:
                return None, f'Please answer: {q["text"]}'
            prepared.append((q['id'], None, text or None))
            continue
        option_ids = {str(o['id']) for o in q['options']}
        if getlist:
            posted = [str(c) for c in getlist(key) if str(c).strip()]
        else:
            raw = form_payload.get(key)
            posted = [str(c) for c in (raw if isinstance(raw, (list, tuple)) else [raw])
                      if c not in (None, '')]
        if any(c not in option_ids for c in posted):
            return None, f'Invalid answer for: {q["text"]}'
        posted = list(dict.fromkeys(posted))
        if q['qtype'] != 'multiple_choice' and len(posted) > 1:
            return None, f'Please choose only one answer for: {q["text"]}'
        if q['is_required'] and not posted:
            return None, f'Please answer: {q["text"]}'
        prepared.extend((q['id'], int(c), None) for c in posted)
    return prepared, None


def check_answers(form_id, form_payload):
    """The error message for a form's posted answers, or None when they are complete and valid.

    Runs the same checks submit_feedback() runs on the answers, without storing anything. The
    phase page uses it to check every form before the first one is saved.
    """
    questions = form_questions(form_id)
    _prepared, error = _parse_answers(questions, form_payload)
    if error:
        return error
    _stars, error = _comment_stars(questions, form_payload)
    return error


def _comment_stars(questions, form_payload):
    """Star rating (1-5) for each written comment.  Returns ``({question_id: stars}, error)``.

    Asked ONLY when the student actually wrote something in that comment box: a comment
    needs its stars, an empty box needs none (and any posted stars are ignored)."""
    stars = {}
    for q in questions:
        if q['qtype'] != 'text':
            continue
        if not (form_payload.get(f'q_{q["id"]}') or '').strip():
            continue
        raw = (form_payload.get(f'qs_{q["id"]}') or '').strip()
        if raw not in ('1', '2', '3', '4', '5'):
            return None, 'Please give a star rating (1 to 5) for your comment.'
        stars[q['id']] = int(raw)
    return stars, None


def submit_feedback(student_user_id, form_id, form_payload):
    """Validate and record a submission. Returns (ok, message).

    Checks, in order: the form is visible to the student, published (open),
    before its deadline, not already submitted, the student is eligible for its
    category/assignment, and every answer matches the form's own questions.

    Storage (Phase 5B).  For the three categories the work is split in two
    tables, written in ONE transaction:
      * ``submissions``        completion tracking only (who finished which form,
                               category and assignment) - holds NO answers;
      * ``feedback_responses`` the anonymous answers: no student id, roll, e-mail
                               or submission id, just a random per-submission
                               ``response_group`` token and the DAY.
    A form whose category is a pre-Phase-5 legacy value keeps the original
    ``answers`` table.  ``UNIQUE(form_id, student_user_id)`` makes duplicate and
    simultaneous submissions impossible; the loser gets the "already submitted"
    message and nothing is stored twice.
    """
    from . import feedback_categories as fc
    form = student_form(student_user_id, form_id)
    if not form:
        return False, 'That feedback form is not available to you.'
    if form['status'] != 'open':
        return False, 'This feedback form is closed and no longer accepts responses.'
    # An archived semester never accepts feedback, even if a form was somehow left open.
    if lifecycle.form_is_archived(db.get_db(), form_id):
        return False, lifecycle.ARCHIVED_MESSAGE
    if deadline_passed(form):
        close_expired_forms(force=True)
        return False, 'The deadline for this feedback form has passed. It is now closed.'
    if form['submission_id']:
        return False, 'You have already submitted feedback for this form.'
    if not student_eligible_for_form(student_user_id, form_id):
        return False, 'You are not eligible for this feedback form.'
    ok, _code, message = fc.access_check(student_user_id, form)
    if not ok:
        return False, message
    if form.get('locked'):
        return False, 'Please finish your earlier feedback for this course first.'

    questions = form_questions(form_id)
    prepared, error = _parse_answers(questions, form_payload)
    if error:
        return False, error
    stars, error = _comment_stars(questions, form_payload)
    if error:
        return False, error

    # Bind the submission to the student's OWN covered session, so a form that
    # spans several timetables still keeps each group's responses attributable
    # to the right teaching session (for per-session, anonymous statistics).
    covered = student_form_session(student_user_id, form_id)
    submission_session = covered['session_id'] if covered else form['session_id']
    category = form['category'] if form['category'] in fc.CATEGORIES else None
    assignment_id = None
    if category == fc.SECOND:
        assignment_id = form['second_faculty_assignment_id']
    elif category:
        assignment_id = form['session_id']

    conn = db.get_db()
    now = datetime.utcnow().isoformat(timespec='seconds')
    try:
        status_sql = 'SELECT status, deadline_at FROM feedback_forms WHERE id=?'
        if db.using_postgres():
            status_sql += ' FOR SHARE'
        elif not conn.in_transaction:
            conn.execute('BEGIN IMMEDIATE')
        cur_form = conn.execute(status_sql, (form_id,)).fetchone()
        if not cur_form or cur_form[0] != 'open' or (
                cur_form[1] and str(cur_form[1]) <= _utc_now_iso()):
            conn.rollback()
            return False, 'This feedback form is closed and no longer accepts responses.'
        if lifecycle.form_is_archived(conn, form_id):     # archived while the student answered
            conn.rollback()
            return False, lifecycle.ARCHIVED_MESSAGE
        sub_id = db.insert_id(
            'INSERT INTO submissions(form_id, session_id, student_user_id, submitted_at, '
            'category, assignment_id) VALUES(?,?,?,?,?,?)',
            (form_id, submission_session, student_user_id, now, category, assignment_id))
        if category:
            import random
            import secrets
            group = secrets.token_hex(12)             # exists ONLY in feedback_responses
            rows = [(form_id, category, submission_session, assignment_id, qid, oid, txt,
                     group, now[:10], stars.get(qid) if txt else None)
                    for (qid, oid, txt) in prepared]
            random.SystemRandom().shuffle(rows)      # no insertion-order fingerprint
            conn.executemany(
                'INSERT INTO feedback_responses(form_id, category, session_id, assignment_id, '
                'question_id, option_id, text_value, response_group, created_day, comment_stars) '
                'VALUES(?,?,?,?,?,?,?,?,?,?)', rows)
        else:
            conn.executemany(
                'INSERT INTO answers(submission_id, question_id, option_id, text_value, '
                'comment_stars) VALUES(?,?,?,?,?)',
                [(sub_id, qid, oid, txt, stars.get(qid) if txt else None)
                 for (qid, oid, txt) in prepared])
        mark_submitted_notices_read(conn, student_user_id)
        conn.commit()
    except Exception:
        conn.rollback()
        if db.query('SELECT 1 FROM submissions WHERE form_id=? AND student_user_id=?',
                    (form_id, student_user_id), one=True):
            return False, 'You have already submitted feedback for this form.'
        return False, 'Your feedback could not be saved. Please try again.'
    audit('feedback.submit', 'feedback_forms', form_id, 'Anonymous response recorded',
          actor={'id': None, 'name': 'system', 'username': 'system'})
    # Never let auto-publishing break a student's submission.
    try:
        maybe_auto_publish(form_id)
    except Exception:
        pass
    return True, 'Thank you! Your feedback has been recorded anonymously.'


# --------------------------------------------------------------------------- #
# Anonymous result statistics (teacher facing)
# --------------------------------------------------------------------------- #
def _scope_clause(session_ids):
    """SQL fragment restricting an anonymous_answers query to given sessions."""
    ids = [int(s) for s in (session_ids or [])]
    if not ids:
        return '', ()
    return ' AND session_id IN (%s)' % ','.join('?' * len(ids)), tuple(ids)


# Anonymous comments are ALWAYS listed in an order derived from their own text,
# never from answer_id / insertion order.  answer_id follows submission order and
# the admin tracking pages show each student's submission time, so listing by id
# would let someone line comments up with students.  Ordering by content makes the
# list a function of the SET of comments only; because it is applied in SQL, every
# page of a paginated listing uses the same order (LIMIT/OFFSET cannot bring the
# submission order back).  Identical texts are interchangeable, so ties leak nothing.
_COMMENT_ORDER = 'LOWER(text_value), text_value'


def question_stats(form_id, session_ids=None):
    """Per-question statistics computed from the anonymous answers view.

    ``session_ids`` (optional) limits the aggregation to specific teaching
    sessions — used so a teacher only ever sees their own sessions' responses,
    never another teacher's, while the answers themselves stay anonymous.
    """
    clause, args = _scope_clause(session_ids)
    result = []
    for q in form_questions(form_id):
        entry = {'id': q['id'], 'text': q['text'], 'qtype': q['qtype'],
                 'required': q['is_required'], 'options': [], 'suggestions': [],
                 'valid': 0}
        if q['qtype'] == 'text':
            rows = db.query("""SELECT text_value FROM anonymous_answers
                WHERE question_id=? AND text_value IS NOT NULL AND TRIM(text_value)<>''
                """ + clause + ' ORDER BY ' + _COMMENT_ORDER, (q['id'],) + args)
            entry['suggestions'] = [r['text_value'] for r in rows]
            entry['valid'] = len(rows)
            result.append(entry)
            continue
        counts = {o['id']: 0 for o in q['options']}
        for row in db.query("""SELECT option_id, COUNT(*) c FROM anonymous_answers
                WHERE question_id=? AND option_id IS NOT NULL""" + clause +
                ' GROUP BY option_id', (q['id'],) + args):
            if row['option_id'] in counts:
                counts[row['option_id']] = row['c']
        valid = sum(counts.values())
        for o in q['options']:
            c = counts[o['id']]
            entry['options'].append({
                'label': o['label'], 'count': c,
                'value': o.get('value'),
                'pct': round(c * 100.0 / valid, 1) if valid else 0.0})
        entry['valid'] = valid
        result.append(entry)
    return result


def response_count(form_id, session_ids=None):
    clause, args = _scope_clause(session_ids)
    return db.query('SELECT COUNT(*) c FROM submissions WHERE form_id=?' + clause,
                    (form_id,) + args, one=True)['c']


def form_has_submissions(form_id):
    return db.query('SELECT COUNT(*) c FROM submissions WHERE form_id=?',
                    (form_id,), one=True)['c'] > 0


def suggestions_all(form_id):
    """Every anonymous written answer for a form (same content-based order)."""
    rows = db.query("""SELECT text_value FROM anonymous_answers
        WHERE form_id=? AND text_value IS NOT NULL AND TRIM(text_value)<>''
        ORDER BY """ + _COMMENT_ORDER, (form_id,))
    return [r['text_value'] for r in rows]


def suggestions_paged(form_id, page=1, per_page=10, session_ids=None):
    """Anonymous written answers for a form, paginated."""
    page = max(1, int(page))
    per_page = max(1, min(100, int(per_page)))
    clause, args = _scope_clause(session_ids)
    total = db.query("""SELECT COUNT(*) c FROM anonymous_answers
        WHERE form_id=? AND text_value IS NOT NULL AND TRIM(text_value)<>''""" + clause,
        (form_id,) + args, one=True)['c']
    rows = db.query("""SELECT text_value FROM anonymous_answers
        WHERE form_id=? AND text_value IS NOT NULL AND TRIM(text_value)<>''""" + clause +
        ' ORDER BY ' + _COMMENT_ORDER + ' LIMIT ? OFFSET ?',
        (form_id,) + args + (per_page, (page - 1) * per_page))
    pages = max(1, (total + per_page - 1) // per_page)
    return {'comments': [r['text_value'] for r in rows], 'total': total,
            'page': page, 'pages': pages, 'per_page': per_page}


def comments_with_stars(form_id, session_ids=None, limit=1000):
    """Anonymous written comments of a form, each with the 1-5 star rating its writer gave.

    Only text and stars are read from the anonymous view; no student is identified."""
    clause, args = _scope_clause(session_ids)
    rows = db.query("""SELECT text_value, comment_stars FROM anonymous_answers
        WHERE form_id=? AND text_value IS NOT NULL AND TRIM(text_value)<>''""" + clause +
        ' ORDER BY ' + _COMMENT_ORDER + ' LIMIT ?', (form_id,) + args + (limit,))
    return [{'text': r['text_value'], 'stars': r['comment_stars']} for r in rows]


# --------------------------------------------------------------------------- #
# Publication
# --------------------------------------------------------------------------- #
def is_published(form_id, session_id):
    row = db.query('SELECT is_published FROM result_publications WHERE form_id=? AND session_id=?',
                   (form_id, session_id), one=True)
    return bool(row and row['is_published'])


def publish_results(form_id, admin_id):
    form = get_form(form_id)
    if not form or not form['session_id']:
        return False
    now = datetime.utcnow().isoformat(timespec='seconds')
    db.execute("""INSERT INTO result_publications(form_id, session_id, is_published,
            published_by, published_at) VALUES(?,?,1,?,?)
        ON CONFLICT(form_id, session_id) DO UPDATE SET
            is_published=1, published_by=excluded.published_by,
            published_at=excluded.published_at, unpublished_by=NULL, unpublished_at=NULL""",
        (form_id, form['session_id'], admin_id, now))
    audit('results.publish', 'feedback_forms', form_id, 'Feedback results published')
    return True


def auto_publish_threshold_pct():
    """Response percentage at which results publish automatically.

    Default 84. Override with the AUTO_PUBLISH_THRESHOLD_PCT environment
    variable; set it to 0 to switch auto-publishing off.
    """
    try:
        return float(os.environ.get('AUTO_PUBLISH_THRESHOLD_PCT', '84'))
    except (TypeError, ValueError):
        return 84.0


def auto_publish_required(eligible, pct=None):
    """Responses needed before auto-publishing (84% of 72 -> 60)."""
    pct = auto_publish_threshold_pct() if pct is None else pct
    if pct <= 0 or not eligible:
        return None
    return max(1, int(eligible * pct // 100))


# Results are released to teachers ONLY by an explicit HOD publish action.
# Auto-publish at the response threshold is switched off so that no teacher
# sees results before the HOD has published them. The threshold helpers above
# are kept (and tested) so the rule can be re-enabled deliberately if ever needed.
AUTO_PUBLISH_ENABLED = False


def maybe_auto_publish(form_id):
    """Publish a form's results to the teacher once enough students responded.

    Disabled (``AUTO_PUBLISH_ENABLED`` is False): the HOD must publish results
    before teachers can see them, regardless of how many students responded.
    Returns True only when this call published the results.
    """
    if not AUTO_PUBLISH_ENABLED:
        return False
    form = get_form(form_id)
    if not form or form['status'] == 'draft' \
            or not form['session_id']:
        return False
    row = db.query(
        'SELECT is_published, unpublished_at FROM result_publications '
        'WHERE form_id=? AND session_id=?', (form_id, form['session_id']), one=True)
    if row and (row['is_published'] or row['unpublished_at']):
        return False
    eligible = eligible_count_for_form(form_id)
    needed = auto_publish_required(eligible)
    if needed is None or response_count(form_id) < needed:
        return False
    now = datetime.utcnow().isoformat(timespec='seconds')
    db.execute("""INSERT INTO result_publications(form_id, session_id, is_published,
            published_by, published_at) VALUES(?,?,1,NULL,?)
        ON CONFLICT(form_id, session_id) DO UPDATE SET
            is_published=1, published_by=NULL, published_at=excluded.published_at,
            unpublished_by=NULL, unpublished_at=NULL""",
        (form_id, form['session_id'], now))
    try:
        db.execute(
            'INSERT INTO audit_log(actor_user_id, actor_label, action, entity, '
            'entity_id, detail) VALUES(?,?,?,?,?,?)',
            (None, 'system', 'results.auto_publish', 'feedback_forms', form_id,
             'Auto-published: responses reached %s%% of eligible students'
             % ('%g' % auto_publish_threshold_pct())))
    except Exception:
        pass
    return True


def unpublish_results(form_id, admin_id):
    form = get_form(form_id)
    if not form or not form['session_id']:
        return False
    now = datetime.utcnow().isoformat(timespec='seconds')
    db.execute("""UPDATE result_publications SET is_published=0, unpublished_by=?,
            unpublished_at=? WHERE form_id=? AND session_id=?""",
        (admin_id, now, form_id, form['session_id']))
    audit('results.unpublish', 'feedback_forms', form_id, 'Feedback results unpublished')
    return True


def publication_info(form_id, session_id):
    return db.query("""SELECT rp.*, u.name AS published_by_name
        FROM result_publications rp LEFT JOIN users u ON u.id=rp.published_by
        WHERE rp.form_id=? AND rp.session_id=?""", (form_id, session_id), one=True)


# --------------------------------------------------------------------------- #
# Teacher side
# --------------------------------------------------------------------------- #
def teacher_subjects(teacher_user_id):
    return db.query("""SELECT cs.subject_code, cs.subject_name,
            COUNT(DISTINCT cs.id) AS sessions
        FROM class_sessions cs WHERE cs.teacher_user_id=? AND cs.is_deleted=0
        GROUP BY cs.subject_code, cs.subject_name ORDER BY cs.subject_name""",
        (teacher_user_id,))


def teacher_sessions(teacher_user_id, subject_code=None):
    sql = SESSION_SELECT + """ WHERE cs.teacher_user_id=? AND cs.is_deleted=0"""
    args = [teacher_user_id]
    if subject_code:
        sql += ' AND cs.subject_code=?'
        args.append(subject_code)
    return db.query(sql + ' ORDER BY cs.subject_code, b.code, cs.period_no', tuple(args))


def sessions_by_section(session_ids):
    """Split sessions into sections (one timetable = one section).

    Several periods of the same section stay together; different sections are
    never combined.  Returns [{'timetable_id', 'timetable', 'branch',
    'session_ids'}] ordered by branch then section code.
    """
    ids = [int(i) for i in (session_ids or [])]
    if not ids:
        return []
    ph = ','.join('?' * len(ids))
    rows = db.query(
        f"""SELECT cs.id AS session_id, t.id AS timetable_id, t.code AS timetable,
                   b.code AS branch
            FROM class_sessions cs
            JOIN timetables t ON t.id=cs.timetable_id
            JOIN department_labels b ON b.id=t.branch_id
            WHERE cs.id IN ({ph})
            ORDER BY b.code, t.code, cs.period_no""", tuple(ids))
    groups = {}
    for r in rows:
        g = groups.setdefault(r['timetable_id'], {
            'timetable_id': r['timetable_id'], 'timetable': r['timetable'],
            'branch': r['branch'], 'session_ids': []})
        g['session_ids'].append(r['session_id'])
    return list(groups.values())


# The faculty member a form is ABOUT: the Second Faculty for a second form, the
# session's Theory Faculty for main and lab forms.  Teachers only ever see results of
# forms about themselves; the Theory Faculty never sees a colleague's Second Faculty
# results (and vice versa).
FACULTY_OF_FORM_SQL = ("(CASE WHEN f.category='second' THEN sfa.second_teacher_user_id "
                       "ELSE cs.teacher_user_id END)")
SFA_JOIN_SQL = ("LEFT JOIN second_faculty_assignments sfa "
                "ON sfa.id=f.second_faculty_assignment_id AND f.category='second'")


def teacher_form_session_ids(teacher_user_id, form_id):
    """The covered sessions of a form that belong to this teacher."""
    rows = db.query(f"""SELECT cs.id FROM form_sessions fs
        JOIN feedback_forms f ON f.id=fs.form_id
        JOIN class_sessions cs ON cs.id=fs.session_id
        {SFA_JOIN_SQL}
        WHERE fs.form_id=? AND {FACULTY_OF_FORM_SQL}=?""", (form_id, teacher_user_id))
    return [r['id'] for r in rows]


def teacher_published_forms(teacher_user_id, subject_code=None):
    """Only published forms that cover at least one of THIS teacher's sessions.

    Resolved through ``form_sessions`` so subject-scoped forms published to the
    whole subject reach every contributing teacher — but each teacher's view is
    later restricted to their own sessions (see ``teacher_form_session_ids``).
    """
    sql = f"""SELECT f.*, MIN(cs.period_no) AS period_no,
                MIN(t.code) AS timetable, MIN(b.code) AS branch,
                MIN(s.number) AS semester, MIN(ay.name) AS academic_year,
                MAX(rp.published_at) AS results_published_at,
                MAX(rp.is_published) AS is_published
            FROM feedback_forms f
            JOIN form_sessions fs ON fs.form_id=f.id
            JOIN class_sessions cs ON cs.id=fs.session_id
            {SFA_JOIN_SQL}
            JOIN timetables t ON t.id=cs.timetable_id
            JOIN department_labels b ON b.id=t.branch_id
            JOIN semesters s ON s.id=t.semester_id
            LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
            JOIN result_publications rp ON rp.form_id=f.id AND rp.is_published=1
            WHERE {FACULTY_OF_FORM_SQL}=? AND f.is_deleted=0 AND f.status<>'draft'"""
    args = [teacher_user_id]
    if subject_code:
        sql += ' AND cs.subject_code=?'
        args.append(subject_code)
    return db.query(sql + ' GROUP BY f.id '
                    'ORDER BY f.subject_name, MIN(b.code), MIN(cs.period_no)',
                    tuple(args))


def teacher_unpublished_forms(teacher_user_id, subject_code=None):
    """Forms (open/closed/archived) covering this teacher's sessions whose
    results are NOT published yet.

    Used only so the teacher can see the form name and how many students are
    eligible / have responded.  Scores and marks are never exposed for these;
    ``teacher_published_forms`` remains the gate for the results pages.
    """
    sql = f"""SELECT f.*, MIN(cs.period_no) AS period_no,
                MIN(t.code) AS timetable, MIN(b.code) AS branch,
                MIN(s.number) AS semester, MIN(ay.name) AS academic_year
            FROM feedback_forms f
            JOIN form_sessions fs ON fs.form_id=f.id
            JOIN class_sessions cs ON cs.id=fs.session_id
            {SFA_JOIN_SQL}
            JOIN timetables t ON t.id=cs.timetable_id
            JOIN department_labels b ON b.id=t.branch_id
            JOIN semesters s ON s.id=t.semester_id
            LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
            WHERE {FACULTY_OF_FORM_SQL}=? AND f.is_deleted=0 AND f.status<>'draft'
              AND NOT EXISTS (SELECT 1 FROM result_publications rp
                              WHERE rp.form_id=f.id AND rp.is_published=1)"""
    args = [teacher_user_id]
    if subject_code:
        sql += ' AND cs.subject_code=?'
        args.append(subject_code)
    return db.query(sql + ' GROUP BY f.id '
                    'ORDER BY f.subject_name, MIN(b.code), MIN(cs.period_no)',
                    tuple(args))


# --------------------------------------------------------------------------- #
# Admin submission tracking
# --------------------------------------------------------------------------- #
def tracking_rows(filters=None):
    """One row per form matching the filters with completion counts.

    Eligibility is counted over every session the form covers, so the numbers
    for a subject-scoped (all-timetables) form match its real eligible
    population exactly.
    """
    filters = filters or {}
    rows = list_forms(filters)
    fids = [f['id'] for f in rows]
    elig_map = eligible_counts_for_forms(fids)      # 1 query for all forms
    resp_map = response_counts_for_forms(fids)      # 1 query for all forms
    out = []
    for f in rows:
        eligible = elig_map.get(f['id'], 0)
        submitted = resp_map.get(f['id'], 0)
        out.append({
            'form': f,
            'eligible': eligible,
            'submitted': submitted,
            'not_submitted': max(0, eligible - submitted),
            'pct': round(submitted * 100.0 / eligible, 1) if eligible else 0.0,
        })
    return out


def submitted_rolls(form_id):
    return db.query("""SELECT u.roll, sb.submitted_at FROM submissions sb
        JOIN users u ON u.id=sb.student_user_id
        WHERE sb.form_id=? ORDER BY u.roll""", (form_id,))


def not_submitted_rolls(form_id):
    return db.query(f"""SELECT DISTINCT u.roll FROM form_sessions fs
        {FORM_STUDENT_JOIN}
        JOIN users u ON u.id=ss.student_user_id
        WHERE fs.form_id=? AND u.is_active=1 AND u.id NOT IN
            (SELECT student_user_id FROM submissions WHERE form_id=?)
        ORDER BY u.roll""", (form_id, form_id))


# --------------------------------------------------------------------------- #
# Exports
# --------------------------------------------------------------------------- #
def tracking_csv(filters=None):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(['Form ID', 'Title', 'Status', 'Academic Year', 'Semester', 'Branch',
                'Timetable', 'Subject Code', 'Subject', 'Teacher', 'Period',
                'Eligible', 'Submitted', 'Not Submitted', 'Completion %'])
    for r in tracking_rows(filters):
        f = r['form']
        w.writerow([f['id'], f['title'], f['status'], f['academic_year'], f['semester'],
                    f['branch'], f['timetable'], f['subject_code'], f['subject_name'],
                    f['teacher_name'], f['period_no'], r['eligible'], r['submitted'],
                    r['not_submitted'], r['pct']])
    return out.getvalue()


def rolls_csv(form_id, which='submitted'):
    out = io.StringIO()
    w = csv.writer(out)
    if which == 'not_submitted':
        w.writerow(['Roll Number', 'Status'])
        for r in not_submitted_rolls(form_id):
            w.writerow([r['roll'], 'Not Submitted'])
    else:
        w.writerow(['Roll Number', 'Submitted At'])
        for r in submitted_rolls(form_id):
            w.writerow([r['roll'], r['submitted_at']])
    return out.getvalue()


def dashboard_stats(branch_ids=None):
    """Count active semester data, independent of retained accounts and departments."""
    ids = tuple(branch_ids) if branch_ids is not None else ()
    scope = ''
    if branch_ids is not None:
        scope = "AND t.branch_id IN (" + (','.join('?' * len(ids)) or 'NULL') + ")"
    row = db.query(f"""
        WITH active_tt AS (
            SELECT t.id, t.branch_id FROM timetables t
            WHERE t.is_deleted=0 AND NOT {lifecycle.archived_term_clause('t')} {scope}
        ), active_sessions AS (
            SELECT cs.id FROM class_sessions cs JOIN active_tt t ON t.id=cs.timetable_id
            WHERE cs.is_deleted=0
        ), active_forms AS (
            SELECT f.id, f.status FROM feedback_forms f
            WHERE f.is_deleted=0 AND f.status<>'archived'
              AND NOT {lifecycle.archived_form_clause('f')}
              AND f.branch_id IN (SELECT branch_id FROM active_tt)
              AND (f.timetable_id IS NULL OR f.timetable_id IN (SELECT id FROM active_tt))
              AND (f.session_id IS NULL OR f.session_id IN (SELECT id FROM active_sessions))
        )
        SELECT
            (SELECT COUNT(DISTINCT e.student_user_id) FROM enrollments e
             JOIN active_tt t ON t.id=e.timetable_id WHERE e.is_deleted=0) AS students,
            (SELECT COUNT(DISTINCT r.faculty_id) FROM ({_ADMIN_TEACHING_ROLES}) r
             JOIN active_sessions cs ON cs.id=r.session_id) AS teachers,
            (SELECT COUNT(DISTINCT branch_id) FROM active_tt) AS branches,
            (SELECT COUNT(*) FROM active_tt) AS timetables,
            (SELECT COUNT(*) FROM active_sessions) AS sessions,
            (SELECT COUNT(*) FROM active_forms) AS forms,
            (SELECT COUNT(*) FROM active_forms WHERE status='open') AS forms_open,
            (SELECT COUNT(*) FROM active_forms WHERE status='draft') AS forms_draft,
            (SELECT COUNT(*) FROM submissions s JOIN active_forms f ON f.id=s.form_id) AS submissions,
            (SELECT COUNT(*) FROM result_publications p JOIN active_forms f ON f.id=p.form_id
             WHERE p.is_published=1) AS published""", ids, one=True)
    return dict(row)


# --------------------------------------------------------------------------- #
# Bulk form generation (create one form per matching teaching session)
# --------------------------------------------------------------------------- #
def default_question_template():
    """The standard question set used when generating forms in bulk."""
    return [
        {'text': 'How well does the teacher explain the subject?', 'qtype': 'rating',
         'is_required': True,
         'options': [{'label': 'Excellent', 'value': 1}, {'label': 'Good', 'value': 2},
                     {'label': 'Bad', 'value': 3}, {'label': 'Very poor', 'value': 4}]},
        {'text': 'Suggestions to improve the teaching', 'qtype': 'text',
         'is_required': False, 'options': []},
    ]


# --------------------------------------------------------------------------- #
# HOD question sets: private to the HOD who created them
# --------------------------------------------------------------------------- #
SCALE_PRESETS = {
    'five_point': {
        'label': 'Excellent · Good · Average · Below average · Poor',
        'options': scoring.five_point_options()},
    'four_point': {
        'label': 'Excellent · Good · Bad · Very poor',
        'options': [{'label': 'Excellent', 'value': 4}, {'label': 'Good', 'value': 3},
                    {'label': 'Bad', 'value': 2}, {'label': 'Very poor', 'value': 1}]},
}
QSET_QTYPES = ('rating', 'text')
COMMON_SET_NAME = 'Common questions'


def _clean_set_questions(questions):
    out = []
    for q in (questions or [])[:100]:
        if not isinstance(q, dict):
            continue
        qtype = q.get('qtype') if q.get('qtype') in QSET_QTYPES else 'rating'
        options = []
        if qtype == 'rating':
            for i, o in enumerate((q.get('options') or [])[:10]):
                label = str((o or {}).get('label') or '').strip()[:200]
                if not label:
                    continue
                try:
                    value = int(o.get('value'))
                except (TypeError, ValueError):
                    value = None
                options.append({'label': label, 'value': value})
            if len(options) < 2:
                options = [dict(o) for o in SCALE_PRESETS['five_point']['options']]
        out.append({'text': str(q.get('text') or '').strip()[:1000], 'qtype': qtype,
                    'is_required': bool(q.get('is_required')), 'options': options})
    return out


_OLD_FIVE_POINT = ['excellent', 'very good', 'good', 'average', 'poor']


def _current_scale(options):
    """Saved question sets made with the old five names now offer the new names."""
    if [str(o.get('label') or '').strip().lower() for o in options] == _OLD_FIVE_POINT:
        return scoring.five_point_options()
    return options


def _set_items(set_id):
    import json
    return [{'text': r['text'], 'qtype': r['qtype'], 'is_required': bool(r['is_required']),
             'options': _current_scale(json.loads(r['options_json'] or '[]'))}
            for r in db.query(
                'SELECT text, qtype, is_required, options_json FROM question_set_items '
                'WHERE set_id=? ORDER BY position, id', (set_id,))]


# Shared sets (from FEEDBACK_QUESTIONS.docx), common to all HODs.  Wording as supplied.
_STARTER_RATING = {
    'Phase 1 Questions': [
        'How well did the teacher prepare for the classes?',
        'How well is the teacher able to communicate?',
        'How is the teachers approach to teaching(way of teaching)?',
        'How is the teachers regularity and promptness to class',
        'How is the syllabus coverage as per the lesson plan',
        'How is the overall teaching-learning process?',
    ],
    'Phase 2 Questions': [
        'How well did the teacher prepare for the classes?',
        'How well is the teacher able to communicate?',
        'How is the teachers approach to teaching(way of teaching)?',
        'The teacher illustrated the concepts through examples and applications.',
        'How was the discussion of student\u2019s performance in assignments or examinations?',
        'Fairness of internal evaluation process by teacher.',
        'How is the overall teaching-learning process?',
    ],
    'Lab Questions (Phase 1 & 2)': [
        "How is the teacher's approach in demonstrating the experiments?",
        "How is the teacher's regularity and promptness to lab sessions",
        'How is the overall teaching-learning process in lab?',
    ],
    'CRT Questions (Phase 1 & 2)': [
        'Clarity and effectiveness of the trainer\u2019s classroom teaching of aptitude concepts.',
        'Trainer\u2019s interaction and engagement with students during the sessions',
        'Explanation of logical approaches, formulas, and shortcuts for solving aptitude problems.',
        'Practice exercises and problem-solving activities conducted during the class',
        'Usefulness of the aptitude study material provided in the CRT program for improving problem-solving skills',
        'Support provided by the CRT aptitude training in improving placement readiness for aptitude tests',
    ],
}
_SUGGESTION_Q = 'Suggestion / Comment'
_STARTER_WRITTEN = {
    'Phase 1 Questions': [_SUGGESTION_Q],
    'Phase 2 Questions': [_SUGGESTION_Q],
    'Lab Questions (Phase 1 & 2)': [_SUGGESTION_Q],
    'CRT Questions (Phase 1 & 2)': [
        'Please provide your comments about the trainer and suggestions to improvise'],
}


SHARED_KEYS = {'Phase 1 Questions': 'shared-phase1', 'Phase 2 Questions': 'shared-phase2',
               'Lab Questions (Phase 1 & 2)': 'shared-lab',
               'CRT Questions (Phase 1 & 2)': 'shared-crt'}


def publish_shared_questions(key, revision, ratings, comments, *, name=None, category=None):
    """Publish one complete set only if the admin edited the current revision."""
    if not ratings or revision is None or revision < 0:
        return False
    if key in SHARED_KEYS.values():
        payload = json.dumps([ratings, comments])
    elif key.startswith('shared-custom-') and name and category in ('all', 'main', 'lab', 'second'):
        payload = json.dumps(dict(name=name, category=category, ratings=ratings, comments=comments))
    else:
        return False
    dean = question_scope_dean()
    if dean:                       # a Dean's changes reach only their own departments
        key = f'dean:{dean}:{key}'
    if revision == 0:
        result = db.execute(
            'INSERT INTO shared_question_sets(set_key, revision, prompts_json) '
            'VALUES(?, 1, ?) ON CONFLICT(set_key) DO NOTHING', (key, payload))
    else:
        result = db.execute(
            'UPDATE shared_question_sets SET prompts_json=?, revision=revision+1 '
            'WHERE set_key=? AND revision=?', (payload, key, revision))
    return result.rowcount == 1


def question_scope_dean():
    """Which Dean's question sets the viewer works with; None means the university-wide ones.

    A Dean gets their own. A HOD gets their Dean's when exactly one Dean covers the HOD's
    departments.
    """
    from flask import g, has_request_context
    from .security import current_user, scoped_branches
    if not has_request_context():
        return None
    user = current_user()
    if not user or user['role'] not in ('dean', 'hod'):
        return None
    if user['role'] == 'dean':
        return user['id']
    if 'question_dean' not in g:
        mine = {b['id'] for b in scoped_branches(user, all_departments=True)}
        deans = [r['id'] for r in db.query(
            "SELECT id FROM users WHERE role='dean' AND is_active=1")]
        covering = [d for d in deans if mine & {
            b['id'] for b in scoped_branches({'id': d, 'role': 'dean'}, all_departments=True)}]
        g.question_dean = covering[0] if len(covering) == 1 else None
    return g.question_dean


def hod_extras_allowed():
    dean = question_scope_dean()
    if dean:
        own = db.query('SELECT prompts_json FROM shared_question_sets WHERE set_key=?',
                       (f'dean:{dean}:extras',), one=True)
        if own:
            return own['prompts_json'] == '1'
    row = db.query('SELECT hod_extras FROM question_permissions WHERE id=1', one=True)
    return bool(row and row['hod_extras'])


def shared_question_sets():
    """Use built-in prompts until an admin publishes a replacement."""
    from flask import has_app_context
    published, own, dean = {}, {}, None
    if has_app_context():
        rows = db.query('SELECT * FROM shared_question_sets')
        published = {r['set_key']: r for r in rows if not r['set_key'].startswith('dean:')}
        dean = question_scope_dean()
        if dean:
            prefix = f'dean:{dean}:'
            own = {r['set_key'][len(prefix):]: r for r in rows if r['set_key'].startswith(prefix)}
            published.update(own)
    out = []
    keys = {key: name for name, key in SHARED_KEYS.items()}
    custom = sorted(k for k in published if k.startswith('shared-custom-'))
    for key in [*keys, *custom]:
        row = published.get(key)
        category = None
        if key in keys:
            name = keys[key]
            texts, written = (json.loads(row['prompts_json']) if row else
                              (_STARTER_RATING[name], _STARTER_WRITTEN.get(name, [])))
        else:
            data = json.loads(row['prompts_json'])
            name, category = data['name'], data['category']
            texts, written = data['ratings'], data['comments']
        qs = [{'text': t, 'qtype': 'rating', 'is_required': True,
               'options': [dict(o) for o in SCALE_PRESETS['five_point']['options']]}
              for t in texts]
        qs += [{'text': t, 'qtype': 'text', 'is_required': False, 'options': []}
               for t in written]
        out.append({'id': key, 'name': name, 'category': category, 'is_common': False,
                    'shared': True, 'questions': qs,
                    # a Dean editing an inherited set starts their own copy at revision 0
                    'revision': row['revision'] if row and (not dean or key in own) else 0})
    return out


def copy_shared_set(owner_id, key):
    """Copy a shared set into the HOD's own sets.  Returns (set_id, error)."""
    src = [s for s in shared_question_sets() if s['id'] == key]
    if not src:
        return None, 'Shared set not found.'
    base = src[0]['name'] + ' (my copy)'
    name, n = base, 2
    while db.query('SELECT 1 FROM question_sets WHERE owner_user_id=? AND is_deleted=0 '
                   'AND LOWER(name)=?', (owner_id, name.lower()), one=True):
        name, n = f'{base} {n}', n + 1
    sid, err = create_question_set(owner_id, name)
    if sid:
        save_set_questions(owner_id, sid, src[0]['questions'])
    return sid, err


def ensure_common_set(owner_id):
    row = db.query('SELECT id FROM question_sets WHERE owner_user_id=? AND is_common=1 '
                   'AND is_deleted=0', (owner_id,), one=True)
    if row:
        return row['id']
    new_id = db.insert_id(
        'INSERT INTO question_sets(owner_user_id, name, is_common) VALUES(?,?,1)',
        (owner_id, COMMON_SET_NAME))
    db.get_db().commit()
    return new_id


def question_sets_for(owner_id):
    """The HOD's own common set plus their named sets, each with its questions."""
    ensure_common_set(owner_id)
    rows = db.query('SELECT id, name, is_common, base_key FROM question_sets '
                    'WHERE owner_user_id=? AND is_deleted=0 '
                    'ORDER BY is_common DESC, LOWER(name), id', (owner_id,))
    return [{'id': r['id'], 'name': r['name'], 'is_common': bool(r['is_common']),
             'base_key': r['base_key'], 'questions': _set_items(r['id'])} for r in rows]


def _override_row(owner_id, key):
    return db.query('SELECT * FROM question_sets WHERE owner_user_id=? AND base_key=? '
                    'AND is_deleted=0', (owner_id, key), one=True)


def customise_shared_set(owner_id, key):
    """Give this HOD their own editable version of a shared (default) set.  The default
    questions stay untouched for everyone else.  Returns (set_id, error)."""
    src = [s for s in shared_question_sets() if s['id'] == key]
    if not src:
        return None, 'Shared set not found.'
    row = _override_row(owner_id, key)
    if row:
        return row['id'], None
    sid = db.insert_id('INSERT INTO question_sets(owner_user_id, name, base_key) VALUES(?,?,?)',
                       (owner_id, src[0]['name'], key))
    db.get_db().commit()
    save_set_questions(owner_id, sid, src[0]['questions'])
    return sid, None


def reset_shared_set(owner_id, key):
    """Throw away this HOD's edits and go back to the default questions."""
    row = _override_row(owner_id, key)
    if not row:
        return False
    db.execute('UPDATE question_sets SET is_deleted=1, updated_at=CURRENT_TIMESTAMP WHERE id=?',
               (row['id'],))
    return True


def effective_shared_sets(owner_id):
    """The phase sets as this HOD sees them: their edited version where they have one,
    otherwise the default."""
    out = []
    for s in shared_question_sets():
        row = _override_row(owner_id, s['id'])
        if row:
            out.append({'id': row['id'], 'name': row['name'], 'is_common': False,
                        'shared': False, 'customised': True, 'base_key': s['id'],
                        'category': s.get('category'),
                        'questions': _set_items(row['id'])})
            # Keep the private version first and offer the published version alongside it.
            if s['revision']:
                out.append(s)
        else:
            out.append(s)
    return out


def get_owned_set(owner_id, set_id):
    return db.query('SELECT * FROM question_sets WHERE id=? AND owner_user_id=? '
                    'AND is_deleted=0', (set_id, owner_id), one=True)


def create_question_set(owner_id, name):
    """Returns (set_id, error)."""
    name = ' '.join((name or '').split())[:80]
    if not name:
        return None, 'Give the set a name.'
    if db.query('SELECT 1 FROM question_sets WHERE owner_user_id=? AND is_deleted=0 '
                'AND LOWER(name)=?', (owner_id, name.lower()), one=True):
        return None, 'You already have a set with that name.'
    sid = db.insert_id('INSERT INTO question_sets(owner_user_id, name) VALUES(?,?)',
                       (owner_id, name))
    db.get_db().commit()
    return sid, None


def rename_question_set(owner_id, set_id, name):
    name = ' '.join((name or '').split())[:80]
    row = get_owned_set(owner_id, set_id)
    if not row or row['is_common'] or row['base_key']:
        return 'Set not found.'
    if not name:
        return 'Give the set a name.'
    if db.query('SELECT 1 FROM question_sets WHERE owner_user_id=? AND is_deleted=0 '
                'AND LOWER(name)=? AND id<>?', (owner_id, name.lower(), set_id), one=True):
        return 'You already have a set with that name.'
    db.execute('UPDATE question_sets SET name=?, updated_at=CURRENT_TIMESTAMP WHERE id=?',
               (name, set_id))
    return None


def delete_question_set(owner_id, set_id):
    row = get_owned_set(owner_id, set_id)
    if not row or row['is_common'] or row['base_key']:
        return False          # phase sets are reset to default instead of deleted
    db.execute('UPDATE question_sets SET is_deleted=1, updated_at=CURRENT_TIMESTAMP '
               'WHERE id=?', (set_id,))
    return True


def save_set_questions(owner_id, set_id, questions):
    """Replace a set's questions (called by the auto-save).  Returns False if not owned."""
    import json
    if not get_owned_set(owner_id, set_id):
        return False
    conn = db.get_db()
    conn.execute('DELETE FROM question_set_items WHERE set_id=?', (set_id,))
    for pos, q in enumerate(_clean_set_questions(questions)):
        conn.execute(
            'INSERT INTO question_set_items(set_id, position, text, qtype, is_required, '
            'options_json) VALUES(?,?,?,?,?,?)',
            (set_id, pos, q['text'], q['qtype'], 1 if q['is_required'] else 0,
             json.dumps(q['options'])))
    conn.execute('UPDATE question_sets SET updated_at=CURRENT_TIMESTAMP WHERE id=?', (set_id,))
    conn.commit()
    return True


def questions_not_from_sets(owner_id, questions):
    """Questions that do not match any question in the HOD's own sets (by text,
    type and option labels).  Used to enforce 'form questions come from sets'."""
    allowed = set()
    for st in question_sets_for(owner_id) + shared_question_sets():
        for q in st['questions']:
            allowed.add((q['text'].strip(), q['qtype'],
                         tuple(o['label'].strip() for o in q['options'])))
    bad = []
    for q in questions or []:
        if q.get('custom'):          # extra question / comment box added for this form only
            if not (q.get('text') or '').strip():
                bad.append('(blank extra question)')
            elif q.get('qtype', 'rating') not in QSET_QTYPES:
                bad.append(q.get('text'))
            elif q.get('qtype', 'rating') == 'rating' and len(
                    [o for o in (q.get('options') or []) if (o.get('label') or '').strip()]) < 2:
                bad.append(q.get('text'))
            continue
        key = ((q.get('text') or '').strip(), q.get('qtype', 'rating'),
               tuple((o.get('label') or '').strip() for o in (q.get('options') or [])))
        if key not in allowed:
            bad.append(q.get('text') or '(blank question)')
    return bad


def sessions_for_bulk(filters=None):
    """Teaching sessions matching the given filters (all filters optional)."""
    filters = filters or {}
    # Sessions of an archived semester are history: never offered for new forms.
    where, args = ['cs.is_deleted=0', 'NOT ' + lifecycle.archived_term_clause('t')], []
    for key, col in (('academic_year_id', 't.academic_year_id'), ('semester_id', 't.semester_id'),
                     ('branch_id', 't.branch_id'), ('timetable_id', 'cs.timetable_id'),
                     ('teacher_id', 'cs.teacher_user_id'), ('subject_code', 'cs.subject_code')):
        if filters.get(key):
            where.append(f'{col}=?')
            args.append(filters[key])
    # Several timetables may be ticked at once (multi-select on the HOD form page).
    tt_ids = [int(x) for x in (filters.get('timetable_ids') or []) if x]
    if tt_ids and not filters.get('timetable_id'):
        where.append('cs.timetable_id IN (' + ','.join('?' * len(tt_ids)) + ')')
        args.extend(tt_ids)
    return db.query(SESSION_SELECT + ' WHERE ' + ' AND '.join(where) +
                    ' ORDER BY b.code, t.code, cs.period_no, cs.subject_code', tuple(args))


def existing_form_session_ids():
    return {r['session_id'] for r in db.query(
        'SELECT DISTINCT session_id FROM feedback_forms '
        'WHERE is_deleted=0 AND session_id IS NOT NULL')}


def existing_form_session_titles():
    """{(session_id, normalised title)} of every live form.

    Bulk generation uses this instead of "session has any form" so that a new
    feedback round (a different title) can be generated for sessions that
    already have earlier rounds, while an accidental re-run with the SAME title
    stays idempotent.
    """
    return {(r['session_id'], (r['title'] or '').strip().lower()[:200]) for r in db.query(
        'SELECT session_id, title FROM feedback_forms '
        'WHERE is_deleted=0 AND session_id IS NOT NULL')}


def format_bulk_title(pattern, session_row):
    p = pattern or '{subject} — {teacher} (Period {period})'
    repl = {
        '{subject}': session_row['subject_name'] or '',
        '{subject_code}': session_row['subject_code'] or '',
        '{teacher}': session_row['teacher_name'] or 'Unassigned',
        '{period}': str(session_row['period_no'] or ''),
        '{timetable}': session_row['timetable'] or '',
        '{branch}': session_row['branch'] or '',
        '{semester}': str(session_row['semester'] or ''),
    }
    for k, v in repl.items():
        p = p.replace(k, v)
    return p.strip()[:200]


def bulk_preview(filters, title_pattern=None):
    sessions = sessions_for_bulk(filters)
    existing = existing_form_session_titles()
    to_create = [s for s in sessions
                 if (s['id'], format_bulk_title(title_pattern, s).lower()) not in existing]
    sample = [{
        'label': f"Period {s['period_no']}: {s['subject_name']} ({s['subject_code']}) – "
                 f"{s['teacher_name'] or 'Unassigned'}",
        'timetable': f"{s['branch']} · {s['timetable']}",
    } for s in to_create[:10]]
    return {'matched': len(sessions), 'existing': len(sessions) - len(to_create),
            'to_create': len(to_create), 'sample': sample}


def bulk_create_forms(filters, questions, title_pattern, status, admin_id, deadline_at=None,
                      auth_required=None):
    """Create one draft (or open) form per matching session for this round.

    A session is skipped only if it already has a form with the SAME title, so
    giving the pattern a round name (e.g. "… — Round 2") adds a new round
    without touching earlier forms.
    """
    sessions = sessions_for_bulk(filters)
    existing = existing_form_session_titles()
    created, skipped, opened, errors, created_ids = 0, 0, 0, [], []
    for s in sessions:
        if (s['id'], format_bulk_title(title_pattern, s).lower()) in existing:
            skipped += 1
            continue
        payload = {
            'auth_required': auth_required,
            'title': format_bulk_title(title_pattern, s),
            'instructions': 'Your responses are anonymous.',
            'academic_year_id': s['year_id'], 'semester_id': s['semester_id'],
            'branch_id': s['branch_id'], 'timetable_id': s['tt_id'], 'session_id': s['id'],
            'scope': 'session', 'subject_code': s['subject_code'],
            'subject_name': s['subject_name'],
        }
        if deadline_at:
            payload['deadline_at'] = deadline_at
        fid = save_form(payload, questions, admin_id)
        created += 1
        created_ids.append(fid)
        if status == 'open':
            errs = validate_form_for_publish(fid)
            if errs:
                errors.append(f'{payload["title"]}: ' + '; '.join(errs))
            else:
                set_form_status(fid, 'open', admin_id)
                opened += 1
        existing.add((s['id'], payload['title'].lower()))
    audit('form.bulk_create', 'feedback_forms', None,
          f'{created} form(s) generated, {skipped} skipped (already existed)')
    return {'matched': len(sessions), 'created': created, 'skipped': skipped,
            'opened': opened, 'errors': errors, 'created_ids': created_ids}


# --------------------------------------------------------------------------- #
# Subject-scoped forms ("No Preference (All Timetables)")
# --------------------------------------------------------------------------- #
def subject_scope_filters(academic_year_id=None, semester_id=None, branch_id=None,
                          timetable_id=None, subject_code=None, timetable_ids=None):
    return {
        'academic_year_id': academic_year_id,
        'semester_id': semester_id,
        'branch_id': branch_id,
        'timetable_id': timetable_id,
        'subject_code': subject_code,
        'timetable_ids': list(timetable_ids or []),
    }


def subjects_for_scope(filters, require_students=False):
    """Distinct subjects taught in the selected academic configuration.

    With ``require_students=True`` only subjects that have at least one
    session with enrolled (eligible) students are returned, so subjects that
    are not linked to any students never appear in the form builder.
    """
    rows = sessions_for_bulk(filters)
    if require_students and rows:
        ids = [s['id'] for s in rows]
        with_students = set()
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            ph = ','.join('?' * len(chunk))
            with_students.update(r['session_id'] for r in db.query(
                f'SELECT DISTINCT session_id FROM session_students '
                f'WHERE session_id IN ({ph})', tuple(chunk)))
        rows = [s for s in rows if s['id'] in with_students]
    seen = {}
    for s in rows:
        seen.setdefault(s['subject_code'], s['subject_name'])
    return [{'code': code, 'name': name} for code, name in sorted(seen.items())]


def subject_scope_preview(filters):
    """Preview a subject-scoped form before it is created.

    Returns the number of matching sessions/timetables and — using exactly the
    same eligibility rule as publication — the distinct eligible-student count.
    Also reports whether a duplicate form already exists.
    """
    filters = {k: v for k, v in (filters or {}).items() if v not in (None, '')}
    sessions = sessions_for_bulk(filters)
    result = {
        'filters': filters,
        'sessions': len(sessions),
        'timetables': len({s['tt_id'] for s in sessions}),
        'teachers': len({s['teacher_user_id'] for s in sessions if s['teacher_user_id']}),
        'eligible': 0,
        'subject_code': filters.get('subject_code'),
        'subject_name': None,
        'existing_form_id': None,
        'existing_form_title': None,
        'sample': [],
    }
    if sessions:
        result['subject_name'] = sessions[0]['subject_name']
        ids = [s['id'] for s in sessions]
        ph = ','.join('?' * len(ids))
        result['eligible'] = db.query(
            f'SELECT COUNT(DISTINCT student_user_id) c FROM session_students ss '
            f'WHERE session_id IN ({ph}) AND '
            + _STUDENT_ACTIVE.format(col='ss.student_user_id'), tuple(ids), one=True)['c']
        result['sample'] = [{
            'timetable': f"{s['branch']} · {s['timetable']}",
            'label': f"P{s['period_no'] or '?'}: {s['subject_code']} — "
                     f"{s['teacher_name'] or 'Unassigned'}",
        } for s in sessions[:12]]
        if filters.get('timetable_ids'):
            existing = find_duplicate_subject_form_for_sessions(
                filters.get('academic_year_id'), filters.get('semester_id'),
                filters.get('branch_id'), filters.get('subject_code'), ids)
        else:
            existing = find_duplicate_subject_form(
                filters.get('academic_year_id'), filters.get('semester_id'),
                filters.get('branch_id'), filters.get('timetable_id'),
                filters.get('subject_code'))
        if existing:
            result['existing_form_id'] = existing['id']
            result['existing_form_title'] = existing['title']
    return result


def round_info(form_ids):
    """{form_id: {round_no, rounds_total, label, created_at, title}}.

    Forms for the same teacher + subject + academic year + semester + branch +
    timetable are the feedback rounds of one class.  They are numbered by
    creation order (oldest = Round 1) so users can tell them apart; every
    round keeps its own form id, responses and results.
    """
    ids = list(dict.fromkeys(int(i) for i in form_ids if i))
    if not ids:
        return {}
    ph = ','.join('?' * len(ids))
    codes = {r['code'] for r in db.query(
        f"SELECT DISTINCT COALESCE(subject_code, snapshot_subject_code) code "
        f"FROM feedback_forms WHERE id IN ({ph})", tuple(ids)) if r['code']}
    groups = {}
    out = {}
    if codes:
        cph = ','.join('?' * len(codes))
        for r in db.query(
                f"""SELECT f.id, f.title, f.created_at, f.academic_year_id, f.semester_id,
                       f.branch_id, f.timetable_id,
                       COALESCE(f.subject_code, f.snapshot_subject_code) AS code,
                       cs.teacher_user_id AS teacher_id
                    FROM feedback_forms f LEFT JOIN class_sessions cs ON cs.id=f.session_id
                    WHERE f.is_deleted=0 AND f.status<>'draft'
                      AND COALESCE(f.subject_code, f.snapshot_subject_code) IN ({cph})""",
                tuple(codes)):
            key = (r['code'], r['academic_year_id'], r['semester_id'], r['branch_id'],
                   r['timetable_id'], r['teacher_id'])
            groups.setdefault(key, []).append(dict(r))
        for members in groups.values():
            members.sort(key=lambda m: (m['created_at'] or '', m['id']))
            for n, m in enumerate(members, 1):
                out[m['id']] = {'round_no': n, 'rounds_total': len(members),
                                'label': f'Round {n}', 'created_at': m['created_at'],
                                'title': m['title']}
    for i in ids:  # drafts / forms without a subject: still identifiable
        if i not in out:
            r = db.query('SELECT title, created_at FROM feedback_forms WHERE id=?',
                         (i,), one=True)
            out[i] = {'round_no': 1, 'rounds_total': 1, 'label': 'Round 1',
                      'created_at': r['created_at'] if r else None,
                      'title': r['title'] if r else None}
    return out


PHASE_LABELS = {'phase1': 'Phase 1', 'phase2': 'Phase 2'}


def phase_from_title(title):
    """'Phase 1' / 'phase2' (any case or spacing) -> 'phase1' / 'phase2'; else None."""
    t = ''.join((title or '').lower().split())
    return t if t in PHASE_LABELS else None


def phase_rule_errors(phase, session_ids, exclude_form_id=None, category=None,
                      second_assignment_id=None):
    """Phase rules for a form that covers ``session_ids``.

    * the same phase may not exist twice for the same teacher + subject + section
      (a session is exactly that triple, so any shared session is a clash);
    * Phase 2 needs every Phase 1 form for those sessions to be closed.
    Custom-named forms (phase is None) are not restricted.
    Phase 5B: when ``category`` is given the rules apply WITHIN that category
    (and, for second, within that Second Faculty assignment), so a Main form, a
    Lab form and a Second Faculty form of the same phase can coexist.
    Returns a list of error strings.
    """
    session_ids = [s for s in dict.fromkeys(session_ids or []) if s]
    if phase not in PHASE_LABELS or not session_ids:
        return []
    ph = ','.join('?' * len(session_ids))
    # GROUP_CONCAT is SQLite-only; PostgreSQL (Supabase) needs STRING_AGG.
    # Using GROUP_CONCAT there raised "function group_concat does not exist",
    # which surfaced as a 500 on /hod/forms/save whenever Phase 1/2 was chosen.
    sections_agg = ("STRING_AGG(DISTINCT t.code::text, ',')" if db.using_postgres()
                    else "GROUP_CONCAT(DISTINCT t.code)")
    base = (f"SELECT DISTINCT f.id, f.title, f.status, f.subject_code, "
            f"{sections_agg} AS sections "
            f"FROM feedback_forms f "
            f"JOIN form_sessions fs ON fs.form_id=f.id "
            f"JOIN class_sessions cs ON cs.id=fs.session_id "
            f"JOIN timetables t ON t.id=cs.timetable_id "
            f"WHERE f.is_deleted=0 AND f.phase=? AND fs.session_id IN ({ph})")
    tail = " GROUP BY f.id ORDER BY f.id"
    cat_args = []
    if category:
        base += " AND COALESCE(f.category,'main')=?"
        cat_args.append(category)
        if category == 'second':
            base += " AND COALESCE(f.second_faculty_assignment_id,0)=?"
            cat_args.append(int(second_assignment_id or 0))
    args = [phase, *session_ids, *cat_args]
    if exclude_form_id:
        base += " AND f.id<>?"
        args.append(exclude_form_id)
    errors = []
    label = PHASE_LABELS[phase]
    conflict_rows = [dict(r) for r in db.query(base + tail, tuple(args))]
    # Batch faculty names for conflict messages (category-aware, no N+1).
    conflict_ids = [r['id'] for r in conflict_rows]
    teacher_by_form = form_teachers_map(conflict_ids) if conflict_ids else {}
    for r in conflict_rows:
        tnames = teacher_by_form.get(r['id']) or []
        # form_teachers_map labels are "NAME (emp)"; strip emp for the short message.
        short = []
        for t in tnames:
            short.append(t.split(' (')[0] if ' (' in t else t)
        who = f', teacher: {", ".join(short)}' if short else ''
        errors.append(
            f'{label} already exists for this teacher, subject and section '
            f'({r["subject_code"] or "subject"}, section {r["sections"]}{who}) — form #{r["id"]}. '
            f'A phase can only be created once.')
    if phase == 'phase2':
        args1 = ['phase1', *session_ids, *cat_args]
        sql1 = base + " AND f.status IN ('draft','open')"
        if exclude_form_id:
            args1.append(exclude_form_id)
        for r in db.query(sql1 + tail, tuple(args1)):
            errors.append(
                f'Phase 2 cannot be created or published until Phase 1 is closed '
                f'(form #{r["id"]}, {r["subject_code"] or "subject"}, section '
                f'{r["sections"]}, currently {r["status"]}).')
    return errors


def find_duplicate_subject_form(academic_year_id, semester_id, branch_id,
                                timetable_id, subject_code, title=None):
    """An existing, non-deleted subject-scoped form that is a true duplicate.

    Used to stop repeated clicks / concurrent requests from creating the same
    form twice.  A college runs several feedback rounds per semester for the
    same subject and timetable, so the SAME configuration is only a duplicate
    when the form TITLE (the round name) is also the same.  Pass ``title`` from
    every create/save call; ``None`` keeps the old "any form" meaning and is
    only meant for informational previews.

    Session-scoped (Normal-mode) forms are intentionally excluded: the
    application has always allowed several forms per period.
    """
    if not subject_code:
        return None
    sql = """SELECT * FROM feedback_forms
        WHERE is_deleted=0 AND scope='subject' AND subject_code=?
          AND COALESCE(academic_year_id,-1)=COALESCE(?,-1)
          AND COALESCE(semester_id,-1)=COALESCE(?,-1)
          AND COALESCE(branch_id,-1)=COALESCE(?,-1)
          AND COALESCE(timetable_id,-1)=COALESCE(?,-1)"""
    args = [subject_code, academic_year_id, semester_id, branch_id, timetable_id]
    if title is not None:
        sql += " AND LOWER(TRIM(title))=?"
        args.append((title or '').strip().lower()[:200])
    return db.query(sql + " ORDER BY id LIMIT 1", tuple(args), one=True)


def find_duplicate_subject_form_for_sessions(academic_year_id, semester_id, branch_id,
                                             subject_code, session_ids, title=None):
    """Duplicate check for a subject form that covers SEVERAL (but not all) timetables.

    Such a form stores no single timetable_id, so it is a duplicate only when an
    existing form has the same subject/title and exactly the same set of sessions.
    """
    if not subject_code or not session_ids:
        return None
    sql = """SELECT * FROM feedback_forms
        WHERE is_deleted=0 AND scope='subject' AND subject_code=?
          AND COALESCE(academic_year_id,-1)=COALESCE(?,-1)
          AND COALESCE(semester_id,-1)=COALESCE(?,-1)
          AND COALESCE(branch_id,-1)=COALESCE(?,-1)"""
    args = [subject_code, academic_year_id, semester_id, branch_id]
    if title is not None:
        sql += " AND LOWER(TRIM(title))=?"
        args.append((title or '').strip().lower()[:200])
    wanted = set(session_ids)
    for row in db.query(sql + ' ORDER BY id', tuple(args)):
        if set(form_session_ids(row['id'])) == wanted:
            return row
    return None


# --------------------------------------------------------------------------- #
# Filtered student reports (used by the admin PDF downloads)
# --------------------------------------------------------------------------- #
def report_forms(filters, include_drafts=False):
    """Forms to include in a student report, honouring the admin filters.

    When a specific ``form_id`` is supplied only that form is returned.  Draft
    forms are excluded by default because they are not distributed to students.
    """
    filters = dict(filters or {})
    form_id = filters.get('form_id')
    if form_id:
        form = get_form(form_id, include_deleted=True)
        return [form] if form else []
    forms = list_forms(filters)
    if not include_drafts and not filters.get('status'):
        forms = [f for f in forms if (f['status'] or '') != 'draft']
    return forms


def report_rows(forms, which):
    """Build the student rows for a submitted / not-submitted report.

    ``which`` is ``'submitted'`` or ``'not_submitted'``.  Rows carry academic and
    form detail only — never any answer content — so anonymity is preserved.
    Duplicate students within a single form are never returned.
    """
    rows = []
    for f in forms:
        if which == 'submitted':
            students = submitted_students_for_form(f['id'])
            status = 'Submitted'
        else:
            students = not_submitted_students_for_form(f['id'])
            status = 'Not Submitted'
        seen = set()
        for s in students:
            if s['id'] in seen:
                continue
            seen.add(s['id'])
            rows.append({
                'roll': s['roll'], 'name': s['name'],
                'academic_year': s['academic_year'], 'semester': s['semester'],
                'branch': s['branch'], 'timetable': s['timetable'],
                'section': s['timetable_name'] or s['timetable'],
                'subject_code': f['subject_code'], 'subject_name': f['subject_name'],
                'form_id': f['id'], 'form_title': f['title'],
                'status': status,
                'submitted_at': s['submitted_at'] if which == 'submitted' else None,
            })
    rows.sort(key=lambda r: (r['branch'] or '', r['semester'] or 0,
                             r['timetable'] or '', r['roll'] or ''))
    return rows


# --------------------------------------------------------------------------- #
# Second-faculty assignments and eligibility
# --------------------------------------------------------------------------- #
def confirmed_second_faculty_for_session(session_id):
    """Return the confirmed second-faculty assignment for a class session, or None.

    Unresolved / missing mappings never grant eligibility.
    """
    return db.query(
        """SELECT * FROM second_faculty_assignments
           WHERE session_id=? AND status='confirmed'
             AND second_teacher_user_id IS NOT NULL
             AND second_emp_code IS NOT NULL AND second_emp_code != ''
           LIMIT 1""",
        (session_id,), one=True)


def student_eligible_for_second_faculty_form(student_user_id, form_id):
    """Eligibility for a second-faculty form.

    Requires:
    * form.category = 'second'
    * a confirmed second_faculty_assignment linked to the form (or covering a
      session the student is enrolled in)
    * the student is in session_students for a covered session
    * no prior submission for this form
    """
    form = get_form(form_id)
    if not form or form.get('status') != 'open':
        return False
    if (form.get('category') or 'main') != 'second':
        return False
    # Student must be eligible under the normal form session coverage first.
    if not student_eligible_for_form(student_user_id, form_id):
        return False
    # And at least one covered session must have a confirmed second-faculty assignment.
    row = db.query(
        """SELECT 1 FROM form_sessions fs
           JOIN second_faculty_assignments sfa ON sfa.session_id=fs.session_id
           WHERE fs.form_id=? AND sfa.status='confirmed'
             AND sfa.second_teacher_user_id IS NOT NULL
           LIMIT 1""",
        (form_id,), one=True)
    return bool(row)


def second_faculty_summary(branch_ids=None):
    """Aggregate counts of second-faculty assignment statuses."""
    sql = """SELECT status, COUNT(*) c FROM second_faculty_assignments"""
    args = []
    if branch_ids:
        ph = ','.join('?' * len(branch_ids))
        sql += f' WHERE branch_id IN ({ph})'
        args = list(branch_ids)
    sql += ' GROUP BY status'
    rows = db.query(sql, tuple(args))
    out = {'confirmed': 0, 'unresolved': 0, 'rejected': 0, 'conflict': 0}
    for r in rows:
        if r['status'] in out:
            out[r['status']] = r['c']
    return out
