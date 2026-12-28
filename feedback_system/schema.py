"""Versioned SQLite migrations.

Design notes
------------
* Migration 1 reproduces the *original* schema verbatim, so an existing
  ``feedback.db`` from the legacy single-file app is recognised as "version 1"
  and no data is ever dropped.
* Later migrations only ADD columns/tables/indexes.  Nothing is renamed or
  deleted, so historical ``assignments``/``feedback`` rows survive untouched.
* ``ALTER TABLE ... ADD COLUMN`` statements are applied defensively (a column
  that already exists is skipped) so a hand-upgraded database still works.
"""

MIGRATIONS = [
    # ------------------------------------------------------------------ v1
    (1, "Baseline schema from the original application", [
        """CREATE TABLE IF NOT EXISTS assignments(
            id INTEGER PRIMARY KEY, roll TEXT, dept TEXT, course_code TEXT,
            course_name TEXT, emp_code TEXT, emp_name TEXT,
            UNIQUE(roll, course_code, emp_code))""",
        """CREATE TABLE IF NOT EXISTS feedback(
            id INTEGER PRIMARY KEY, roll TEXT, course_code TEXT, emp_code TEXT,
            rating INTEGER, comment TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(roll, course_code, emp_code))""",
        "CREATE INDEX IF NOT EXISTS ix_roll ON assignments(roll)",
    ]),

    # ------------------------------------------------------------------ v2
    (2, "Add timetable / period / academic context to assignments", [
        "ALTER TABLE assignments ADD COLUMN timetable TEXT",
        "ALTER TABLE assignments ADD COLUMN period_no INTEGER",
        "ALTER TABLE assignments ADD COLUMN semester INTEGER",
        "ALTER TABLE assignments ADD COLUMN academic_year TEXT",
        "CREATE INDEX IF NOT EXISTS ix_assignments_tt ON assignments(dept, timetable)",
        "CREATE INDEX IF NOT EXISTS ix_assignments_emp ON assignments(emp_code)",
    ]),

    # ------------------------------------------------------------------ v3
    (3, "Academic structure, users and feedback domain tables", [
        """CREATE TABLE IF NOT EXISTS branches(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS academic_years(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            is_active INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS semesters(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number INTEGER NOT NULL UNIQUE,
            label TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL CHECK(role IN ('admin','teacher','student')),
            username TEXT NOT NULL UNIQUE,
            email TEXT,
            name TEXT,
            roll TEXT,
            emp_code TEXT,
            password_hash TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            must_change_password INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_users_role ON users(role)",
        "CREATE INDEX IF NOT EXISTS ix_users_roll ON users(roll)",
        "CREATE INDEX IF NOT EXISTS ix_users_emp ON users(emp_code)",
        "CREATE INDEX IF NOT EXISTS ix_users_username ON users(username)",
        """CREATE TABLE IF NOT EXISTS timetables(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            branch_id INTEGER NOT NULL REFERENCES branches(id),
            semester_id INTEGER NOT NULL REFERENCES semesters(id),
            academic_year_id INTEGER REFERENCES academic_years(id),
            code TEXT NOT NULL,
            name TEXT NOT NULL,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            deleted_at TEXT,
            UNIQUE(branch_id, semester_id, academic_year_id, code))""",
        """CREATE TABLE IF NOT EXISTS class_sessions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timetable_id INTEGER NOT NULL REFERENCES timetables(id),
            subject_code TEXT NOT NULL,
            subject_name TEXT NOT NULL,
            teacher_user_id INTEGER REFERENCES users(id),
            period_no INTEGER,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            deleted_at TEXT,
            UNIQUE(timetable_id, subject_code, teacher_user_id))""",
        "CREATE INDEX IF NOT EXISTS ix_sessions_teacher ON class_sessions(teacher_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_sessions_tt ON class_sessions(timetable_id)",
        """CREATE TABLE IF NOT EXISTS enrollments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_user_id INTEGER NOT NULL REFERENCES users(id),
            timetable_id INTEGER NOT NULL REFERENCES timetables(id),
            semester_id INTEGER NOT NULL REFERENCES semesters(id),
            academic_year_id INTEGER REFERENCES academic_years(id),
            is_deleted INTEGER NOT NULL DEFAULT 0,
            deleted_at TEXT,
            UNIQUE(student_user_id, timetable_id))""",
        "CREATE INDEX IF NOT EXISTS ix_enroll_tt ON enrollments(timetable_id)",
        """CREATE TABLE IF NOT EXISTS feedback_forms(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            instructions TEXT NOT NULL DEFAULT '',
            academic_year_id INTEGER REFERENCES academic_years(id),
            semester_id INTEGER REFERENCES semesters(id),
            branch_id INTEGER REFERENCES branches(id),
            timetable_id INTEGER REFERENCES timetables(id),
            session_id INTEGER REFERENCES class_sessions(id),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK(status IN ('draft','open','closed','archived')),
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            published_at TEXT,
            closed_at TEXT,
            archived_at TEXT,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            deleted_at TEXT,
            snapshot_academic_year TEXT,
            snapshot_semester INTEGER,
            snapshot_branch TEXT,
            snapshot_timetable TEXT,
            snapshot_subject_code TEXT,
            snapshot_subject_name TEXT,
            snapshot_teacher TEXT,
            snapshot_period INTEGER)""",
        "CREATE INDEX IF NOT EXISTS ix_forms_status ON feedback_forms(status)",
        """CREATE TABLE IF NOT EXISTS form_questions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0,
            text TEXT NOT NULL,
            qtype TEXT NOT NULL DEFAULT 'rating'
                CHECK(qtype IN ('rating','text','single_choice','multiple_choice')),
            is_required INTEGER NOT NULL DEFAULT 1,
            help_text TEXT)""",
        "CREATE INDEX IF NOT EXISTS ix_questions_form ON form_questions(form_id)",
        """CREATE TABLE IF NOT EXISTS question_options(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER NOT NULL REFERENCES form_questions(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0,
            label TEXT NOT NULL,
            value INTEGER)""",
        "CREATE INDEX IF NOT EXISTS ix_options_question ON question_options(question_id)",
        """CREATE TABLE IF NOT EXISTS submissions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id),
            session_id INTEGER REFERENCES class_sessions(id),
            student_user_id INTEGER NOT NULL REFERENCES users(id),
            submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(form_id, student_user_id))""",
        "CREATE INDEX IF NOT EXISTS ix_submissions_form ON submissions(form_id)",
        "CREATE INDEX IF NOT EXISTS ix_submissions_student ON submissions(student_user_id)",
        """CREATE TABLE IF NOT EXISTS answers(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            submission_id INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES form_questions(id),
            option_id INTEGER REFERENCES question_options(id),
            text_value TEXT)""",
        "CREATE INDEX IF NOT EXISTS ix_answers_question ON answers(question_id)",
        "CREATE INDEX IF NOT EXISTS ix_answers_submission ON answers(submission_id)",
        # Anonymity enforced at the database layer: this view deliberately
        # exposes answers WITHOUT any link to the student who produced them.
        """CREATE VIEW IF NOT EXISTS anonymous_answers AS
            SELECT a.id AS answer_id, a.question_id, a.option_id, a.text_value,
                   s.form_id, s.session_id, s.submitted_at
            FROM answers a
            JOIN submissions s ON s.id = a.submission_id""",
        """CREATE TABLE IF NOT EXISTS result_publications(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id),
            session_id INTEGER NOT NULL REFERENCES class_sessions(id),
            is_published INTEGER NOT NULL DEFAULT 0,
            published_by INTEGER REFERENCES users(id),
            published_at TEXT,
            unpublished_by INTEGER REFERENCES users(id),
            unpublished_at TEXT,
            UNIQUE(form_id, session_id))""",
        """CREATE TABLE IF NOT EXISTS audit_log(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_user_id INTEGER REFERENCES users(id),
            actor_label TEXT,
            action TEXT NOT NULL,
            entity TEXT,
            entity_id INTEGER,
            detail TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_audit_created ON audit_log(created_at)",
    ]),

    # ------------------------------------------------------------------ v4
    (4, "Eligible student population per teaching session", [
        """CREATE TABLE IF NOT EXISTS session_students(
            session_id INTEGER NOT NULL REFERENCES class_sessions(id),
            student_user_id INTEGER NOT NULL REFERENCES users(id),
            PRIMARY KEY (session_id, student_user_id))""",
        "CREATE INDEX IF NOT EXISTS ix_session_students_student "
        "ON session_students(student_user_id)",
    ]),

    # ------------------------------------------------------------------ v5
    # Subject-scoped ("all timetables") feedback forms.  A form can now cover
    # several teaching sessions so one form serves every student group that
    # studies the same subject in the selected academic configuration.
    # Purely additive: existing session-scoped forms are back-filled so every
    # form has at least one row in ``form_sessions``.  No data is dropped.
    (5, "Subject-scoped forms and the sessions they cover", [
        """CREATE TABLE IF NOT EXISTS form_sessions(
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id),
            session_id INTEGER NOT NULL REFERENCES class_sessions(id),
            PRIMARY KEY (form_id, session_id))""",
        "CREATE INDEX IF NOT EXISTS ix_form_sessions_session ON form_sessions(session_id)",
        "ALTER TABLE feedback_forms ADD COLUMN scope TEXT NOT NULL DEFAULT 'session'",
        "ALTER TABLE feedback_forms ADD COLUMN subject_code TEXT",
        "ALTER TABLE feedback_forms ADD COLUMN subject_name TEXT",
        # Back-fill: every pre-existing form covers exactly its own session.
        """INSERT OR IGNORE INTO form_sessions(form_id, session_id)
            SELECT id, session_id FROM feedback_forms WHERE session_id IS NOT NULL""",
        """UPDATE feedback_forms SET
            subject_code = (SELECT cs.subject_code FROM class_sessions cs
                            WHERE cs.id = feedback_forms.session_id),
            subject_name = (SELECT cs.subject_name FROM class_sessions cs
                            WHERE cs.id = feedback_forms.session_id)
            WHERE session_id IS NOT NULL
              AND (subject_code IS NULL OR subject_code = '')""",
    ]),
    # ------------------------------------------------------------------ v6
    # One-time e-mail codes: confirming a user's e-mail address and resetting a
    # forgotten password.  Only a keyed hash of the code is stored.
    (6, "E-mail verification / password-reset codes", [
        """CREATE TABLE IF NOT EXISTS email_codes(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            purpose TEXT NOT NULL,
            email TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            created_ts BIGINT NOT NULL,
            expires_ts BIGINT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_email_codes_user ON email_codes(user_id, purpose)",
    ]),

    # ------------------------------------------------------------------ v7
    # Prevent duplicate workbook imports and identify imports interrupted in flight.
    (7, "Track timetable workbook imports", [
        """CREATE TABLE IF NOT EXISTS timetable_imports(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fingerprint TEXT NOT NULL,
            semester INTEGER NOT NULL,
            academic_year TEXT NOT NULL,
            filename TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('importing','completed')),
            started_ts BIGINT NOT NULL,
            UNIQUE(fingerprint, semester, academic_year))""",
    ]),

    # ------------------------------------------------------------------ v8
    # HOD / Dean portals, department scopes, second-faculty assignments,
    # feedback requirements, and form category (main vs second faculty).
    # Role CHECK expansion is performed by a post-migration step in db.py
    # (SQLite table rebuild + PostgreSQL constraint replace) so existing
    # users and records are never dropped.
    (8, "HOD/Dean scopes, second-faculty, feedback requirements", [
        # Explicit department scopes for HOD and Dean accounts.
        """CREATE TABLE IF NOT EXISTS user_department_scopes(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            branch_id INTEGER NOT NULL REFERENCES branches(id),
            is_primary INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, branch_id))""",
        "CREATE INDEX IF NOT EXISTS ix_user_scopes_user ON user_department_scopes(user_id)",
        "CREATE INDEX IF NOT EXISTS ix_user_scopes_branch ON user_department_scopes(branch_id)",

        # Second-faculty assignment mappings (verified or unresolved).
        # NULL second_emp_code / second_teacher_user_id = unresolved / not configured.
        """CREATE TABLE IF NOT EXISTS second_faculty_assignments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            academic_year_id INTEGER REFERENCES academic_years(id),
            semester_id INTEGER REFERENCES semesters(id),
            branch_id INTEGER REFERENCES branches(id),
            timetable_id INTEGER REFERENCES timetables(id),
            session_id INTEGER REFERENCES class_sessions(id),
            subject_code TEXT NOT NULL,
            subject_name TEXT,
            main_emp_code TEXT,
            main_teacher_user_id INTEGER REFERENCES users(id),
            second_emp_code TEXT,
            second_teacher_user_id INTEGER REFERENCES users(id),
            period_no INTEGER,
            day_label TEXT,
            room TEXT,
            status TEXT NOT NULL DEFAULT 'unresolved'
                CHECK(status IN ('confirmed','unresolved','rejected','conflict')),
            source_batch_id INTEGER,
            source_row INTEGER,
            notes TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(session_id, second_emp_code))""",
        "CREATE INDEX IF NOT EXISTS ix_sfa_session ON second_faculty_assignments(session_id)",
        "CREATE INDEX IF NOT EXISTS ix_sfa_branch ON second_faculty_assignments(branch_id)",
        "CREATE INDEX IF NOT EXISTS ix_sfa_status ON second_faculty_assignments(status)",
        "CREATE INDEX IF NOT EXISTS ix_sfa_second ON second_faculty_assignments(second_teacher_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_sfa_subject ON second_faculty_assignments(subject_code)",

        # Import batch history for second-faculty workbooks.
        """CREATE TABLE IF NOT EXISTS second_faculty_import_batches(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            fingerprint TEXT,
            academic_year TEXT,
            semester INTEGER,
            branch_code TEXT,
            status TEXT NOT NULL DEFAULT 'preview'
                CHECK(status IN ('preview','committed','cancelled','failed')),
            total_rows INTEGER NOT NULL DEFAULT 0,
            confirmed_rows INTEGER NOT NULL DEFAULT 0,
            unresolved_rows INTEGER NOT NULL DEFAULT 0,
            rejected_rows INTEGER NOT NULL DEFAULT 0,
            conflict_rows INTEGER NOT NULL DEFAULT 0,
            duplicate_rows INTEGER NOT NULL DEFAULT 0,
            imported_by INTEGER REFERENCES users(id),
            detail_json TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            committed_at TEXT)""",

        # Staging rows for preview-before-commit second-faculty imports.
        """CREATE TABLE IF NOT EXISTS second_faculty_import_staging(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id INTEGER NOT NULL REFERENCES second_faculty_import_batches(id),
            row_number INTEGER,
            academic_year TEXT,
            semester INTEGER,
            branch_code TEXT,
            timetable_code TEXT,
            subject_code TEXT,
            subject_name TEXT,
            main_emp_code TEXT,
            second_emp_code TEXT,
            period_no INTEGER,
            day_label TEXT,
            room TEXT,
            match_status TEXT,
            match_notes TEXT,
            session_id INTEGER,
            main_teacher_user_id INTEGER,
            second_teacher_user_id INTEGER,
            is_duplicate INTEGER NOT NULL DEFAULT 0,
            is_conflict INTEGER NOT NULL DEFAULT 0)""",
        "CREATE INDEX IF NOT EXISTS ix_sfis_batch ON second_faculty_import_staging(batch_id)",

        # Admin-configured feedback requirements (for Dean publication monitoring).
        """CREATE TABLE IF NOT EXISTS feedback_requirements(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            academic_year_id INTEGER REFERENCES academic_years(id),
            semester_id INTEGER REFERENCES semesters(id),
            branch_id INTEGER REFERENCES branches(id),
            category TEXT NOT NULL DEFAULT 'main'
                CHECK(category IN ('main','second','subject_only','any')),
            subject_code TEXT,
            title TEXT NOT NULL,
            deadline TEXT,
            status TEXT NOT NULL DEFAULT 'required'
                CHECK(status IN ('required','optional','cancelled')),
            matched_form_id INTEGER REFERENCES feedback_forms(id),
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_freq_branch ON feedback_requirements(branch_id)",
        "CREATE INDEX IF NOT EXISTS ix_freq_ay_sem ON feedback_requirements(academic_year_id, semester_id)",

        # Form category: main-faculty vs second-faculty (additive; default main).
        "ALTER TABLE feedback_forms ADD COLUMN category TEXT NOT NULL DEFAULT 'main'",
        "ALTER TABLE feedback_forms ADD COLUMN second_faculty_assignment_id INTEGER",

        # Submissions already unique on (form_id, student_user_id) — category
        # separation is achieved by distinct forms, so no schema change needed
        # for completion tracking. Answers remain anonymous via the existing view.
    ]),

    # ------------------------------------------------------------------ v9
    # HOD/Dean exclusive multi-dimensional allocations, onboarding state,
    # Dean↔HOD assignments, and allocation audit history.
    (9, "HOD/Dean exclusive allocations, onboarding, Dean-HOD assignments", [
        # Onboarding / email verification flags (additive; safe defaults).
        "ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN onboarding_complete INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN designation TEXT",

        # Canonical exclusive allocation key:
        # (academic_year_id, branch_id, semester_id, timetable_id)
        # One HOD owns each exact combination. timetable_id may be NULL only when
        # the schema truly has no timetable (we keep it NOT NULL when possible).
        """CREATE TABLE IF NOT EXISTS hod_allocations(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            hod_user_id INTEGER NOT NULL REFERENCES users(id),
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
            branch_id INTEGER NOT NULL REFERENCES branches(id),
            semester_id INTEGER NOT NULL REFERENCES semesters(id),
            timetable_id INTEGER NOT NULL REFERENCES timetables(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            created_by INTEGER REFERENCES users(id),
            UNIQUE(academic_year_id, branch_id, semester_id, timetable_id))""",
        "CREATE INDEX IF NOT EXISTS ix_hod_alloc_hod ON hod_allocations(hod_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_hod_alloc_branch ON hod_allocations(branch_id)",
        "CREATE INDEX IF NOT EXISTS ix_hod_alloc_tt ON hod_allocations(timetable_id)",

        # Dean is assigned one or more HODs; visibility is derived from those
        # HOD allocations. No second ownership claim on the allocation itself.
        """CREATE TABLE IF NOT EXISTS dean_hod_assignments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dean_user_id INTEGER NOT NULL REFERENCES users(id),
            hod_user_id INTEGER NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            created_by INTEGER REFERENCES users(id),
            UNIQUE(dean_user_id, hod_user_id))""",
        "CREATE INDEX IF NOT EXISTS ix_dean_hod_dean ON dean_hod_assignments(dean_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_dean_hod_hod ON dean_hod_assignments(hod_user_id)",

        # Allocation ownership history (admin reassign / release).
        """CREATE TABLE IF NOT EXISTS allocation_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            allocation_key TEXT NOT NULL,
            academic_year_id INTEGER,
            branch_id INTEGER,
            semester_id INTEGER,
            timetable_id INTEGER,
            previous_hod_user_id INTEGER,
            new_hod_user_id INTEGER,
            action TEXT NOT NULL CHECK(action IN ('claim','release','reassign','admin_assign')),
            actor_user_id INTEGER REFERENCES users(id),
            reason TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_alloc_hist_key ON allocation_history(allocation_key)",
    ]),

    # ------------------------------------------------------------------ v10
    # Student notifications, form drafts, improvement action tracker (Dean).
    (10, "Notifications, drafts, improvement actions", [
        """CREATE TABLE IF NOT EXISTS notifications(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            kind TEXT NOT NULL DEFAULT 'info'
                CHECK(kind IN ('deadline','published','confirmation','announcement','info')),
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            link TEXT,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_notif_user ON notifications(user_id, is_read)",

        """CREATE TABLE IF NOT EXISTS form_drafts(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_user_id INTEGER NOT NULL REFERENCES users(id),
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id),
            payload_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(student_user_id, form_id))""",
        "CREATE INDEX IF NOT EXISTS ix_drafts_student ON form_drafts(student_user_id)",

        """CREATE TABLE IF NOT EXISTS improvement_actions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            branch_id INTEGER REFERENCES branches(id),
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'planned'
                CHECK(status IN ('planned','in_progress','completed','cancelled')),
            priority TEXT NOT NULL DEFAULT 'medium'
                CHECK(priority IN ('low','medium','high','critical')),
            owner_user_id INTEGER REFERENCES users(id),
            owner_name TEXT,
            due_date TEXT,
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            completed_at TEXT)""",
        "CREATE INDEX IF NOT EXISTS ix_ia_branch ON improvement_actions(branch_id)",
        "CREATE INDEX IF NOT EXISTS ix_ia_status ON improvement_actions(status)",

        """CREATE TABLE IF NOT EXISTS improvement_action_log(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action_id INTEGER NOT NULL REFERENCES improvement_actions(id) ON DELETE CASCADE,
            actor_user_id INTEGER REFERENCES users(id),
            note TEXT NOT NULL DEFAULT '',
            old_status TEXT,
            new_status TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_ial_action ON improvement_action_log(action_id)",
    ]),
    (11, "Feedback phase (Phase 1 / Phase 2) on forms", [
        "ALTER TABLE feedback_forms ADD COLUMN phase TEXT",
        # Back-fill: forms already named exactly "Phase 1" / "Phase 2".
        """UPDATE feedback_forms SET phase='phase1'
            WHERE phase IS NULL AND REPLACE(LOWER(TRIM(title)),' ','') = 'phase1'""",
        """UPDATE feedback_forms SET phase='phase2'
            WHERE phase IS NULL AND REPLACE(LOWER(TRIM(title)),' ','') = 'phase2'""",
        "CREATE INDEX IF NOT EXISTS ix_forms_phase ON feedback_forms(phase)",
    ]),
    (12, "HOD question sets (private to each HOD)", [
        """CREATE TABLE IF NOT EXISTS question_sets(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_user_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL,
            is_common INTEGER NOT NULL DEFAULT 0,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_qsets_owner ON question_sets(owner_user_id)",
        """CREATE TABLE IF NOT EXISTS question_set_items(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            set_id INTEGER NOT NULL REFERENCES question_sets(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0,
            text TEXT NOT NULL DEFAULT '',
            qtype TEXT NOT NULL DEFAULT 'rating',
            is_required INTEGER NOT NULL DEFAULT 1,
            options_json TEXT NOT NULL DEFAULT '[]')""",
        "CREATE INDEX IF NOT EXISTS ix_qset_items_set ON question_set_items(set_id)",
    ]),
    (13, "HOD-editable copies of the shared phase question sets", [
        # base_key = the shared set this row customises (e.g. 'shared-phase1'); NULL for ordinary sets.
        "ALTER TABLE question_sets ADD COLUMN base_key TEXT",
        "CREATE INDEX IF NOT EXISTS ix_qsets_base ON question_sets(owner_user_id, base_key)",
    ]),
    (14, "Admin recovery e-mails (two OTP-verified addresses used for password reset)", [
        "ALTER TABLE users ADD COLUMN recovery_email1 TEXT",
        "ALTER TABLE users ADD COLUMN recovery_email2 TEXT",
    ]),
    (15, "Speed: indexes for the HOD/Dean dashboards and form lists", [
        "CREATE INDEX IF NOT EXISTS ix_forms_branch_status "
        "ON feedback_forms(branch_id, is_deleted, status)",
        "CREATE INDEX IF NOT EXISTS ix_forms_branch_created "
        "ON feedback_forms(branch_id, created_at)",
    ]),
    (16, "Mandatory form deadline (UTC ISO text); open forms close automatically after it", [
        # NULL = legacy form created before deadlines existed (never auto-closes).
        "ALTER TABLE feedback_forms ADD COLUMN deadline_at TEXT",
        "CREATE INDEX IF NOT EXISTS ix_forms_deadline ON feedback_forms(status, deadline_at)",
    ]),    (17, "Improvement actions: link to a teacher/form and store the HOD's reply", [
        "ALTER TABLE improvement_actions ADD COLUMN teacher_user_id INTEGER",
        "ALTER TABLE improvement_actions ADD COLUMN form_id INTEGER",
        "ALTER TABLE improvement_actions ADD COLUMN hod_reply TEXT",
        "ALTER TABLE improvement_actions ADD COLUMN hod_replied_at TEXT",
        "CREATE INDEX IF NOT EXISTS ix_ia_teacher ON improvement_actions(teacher_user_id, form_id)",
    ]),
    # ------------------------------------------------------------------ v18
    # Login lockout shared by every server instance (serverless-safe). Keys are
    # stored as SHA-256 hashes, never as raw roll numbers / e-mails.
    (18, "Shared login-attempt counters for lockout", [
        """CREATE TABLE IF NOT EXISTS login_attempts(
            attempt_key TEXT PRIMARY KEY,
            fail_count INTEGER NOT NULL DEFAULT 0,
            first_ts BIGINT NOT NULL,
            until_ts BIGINT NOT NULL DEFAULT 0)""",
    ]),
    # ------------------------------------------------------------------ v19
    # Phase 1 of the Main / Second / Lab feedback upgrade.  Purely additive:
    # no existing table is rebuilt and no row is touched.
    #  * employee_photos          one photo per employee code (stored in the DB so
    #                             it survives serverless/read-only hosting)
    #  * teacher_subject_settings room + lab availability, per teaching session
    #                             (a session = timetable/section + subject + teacher)
    #  * lab_faculty_assignments  who takes the lab for a session; independent of
    #                             second_faculty_assignments so one person can hold
    #                             both roles on the same session
    #  * second_faculty_assignments gains created_by/source (teacher-made vs import)
    #  * feedback_forms.lab_faculty_assignment_id links a 'lab' form to its
    #    assignment (feedback_forms.category already exists and is free text,
    #    so 'lab' needs no constraint change)
    (19, "Employee photos, teacher room/lab settings, lab assignments, form categories", [
        """CREATE TABLE IF NOT EXISTS employee_photos(
            emp_code TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            mime TEXT NOT NULL,
            data BLOB NOT NULL,
            size_bytes INTEGER NOT NULL,
            uploaded_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",

        """CREATE TABLE IF NOT EXISTS teacher_subject_settings(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL REFERENCES class_sessions(id),
            teacher_user_id INTEGER NOT NULL REFERENCES users(id),
            room TEXT,
            lab_available INTEGER NOT NULL DEFAULT 0 CHECK(lab_available IN (0,1)),
            updated_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(session_id))""",
        "CREATE INDEX IF NOT EXISTS ix_tss_teacher ON teacher_subject_settings(teacher_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_tss_lab ON teacher_subject_settings(lab_available)",

        """CREATE TABLE IF NOT EXISTS lab_faculty_assignments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL REFERENCES class_sessions(id),
            main_teacher_user_id INTEGER NOT NULL REFERENCES users(id),
            lab_teacher_user_id INTEGER NOT NULL REFERENCES users(id),
            lab_emp_code TEXT NOT NULL,
            room TEXT,
            status TEXT NOT NULL DEFAULT 'confirmed'
                CHECK(status IN ('confirmed','cancelled')),
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(session_id, lab_teacher_user_id))""",
        "CREATE INDEX IF NOT EXISTS ix_lfa_session ON lab_faculty_assignments(session_id)",
        "CREATE INDEX IF NOT EXISTS ix_lfa_lab ON lab_faculty_assignments(lab_teacher_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_lfa_main ON lab_faculty_assignments(main_teacher_user_id)",

        "ALTER TABLE second_faculty_assignments ADD COLUMN created_by INTEGER",
        "ALTER TABLE second_faculty_assignments ADD COLUMN source TEXT NOT NULL DEFAULT 'import'",
        "CREATE INDEX IF NOT EXISTS ix_sfa_main ON second_faculty_assignments(main_teacher_user_id)",

        "ALTER TABLE feedback_forms ADD COLUMN lab_faculty_assignment_id INTEGER",
        "CREATE INDEX IF NOT EXISTS ix_forms_category ON feedback_forms(category, status)",
    ]),

    # Phase 2: first-login onboarding for teachers.
    #  * users.first_login_complete  1 once the teacher finished the one-time
    #    flow (email code -> new password -> photo step).  Teachers who already
    #    finished the old email/password setup are grandfathered in (flag = 1)
    #    so nobody is pushed back through onboarding after the upgrade.
    (20, "Teacher first-login onboarding flag", [
        "ALTER TABLE users ADD COLUMN first_login_complete INTEGER NOT NULL DEFAULT 0",
        """UPDATE users SET first_login_complete=1
           WHERE role='teacher' AND COALESCE(TRIM(email), '') <> ''
             AND must_change_password=0""",
        "UPDATE users SET email_verified=1 WHERE role='teacher' AND COALESCE(TRIM(email), '') <> ''",
    ]),
    # Phase 4: teacher-managed second-faculty assignments.
    # The v8/v19 table already carries every scope column (academic year,
    # semester, branch, timetable/section, session, subject) and
    # UNIQUE(session_id, second_emp_code), so no new table is needed.  Only the
    # audit trail for soft removal is added.  A removed assignment keeps its row
    # (status 'rejected' + removed_at) so forms/feedback that reference it stay
    # intact; re-adding the same employee re-activates that row.
    (21, "Second-faculty soft-removal audit columns", [
        "ALTER TABLE second_faculty_assignments ADD COLUMN removed_at TEXT",
        "ALTER TABLE second_faculty_assignments ADD COLUMN removed_by INTEGER",
        "ALTER TABLE second_faculty_assignments ADD COLUMN updated_by INTEGER",
        "CREATE INDEX IF NOT EXISTS ix_sfa_second_status "
        "ON second_faculty_assignments(second_teacher_user_id, status)",
        "CREATE INDEX IF NOT EXISTS ix_sfa_main_status "
        "ON second_faculty_assignments(main_teacher_user_id, status)",
    ]),
    # Phase 3 was developed on a branch that also used version 21. Keep it
    # separate at v22 so databases already upgraded through main's v21 still
    # receive the new teacher setup column.
    (22, "Teacher setup: tri-state lab status", [
        "ALTER TABLE teacher_subject_settings ADD COLUMN lab_status TEXT "
        "CHECK(lab_status IN ('available','none'))",
        "UPDATE teacher_subject_settings SET lab_status='available' "
        "WHERE lab_available=1 AND lab_status IS NULL",
        "CREATE INDEX IF NOT EXISTS ix_tss_lab_status ON teacher_subject_settings(lab_status)",
    ]),

    # ------------------------------------------------------------------ v23
    # Phase 5A: three independent feedback categories (main / second / lab).
    # Purely additive: no row is rewritten, no table rebuilt.
    #  * feedback_forms.category keeps its existing stored values
    #    ('main','second','lab', plus legacy 'subject_only'/'any').  Canonical
    #    names (main_faculty ...) are mapped in feedback_categories.py.
    #  * category_basis records HOW RELIABLE a form's category is, so legacy
    #    forms are never silently called "main":
    #      declared        category is backed by an assignment id on the form
    #      session_teacher session-scoped 'main' form whose session has a teacher
    #      unclassified    nothing reliable (subject-scoped, no session, ...)
    #  * form_eligible_students freezes WHO was eligible when a form was published
    #    (identity is kept here, never next to answers).
    #  * feedback_responses is the anonymous answer store: no student column and
    #    no submission id.  response_group is a random per-submission token that
    #    exists ONLY in this table, so answers of one submission can be grouped
    #    without any path back to a student.  (Written by Phase 5B.)
    #  * submissions gains category/assignment_id (completion tracking per category).
    #  * lab_batch_students: optional lab batch membership.  If an assignment has
    #    rows here only those students are eligible; if none, the whole session.
    (23, "Three feedback categories: scope, eligibility snapshot, anonymous responses", [
        "ALTER TABLE feedback_forms ADD COLUMN category_basis TEXT",
        "ALTER TABLE feedback_forms ADD COLUMN eligible_count_at_publish INTEGER",
        "ALTER TABLE feedback_forms ADD COLUMN eligibility_snapshot_at TEXT",
        "ALTER TABLE submissions ADD COLUMN category TEXT",
        "ALTER TABLE submissions ADD COLUMN assignment_id INTEGER",
        """CREATE TABLE IF NOT EXISTS form_eligible_students(
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id),
            student_user_id INTEGER NOT NULL REFERENCES users(id),
            PRIMARY KEY (form_id, student_user_id))""",
        "CREATE INDEX IF NOT EXISTS ix_fes_student ON form_eligible_students(student_user_id)",
        """CREATE TABLE IF NOT EXISTS feedback_responses(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id),
            category TEXT NOT NULL CHECK(category IN ('main','second','lab')),
            session_id INTEGER REFERENCES class_sessions(id),
            assignment_id INTEGER,
            question_id INTEGER NOT NULL REFERENCES form_questions(id),
            option_id INTEGER REFERENCES question_options(id),
            text_value TEXT,
            response_group TEXT NOT NULL,
            created_day TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_fresp_form_q ON feedback_responses(form_id, question_id)",
        "CREATE INDEX IF NOT EXISTS ix_fresp_form_session ON feedback_responses(form_id, session_id)",
        "CREATE INDEX IF NOT EXISTS ix_fresp_category ON feedback_responses(category, form_id)",
        """CREATE TABLE IF NOT EXISTS lab_batch_students(
            lab_faculty_assignment_id INTEGER NOT NULL REFERENCES lab_faculty_assignments(id),
            student_user_id INTEGER NOT NULL REFERENCES users(id),
            PRIMARY KEY (lab_faculty_assignment_id, student_user_id))""",
        "CREATE INDEX IF NOT EXISTS ix_lbs_student ON lab_batch_students(student_user_id)",
        "CREATE INDEX IF NOT EXISTS ix_forms_sfa ON feedback_forms(second_faculty_assignment_id)",
        "CREATE INDEX IF NOT EXISTS ix_forms_lfa ON feedback_forms(lab_faculty_assignment_id)",
        "CREATE INDEX IF NOT EXISTS ix_forms_session_cat ON feedback_forms(session_id, category)",
        # --- conservative back-fill of category_basis (category values untouched)
        """UPDATE feedback_forms SET category_basis='declared'
           WHERE category_basis IS NULL AND category='second'
             AND second_faculty_assignment_id IS NOT NULL""",
        """UPDATE feedback_forms SET category_basis='declared'
           WHERE category_basis IS NULL AND category='lab'
             AND lab_faculty_assignment_id IS NOT NULL""",
        """UPDATE feedback_forms SET category_basis='session_teacher'
           WHERE category_basis IS NULL AND category='main'
             AND COALESCE(scope,'session')='session'
             AND session_id IS NOT NULL
             AND EXISTS (SELECT 1 FROM class_sessions cs
                         WHERE cs.id=feedback_forms.session_id
                           AND cs.teacher_user_id IS NOT NULL)""",
        "UPDATE feedback_forms SET category_basis='unclassified' WHERE category_basis IS NULL",
        # Submission tracking inherits the form's category only where that is reliable.
        """UPDATE submissions SET category=(SELECT f.category FROM feedback_forms f
                                           WHERE f.id=submissions.form_id)
           WHERE category IS NULL AND EXISTS (
               SELECT 1 FROM feedback_forms f WHERE f.id=submissions.form_id
                 AND f.category_basis IN ('declared','session_teacher'))""",
    ]),

    # ------------------------------------------------------------------ v24
    # Phase 5B: the Lab category is the MAIN faculty's lab teaching (no separate
    # Lab Faculty) and new submissions store their answers ONLY in the anonymous
    # feedback_responses table (v23).  Purely additive; v23 is untouched.
    #  * anonymous_answers (the read-side every results page uses) is replaced by
    #    a view over BOTH stores: legacy `answers` (pre-5B submissions) and
    #    `feedback_responses` (5B).  Neither branch exposes a student or a
    #    submission id.  For 5B rows submitted_at is the DAY only, and answer_id
    #    is offset so ids from the two stores never collide.
    #  * ix_submissions_form_cat: completion lookups per form / category.
    (24, "Phase 5B: anonymous_answers reads legacy + feedback_responses", [
        "DROP VIEW IF EXISTS anonymous_answers",
        """CREATE VIEW anonymous_answers AS
            SELECT a.id AS answer_id, a.question_id AS question_id, a.option_id AS option_id,
                   a.text_value AS text_value, s.form_id AS form_id,
                   s.session_id AS session_id, s.submitted_at AS submitted_at
            FROM answers a
            JOIN submissions s ON s.id = a.submission_id
            UNION ALL
            SELECT r.id + 1000000000 AS answer_id, r.question_id AS question_id,
                   r.option_id AS option_id, r.text_value AS text_value,
                   r.form_id AS form_id, r.session_id AS session_id,
                   r.created_day AS submitted_at
            FROM feedback_responses r""",
        "CREATE INDEX IF NOT EXISTS ix_submissions_form_cat ON submissions(form_id, category)",
        "CREATE INDEX IF NOT EXISTS ix_fresp_group ON feedback_responses(form_id, response_group)",
    ]),
    # ------------------------------------------------------------------ v25
    # Student authenticator (TOTP) 2FA, Checkpoint 1: encrypted secret store,
    # the last-accepted time step (replay protection), hashed single-use backup
    # codes, and the per-form "Authentication Required" flag.  Purely additive.
    # Existing forms are backfilled to 0 (OFF) so their behaviour is unchanged.
    # The column default is also 0; new forms are set to 1 explicitly by
    # services.save_form, never by relying on this default.
    (25, "Student authenticator (TOTP): secrets, backup codes, per-form auth flag", [
        """CREATE TABLE IF NOT EXISTS student_authenticators(
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            secret_enc TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending','active')),
            last_step INTEGER,
            enrolled_at TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        """CREATE TABLE IF NOT EXISTS student_backup_codes(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            code_hash TEXT NOT NULL,
            used_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_backup_codes_user ON student_backup_codes(user_id)",
        "ALTER TABLE feedback_forms ADD COLUMN auth_required INTEGER NOT NULL DEFAULT 0",
        "UPDATE feedback_forms SET auth_required=0 WHERE auth_required IS NULL",
    ]),
    # ------------------------------------------------------------------ v26
    # Star rating (1-5) a student gives to their OWN written comment, so comments can later
    # be grouped (e.g. Positive / Neutral / Needs improvement) for the HOD and Dean.  It is
    # stored with the anonymous comment text only: no student id.  NULL for comments written
    # before this version and for questions without a comment.  Purely additive; the
    # anonymous_answers view is recreated with one extra trailing column.
    (26, "Star rating on student comments", [
        "ALTER TABLE feedback_responses ADD COLUMN comment_stars INTEGER",
        "ALTER TABLE answers ADD COLUMN comment_stars INTEGER",
        "DROP VIEW IF EXISTS anonymous_answers",
        """CREATE VIEW anonymous_answers AS
            SELECT a.id AS answer_id, a.question_id AS question_id, a.option_id AS option_id,
                   a.text_value AS text_value, s.form_id AS form_id,
                   s.session_id AS session_id, s.submitted_at AS submitted_at,
                   a.comment_stars AS comment_stars
            FROM answers a
            JOIN submissions s ON s.id = a.submission_id
            UNION ALL
            SELECT r.id + 1000000000 AS answer_id, r.question_id AS question_id,
                   r.option_id AS option_id, r.text_value AS text_value,
                   r.form_id AS form_id, r.session_id AS session_id,
                   r.created_day AS submitted_at, r.comment_stars AS comment_stars
            FROM feedback_responses r""",
    ]),
    (27, "Student feedback publication and deadline notifications", [
        "ALTER TABLE notifications ADD COLUMN form_id INTEGER REFERENCES feedback_forms(id) ON DELETE CASCADE",
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_notifications_form_kind ON notifications(user_id, form_id, kind)",
    ]),
    (28, "Student complaints", [
        """CREATE TABLE IF NOT EXISTS student_complaints(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            branch_id INTEGER NOT NULL REFERENCES branches(id),
            semester_id INTEGER NOT NULL REFERENCES semesters(id),
            timetable_id INTEGER NOT NULL REFERENCES timetables(id),
            academic_year_id INTEGER REFERENCES academic_years(id),
            submission_key TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending', 'in_progress', 'resolved')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(student_user_id, submission_key))""",
        "CREATE INDEX IF NOT EXISTS ix_complaints_branch_semester ON student_complaints(branch_id, semester_id)",
    ]),
    # ------------------------------------------------------------------ v29
    # HOD can raise an improvement action to the Dean.  Purely additive: the existing
    # status values (planned / in_progress / completed / cancelled) are reused.
    #  * raised_by_role  'hod' for an action a HOD raised for the Dean; NULL = Dean-raised
    #                    (every row created before this version).
    #  * closed_at       set only when the Dean closes the action.  'completed' with a NULL
    #                    closed_at = "resolved, awaiting confirmation".
    #  * log.kind        'reply' (a discussion message) or 'status' (activity line); NULL on
    #                    older rows, which the pages classify from their note/status.
    (29, "HOD-raised improvement actions: direction, Dean confirmation, thread message kind", [
        "ALTER TABLE improvement_actions ADD COLUMN raised_by_role TEXT",
        "ALTER TABLE improvement_actions ADD COLUMN closed_at TEXT",
        "ALTER TABLE improvement_action_log ADD COLUMN kind TEXT",
        # Before this version 'completed' was final, so those rows count as closed.
        "UPDATE improvement_actions SET closed_at=COALESCE(completed_at, updated_at) "
        "WHERE status='completed' AND closed_at IS NULL",
        "CREATE INDEX IF NOT EXISTS ix_ia_creator ON improvement_actions(created_by, raised_by_role)",
        "CREATE INDEX IF NOT EXISTS ix_ia_owner ON improvement_actions(owner_user_id)",
    ]),
    # ------------------------------------------------------------------ v30
    # "Trust this device" for the student e-mailed-code sign-in.  Only a SHA-256 hash of the
    # random cookie token is stored, so a copy of the database cannot be used to sign in.
    # Purely additive: one new table, no change to existing data.
    (30, "Student trusted devices (skip the e-mailed code for 30 days)", [
        """CREATE TABLE IF NOT EXISTS student_trusted_devices(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            created_ts BIGINT NOT NULL,
            expires_ts BIGINT NOT NULL,
            last_used_ts BIGINT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_trusted_devices_user ON student_trusted_devices(user_id)",
    ]),
    # Repair databases that recorded v30 without creating its table.
    (31, "Repair missing student trusted devices table", [
        """CREATE TABLE IF NOT EXISTS student_trusted_devices(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            created_ts BIGINT NOT NULL,
            expires_ts BIGINT NOT NULL,
            last_used_ts BIGINT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_trusted_devices_user ON student_trusted_devices(user_id)",
    ]),
    (32, "Teacher leave / removal, class replacement, student TC / removal", [
        # users.status NULL means active.  users.is_active stays the switch that
        # blocks sign-in and eligibility; status says WHY it was switched off.
        "ALTER TABLE users ADD COLUMN status TEXT",
        "ALTER TABLE users ADD COLUMN status_date TEXT",
        """CREATE TABLE IF NOT EXISTS user_status_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            old_status TEXT NOT NULL,
            new_status TEXT NOT NULL,
            effective_date TEXT NOT NULL,
            reason TEXT,
            changed_by INTEGER REFERENCES users(id),
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        "CREATE INDEX IF NOT EXISTS ix_ush_user ON user_status_history(user_id)",
        # One row per class a teacher was taken off.  The old class session is kept
        # (is_deleted=1) so its feedback stays with the old teacher.
        """CREATE TABLE IF NOT EXISTS class_replacements(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            old_session_id INTEGER NOT NULL REFERENCES class_sessions(id),
            new_session_id INTEGER REFERENCES class_sessions(id),
            old_teacher_user_id INTEGER NOT NULL REFERENCES users(id),
            new_teacher_user_id INTEGER REFERENCES users(id),
            kind TEXT NOT NULL CHECK(kind IN ('temporary','permanent')),
            start_date TEXT NOT NULL,
            changed_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            ended_at TEXT,
            ended_by INTEGER REFERENCES users(id))""",
        "CREATE INDEX IF NOT EXISTS ix_crep_old ON class_replacements(old_session_id)",
        "CREATE INDEX IF NOT EXISTS ix_crep_teacher ON class_replacements(old_teacher_user_id)",
    ]),
    (33, "HOD switch for the public teacher-report download link (off until enabled)", [
        # One row per department.  No row (or enabled=0) means the public
        # /teacher-report page refuses every teacher of that department.
        """CREATE TABLE IF NOT EXISTS teacher_report_access(
            branch_id INTEGER PRIMARY KEY REFERENCES branches(id),
            enabled INTEGER NOT NULL DEFAULT 0,
            changed_by INTEGER REFERENCES users(id),
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
    ]),
    # ------------------------------------------------------------------ v34
    # Old Phase 1 / Phase 2 percentages imported from the college workbook.
    # Kept apart from live feedback: no responses or forms are invented.
    (34, "Old teacher Phase 1 / Phase 2 scores imported from Excel", [
        """CREATE TABLE IF NOT EXISTS historical_scores(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            program TEXT NOT NULL,
            emp_code TEXT NOT NULL,
            teacher_name TEXT NOT NULL,
            semester INTEGER NOT NULL,
            subject TEXT NOT NULL,
            batch TEXT NOT NULL,
            phase1 REAL,
            phase2 REAL,
            imported_by INTEGER REFERENCES users(id),
            imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(program, emp_code, semester, subject, batch))""",
    ]),
    # ------------------------------------------------------------------ v35
    # Semester lifecycle.  One row per (academic year, semester, branch) term that
    # an administrator has archived (and possibly restored).  A term with NO row is
    # active, so an existing database needs no back-fill and behaves exactly as it
    # did before.  Nothing here deletes or rewrites feedback: archiving only flips
    # ``status`` and the application refuses new feedback for an archived term.
    (35, "Semester lifecycle: archive status per academic year, semester and branch", [
        """CREATE TABLE IF NOT EXISTS semester_lifecycle(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
            semester_id INTEGER NOT NULL REFERENCES semesters(id),
            branch_id INTEGER NOT NULL REFERENCES branches(id),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK(status IN ('active','archived')),
            archived_at TEXT,
            archived_by INTEGER REFERENCES users(id),
            archive_note TEXT,
            archive_summary TEXT,
            restored_at TEXT,
            restored_by INTEGER REFERENCES users(id),
            restore_reason TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(academic_year_id, semester_id, branch_id))""",
        "CREATE INDEX IF NOT EXISTS ix_semlife_status ON semester_lifecycle(status)",
    ]),
    (36, "Student Microsoft identities and revoked browser sessions", [
        "ALTER TABLE users ADD COLUMN microsoft_identity TEXT",
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_microsoft_identity ON users(microsoft_identity)",
        """CREATE TABLE IF NOT EXISTS revoked_sessions(
            token_hash TEXT PRIMARY KEY, expires_ts INTEGER NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_revoked_sessions_expiry ON revoked_sessions(expires_ts)",
    ]),
    (37, "Record the roster roll verified against Microsoft Graph", [
        "ALTER TABLE users ADD COLUMN microsoft_provisioned_roll TEXT",
    ]),
    (38, "Archive resolved student complaints", [
        # Additive: NULL = active complaint, a timestamp = archived (hidden from the main list).
        "ALTER TABLE student_complaints ADD COLUMN archived_at TEXT",
        "UPDATE student_complaints SET archived_at=CAST(CURRENT_TIMESTAMP AS TEXT) "
        "WHERE status='resolved' AND archived_at IS NULL",
        "CREATE INDEX IF NOT EXISTS ix_complaints_archived ON student_complaints(archived_at)",
    ]),
    (39, "One student complaint per feedback phase", [
        # Additive: NULL = a complaint filed before phases were tracked (left untouched).
        "ALTER TABLE student_complaints ADD COLUMN phase TEXT",
        # Server-side guarantee of one complaint per student, semester and phase.
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_complaints_student_phase ON student_complaints"
        "(student_user_id, semester_id, COALESCE(academic_year_id, 0), phase) WHERE phase IS NOT NULL",
    ]),
    (41, "Dean releases department results to the HOD", [
        """CREATE TABLE IF NOT EXISTS dean_hod_releases(
            branch_id INTEGER PRIMARY KEY, published_by INTEGER, published_at TEXT NOT NULL)""",
    ]),
    # A log only.  Deliberately no foreign keys, so deleting a HOD or Dean behaves as before.
    # phase / term are NULL when a score-review mail does not belong to just one.
    (42, "Log of Dean request mails to HODs", [
        """CREATE TABLE IF NOT EXISTS dean_request_mails(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dean_id INTEGER NOT NULL,
            hod_id INTEGER NOT NULL,
            phase TEXT CHECK(phase IN ('phase1','phase2')),
            academic_year_id INTEGER,
            semester_id INTEGER,
            sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            status TEXT NOT NULL CHECK(status IN ('sent','failed','no_email')))""",
        "CREATE INDEX IF NOT EXISTS ix_dean_request_mails ON dean_request_mails(dean_id, hod_id)",
    ]),
    # A Dean belongs to a school (code + name). Departments are linked to a school
    # when the Dean imports HODs, so the admin no longer types department codes
    # for a Dean. Purely additive: existing Dean scopes keep working unchanged.
    (43, "Schools: Dean school code/name and department-to-school link", [
        "ALTER TABLE users ADD COLUMN school_code TEXT",
        "ALTER TABLE users ADD COLUMN school_name TEXT",
        "ALTER TABLE branches ADD COLUMN school_code TEXT",
        "CREATE INDEX IF NOT EXISTS ix_branches_school ON branches(school_code)",
        "CREATE INDEX IF NOT EXISTS ix_users_school ON users(school_code)",
    ]),
    (44, "Dean result publication by feedback phase", [
        "ALTER TABLE dean_hod_releases ADD COLUMN legacy_migrated INTEGER NOT NULL DEFAULT 1",
        "UPDATE dean_hod_releases SET legacy_migrated=0",
        """CREATE TABLE IF NOT EXISTS dean_hod_phase_releases(
            branch_id INTEGER NOT NULL,
            phase TEXT NOT NULL CHECK(phase IN ('phase1','phase2')),
            published_by INTEGER,
            published_at TEXT NOT NULL,
            PRIMARY KEY(branch_id, phase))""",
        """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_by, published_at)
           SELECT DISTINCT r.branch_id, f.phase, r.published_by, r.published_at
           FROM dean_hod_releases r
           JOIN feedback_forms f ON f.branch_id=r.branch_id
           WHERE r.legacy_migrated=0
             AND f.phase IN ('phase1','phase2') AND f.is_deleted=0
             AND f.published_at IS NOT NULL
             AND SUBSTR(f.published_at,1,19) <= SUBSTR(r.published_at,1,19)
           ON CONFLICT(branch_id, phase) DO NOTHING""",
        "UPDATE dean_hod_releases SET legacy_migrated=1",
        "CREATE INDEX IF NOT EXISTS ix_dean_hod_phase_releases_phase "
        "ON dean_hod_phase_releases(phase)",
    ]),
    (45, "Preserve Dean HOD removals and exclude archived dashboard data", [
        """CREATE TABLE IF NOT EXISTS dean_hod_exclusions(
            dean_user_id INTEGER NOT NULL REFERENCES users(id),
            hod_user_id INTEGER NOT NULL REFERENCES users(id),
            removed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(dean_user_id, hod_user_id))""",
        "CREATE INDEX IF NOT EXISTS ix_dean_hod_exclusions_hod "
        "ON dean_hod_exclusions(hod_user_id)",
        """INSERT INTO dean_hod_exclusions(dean_user_id, hod_user_id, removed_at)
           SELECT a.actor_user_id, a.entity_id, MAX(a.created_at)
           FROM audit_log a
           JOIN users d ON d.id=a.actor_user_id AND d.role='dean'
           JOIN users h ON h.id=a.entity_id AND h.role='hod'
           WHERE a.action='dean.hod_removed'
             AND NOT EXISTS (
                 SELECT 1 FROM dean_hod_assignments dha
                 WHERE dha.dean_user_id=a.actor_user_id
                   AND dha.hod_user_id=a.entity_id)
           GROUP BY a.actor_user_id, a.entity_id""",
    ]),
    (46, "Separate HOD switch for the public pending-students link", [
        """CREATE TABLE IF NOT EXISTS teacher_pending_access(
            branch_id INTEGER PRIMARY KEY REFERENCES branches(id),
            enabled INTEGER NOT NULL DEFAULT 0,
            changed_by INTEGER REFERENCES users(id),
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
        # Departments that were ON under the shared switch stay ON.
        """INSERT INTO teacher_pending_access(branch_id, enabled, changed_by, changed_at)
           SELECT branch_id, enabled, changed_by, changed_at FROM teacher_report_access""",
    ]),
    # A HOD may archive a semester but only the Administrator can restore it, so the HOD
    # files a request here.  The user columns deliberately have NO foreign key (like
    # dean_request_mails): deleting a HOD or admin account behaves as before, and the
    # *_name columns keep the history readable afterwards.  A term can have at most one
    # pending request (partial unique index; the application checks first for a clear message).
    (47, "HOD requests to unarchive a semester, decided by the Administrator", [
        """CREATE TABLE IF NOT EXISTS semester_unarchive_requests(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
            semester_id INTEGER NOT NULL REFERENCES semesters(id),
            branch_id INTEGER NOT NULL REFERENCES branches(id),
            requested_by INTEGER,
            requested_by_name TEXT,
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending','approved','rejected')),
            requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            decided_by INTEGER,
            decided_by_name TEXT,
            decided_at TEXT,
            decision_note TEXT)""",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_unarchive_pending ON "
        "semester_unarchive_requests(academic_year_id, semester_id, branch_id) "
        "WHERE status='pending'",
        "CREATE INDEX IF NOT EXISTS ix_unarchive_status ON "
        "semester_unarchive_requests(status, requested_at)",
    ]),
    # One permanent, random access code per teacher for the public report and
    # pending-students pages (it replaces the code that used to be calculated from the
    # teacher's departments).  Created the first time it is needed; additive only.  No foreign
    # key on purpose (like the unarchive requests): removing a teacher account is unchanged,
    # and the import clean-up deletes the leftover code row.
    (48, "Permanent access code per teacher", [
        """CREATE TABLE IF NOT EXISTS teacher_access_codes(
            user_id INTEGER PRIMARY KEY,
            code TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            emailed_at TEXT,
            emailed_to TEXT)""",
    ]),
    (49, "Dean release of one semester's phase results to the HOD", [
        """CREATE TABLE IF NOT EXISTS dean_hod_semester_releases(
            branch_id INTEGER NOT NULL,
            semester_number INTEGER NOT NULL,
            phase TEXT NOT NULL CHECK(phase IN ('phase1','phase2')),
            published_by INTEGER,
            published_at TEXT NOT NULL,
            PRIMARY KEY(branch_id, semester_number, phase))""",
    ]),
    (50, "B.Tech timetable and confirmed final-semester graduation", [
        "ALTER TABLE timetables ADD COLUMN is_btech INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE semester_lifecycle ADD COLUMN graduated INTEGER NOT NULL DEFAULT 0",
    ]),
    (51, "Keep independently imported teachers after timetable deletion", [
        "ALTER TABLE users ADD COLUMN teacher_master INTEGER NOT NULL DEFAULT 0",
    ]),
    (52, "Dean request deadlines for HOD forms", [
        "ALTER TABLE dean_request_mails ADD COLUMN due_date TEXT",
        "ALTER TABLE dean_request_mails ADD COLUMN student_deadline_at TEXT",
        "CREATE INDEX IF NOT EXISTS ix_request_deadlines ON dean_request_mails(hod_id, phase, academic_year_id, semester_id)",
    ]),
    (53, "HOD form change tickets for Dean review", [
        """CREATE TABLE IF NOT EXISTS form_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id) ON DELETE CASCADE,
            hod_id INTEGER NOT NULL REFERENCES users(id),
            action TEXT NOT NULL CHECK(action IN ('deadline','close','reopen')),
            original_status TEXT NOT NULL,
            original_deadline TEXT,
            proposed_deadline TEXT,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
            reviewed_by INTEGER REFERENCES users(id),
            reviewed_at TEXT,
            note TEXT)""",
        """CREATE UNIQUE INDEX IF NOT EXISTS ix_form_ticket_pending
           ON form_tickets(form_id, hod_id) WHERE status='pending'""",
    ]),
    (54, "Group form ticket items for a single Dean decision", [
        "ALTER TABLE form_tickets ADD COLUMN batch_id INTEGER",
        "CREATE INDEX IF NOT EXISTS ix_ticket_batch ON form_tickets(batch_id)",
    ]),
    (55, "University-wide shared question set revisions", [
        """CREATE TABLE IF NOT EXISTS shared_question_sets (
            set_key TEXT PRIMARY KEY,
            revision INTEGER NOT NULL,
            prompts_json TEXT NOT NULL)""",
    ]),
    # The legacy key excludes faculty type. Keep that table intact for untyped imports.
    (56, "Historical scores by faculty type", [
        """CREATE TABLE IF NOT EXISTS historical_faculty_scores(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            program TEXT NOT NULL,
            emp_code TEXT NOT NULL,
            teacher_name TEXT NOT NULL,
            semester INTEGER NOT NULL,
            subject TEXT NOT NULL,
            batch TEXT NOT NULL,
            faculty_type TEXT NOT NULL CHECK(faculty_type IN ('main','lab','second')),
            phase1 REAL,
            phase2 REAL,
            imported_by INTEGER REFERENCES users(id),
            imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(program, emp_code, semester, subject, batch, faculty_type))""",
        "CREATE INDEX IF NOT EXISTS ix_history_faculty_emp ON historical_faculty_scores(emp_code)",
    ]),
    (57, "Short-lived single-use email copy links", [
        """CREATE TABLE IF NOT EXISTS email_copy_links (
            key_hash TEXT PRIMARY KEY,
            ciphertext TEXT NOT NULL,
            expires_ts INTEGER NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_email_copy_expiry ON email_copy_links(expires_ts)",
    ]),
    (58, "Deduplicate HOD opening emails across faculty categories", [
        """CREATE TABLE IF NOT EXISTS form_open_mail_claims (
            student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            year_id INTEGER NOT NULL,
            semester_number INTEGER NOT NULL,
            phase TEXT NOT NULL,
            form_id INTEGER NOT NULL REFERENCES feedback_forms(id) ON DELETE CASCADE,
            PRIMARY KEY(student_id, year_id, semester_number, phase))""",
        "CREATE INDEX IF NOT EXISTS ix_open_mail_form ON form_open_mail_claims(form_id)",
    ]),
    (59, "Exclusive study years under a shared department code", [
        """CREATE TABLE IF NOT EXISTS department_years(
            root_id INTEGER NOT NULL REFERENCES branches(id),
            study_year INTEGER NOT NULL CHECK(study_year BETWEEN 1 AND 4),
            branch_id INTEGER NOT NULL REFERENCES branches(id),
            dean_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            hod_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            PRIMARY KEY(root_id, study_year))""",
        "CREATE INDEX IF NOT EXISTS ix_department_year_branch ON department_years(branch_id)",
        "CREATE INDEX IF NOT EXISTS ix_department_year_hod ON department_years(hod_id)",
        """CREATE VIEW department_labels AS
           SELECT b.id, COALESCE(root.code, b.code) AS code, b.name
           FROM branches b
           LEFT JOIN (SELECT DISTINCT branch_id, root_id FROM department_years) y ON y.branch_id=b.id
           LEFT JOIN branches root ON root.id=y.root_id""",
    ]),
    (60, "Suggestions to developers", [
        """CREATE TABLE IF NOT EXISTS dev_suggestions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            role TEXT NOT NULL,
            email TEXT NOT NULL,
            message TEXT NOT NULL,
            created_ts INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS dev_suggestion_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            suggestion_id INTEGER NOT NULL REFERENCES dev_suggestions(id) ON DELETE CASCADE,
            data BLOB NOT NULL)""",
    ]),
    (61, "Remove HOD draft forms: forms are published when created", [
        # The HOD screens no longer have drafts.  Drafts the HODs left behind are soft
        # deleted (never shown, never published); they held no student answers.
        """UPDATE feedback_forms SET is_deleted=1, deleted_at=CURRENT_TIMESTAMP
           WHERE status='draft' AND is_deleted=0
             AND created_by IN (SELECT id FROM users WHERE role='hod')""",
    ]),
    (62, "Study years up to 6 for longer programmes", [
        # The year limit lived in a CHECK constraint, so the table is rebuilt without it.
        "DROP VIEW IF EXISTS department_labels",
        """CREATE TABLE department_years_new(
            root_id INTEGER NOT NULL REFERENCES branches(id),
            study_year INTEGER NOT NULL CHECK(study_year BETWEEN 1 AND 12),
            branch_id INTEGER NOT NULL REFERENCES branches(id),
            dean_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            hod_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            PRIMARY KEY(root_id, study_year))""",
        "INSERT INTO department_years_new(root_id, study_year, branch_id, dean_id, hod_id) "
        "SELECT root_id, study_year, branch_id, dean_id, hod_id FROM department_years",
        "DROP TABLE department_years",
        "ALTER TABLE department_years_new RENAME TO department_years",
        "CREATE INDEX IF NOT EXISTS ix_department_year_branch ON department_years(branch_id)",
        "CREATE INDEX IF NOT EXISTS ix_department_year_hod ON department_years(hod_id)",
        """CREATE VIEW department_labels AS
           SELECT b.id, COALESCE(root.code, b.code) AS code, b.name
           FROM branches b
           LEFT JOIN (SELECT DISTINCT branch_id, root_id FROM department_years) y ON y.branch_id=b.id
           LEFT JOIN branches root ON root.id=y.root_id""",
    ]),
    (63, "Store optional imported course type on sessions", [
        "ALTER TABLE class_sessions ADD COLUMN course_type TEXT",
    ]),
    (64, "Admin permission for HOD per-form extra questions", [
        """CREATE TABLE IF NOT EXISTS question_permissions (
            id INTEGER PRIMARY KEY CHECK (id=1),
            hod_extras INTEGER NOT NULL DEFAULT 0 CHECK (hod_extras IN (0,1))
        )""",
        "INSERT INTO question_permissions(id, hod_extras) VALUES(1, 0) ON CONFLICT(id) DO NOTHING",
    ]),
    (65, "Queue opening emails for batch publication", [
        "ALTER TABLE form_open_mail_claims ADD COLUMN pending_lease TEXT",
        "CREATE INDEX ix_open_claim_pending ON form_open_mail_claims(pending_lease)",
        """CREATE TABLE form_open_jobs(
            form_id INTEGER PRIMARY KEY REFERENCES feedback_forms(id) ON DELETE CASCADE,
            publisher_id INTEGER NOT NULL,
            batch_key TEXT NOT NULL,
            ready_at INTEGER NOT NULL,
            lease TEXT,
            failures INTEGER NOT NULL DEFAULT 0
        )""",
        "CREATE INDEX ix_open_jobs_ready ON form_open_jobs(ready_at, batch_key)",
    ]),
    (66, "Admin switch for student e-mails", [
        """CREATE TABLE IF NOT EXISTS mail_settings (
            id INTEGER PRIMARY KEY CHECK (id=1),
            student_mails INTEGER CHECK (student_mails IN (0,1))
        )""",
    ]),
    (67, "Admin chooses which departments' students receive e-mail", [
        """CREATE TABLE IF NOT EXISTS mail_departments (
            branch_id INTEGER PRIMARY KEY REFERENCES branches(id) ON DELETE CASCADE
        )""",
    ]),
    (68, "Daily e-mail quota: count per 9 AM to 9 AM window (India time)", [
        """CREATE TABLE IF NOT EXISTS mail_quota(
            day TEXT PRIMARY KEY,
            sent INTEGER NOT NULL DEFAULT 0)""",
    ]),
    (69, "Student e-mails per department and semester", [
        """CREATE TABLE IF NOT EXISTS mail_semesters(
            branch_id INTEGER NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
            semester_id INTEGER NOT NULL REFERENCES semesters(id) ON DELETE CASCADE,
            PRIMARY KEY(branch_id, semester_id))""",
        """INSERT INTO mail_semesters(branch_id, semester_id)
           SELECT DISTINCT t.branch_id, t.semester_id FROM timetables t
           WHERE t.branch_id IN (SELECT branch_id FROM mail_departments)
           ON CONFLICT(branch_id, semester_id) DO NOTHING""",
    ]),
]
