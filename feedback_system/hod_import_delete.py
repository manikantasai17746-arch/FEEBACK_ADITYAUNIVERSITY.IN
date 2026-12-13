"""HOD: delete one department's imported timetable data for one semester.

Rules (enforced again on the server, not only by hiding the button):

* Only before Phase 1 is created: once any Phase 1 feedback form exists for the
  semester (any status, deleted or not), the imported data is kept.
* Only while nothing depends on it: no feedback form, submission, response, published
  result, complaint, replacement or second-faculty/lab assignment may reference it.
* Only the HOD's own department, and only timetables the HOD may see.
* Archived semesters are never changed.

Scope is one (academic year, semester, department) term; other departments' data for
the same semester are untouched.  The caller owns the transaction.
"""
from .import_data import USER_REFERENCES, _IMPORT_ALLOCATION

# ``{tt}`` / ``{ss}`` are replaced by the timetable / class-session subqueries below.
_TT = ("SELECT id FROM timetables WHERE academic_year_id=? AND semester_id=? "
       "AND branch_id=?")
_SS = f"SELECT id FROM class_sessions WHERE timetable_id IN ({_TT})"

_PHASE1_SQL = (
    "SELECT 1 FROM feedback_forms f WHERE f.phase='phase1' AND ("
    "(f.academic_year_id=? AND f.semester_id=? AND f.branch_id=?) "
    "OR f.timetable_id IN ({tt}) OR f.session_id IN ({ss}) "
    "OR f.id IN (SELECT form_id FROM form_sessions WHERE session_id IN ({ss}))) LIMIT 1")

_BLOCKER_SQL = (
    ('feedback form(s), including archived ones',
     "SELECT COUNT(*) FROM feedback_forms WHERE timetable_id IN ({tt}) "
     "OR session_id IN ({ss})"),
    ('form-to-session link(s)',
     "SELECT COUNT(*) FROM form_sessions WHERE session_id IN ({ss})"),
    ('student submission(s)',
     "SELECT COUNT(*) FROM submissions WHERE session_id IN ({ss})"),
    ('feedback response(s)',
     "SELECT COUNT(*) FROM feedback_responses WHERE session_id IN ({ss})"),
    ('published result(s)',
     "SELECT COUNT(*) FROM result_publications WHERE session_id IN ({ss})"),
    ('second-faculty assignment(s)',
     "SELECT COUNT(*) FROM second_faculty_assignments WHERE timetable_id IN ({tt}) "
     "OR session_id IN ({ss})"),
    ('lab faculty assignment(s)',
     "SELECT COUNT(*) FROM lab_faculty_assignments WHERE session_id IN ({ss})"),
    ('teacher room/lab setting(s)',
     "SELECT COUNT(*) FROM teacher_subject_settings WHERE session_id IN ({ss})"),
    ('HOD allocation(s)',
     "SELECT COUNT(*) FROM hod_allocations WHERE timetable_id IN ({tt}) AND NOT "
     + _IMPORT_ALLOCATION),
    ('teacher replacement record(s)',
     "SELECT COUNT(*) FROM class_replacements WHERE old_session_id IN ({ss})"),
    ('student complaint(s)',
     "SELECT COUNT(*) FROM student_complaints WHERE timetable_id IN ({tt})"),
)


def _sql(template):
    return template.format(tt=_TT, ss=_SS)


def _args(sql, key):
    """Bind the (academic_year, semester, branch) key once per ``?`` triple in ``sql``."""
    return tuple(key) * (sql.count('?') // 3)


def timetable_ids(conn, key):
    return [r[0] for r in conn.execute(_TT, tuple(key)).fetchall()]


def phase1_created(conn, key):
    sql = _sql(_PHASE1_SQL)
    return conn.execute(sql, _args(sql, key)).fetchone() is not None


def blockers(conn, key):
    """[(label, count)] of dependent rows that keep this term's imported data."""
    found = []
    for label, template in _BLOCKER_SQL:
        sql = _sql(template)
        n = conn.execute(sql, _args(sql, key)).fetchone()[0]
        if n:
            found.append((label, n))
    return found


def delete_term_import(conn, key):
    """Delete this department's imported timetables for one semester.

    The caller must already have checked :func:`phase1_created` and :func:`blockers`.
    Returns counts of what was removed.
    """
    removed = {'allocations': 0, 'eligibility': 0, 'enrollments': 0, 'sessions': 0,
               'timetables': 0, 'accounts': 0}
    tt_args = tuple(key)

    # Accounts this import may have created; decided after their links are gone.
    cand_sql = _sql(
        "SELECT student_user_id FROM enrollments WHERE timetable_id IN ({tt}) "
        "UNION SELECT student_user_id FROM session_students WHERE session_id IN ({ss}) "
        "UNION SELECT teacher_user_id FROM class_sessions "
        "WHERE timetable_id IN ({tt}) AND teacher_user_id IS NOT NULL")
    candidates = sorted({r[0] for r in conn.execute(cand_sql, _args(cand_sql, key)).fetchall()
                         if r[0] is not None})

    def run(name, sql, args):
        cur = conn.execute(sql, args)
        removed[name] = cur.rowcount if cur.rowcount is not None else 0

    sql = _sql("DELETE FROM hod_allocations WHERE timetable_id IN ({tt}) AND "
               + _IMPORT_ALLOCATION)
    run('allocations', sql, _args(sql, key))
    sql = _sql("DELETE FROM session_students WHERE session_id IN ({ss})")
    run('eligibility', sql, _args(sql, key))
    sql = _sql("DELETE FROM enrollments WHERE timetable_id IN ({tt})")
    run('enrollments', sql, _args(sql, key))
    sql = _sql("DELETE FROM class_sessions WHERE timetable_id IN ({tt})")
    run('sessions', sql, _args(sql, key))
    run('timetables', "DELETE FROM timetables WHERE academic_year_id=? AND semester_id=? "
                      "AND branch_id=?", tt_args)

    unused = ' AND '.join(
        f'NOT EXISTS (SELECT 1 FROM {t} WHERE {c} = users.id)' for t, c in USER_REFERENCES)
    removed['accounts'] = 0
    for i in range(0, len(candidates), 500):
        chunk = candidates[i:i + 500]
        marks = ','.join('?' for _ in chunk)
        cur = conn.execute(
            f"DELETE FROM users WHERE role IN ('student','teacher') AND id IN ({marks}) "
            f"AND {unused}", tuple(chunk))
        removed['accounts'] += cur.rowcount or 0
    # A removed teacher's permanent access code (and the address it was emailed to) goes too.
    conn.execute('DELETE FROM teacher_access_codes WHERE user_id NOT IN (SELECT id FROM users)')
    return removed
