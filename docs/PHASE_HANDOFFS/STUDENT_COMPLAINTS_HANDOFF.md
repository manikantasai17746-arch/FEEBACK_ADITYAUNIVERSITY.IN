# Student Complaints

Implemented on 2026-11-21 from `44818ef`.

- My Feedback shows **Report a College Issue** after a student has submitted every feedback form returned by the existing eligible-forms service. Drafts are excluded. A closed or archived assigned form with no submission still counts as incomplete. **Skip for now** hides the report for the current dashboard view.
- `POST /student/complaints` rechecks completion and loads department and semester from the latest active enrollment. The form uses a retry key so reposting it creates one complaint. Staff screens display the report without the student's name or roll number.
- `/hod/student-complaints` uses the existing HOD department scope and offers a semester filter. `/dean/student-complaints` covers all departments and offers department and semester filters. The Dean page looks up the active HOD for the report's timetable allocation, then checks legacy department scopes when applicable. Reports without a matching assignment show **Unassigned**.
- Each portal has a CSRF-protected status update for Pending, In Progress, and Resolved. The server checks staff scope and detects stale changes. The audit entry records the status change without copying the complaint description.
- Migration 28 creates the separate `student_complaints` table. The usual application startup applies the migration. Existing faculty feedback storage and submission routes keep their existing behavior.

## Verification

- SQLite regression run with Python UTF-8 mode and temporary databases in the workspace. `pytest tests/test_student_complaints.py tests/test_student_portal_theme.py tests/test_app.py tests/test_feedback_gate_stepc.py tests/test_deadline_and_pending.py tests/test_hod_dean_second_faculty.py tests/test_dean_dashboard_counts.py tests/test_dean_action_assignment.py --tb=short -rs` passed 134 tests.
- Chrome at 390 px and 1440 px exercised skip and submit, the HOD list and a status update, and the Dean list and combined filters. It also verified mobile table scrolling under enforced CSP.
- Embedded PostgreSQL applied migration 28 and exercised enrollment selection, HOD resolution, duplicate submission handling, and conditional status updates.

## Status updates in the student inbox

Both staff portals use the existing complaint status handler. When its conditional update succeeds, it reads the filing student's ID from the updated row and inserts an unread notice in the same transaction. The notice identifies the complaint number, category, staff role and status transition. The description stays in the complaint record. If the filing account was removed, staff can still change the status. Deploy `feedback_system/complaints.py` and the student notifications template with the normal build. The change uses the existing schema.

- `uv run --offline --no-project --with-requirements requirements-dev.txt python -X utf8 -m pytest -q tests/test_student_complaints.py tests/test_student_portal_theme.py::test_mark_as_read_removes_only_the_selected_notification --tb=short -o addopts=` passed all four tests on SQLite after correcting the new test's missing timetable ID. Coverage includes HOD and Dean changes, student-only delivery, duplicate and stale saves, HOD scope, a forged recipient and marking an update as read.
- `uv run --offline --no-project --with-requirements requirements-dev.txt python -X utf8 -m pytest -q tests --maxfail=5 --tb=line -o addopts=` stopped after five account-setup failures and one skip. Four tests could not retrieve their fixture user and one received the teacher login redirect instead of photo setup. PostgreSQL was not exercised for this change.

## Current student reporting flow

The dashboard shows the optional report below the feedback totals for enrolled students, including before feedback is assigned and while forms are pending. The protected feedback receipt also offers the report after the final pending form. Skip for now opens feedback progress. Dashboard submission requires a fresh six-digit authenticator or email code. The email challenge is tied to the signed-in student, browser and report retry key. The server grants the code-free final report its own retry key on successful completion of the last pending feedback form. Both paths retain CSRF and duplicate protection. No database migration is required.

The isolated fixture runner executed tests/test_student_complaints.py and tests/test_student_email_code_login.py together on SQLite and PostgreSQL. All 36 selected tests passed on each. The final skip-and-submit test also passed independently on both databases.

Dashboard verification regression run: tests/test_student_complaints.py and tests/test_student_email_code_login.py passed all 37 selected cases on each engine. The tests used synthetic enrolled authenticators and captured email locally.

Each of the four new hostel, transport and ragging options was submitted through the student dashboard and checked on the Dean page and in the Excel export. All nine tests in tests/test_student_complaints.py passed on both SQLite and PostgreSQL. The existing text category column supports these options without a migration.

The bus number or campus name is included in the complaint description for Dean review and Excel export. Existing records need no migration. All 10 cases in tests/test_student_complaints.py passed on SQLite and PostgreSQL.

Blank bus numbers are accepted and omitted from the report description. All 12 cases in tests/test_student_complaints.py passed on both SQLite and PostgreSQL.
