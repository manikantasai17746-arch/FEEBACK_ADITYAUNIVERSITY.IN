"""HOD dashboard: Students = distinct roll numbers, Faculty = distinct employee IDs."""
import re

import pytest

from feedback_system import create_app, db
from feedback_system.security import hash_password
from helpers import login


@pytest.fixture()
def app(tmp_path):
    application = create_app({
        'TESTING': True, 'DATABASE': str(tmp_path / 'counts.db'), 'DATABASE_URL': None,
        'SECRET_KEY': 'counts', 'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@example.test',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False})
    with application.app_context():
        db.execute("INSERT INTO branches(code,name) VALUES('UNQ','Unique Test')")
        branch = db.query("SELECT id FROM branches WHERE code='UNQ'", one=True)['id']
        db.execute("INSERT INTO academic_years(name,is_active) VALUES('2025-26',1)")
        year = db.query("SELECT id FROM academic_years", one=True)['id']
        db.execute("INSERT INTO semesters(number,label) VALUES(3,'Semester 3')")
        sem = db.query("SELECT id FROM semesters", one=True)['id']
        hod = db.insert_id(
            """INSERT INTO users(role,username,emp_code,name,email,password_hash,
                                 is_active,onboarding_complete)
               VALUES('hod','UNQHOD','UNQHOD','HOD','h@example.test',?,1,1)""",
            (hash_password('hodpass123'),))
        db.execute("INSERT INTO user_department_scopes(user_id,branch_id) VALUES(?,?)", (hod, branch))

        def student(username, roll):
            return db.insert_id(
                """INSERT INTO users(role,username,roll,name,password_hash,is_active,onboarding_complete)
                   VALUES('student',?,?,?,?,1,1)""", (username, roll, roll, hash_password('x')))

        def teacher(username, emp):
            return db.insert_id(
                """INSERT INTO users(role,username,emp_code,name,password_hash,is_active,onboarding_complete)
                   VALUES('teacher',?,?,?,?,1,1)""", (username, emp, emp, hash_password('x')))

        s1, s1_dup = student('S1', 'S1'), student('s1-dup', ' s1 ')    # same roll, two account rows
        s2 = student('S2', 'S2')
        t1, t1_dup, t2 = teacher('E1', 'E1'), teacher('e1-dup', ' e1'), teacher('E2', 'E2')
        tts = []
        for code in ('TT_A', 'TT_B'):
            tt = db.insert_id(
                """INSERT INTO timetables(branch_id,semester_id,academic_year_id,code,name)
                   VALUES(?,?,?,?,?)""", (branch, sem, year, code, code))
            tts.append(tt)
        for tt in tts:                       # S2 sits in both timetables; S1 + its duplicate in TT_A
            db.execute("INSERT INTO enrollments(student_user_id,timetable_id,semester_id,academic_year_id) VALUES(?,?,?,?)",
                       (s2, tt, sem, year))
        for sid in (s1, s1_dup):
            db.execute("INSERT INTO enrollments(student_user_id,timetable_id,semester_id,academic_year_id) VALUES(?,?,?,?)",
                       (sid, tts[0], sem, year))
        for n, (tt, tid) in enumerate(((tts[0], t1), (tts[0], t1_dup), (tts[1], t1), (tts[1], t2))):
            db.execute("INSERT INTO class_sessions(timetable_id,subject_code,subject_name,teacher_user_id) VALUES(?,?,?,?)",
                       (tt, f'SUB{n}', f'Subject {n}', tid))
    return application


def _tile(html, label):
    m = re.search(r'<div class="num">(\d+)</div><div class="lbl">' + label + '</div>', html)
    assert m, f'{label} tile not found'
    return int(m.group(1))


def test_students_counted_once_per_roll_and_faculty_once_per_emp_id(app):
    client = app.test_client()
    assert login(client, '/hod/login', {'emp_code': 'UNQHOD', 'password': 'hodpass123'}).status_code == 302
    html = client.get('/hod/').get_data(as_text=True)
    # 4 student accounts / 3 enrolment rows-per-roll collapse to 2 rolls (S1, S2);
    # 3 teacher accounts / 4 sessions collapse to 2 employee IDs (E1, E2).
    assert _tile(html, 'Students') == 2
    assert _tile(html, 'Faculty') == 2
