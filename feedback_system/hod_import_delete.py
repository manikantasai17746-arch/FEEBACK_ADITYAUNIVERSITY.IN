"""Remove one selected HOD import and empty open forms, retaining user accounts."""
from . import db
from .import_data import _IMPORT_ALLOCATION

# ``{tt}`` / ``{ss}`` are replaced by the timetable / class-session subqueries below.
_TT = ("SELECT id FROM timetables WHERE academic_year_id=? AND semester_id=? "
       "AND branch_id=?")
_SS = f"SELECT id FROM class_sessions WHERE timetable_id IN ({_TT})"

_FORMS = (
    "SELECT f.id FROM feedback_forms f WHERE ("
    "(f.academic_year_id=? AND f.semester_id=? AND f.branch_id=?) "
    "OR f.timetable_id IN ({tt}) OR f.session_id IN ({ss}) "
    "OR f.id IN (SELECT form_id FROM form_sessions WHERE session_id IN ({ss})))")

_BLOCKER_SQL = (
    ('closed, archived or deleted form(s)',
     "SELECT COUNT(*) FROM feedback_forms WHERE id IN ({forms}) "
     "AND (status NOT IN ('open','draft') OR is_deleted<>0)"),
    ('form(s) linked to another term',
     "SELECT COUNT(*) FROM feedback_forms WHERE id IN ({forms}) AND "
     "(academic_year_id<>? OR semester_id<>? OR branch_id<>? "
     "OR timetable_id NOT IN ({tt}) OR session_id NOT IN ({ss}) "
     "OR id IN (SELECT form_id FROM form_sessions WHERE session_id NOT IN ({ss})))"),
    ('student submission(s)',
     "SELECT COUNT(*) FROM submissions WHERE session_id IN ({ss}) OR form_id IN ({forms})"),
    ('saved student draft(s)', "SELECT COUNT(*) FROM form_drafts WHERE form_id IN ({forms})"),
    ('feedback response(s)',
     "SELECT COUNT(*) FROM feedback_responses WHERE session_id IN ({ss}) OR form_id IN ({forms})"),
    ('published result(s)',
     "SELECT COUNT(*) FROM result_publications WHERE session_id IN ({ss}) OR form_id IN ({forms})"),
    ('feedback requirement(s)',
     "SELECT COUNT(*) FROM feedback_requirements WHERE matched_form_id IN ({forms})"),
    ('manual or shared second-faculty assignment(s)',
     "SELECT COUNT(*) FROM second_faculty_assignments WHERE "
     "(timetable_id IN ({tt}) OR session_id IN ({ss})) AND "
     "(source<>'import' OR timetable_id NOT IN ({tt}) OR session_id NOT IN ({ss}) "
     "OR academic_year_id<>? OR semester_id<>? OR branch_id<>?)"),
    ('lab faculty assignment(s)',
     "SELECT COUNT(*) FROM lab_faculty_assignments WHERE session_id IN ({ss})"),
    ('HOD allocation(s)',
     "SELECT COUNT(*) FROM hod_allocations WHERE timetable_id IN ({tt}) AND NOT "
     + _IMPORT_ALLOCATION),
    ('teacher replacement record(s)',
     "SELECT COUNT(*) FROM class_replacements WHERE old_session_id IN ({ss})"),
    ('student complaint(s)',
     "SELECT COUNT(*) FROM student_complaints WHERE timetable_id IN ({tt})"),
)


def _sql(template):
    return template.format(tt=_TT, ss=_SS, forms=_FORMS.format(tt=_TT, ss=_SS))


def _args(sql, key):
    """Bind the (academic_year, semester, branch) key once per ``?`` triple in ``sql``."""
    return tuple(key) * (sql.count('?') // 3)


def timetable_ids(conn, key):
    return [r[0] for r in conn.execute(_TT, tuple(key)).fetchall()]


def form_ids(conn, key, lock=False):
    sql = _sql(_FORMS) + ' ORDER BY f.id'
    if lock and db.using_postgres():
        sql += ' FOR UPDATE'
    return [r[0] for r in conn.execute(sql, _args(sql, key)).fetchall()]


def blockers(conn, key):
    """[(label, count)] of dependent rows that keep this term's imported data."""
    found = []
    for label, template in _BLOCKER_SQL:
        sql = _sql(template)
        n = conn.execute(sql, _args(sql, key)).fetchone()[0]
        if n:
            found.append((label, n))
    return found


def delete_term_import(conn, key, ids):
    """Called after authorization and dependency checks under the lifecycle lock."""
    removed = {}
    tt_args = tuple(key)

    def run(name, sql, args):
        cur = conn.execute(sql, args)
        removed[name] = cur.rowcount if cur.rowcount is not None else 0

    # Materialize ids before removing form_sessions, the only link on some forms.
    removed['forms'] = len(ids)
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ','.join('?' for _ in chunk)
        for table in ('form_eligible_students', 'form_sessions'):
            conn.execute(f'DELETE FROM {table} WHERE form_id IN ({marks})', tuple(chunk))
        conn.execute(f'DELETE FROM feedback_forms WHERE id IN ({marks})', tuple(chunk))
    sql = _sql("DELETE FROM second_faculty_assignments WHERE "
               "timetable_id IN ({tt}) OR session_id IN ({ss})")
    run('second', sql, _args(sql, key))
    sql = _sql("DELETE FROM teacher_subject_settings WHERE session_id IN ({ss})")
    run('settings', sql, _args(sql, key))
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

    return removed
