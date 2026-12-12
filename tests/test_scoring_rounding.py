"""form_marks()['score_pct'] must not be rounded twice.

``obtained`` is rounded to 2 dp for display; the percentage has to come from the
exact total, otherwise it can sit 0.01 below the (correct) compute_form_scores value.
"""
import os
import tempfile

import pytest

from feedback_system import create_app, db, scoring

SCALE = list(scoring.FIVE_POINT_SCALE)          # Excellent 5 ... Poor 1  (100/80/60/40/20 %)
POINTS = {label: value for label, value in SCALE}
LABEL = {value: label for label, value in SCALE}


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp(prefix='ffs-rounding-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmp, 'test.db'), 'DATABASE_URL': None,
        'SECRET_KEY': 'test-secret-rounding', 'AUTO_IMPORT': False,
        'ADMIN_EMAIL': 'admin@college.edu', 'ADMIN_PASSWORD': 'admin123',
        'REQUIRE_ACCOUNT_SETUP': False,
    })


def _insert(sql, args):
    db.execute(sql, args)
    table = sql.split()[2].split('(')[0]
    return db.query(f'SELECT MAX(rowid) AS i FROM {table}', one=True)['i']


def _closed_form(points_per_question):
    """One closed form. ``points_per_question`` = one list of 1-5 points per question,
    one entry per student (every list has the same length)."""
    students = len(points_per_question[0])
    branch = _insert('INSERT INTO branches(code, name) VALUES(?,?)', ('RND', 'Rounding'))
    sem = _insert('INSERT INTO semesters(number, label) VALUES(?,?)', (1, 'Semester 1'))
    tt = _insert('INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)',
                 (branch, sem, 'RND-T1', 'T1'))
    teacher = _insert(
        """INSERT INTO users(role, username, emp_code, name, password_hash, is_active,
                             onboarding_complete) VALUES('teacher','T1','T1','T One','x',1,1)""", ())
    cs = _insert("""INSERT INTO class_sessions(timetable_id, subject_code, subject_name,
                    teacher_user_id) VALUES(?,?,?,?)""", (tt, 'S1', 'Maths', teacher))
    fid = _insert("""INSERT INTO feedback_forms(title, branch_id, semester_id, status,
                     session_id, category, subject_name, phase) VALUES(?,?,?,?,?,?,?,?)""",
                  ('F', branch, sem, 'closed', cs, 'main', 'Maths', 'phase1'))
    db.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid, cs))
    qids, options = [], []
    for pos in range(len(points_per_question)):
        qid = _insert("INSERT INTO form_questions(form_id, text, qtype, position) "
                      "VALUES(?,?,'rating',?)", (fid, f'Q{pos + 1}', pos))
        qids.append(qid)
        options.append({label: _insert(
            'INSERT INTO question_options(question_id, label, value, position) '
            'VALUES(?,?,?,?)', (qid, label, value, i)) for i, (label, value) in enumerate(SCALE)})
    for s in range(students):
        student = _insert("""INSERT INTO users(role, username, roll, name, password_hash,
                             is_active, onboarding_complete)
                             VALUES('student',?,?,?,'x',1,1)""", (f'ST{s}', f'ST{s}', f'S{s}'))
        sub = _insert('INSERT INTO submissions(form_id, session_id, student_user_id) '
                      'VALUES(?,?,?)', (fid, cs, student))
        for q, pts in enumerate(points_per_question):
            db.execute('INSERT INTO answers(submission_id, question_id, option_id) '
                       'VALUES(?,?,?)', (sub, qids[q], options[q][LABEL[pts[s]]]))
    return fid


def _both(fid, eligible):
    marks = scoring.form_marks(fid, eligible)
    scores = scoring.compute_form_scores(fid, min_responses=1)
    return marks, scores


def test_reported_case_is_68_33_in_both_methods(app):
    # 4 students, 3 questions: per-question 70 %, 65 %, 70 %  ->  overall 68.3333 %
    with app.app_context():
        fid = _closed_form([[5, 3, 3, 3], [5, 4, 2, 2], [5, 3, 3, 3]])
        marks, scores = _both(fid, 4)
    assert marks['obtained'] == 27.33              # display value stays rounded
    assert marks['maximum'] == 40.0
    assert marks['score_pct'] == 68.33             # was 68.32 (27.33 / 40 * 100)
    assert marks['score_pct'] == scores['overall_score']


@pytest.mark.parametrize('answers', [
    [[5, 5, 4], [3, 3, 3], [2, 4, 5]],                          # 3 students, 3 questions
    [[4, 4, 4, 5, 3, 2, 5]] * 3,                                # 7 students (1/7 fractions)
    [[5, 1, 3], [2, 2, 2], [4, 5, 1], [3, 3, 4], [1, 2, 5], [5, 5, 5]],   # 6 questions
    [[3, 4, 5, 2, 4, 4, 3]] * 7,                                # 7 questions, 7 students
])
def test_form_marks_and_form_scores_agree(app, answers):
    with app.app_context():
        fid = _closed_form(answers)
        marks, scores = _both(fid, len(answers[0]))
    assert marks['score_pct'] == scores['overall_score']
