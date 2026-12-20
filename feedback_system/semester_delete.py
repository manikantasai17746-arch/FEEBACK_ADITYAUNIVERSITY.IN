"""Admin-only destruction of a single department term, after an OTP review."""
import hashlib
import json
from collections import defaultdict

from . import db, history_import, hod_import_delete as imports, scoring
from . import semester_lifecycle as lifecycle
from .security import insert_audit

Error = lifecycle.LifecycleError
_KEY = 'academic_year_id=? AND semester_id=? AND branch_id=?'
_SECOND = '(timetable_id IN ({tt}) OR session_id IN ({ss}) OR (' + _KEY + '))'


def _run(conn, key, template):
    sql = imports._sql(template)
    return conn.execute(sql, imports._args(sql, key))


def _check_scope(conn, key):
    # Refuse to purge a form or assignment linked to any other term.
    checks = [
        "SELECT 1 FROM feedback_forms WHERE id IN ({forms}) AND ("
        "academic_year_id<>? OR semester_id<>? OR branch_id<>? OR timetable_id NOT IN ({tt}) "
        "OR session_id NOT IN ({ss}) OR id IN (SELECT form_id FROM form_sessions "
        "WHERE session_id NOT IN ({ss})))",
        "SELECT 1 FROM feedback_requirements WHERE matched_form_id IN ({forms}) "
        "AND (academic_year_id<>? OR semester_id<>? OR branch_id<>?)",
        "SELECT 1 FROM hod_allocations WHERE timetable_id IN ({tt}) "
        "AND (academic_year_id<>? OR semester_id<>? OR branch_id<>?)",
        "SELECT 1 FROM student_complaints WHERE timetable_id IN ({tt}) "
        "AND (academic_year_id<>? OR semester_id<>? OR branch_id<>?)",
        "SELECT 1 FROM second_faculty_assignments WHERE " + _SECOND +
        " AND (academic_year_id<>? OR semester_id<>? OR branch_id<>? "
        "OR timetable_id NOT IN ({tt}) OR session_id NOT IN ({ss}))",
        "SELECT 1 FROM feedback_forms WHERE id NOT IN ({forms}) AND "
        "(second_faculty_assignment_id IN (SELECT id FROM second_faculty_assignments WHERE "
        + _SECOND + ") OR lab_faculty_assignment_id IN (SELECT id FROM lab_faculty_assignments "
        "WHERE session_id IN ({ss})))",
        "SELECT 1 FROM class_replacements WHERE (old_session_id IN ({ss}) AND "
        "new_session_id NOT IN ({ss})) OR (new_session_id IN ({ss}) AND old_session_id NOT IN ({ss}))",
    ]
    if conn.execute('SELECT 1 FROM enrollments WHERE timetable_id IN (' + imports._TT +
                    ') AND (academic_year_id<>? OR semester_id<>?) LIMIT 1', key + key[:2]).fetchone():
        raise Error('A student enrollment belongs to another semester. Nothing was deleted.')
    for table in ('submissions', 'feedback_responses', 'result_publications'):
        checks.append(f"SELECT 1 FROM {table} WHERE form_id IN ({{forms}}) AND session_id NOT IN ({{ss}})")
    if any(_run(conn, key, sql + ' LIMIT 1').fetchone() for sql in checks):
        raise Error('This semester shares records with another term. Resolve those links before deleting.')


def _percentages(key):
    """Use the same usable form scores and equal form weights as teacher Stats."""
    ay, sem, branch = key
    rows = scoring.faculty_scores_for_branches([branch], academic_year_id=ay, semester_id=sem)
    # Older forms sometimes carry the subject only on the class session.
    subjects = {r['id']: (r['subject_name'] or r['subject_code']) for r in db.query(
        'SELECT f.id, cs.subject_name, cs.subject_code FROM feedback_forms f '
        'JOIN class_sessions cs ON cs.id=f.session_id '
        'WHERE f.academic_year_id=? AND f.semester_id=? AND f.branch_id=?', key)}
    groups = defaultdict(lambda: {'phase1': [], 'phase2': []})
    missing = 0
    for row in rows:
        if row['phase'] not in ('phase1', 'phase2') or row['overall_score'] is None:
            missing += 1
            continue
        subject = (row['subject_name'] or subjects.get(row['form_id']) or row['subject_code'] or '').strip()
        if not row['teacher_emp_code'] or not subject or row['category'] not in ('main', 'lab', 'second'):
            missing += 1
            continue
        group = (row['teacher_emp_code'], row['teacher_name'], subject, row['category'])
        groups[group][row['phase']].append(float(row['overall_score']))
    scores = []
    for group, phases in sorted(groups.items()):
        averages = [round(sum(values) / len(values), 1) if values else None
                    for values in phases.values()]
        scores.append((*group, *averages))
    return scores, missing


def review(conn, key, lock=False):
    if lock:
        lifecycle.lock_lifecycle(conn)
        if db.using_postgres():
            for table, scope in (('timetables', '{tt}'), ('class_sessions', '{ss}')):
                _run(conn, key, f'SELECT id FROM {table} WHERE id IN ({scope}) ORDER BY id FOR UPDATE').fetchall()
    terms = lifecycle.list_terms(conn, branch_ids=[key[2]], academic_year_id=key[0], semester_id=key[1])
    term = next((t for t in terms if tuple(t['key']) == key), None)
    if not term:
        raise Error('That semester no longer exists.')
    ids = imports.form_ids(conn, key, lock=lock)
    _check_scope(conn, key)
    tables = sorted(imports.timetable_ids(conn, key))
    counts = {'Timetables': len(tables), 'Feedback forms': len(ids)}
    for label, table, scope in (
        ('Class sessions', 'class_sessions', 'timetable_id IN ({tt})'),
        ('Enrollments', 'enrollments', 'timetable_id IN ({tt})'),
        ('Submissions', 'submissions', 'form_id IN ({forms})'),
        ('Open forms', 'feedback_forms', "id IN ({forms}) AND status='open' AND is_deleted=0"),
        ('Saved drafts', 'form_drafts', 'form_id IN ({forms})'),
        ('Published results', 'result_publications', 'form_id IN ({forms}) AND is_published=1'),
        ('Management suggestions', 'student_complaints', 'timetable_id IN ({tt})'),
    ):
        counts[label] = _run(conn, key, f'SELECT COUNT(*) FROM {table} WHERE {scope}').fetchone()[0]
    scores, missing = _percentages(key)
    snapshot = [key, term['label'], term['status'], term['archived_at'], tables, ids,
                term['forms'], counts, scores, missing]
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True, default=str).encode()).hexdigest()
    return dict(term=term, ids=ids, counts=counts, scores=scores, missing=missing,
                percentages=sum(v is not None for row in scores for v in row[-2:]), digest=digest)


def _save_scores(conn, state, actor):
    t = state['term']
    batch = history_import.normalize_batch(t['academic_year'])
    for emp, name, subject, role, p1, p2 in state['scores']:
        key = (t['branch_code'], emp, t['semester'], subject, role)
        old = conn.execute(
            'SELECT phase1,phase2 FROM historical_faculty_scores WHERE program=? AND emp_code=? '
            'AND semester=? AND subject=? AND faculty_type=? AND batch IN (?,?)',
            key + history_import._batch_spellings(batch)).fetchone()
        if old:
            if (old[0], old[1]) != (p1, p2):
                raise Error('Existing teacher history conflicts with these scores. Nothing was deleted.')
            continue
        conn.execute('INSERT INTO historical_faculty_scores(program,emp_code,semester,subject,'
                     'faculty_type,batch,teacher_name,phase1,phase2,imported_by) VALUES(?,?,?,?,?,?,?,?,?,?)',
                     key + (batch, name, p1, p2, actor['id']))


def remove(conn, state, keep, actor):
    """Caller holds the lifecycle lock and owns the transaction, including OTP consumption."""
    term = state['term']
    key = term['key']
    if keep:
        _save_scores(conn, state, actor)
    def run(sql):
        return _run(conn, key, sql)

    run('DELETE FROM student_complaints WHERE timetable_id IN ({tt})')
    run('DELETE FROM feedback_requirements WHERE ' + _KEY)
    run('UPDATE feedback_requirements SET matched_form_id=NULL WHERE matched_form_id IN ({forms})')
    run('UPDATE improvement_actions SET form_id=NULL WHERE form_id IN ({forms})')
    for table in ('feedback_responses', 'submissions', 'result_publications', 'form_drafts'):
        run(f'DELETE FROM {table} WHERE form_id IN ({{forms}})')
    run('DELETE FROM class_replacements WHERE old_session_id IN ({ss})')
    run('DELETE FROM lab_batch_students WHERE lab_faculty_assignment_id IN '
        '(SELECT id FROM lab_faculty_assignments WHERE session_id IN ({ss}))')
    run('DELETE FROM lab_faculty_assignments WHERE session_id IN ({ss})')
    run('DELETE FROM second_faculty_import_staging WHERE session_id IN ({ss})')
    run('DELETE FROM second_faculty_assignments WHERE ' + _SECOND)
    run('DELETE FROM hod_allocations WHERE timetable_id IN ({tt})')
    imports.delete_term_import(conn, key, state['ids'])
    for table in ('semester_unarchive_requests', 'semester_lifecycle'):
        run(f'DELETE FROM {table} WHERE ' + _KEY)
    # Upload fingerprints span departments. Only clear them after the last timetable.
    if not conn.execute('SELECT 1 FROM timetables WHERE academic_year_id=? AND semester_id=? LIMIT 1',
                        key[:2]).fetchone():
        conn.execute("DELETE FROM timetable_imports WHERE semester=? AND academic_year=? AND status='completed'",
                     (term['semester'], term['academic_year']))
    insert_audit(conn, 'admin.semester_deleted', 'semester_lifecycle', None,
                 json.dumps(dict(term=term['label'], token=term['token'], removed=state['counts'],
                                 keep_scores=keep, percentages=state['percentages'] if keep else 0)), actor)
