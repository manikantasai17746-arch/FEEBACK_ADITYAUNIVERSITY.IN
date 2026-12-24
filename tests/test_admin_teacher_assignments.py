"""Admin assignment visibility is independent of form creation."""
from feedback_system import db, services
from test_photo_import_no_limit import _admin, _app


def test_admin_teacher_roles_and_counts():
    app = _app()
    client = _admin(app)
    with app.app_context():
        main, lab, second = [
            db.insert_id("INSERT INTO users(role, username, name, emp_code, password_hash) "
                         "VALUES('teacher',?,?,?,'x')", (code, code, code))
            for code in ('PRIMARY', 'PRACTICAL', 'ASSISTANT')]
        branch = db.insert_id("INSERT INTO branches(code,name) VALUES('CS','CS')")
        sem = db.insert_id("INSERT INTO semesters(number,label) VALUES(3,'Third')")
        year = db.insert_id("INSERT INTO academic_years(name) VALUES('2026-27')")
        tt = db.insert_id("INSERT INTO timetables(branch_id,semester_id,academic_year_id,code,name) "
                          "VALUES(?,?,?,'T1','T1')", (branch, sem, year))
        sid = db.insert_id("INSERT INTO class_sessions(timetable_id,subject_code,subject_name,"
                           "teacher_user_id) VALUES(?,'CS1','Algorithms',?)", (tt, main))
        db.execute("INSERT INTO teacher_subject_settings(session_id,teacher_user_id,lab_status,"
                   "lab_available) VALUES(?,?,'available',1)", (sid, main))
        db.execute("INSERT INTO second_faculty_assignments(session_id,subject_code,second_emp_code,"
                   "second_teacher_user_id,status) VALUES(?,'CS1','ASSISTANT',?,'confirmed')",
                   (sid, second))
        assert len(services.admin_teacher_sessions(main)) == 1
        assert services.teacher_sessions(second) == []

    def page(uid):
        response = client.get(f'/admin/teachers/{uid}')
        assert response.status_code == 200
        return response.get_data(as_text=True)

    assert '<th>Room No.</th>' in page(main)
    assert '<td>—</td>' in page(main)
    with app.app_context():
        db.execute("UPDATE teacher_subject_settings SET room='B-101' WHERE session_id=?", (sid,))
    assert page(main).count('<td>B-101</td>') == 1
    assert '<td>B-101</td>' in page(second)
    assert '<td>Theory + Lab</td>' in page(main)
    assert '<td>Second Faculty</td>' in page(second)
    assert 'No assignments.' in page(lab)
    with app.app_context():
        db.execute("INSERT INTO lab_faculty_assignments(session_id,main_teacher_user_id,"
                   "lab_teacher_user_id,lab_emp_code) VALUES(?,?,?,'PRACTICAL')", (sid, main, lab))
        db.execute("UPDATE lab_faculty_assignments SET room='Lab 2' WHERE session_id=?", (sid,))
        db.execute("UPDATE second_faculty_assignments SET room='C-204' WHERE session_id=?", (sid,))
        rows = services.teachers_list(branch_id=branch)
        assert {r['id']: (r['sessions'], r['subjects']) for r in rows} == {
            main: (1, 1), lab: (1, 1), second: (1, 1)}
    assert '<td>Theory</td>' in page(main)
    assert '<td>Lab</td>' in page(lab)
    assert '<td>Lab 2</td>' in page(lab)
    assert '<td>C-204</td>' in page(second)
    assert '<td>B-101</td>' in page(main)
    with app.app_context():
        other = db.insert_id("INSERT INTO class_sessions(timetable_id,subject_code,subject_name,"
                             "teacher_user_id) VALUES(?,'CS2','Networks',?)", (tt, second))
        student = db.insert_id("INSERT INTO users(role,username,name,password_hash) "
                               "VALUES('student','learner','Learner','x')")
        db.execute("INSERT INTO session_students(session_id,student_user_id) VALUES(?,?)",
                   (sid, student))
        row, = services.teachers_list(search='ASSISTANT', branch_id=branch)
        assert (row['sessions'], row['subjects']) == (2, 2)
        assert services.dashboard_stats([branch])['teachers'] == 3
    mixed = page(second)
    assert '<td>Theory</td>' in mixed and '<td>Second Faculty</td>' in mixed
    assert '<td>1</td></tr>' in mixed and '<td>0</td></tr>' in mixed
    with app.app_context():
        db.execute("UPDATE class_sessions SET is_deleted=1 WHERE id=?", (other,))
        db.execute("UPDATE lab_faculty_assignments SET status='cancelled' WHERE session_id=?", (sid,))
        db.execute("UPDATE second_faculty_assignments SET removed_at=CURRENT_TIMESTAMP "
                   "WHERE session_id=?", (sid,))
        assert [r['id'] for r in services.teachers_list(branch_id=branch)] == [main]
        assert services.admin_teacher_sessions(second) == []
        assert services.admin_teacher_sessions(lab) == []
        assert services.dashboard_stats()['teachers'] == 1
        db.execute("UPDATE class_sessions SET is_deleted=1 WHERE id=?", (sid,))
        assert services.admin_teacher_sessions(main) == []
