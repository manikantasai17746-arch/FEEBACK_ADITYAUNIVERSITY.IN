# Development Status

## Deadline tickets approved after the deadline has passed

A HOD "Change deadline" ticket can now be approved by the Dean or Admin even if the deadline ran out while it was pending; a form the deadline closed reopens (publish checks apply). Forms closed by hand still refuse the old ticket. Single-form deadline changes by Dean and Admin already worked after the deadline. No migration. Browser behaviour unverified.

## Dean: whole-phase deadline change reopens deadline-closed forms

"All Phase N forms" now also gives the new deadline to forms that the deadline closed (closed_at on or after deadline_at) and reopens them if they pass the publish checks. Forms closed by hand stay closed. No migration. Not verified with a large live batch or in a browser.

## Admin Faculty Performance: Subject filter shows names

The Subject dropdown lists subject names, sorted by name. The code is still the submitted value, so filtering is unchanged. Codes sharing one name show the code in brackets; a missing name falls back to the code. No migration. Browser layout unverified.

## HOD pending-forms popup: Remind me later

"Remind me later" (or Escape) now hides the popup until the HOD logs out and in again. It returns in the same login when the pending list changes, for example after publishing some of the forms. Stored in the session. No migration. Tests in tests/test_hod_pending_forms.py. Browser behaviour unverified.

## HOD pending-forms popup stops after the deadline

The popup now drops a requested phase once the latest sent student submission deadline for that term and phase has passed. A later request with a new deadline brings it back. Requests without a deadline behave as before. The Dean's form count check is unchanged. No migration.

`python -m pytest -o addopts="-p no:cacheprovider" -q tests/test_hod_pending_forms.py tests/test_dean_request_tracking.py tests/test_dean_request_form.py` run locally. Browser layout unverified.

## Vercel project reconnected

The Vercel project `feedback` (team abcd) is connected to FEEBACK_ADITYAUNIVERSITY.IN, branch main. It was previously connected to a separate snapshot repository, so recent pushes had not deployed. Environment variables and the tlfeedback.adityauniversity.in domain must be set on this project. Unverified from the repository.

## HOD: download an imported semester

Each semester on the HOD Import page has a "Download this semester (Excel)" button. It exports the current data (so later updates to names, lab, room and Second Faculty are included) in the import file layout: one sheet per department, one row per student and subject, so it can be edited and imported again. Scope matches the roll lists (own departments, claimed timetables only, archived terms included). Read-only, audited as hod.import.export. No migration.

`python -m pytest -o addopts="-p no:cacheprovider" -q tests/test_hod_import_listing.py` passed 9 tests, including reading the download back through the importer and a different department being refused. Browser layout unverified.

## Dean request mail: retry and failure reason

When the Dean's request email to a HOD fails, the send now retries once on a dropped or timed-out connection, and the warning names a safe reason (login rejected, sending limit reached, server unreachable, not set up, no valid address) instead of only "mail error". Reasons never include addresses or server text. Delivery itself is unchanged: the real cause of the live failure on 2026-12-27 is unverified; a Gmail daily sending limit after the student mails is suspected. No migration.

`python -m pytest -o addopts="-p no:cacheprovider" -q tests/test_mailer.py tests/test_dean_request_tracking.py tests/test_dean_request_form.py` passed 24 tests.

## Dean Theory count excludes pure Lab subjects

The Dean's Form count check expected a Theory form for every session, including pure Lab subjects (course_type L) that the HOD Theory wizard never offers, so 123 selected showed as 141. Theory now uses the same rule as the wizard. Lab and Second rows are unchanged. No migration.

`python -m pytest -o addopts="-p no:cacheprovider" -q tests/test_dean_request_tracking.py tests/test_hod_feedback_wizard_second_lab.py` passed 32 tests; the new test fails without the change. Live counts unverified.

## Link preview image on the shared address

The share card image is renamed to share-card-2.png so WhatsApp refetches it instead of reusing a cached failed fetch. og:url, og:image, og:image:secure_url and the Twitter tags now use the host the page was opened on. No migration.

`python -m pytest -o addopts="-p no:cacheprovider" -q tests/test_seo.py` passed, including a new test for both hosts (image served, 1200x630, under 300 KB). Live WhatsApp rendering is unverified, and tlfeedback.adityauniversity.in must point at the same Vercel project.

## Dean form count: Theory counts Lab-wizard forms

A Theory row in the Dean's Form count check is now done when a published Lab form exists for the same session and phase, because the Lab wizard lists theory faculty lab teaching sections. Drafts still count as missing. No migration.

`python -m pytest -o addopts="-p no:cacheprovider" -q tests/test_dean_request_tracking.py tests/test_hod_feedback_wizard_second_lab.py` passed 31 tests; the new test fails without the change. A wider dean/hod run showed a few auth-role failures in other files that I did not compare against an untouched baseline, so they remain unverified.

## Single-line phase notice

The phase banner now shows Anonymous feedback and one compact ID without submission instructions. The individual form retains its one-submission notice. The student_form_shortens test passed. Phase template syntax checked locally, mobile rendering unverified.

## Compact anonymous feedback notice

The ID wraps below the shorter notice on narrow screens. Submission and ID handling are unchanged. Browser layout unverified.
`python -m pytest -q tests/test_student_portal_theme.py -k "student_form_shortens or feedback_categories_on_forms"` had one pass and the same history/category redirect failure (302 instead of 200) before and after the change.

## Dean form counts by semester and department

Dean Actions defaults to all active requested semesters and groups HOD counts by term and department. The department filter applies within the working scope. Request mail history and requested phases remain per HOD and term because existing mail records have no department ID. No migration.

`python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_dean_request_tracking.py` passed 12 tests including multiple departments and terms for one HOD. Browser layout unverified.

## Student feedback header

Student and anonymous session headers use T L Feedback. The numbered strip remains available to screen readers only. No routing or schema changes.

`python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_anonymity_card.py tests/test_feedback_gate_stepc.py` yielded 17 passed, 1 skipped and 1 failure. The same 302 instead of 200 in test_form_without_the_requirement_is_open_without_a_code reproduced on 3f4bcaf. Browser layout unverified.

## Dean Actions tracker

The tracker shows requested phases side by side on wide screens. HODs, missing assignments and action rows use the existing employee photo service. Counts and permissions are unchanged. No migration required.

`python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_dean_request_tracking.py tests/test_dean_action_assignment.py tests/test_dean_request_form.py` passed all 27 tests. The missing list test passed again after a wording change. Browser layout and live photos remain unverified.

## Closed phase reporting after late enrollment

HOD and Dean progress, tracking totals and pending lists now restrict live session membership to saved form eligibility when present. Legacy forms without a roster retain session-based counting. No migration or registration changes. SQLite regression verified 106 eligible, 2 submitted, 104 pending and 1.9% in a closed phase after importing student 107, who was included in the next phase. Production data was not inspected.

`python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_hod_department_progress.py tests/test_dean_dashboard_counts.py tests/test_hod_semester_import.py -k "department_progress or dashboard_counts or late_registration or existing_student_gets or closed_phase_roster"` gave 23 passed, 21 deselected and one existing Quick Actions text failure. The same failure reproduced on b8106c1 with `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_hod_department_progress.py -k dean_shortcuts_open_existing_pages` (14 deselected).

## Batch opening mail

Publish all displays a rough initial estimate of three seconds plus one second per form. Later estimates use the last successful batch in the same tab. Email time is excluded. Migration 65 runs at startup. Publish all commits a queue entry with each opened form. The publisher's browser triggers separate authenticated deliveries and resumes pending work on subsequent visits with local storage. Single-form publishing and import mail remain synchronous. For unattended processing, schedule `flask --app app deliver-opening-mail` every minute in the same environment with the same database, SMTP credentials and HTTPS APP_BASE_URL. Each invocation claims one batch. Failed deliveries back off up to one hour. Interrupted leases expire after three minutes. A crash after SMTP acceptance but before confirmation can cause a duplicate. Check hod.forms.open_mail audit counts and pending form_open_jobs.

`python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_form_open_mail_wizard.py tests/test_form_open_mail.py tests/test_hod_batch_create.py tests/test_hod_feedback_wizard_second_lab.py` passed 51 tests on SQLite with simulated mail. Node syntax checks for opening-mail.js and hod_feedback_main.js and simulated browser retry checks passed. No live deployment, scheduler configuration, PostgreSQL or actual inbox test.

## HOD late registration

A confirmed HOD import extends matching open, unexpired snapshots inside the import transaction. Legacy forms keep live eligibility. After commit the opening mail service limits delivery to the added pairs with existing student/year/semester/phase deduplication. No migration or backfill. SQLite tests used simulated email. PostgreSQL and live email were not exercised.

- `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_hod_semester_import.py tests/test_form_open_mail.py tests/test_form_open_mail_wizard.py` ran before the final existing-account test. 48 passed and 2 failed. Both failures reproduced at e5047a1 with the same command restricted to the first file and `-k 'blank_template or student_fresh_phase'` (19 deselected). They concern workbook column count and promotion page text.
- `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_hod_semester_import.py -k 'existing_student_gets or late_registration'` passed all 4 focused cases, 21 deselected.

## Dean feedback request page

The responsive form separates phase, semester and deadline fields from HOD selection, the message and sending. Selection counts follow enabled rows. No backend changes or migration. `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_dean_request_form.py tests/test_dean_request_tracking.py` passed 15 tests. Simulated JS phase and select-all checks passed. Browser layout remains unverified.

## Dean appreciation letters

The preview, PDF and DOCX reuse the improvement letter portrait beside faculty details when available. No migration required. `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_band_appreciation_letters.py` passed all 10 tests using synthetic data. Live rendering and Word pagination were not visually verified.

## Dean performance insights

Selecting one scored teacher shows matching form scores by type, subject, semester, timetable and phase. Unscored forms are listed separately from the average. No migration required. `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_dean_insights.py` passed all 4 tests. `node --check feedback_system/static/js/dean_insights.js` and simulated DOM checks passed for multiple timetables, Lab filtering and missing scores. Production scores and browser layout were not verified.

The department heatmap groups scored semesters under each department total. Selecting a score filters the dashboard by department, semester and year. All semesters remains the default. `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_dean_insights.py` passed all 3 tests. Node syntax and simulated two-semester selection checks passed. Browser layout remains unverified.

The Dean navigation opens Analytics after Comparison at `/dean/performance/insights`. Each teacher counts once per filtered department and year, using the arithmetic mean of matching form scores. Existing Dean scope and archived semester exclusions apply. Analytics uses the shared centered Dean navigation and a full-width dashboard. The four Dean insights tests passed after this CSS change. Browser layout remains unverified. No migration required.

- `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_dean_insights.py tests/test_dean_recent_forms_page.py tests/test_dean_hides_archived_performance.py tests/test_dean_performance_interactions.py` ran against temporary SQLite databases. 42 passed, 2 failed. Both failures also reproduced on unchanged HEAD using `python -m pytest -o addopts="-p no:cacheprovider" -q --tb=short tests/test_dean_performance_interactions.py -k 'apply_shows_summary or requires_all_choices'` (2 failed, 33 deselected). The existing page tests expect band markup and a selection prompt.
- `node --check feedback_system/static/js/dean_insights.js` and a synthetic DOM smoke test passed for search, heatmap, comparison limit, score bands and missing phase data. Browser layout and production data were not verified.

## Combined local verification

12 checks passed for role scope, deletion approvals, CSRF, session revocation, OTP replay, lockout, archive rollback, cookie and header defaults, audit records and temporary SQLite backup restoration. Local pip check found no broken requirements. Live alerts, Vercel settings, dependency advisories and production PostgreSQL recovery remain unverified. Only tests and documentation changed.

## Phase 1 security test readiness

The local SQLite security selection finished with 171 passed, 15 skipped and zero failures or errors. Of the original 46 unsuccessful cases, 45 passed and one reached an existing teacher portal skip. Fourteen skips reflect disabled teacher access and one reflects missing Playwright. An overlapping import and form management run passed 11 checks. Generated test data and current workflow assertions only. No application, migration or deployment changes. Production and PostgreSQL were not tested.

## Dean form deletion

Dean Recent Forms supports individual and multiple deletion. Select all visible follows the filters. One approval code covers exactly the selected forms. The Dean enters the code sent to DELETE_OTP_EMAIL. The server checks scope again before soft deletion and preserves submissions. Admin handles restoration and permanent deletion. See tests/test_dean_recent_forms_page.py.

## Score band letters

HOD improvement letters include a 31.5 x 40.5 mm faculty photo when available and space for both signatures in preview, PDF and Word. The shared A4 preview has page navigation and download controls. Dean appreciation and HOD improvement requests with no results now show phase guidance and a link back to filters. A separate message covers an empty score band when other scores exist. Role restrictions still apply. Run tests/test_band_appreciation_letters.py with pytest.

## Profile suggestions and Dean publication

Admin, Dean and HOD profiles show the supplied laptop bot above the scroll control. The 88px bot (68px on mobile) opens the suggestion form. The separate suggestion card has been removed. Dean semester publishing now shows progress inside Yes, publish and skips the full-page loader. Duplicate submissions are blocked while the button is busy. No migration or backend changes.

Eight tests passed with python -m pytest -q tests/test_dev_suggestions.py tests/test_hod_profile_edit.py --tb=short and eleven with python -m pytest -q tests/test_semester_release.py --tb=short. Both scripts passed node --check. A simulated submit check covered duplicate clicks, cancellation and page restoration. Live publication and browser layout were not tested.

## Form review validation

Theory, Lab and Second Faculty creation show review errors above Back and Review and confirm. The message clears when the form name, question set or wizard step changes. No migration.

Three tests passed with python -m pytest -q tests/test_hod_feedback_wizard_second_lab.py -k wizard_page --tb=short. node --check feedback_system/static/js/hod_feedback_main.js and a Node check of the validation handlers with simulated controls passed. Browser layout remains unverified.

## Optional extra questions for HODs

Migration 64 creates question_permissions with HOD extras disabled. Normal startup applies it. Admins use the CSRF-protected control on Shared question sets to allow or disable per-form rating and written additions for all HODs. Admin creation retains both controls. Theory, Lab and Second Faculty creation check permissions on submission, including Lab edits on L courses and a preflight before batch publishing. Existing forms and question sets are unchanged.

SQLite tests passed after seeding missing timetable fixtures. Ran python -m pytest -q tests/test_admin_shared_questions.py tests/test_hod_feedback_wizard_second_lab.py tests/test_hod_timetable_scope.py::test_create_with_shared_set_phase_exclusions_and_extras --tb=short (22 passed), then python -m pytest -q tests/test_admin_shared_questions.py -k admin_keeps --tb=short (1 passed). A temporary SQLite upgrade from 63 to 64 preserved the permission after restart. node --check feedback_system/static/js/hod_feedback_main.js passed. Browser and PostgreSQL checks were not run.

## Feedback forms preview PDF

Only the first preview page shows the university logo, title and total. The preview omits the publication badge, question-set and deadline summary, and footer branding. Page numbers remain. The active assignments export keeps its own layout. No migration.

Six checks passed with python -m pytest -q tests/test_batch_preview_pdf.py tests/test_hod_batch_create.py --tb=short tests/test_hod_import_listing.py -k "preview or assignment_download or semester_counts". Inspected both rendered pages of a synthetic 27-form preview.

The shared HOD and Admin preview uses A4 portrait pages with employee codes beneath faculty names. It uses black text and rules, a full-color Aditya University logo and employee photos in their original colors. Each employee code groups all roles and sections under one identity. Continuation pages repeat the identity and column headings. Room and employee codes come from scoped assignment lists. Missing images or rooms display a dash. No migration or changes to publishing.

Eight checks passed with python -m pytest -q tests/test_batch_preview_pdf.py tests/test_hod_batch_create.py --tb=short. The HOD test uses synthetic assignments and a stand-in image. Inspected the first page of a 27-row sample. Live employee photos and the Admin browser workflow remain unverified.

## HOD student roll numbers

The roll list Close form uses data-no-loader to dismiss the dialog without the page loading overlay. The rendered markup check passed with python -m pytest -q tests/test_hod_import_listing.py -k roll_lists --tb=short. Browser interaction remains unverified.

Semester and timetable student counts in Imported data open a searchable list. GET /hod/import/student-rolls/<semester> uses the same distinct student IDs, enrollment rules, department and timetable scope as the counts. Only roll numbers (username fallback) are sent on demand with private, no-store caching. No migration.

All eight tests passed with python -m pytest tests/test_hod_import_listing.py -q --tb=short, including shared enrollments and restricted access. The new script passed node --check. Browser and PostgreSQL checks were not run.

## HOD active teacher assignment download

Import & Archive Sem now offers an A4 portrait PDF under Imported data. GET /hod/import/teacher-assignments.pdf replaces the Excel endpoint. It groups scoped active sessions by employee, includes confirmed Second Faculty for available labs and shows eligible counts without student identities. The shared preview layout retains the color logo, employee photos and room numbers. No migration.

All 16 checks passed with python -m pytest -q tests/test_hod_import_listing.py tests/test_batch_preview_pdf.py tests/test_hod_batch_create.py --tb=short. Inspected a sample with synthetic data and stand-in images. Browser and PostgreSQL checks were not run.

Earlier semester import suite failures for the blank template column count and student academic year markup reproduced on unchanged 455a112.

## Admin bulk permanent deletion

Deleted forms now supports individual selection and Select all shown. Filtering clears hidden selections. The Admin review page lists the selected forms, faculty and submission counts. One mailbox OTP covers the exact reviewed set. The service rechecks all rows under lock and purges them in one transaction with per-form audit entries. No migration.

Seven temporary SQLite tests passed with python -m pytest -q tests/test_admin_deleted_forms.py tests/test_admin_forms_recent_style.py --tb=short after replacing a missing sample session in the layout fixture. PostgreSQL and browser interaction remain unverified.

## Lab-only feedback for separately selected Second Faculty

HOD and Admin select each confirmed Second Faculty assignment separately. For L courses with Lab available, the wizard previews and uses the Lab step questions and edits, or the effective default Lab set when that step is skipped. Only mixed or non-L selections require a regular Second Faculty set. The wizard, lists, default titles and student labels use Theory Faculty and Second Faculty. Both roles still receive only Lab questions for L courses. Existing questions and responses are unchanged. No migration.

Python compilation, JavaScript syntax, Jinja compilation and git diff checks passed. No runtime tests run.

## Theory faculty preview

The shared HOD and Admin Theory picker and overview exclude inactive faculty and deleted timetables. Preview identifies the course and timetable if a teacher becomes inactive after selection. The selection total counts students per section. A temporary SQLite check covered filtering, overview, preview and deactivation. No migration.

## Preserve guided skip when returning from assignment lists

HOD list-page Back and Create links now keep `batch=1` along with the selected department for Theory, Lab and Second Faculty. Returning to a wizard from Show list therefore remains in the guided run and restores “Skip this form.” The wizard also keeps Skip visible if student preview fails, removing it only after a valid preview. Python, JavaScript and Jinja checks passed; tests were not run.

## Incremental student timetable imports

Re-importing a semester now filters existing timetable enrollments and subject eligibility pairs before writing. Only newly appearing student accounts, timetable enrollments and session eligibility rows are inserted; existing enrollment rows and feedback submissions remain untouched. Admin and HOD import results show the new-row counts separately from the file totals. Python and Jinja compilation passed; tests were not run.

## Imported course type for I and L subjects

Timetable imports now accept an optional Course Type column on either the student sheet or the matching Second Faculty sheet. Only `I` (integrated) and `L` (lab-only) are stored; blank, `T`, `O` and `Z` use existing behavior, and re-import clears a prior I/L value when the new value is not I/L. The separate Lab YES/NO value remains the switch for Lab and Second Faculty form availability. L sessions do not offer a Main/Theory form; when Lab is available they offer Lab plus one Second Faculty form per confirmed assignment. L Second Faculty forms use the same Lab question set selected for that run. The generated HOD workbook includes optional I/L dropdowns. Migration 63 adds `class_sessions.course_type`. Tests were not run for this change.

## Admin department form cards and guided creation

On the Admin department form page, the Theory, Lab and Second Faculty status cards use three columns on wide screens and collapse at tablet/mobile widths. Their individual create buttons are removed; one right-aligned Create Form button starts the same guided Theory → Lab → Second Faculty creation run used by the HOD dashboard. It carries the selected Dean, HOD and department into the shared HOD wizard; the HOD wizard revalidates scope, previews all selected forms and publishes them together. Admin wizard Show list links now open the matching HOD-style assignment list, scoped to the selected Dean, HOD and department, with Admin-safe create/select links. No migration. Tests were not run for this UI change.

## Student order after the last feedback form

Code accepted, Anonymous form, Feedback submitted, Report college issue (optional), Log out of anonymous ID, Your progress. New route /student/anonymous/report holds the complaint; the logout button leads to progress. Tests: test_student_complaints.py passes. test_feedback_gate_stepc.py errors in fixture setup (no eligible students), as it did before this change. No migration.

## HOD and Dean first login: verify e-mail first, then the new password

A new HOD or Dean now verifies the official e-mail first and then replaces the temporary password; there is no photo step for them any more (they can add a photo from Profile). Teachers keep photo, password, e-mail. auth.py: _pending_first_login_step returns 'email' until onboarding is complete, then 'password' while must_change_password is set; _photo_step_pending is teacher-only; _step_label shows "Step 2 of 2" (3 with the authenticator); /change-password and /setup/authenticator send an un-verified HOD/Dean back to the e-mail page. hod.onboarding and dean.onboarding no longer bounce to the photo/password steps, and the Dean's verified message says to choose a new password. The Dean setup page's progress row now reads Send the code, Enter the code, New password. Tests: test_first_login_phase2.py and test_admin_init_login.py follow the new order. No migration.

## Dean first-login setup page: landing-page look

/dean/onboarding (verify official email) no longer uses the in-app layout. It is a standalone page built from the landing page parts: the landing header (logo, "Faculty Feedback", signed-in name, Log out), the pale hero with the orange sun, a large headline with the orange highlight, a 3-step progress row, and the paper "answer sheet" card (OMR marks, folded corner) holding the form: Step 1 email + "Send verification code"; Step 2 six-box code entry (otp-boxes.js) with Verify, Resend code and Use another email. Buttons lock and show "Sending..." / "Verifying..." while a request runs. Behaviour is unchanged (same actions, flash messages shown on the sheet); the address the code went to is remembered in the session (dean_onboard_email) so step 2 can show it. New: static/css/onboarding-landing.css, static/js/onboarding-busy.js; changed: templates/dean_onboarding.html, dean.py (sent_to), tests/test_first_login_phase2.py. The HOD onboarding page still has the old look. No migration.

## HOD feedback screens: "Show list" and "Back"

Each HOD create screen (Theory, Lab, Second Faculty) now has a "Show list" button next to its back button that opens that category's list screen; each list screen has a "Back" button (before "Create ... form") that returns to the create screen, keeping the chosen department. Admin's copies of the create screens have no list screens, so they do not get "Show list". Change: hod_feedback/main_create.html, _create_wizard.html, the three *_list.html, _dept_block.html (dept_back_button macro), tests. No migration.

## HOD Create Form: Back button follows the guided order

The "Back to list" button on the three create screens now reads "Back to overview" on Theory Faculty, "Back to Theory Faculty" on Lab and "Back to Lab Faculty" on Second Faculty, keeping ?batch=1 in a guided run (hod_feedback.py _back_link; main_create.html, _create_wizard.html). The Admin copies of these screens follow the same order. No migration.

## HOD: no "Edit sets"; HODs add extra questions per form

The HOD Create Form screens (Theory, Lab, Second Faculty) no longer have the "Edit sets" button or its dialog; the hint now reads "Pick a shared question set, then add your own extra questions below". HODs still add extra rating / written questions to the form they are creating (the "+ Add a question" and "+ Add written/suggestion question" buttons), which apply to that form only. The older New form page also drops its "Edit sets" and "Question sets" links. The /hod/question-sets pages and their APIs are not linked from the HOD screens any more but are still served. Change: main_create.html, _create_wizard.html, hod_form_new.html, hod_feedback_main.js (dialog wiring is skipped when the dialog is absent), tests. No migration.

## HOD: no drafts, forms are published when created

The HOD Create Form screens (Theory, Lab, Second Faculty) no longer have "Save as draft": Publish creates and publishes the forms at once and needs a deadline. The guided run (Theory, Lab, Second) publishes each step as you go ("Publish & Next: ..."); the old save-three-drafts-then-"Publish all forms" step is gone (students now get the opening mail per category instead of one mail for the run). The Draft chip on Recent Forms, the "drafts" count on the three category cards and the draft count in the overview tile ("Forms (open / closed)") are removed. Migration v61 soft-deletes the draft forms HOD accounts had left (is_deleted=1; admin-created drafts are untouched). The server create APIs still accept publish=false (Admin screens and tests use it); /batch/api/publish is kept but no longer called by the HOD wizard. Change: hod_feedback_main.js, the two wizard templates, _hod_recent_forms.html, _feedback_cards.html, hod_dashboard.html, schema.py, tests/test_hod_drafts_removed.py. Deploy together; the migration runs on first start.

## Back-to-top button on scrolling pages

New static/js/back-to-top.js adds a gold ring-and-chevron button (bottom-right) that shows on every page that scrolls: pointing down at the top of the page (jumps to the bottom), pointing up once scrolled (smooth-scrolls back to the top; instant with reduced-motion; hidden when printing; no markup needed, it injects its own style and button). It is loaded from base.html (every logged-in page), landing.html and dev_desk.html. The one-time email-copy page is left out because its Content-Security-Policy forbids inline styles. Test: tests/test_back_to_top.py. No migration.

## HOD overview and Create Form: Theory, then Lab, then Second Faculty

The three category cards on the HOD (and Admin department) overview, the guided Create Form run, and the category dropdowns / tabs on the HOD and Admin pages (HOD results, performance bands, comparison, Dashboard band filter, pending list, Admin results) now run Theory, Lab, Second Faculty instead of Theory, Second, Lab. The guided run is Theory (1 of 3), Lab (2 of 3), Second Faculty (3 of 3); the last step publishes all forms and its skip link reads "Skip Second Faculty and publish the saved forms". The step URLs, form categories and data are unchanged. Dean pages and the student pages keep their current order. No migration. Deploy hod.py, hod_feedback_main.js and the templates together.

## Timetable import: separate "Second Faculty" sheet

The HOD/Admin timetable import now also reads the college's two-sheet layout: the student sheet (Time Table, Course Code, Course Name, Emp.Code, Emp.Name, Roll.No, Room No) plus a sheet named like "MCA Second Faculty" (Time Table, Course Code, Course Name, Theory Emp.Code, Lab, Second Emp.Code, Second Emp.Name, Room No) that lists only the lab sections, one row per timetable/course/theory teacher; several Second Faculty are separated by ";". The sheet is matched to the student sheet whose name starts with its name (MCA -> "MCA I SEM"). Sessions it does not list get Lab = NO; listed rows get Lab YES, the Second Faculty and the lab room. Unmatched rows are reported as warnings. The older layout (Lab / Second Emp.Code / Second Emp.Name columns inside the student sheet) still works and gives the same result. Change: import_data.py (read_workbook), hod_import.html help text, tests/test_import_lab_room_second.py. No migration.

## HOD Comparison page: download is the all-teachers comparison PDF

On the HOD Comparison page the button beside "Teachers by Score Band" is now "Download comparison PDF". It downloads /hod/comparison/pdf/all in the layout of the per-teacher comparison PDF (logo, bordered tables, one block per subject and class, Main then Lab then Second), with the page's own filters (department, year, semester, timetable, faculty type, search). Clicking a score-band card or a trend tile adds band and trend to the link (hod_comparison.js), and the PDF holds only those subjects; teachers left with none are dropped. The all-teachers PDF is now built like the page table (separate classes, phase-to-phase change), so its Net change can differ from the earlier first-to-latest figure. The score-band Excel/PDF download and its column picker are unchanged on the other pages; they are no longer offered from the Comparison page. The comparison PDFs (per teacher and all teachers, HOD and Dean, one shared builder) now print the teacher's photo inside the bordered Faculty Name box (same source as the faculty report; none if the teacher has no photo) and no longer print the "Generated" date row. The all-teachers PDF has no teacher-count box and puts each teacher on their own page, each page starting like the single-teacher PDF (logo, title, name box, subjects, note); a teacher with many subjects continues onto the next page. No migration. Deploy hod.py, _hod_bands.html, hod_comparison.html and hod_comparison.js together.

- `python -m pytest -q -p no:cacheprovider tests/test_comparison.py` passed 21 tests, including one that reads the PDF text for the band and trend filters and one that checks the photo and the missing Generated row.
- tests/test_band_form_name_filter.py::test_band_data_filters_by_form_name fails identically on unchanged main; cause not investigated.
- Not run: the full suite and a browser check of the link update on band or tile clicks (JS syntax checked only). The Dean Comparison page is unchanged. SQLite only.

## Admin shared question sets

Admin Quick Actions opens GET/POST /admin/question-sets. Admins can publish required five-point prompts and optional written prompts for Phase 1, Phase 2, Lab and CRT. CSRF, admin authorization, revision checks and audit logging apply. HODs can select a published set alongside their private copy. Existing forms retain their questions. Reload open builders after publication.

Deploy with additive migration 55 through the normal database startup migration. Built-in defaults remain until publication. SQLite tested locally. Live PostgreSQL untested.

`python -m pytest -o addopts="" -q --tb=short tests/test_admin_shared_questions.py tests/test_question_sets.py tests/test_hod_feedback_department.py` ran 42 tests. 41 passed. The dashboard link test expects the previous HOD links and also failed on an isolated archive of 4a13ed6 with `python -m pytest -o addopts= -q --tb=short tests/test_hod_feedback_department.py::test_dashboard_links_carry_the_shared_department`. `node --check feedback_system/static/js/hod_feedback_main.js` passed.

## Admin student directory and detail

The directory keeps Timetable visible and groups account actions under More. Detail preserves search filters and separates timetable and feedback into full-width tables with completion counts. Narrow windows retain the desktop tables with horizontal scrolling. Deploy both student templates and admin-students.css together. No migration is required.

Four tests passed with `python -m pytest -o addopts="" -q --tb=short tests/test_admin_students_ui.py tests/test_admin_no_pagination.py tests/test_app.py::test_student_search_admin tests/test_email_lock_stepa.py::test_only_an_administrator_can_clear_the_email`. Desktop previews used synthetic data.

## Existing portraits in the filtered teacher template

The admin-only missing details download now embeds saved portraits in column D, using uploaded images first and bundled photos as a fallback. Rows with photos expand to 72 points. Designations and valid emails remain prefilled. The blank import template is unchanged. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_admin_teacher_directory.py tests/test_photo_import_missing_list.py tests/test_teacher_master.py::test_unified_import_modes tests/test_photos_phase1.py::test_admin_photo_templates_are_blank_and_excel_round_trips` passed all 7 tests, including verification of photo placement and original image bytes after reopening and saving.

## Missing teacher details template

Admin Teachers offers a filtered Excel download at /admin/teachers/missing.xlsx for any, email, photo and both. It follows the directory search and department filters. The six-column template uses a blue header and compact white rows. Saved designations are prefilled and missing fields are blank. Existing photos are embedded in the Photo column. Use Update existing teachers to upload the workbook. Existing import eligibility and size rules apply. Deploy admin.py, photos.py, services.py, admin_teachers.html and admin-teachers.css together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_admin_teacher_directory.py tests/test_photo_import_missing_list.py tests/test_teacher_master.py::test_unified_import_modes` passed 6 tests including a filtered workbook round trip. `python -m pytest -o addopts="" -q --tb=short tests/test_photos_phase1.py::test_admin_photo_templates_are_blank_and_excel_round_trips` passed 1 test.

## Pending tickets in Dean navigation

Recent Forms displays the Dean's scoped pending ticket count on page load. A batch counts once. Zero hides the badge. The navigation and ticket link reuse the pending rows for each render. Deploy the templates, form_tickets.py and Dean CSS together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_form_tickets.py tests/test_dean_recent_forms_page.py` passed all 10 tests after correcting the multi-form test to account for earlier pending tickets in the shared fixture. Chrome preview used sample counts.

## Dean suggestion downloads

Download Excel directly exports one A4 portrait sheet per department. Each semester groups suggestions alphabetically by category, then by timetable with serial numbers restarting at 1. Category headings are consistently centered and uppercase. Customize opens the previous picker. Admin downloads are unchanged. Deploy the template, picker script and complaints module together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py tests/test_archive_complaints.py tests/test_admin_student_complaints.py -k "excel or export or category_first or suggestion or admin_can"` passed 14 tests with 22 deselected. `node --check feedback_system/static/js/complaints_excel_picker.js` passed. An in-memory comparison preserved 45 descriptions across three sheets, column widths, logos and print title rows.

## Read-only suggestions for Deans

Deans can filter, view active and archived suggestions, and download Excel within their department scope. The Dean status column, row selection, bulk actions and both status POST routes are removed. Admin retains status and archive management. No migration or automatic status changes. Deploy the shared template and Flask changes together.

`python -m pytest -o addopts="" -q --tb=short (Get-ChildItem tests/test_*complaint*.py).FullName` passed 45 tests and failed one using the wrong admin sign-in fixture. After fixing the fixture, `python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py::test_staff_filters_and_status_updates` passed. The focused run `python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py::test_staff_filters_and_status_updates tests/test_bulk_complaint_status.py::test_only_admin_has_status_controls tests/test_complaint_dean_scope.py::test_dean_cannot_bulk_update_any_department` also passed all three tests.

## Google Search for the university portal

The public homepage has a shorter search description. Sign-in pages using the landing template omit homepage metadata and retain noindex. The login test now checks the rendered overlay instead of a removed inline script.

Deploy the Flask app with feedback_system/seo.py, its registration in feedback_system/__init__.py and the updated landing template. No migration. SITE_URL defaults to https://tlfeedback.adityauniversity.in. Check that the proxy preserves the public Host and forwards /robots.txt and /sitemap.xml to Flask. Both returned 404 on the live domain before deployment. Verify HTTP 200 and the homepage canonical URL after restart.

For HTML-tag verification in Google Search Console, set GOOGLE_SITE_VERIFICATION to the content value from the URL-prefix property and restart before verifying. Submit https://tlfeedback.adityauniversity.in/sitemap.xml after verification.

`python -m pytest -o addopts="" -q --tb=short tests/test_seo.py tests/test_app.py::test_role_login_uses_landing_modal_on_get_and_failure` passed 11 tests and skipped disabled teacher password login.

## Timetable in ticket emails

Request and decision emails include the current timetable code or its saved snapshot for each form. The HTML table places Timetable after Semester. Plain text includes the same value. No database changes.

`python -m pytest -o addopts="" -q --tb=short tests/test_form_tickets.py tests/test_dean_recent_forms_page.py` passed all 10 tests with mocked email delivery. Outlook rendering was not verified.

## Subject names on form tickets

HOD ticket creation, HOD and Dean history, and HTML and plain-text request and decision emails show the saved subject name, then the current name, then a dash. No schema or permission changes. Deploy form_tickets.py with both ticket templates. The lifecycle test now checks the Dean Recent Forms count and Dean-supplied deadlines.

Verified with `python -m pytest -o addopts="" -q --tb=short tests/test_form_tickets.py tests/test_dean_recent_forms_page.py` (10 passed, mocked email).

## Timetable on form tickets and Recent Forms

Form tickets (HOD and Dean) now show a Timetable column (the form's timetable code, else its saved snapshot) and the page frame is wider (up to 90rem) so the table fits without sideways scrolling. Recent Forms (HOD overview and Dean page) gets a Timetable filter that narrows the list live and is hidden when no form has a timetable; options are the timetables present, in natural order (Time Table-2 before Time Table-10). The forms queries in hod.py and dean._managed_forms and the tickets query now LEFT JOIN timetables; new natural_sort template filter. No migration. Deploy form_tickets.py, hod.py, dean.py, __init__.py, the two templates and hod_overview.js together.

- `python -m pytest -q -p no:cacheprovider tests/test_recent_forms_filters.py` passed 8 tests; `tests/test_form_tickets.py::test_ticket_page_shows_the_forms_timetable_and_a_wide_frame` passed.
- Failing identically on unchanged main, so not caused by this change: tests/test_form_tickets.py::test_ticket_lifecycle, tests/test_hod_department_selector.py::test_score_band_downloads_and_filters_keep_the_department, and three tests in tests/test_dean_hod_scope.py (one view link per HOD, same department and semester rows, overview prefills quick action filters). Causes not investigated.
- Not run: the full suite and a browser check of the wider frame or the new filter. SQLite only.

## HOD ticket selection table

Raise a ticket shows department, semester, teacher names with employee codes, subject code, form title and ID, and current deadline in one row per form. The existing faculty lookup resolves second faculty separately. Deploy form_tickets.py and form_ticket_new.html together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_form_tickets.py tests/test_phase1_category_identity.py::test_form_teachers_map_second_uses_second_faculty` passed 7 tests. Local Chrome with synthetic data at 1500 and 390 pixels verified both selected form IDs, table scrolling without page overflow and deadline controls. No live deployment check.

## HOD Form Management page removal

Removed the standalone HOD list and header entry. The HOD-only GET /hod/forms redirects to /hod/#sec-recent. Existing links and post-save navigation target Recent Forms. The existing form creation, question set, status and ticket routes remain. Recent Forms retains the 50-form limit and has no new draft publishing or Edit sets controls. No database migration or record changes.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py::test_hod_cards_open_category_builders_without_duplicate_navigation tests/test_hod_department_selector.py::test_recent_filters_mirror_overview_before_limit tests/test_hod_archived_overview.py::test_hod_form_management_hides_archived_forms_and_counts tests/test_hod_feedback_lab.py::test_hod_nav_links_resolve tests/test_hod_feedback_wizard_second_lab.py::test_dean_deadline_is_inherited_and_locked tests/test_recent_forms_search_close.py tests/test_deadline_and_pending.py::test_hod_forms_displays_saved_deadline tests/test_close_phase.py::test_hod_actions_forbidden tests/test_logout_button.py` passed 17 tests. `node --check feedback_system/static/js/hod_overview.js` passed. No live deployment check.

## HOD header alignment

HOD desktop navigation keeps Logout beside Security. Below 75rem the header uses the existing menu toggle. Deploy hod-theme.css. No migration.

Local Chrome with synthetic Overview and Form Management pages verified aligned desktop controls from 1200 to 1880 pixels and a visible Logout in the opened menu at smaller widths down to 390 pixels. Checked with node ../../work/header.cjs and node ../../work/forms-header.cjs. No live deployment or sign-out performed.

## HOD Overview form creation

The HOD header no longer repeats the three category links. Each Overview card links directly to its category's Create Form page and carries the selected department. Form Management remains available. Deploy base.html and hod_dashboard.html together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py::test_hod_cards_open_category_builders_without_duplicate_navigation tests/test_hod_overview_auto_filter.py tests/test_hod_teacher_picker.py` passed 8 tests including all three builder links through the Flask test client. No live deployment check.

## Pending student email deadlines

HOD Email pending students now shows each recipient's distinct pending deadlines in college time, earliest first, in HTML and plain text. The existing recipient logic is unchanged. Forms without dates retain the generic reminder. Deploy hod.py and mailer.py together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_pending_reminder.py tests/test_hod_department_progress.py tests/test_mailer.py` yielded 28 passes including all reminder tests and two Dean dashboard failures. Both failures reproduced on unmodified 559cf65 with `python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_progress.py::test_dean_progress_is_scoped_with_pending_downloads tests/test_hod_department_progress.py::test_dean_shortcuts_open_existing_pages`. They concern link counts and Quick Actions text. Mail was simulated. No live delivery check.

## Teaching assignments for existing HODs and Deans

The semester timetable importer accepts an active HOD or Dean employee code for main, lab and second faculty. A separate teacher row uses a distinct internal username, the same employee code and the staff name. Reimport reuses the teacher row. No staff login, role or password is changed. No staff email or credentials are copied. Student rolls, admin usernames and unrelated staff usernames remain protected. Deploy feedback_system/import_data.py and retry the rejected workbook. No migration. The separate Teacher Master import is unchanged.

SQLite verification with `python -m pytest -o addopts="" -q --tb=short tests/test_import_lab_room_second.py tests/test_semester_lifecycle.py tests/test_dean_add_one_hod.py` passed 54 tests with 5 isolated PostgreSQL checks skipped. Four additional cases passed with `python -m pytest -o addopts="" -q --tb=short tests/test_semester_lifecycle.py::test_staff_teaching_exception_rejects_other_conflicts`. A temporary SQLite database with a synthetic Dean accepted the supplied workbook twice with one teaching profile and an unchanged Dean row. No production data was modified.

## Recent Forms without page navigation

Department and Semester in Recent Forms fetch only the HOD dashboard fragment with panel=recent. The top Overview remains in place. Changing department clears the local semester. Replaced results require Apply again. Requests supersede earlier requests and a failed load offers Retry. Deploy hod.py, hod_overview.js and the updated templates including _hod_recent_panel.html together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py::test_recent_fragment_is_scoped_and_excludes_overview tests/test_hod_department_selector.py::test_recent_forms_follow_the_selected_department tests/test_hod_department_selector.py::test_single_department_hod_gets_that_department_only tests/test_hod_department_selector.py::test_recent_filters_mirror_overview_before_limit tests/test_hod_department_selector.py::test_recent_filters_leave_overview_unchanged tests/test_hod_overview_auto_filter.py tests/test_recent_forms_filters.py tests/test_form_tickets.py` passed 19 tests. `node --check feedback_system/static/js/hod_overview.js` passed. Local Chrome with synthetic Flask responses verified the original Overview element remained through both changes, then Apply and ticket selection worked. No live deployment check.

## Close form ticket deadline

The shared HOD ticket template hides and disables the new deadline for Close form, including validation retries. Change deadline and Reopen still require a date. Deploy form_ticket_new.html. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_form_tickets.py` passed 6 tests. Local Chrome with synthetic data verified visibility, validation and deadline omission from FormData when closing. No live deployment check.

## Independent HOD Recent Forms filters

Overview Department and Semester set the initial Recent Forms selections. The lower controls submit recent_branch_id and recent_semester_id and preserve the Overview values. The lower department is checked against assigned departments and existing timetable scope still applies. Changing it resets only the lower semester. The Apply requirement stays in place. Deploy hod.py, hod_dashboard.html and _hod_recent_forms.html together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py::test_recent_forms_follow_the_selected_department tests/test_hod_department_selector.py::test_single_department_hod_gets_that_department_only tests/test_hod_department_selector.py::test_recent_filters_mirror_overview_before_limit tests/test_recent_forms_filters.py tests/test_form_tickets.py tests/test_hod_department_selector.py::test_recent_filters_leave_overview_unchanged tests/test_hod_overview_auto_filter.py` passed 17 tests. Local Chrome with synthetic Flask pages verified changing both lower dropdowns retained both top selections. No live deployment check.

## HOD Recent Forms Apply button

This supersedes the earlier automatic visibility behavior. Department and semester still narrow the latest 50 forms. On HOD Overview the table and ticket controls stay hidden until Feedback form and Form name have explicit selections and the user clicks Apply. Either All option is valid. Changing either dropdown hides results and clears checked rows. Search and status cannot reveal results before Apply. This affects display only. Deploy _hod_recent_forms.html and hod_overview.js together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py::test_recent_forms_follow_the_selected_department tests/test_hod_department_selector.py::test_single_department_hod_gets_that_department_only tests/test_hod_department_selector.py::test_recent_filters_mirror_overview_before_limit tests/test_recent_forms_filters.py tests/test_form_tickets.py` passed 14 tests. `node --check feedback_system/static/js/hod_overview.js` passed. Local Chrome with synthetic department and semester selections verified disabled Apply, search and status, explicit All, specific options, reapplying and clearing checked rows. No live deployment check.

## Recent Forms dropdown prompts

HOD Overview starts Feedback form and Form name with empty prompts. Explicit All choices show matching results. Clearing the last filter hides results. The name list keeps its prompt when feedback type changes. Deploy _hod_recent_forms.html and hod_overview.js together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py::test_recent_forms_follow_the_selected_department tests/test_recent_forms_filters.py` passed 7 tests. Local Chrome with synthetic data verified the initial prompts, explicit All choices, clearing, name list updates and filtered ticket selection. No live deployment check.

## HOD Recent Forms visibility

The HOD dashboard hides the table and bulk ticket controls until a department, semester, status, feedback type, form name or search narrows the results. The sole assigned department is a default. Clearing the last filter hides results and clears selections. This is a display change only. Authorized rows still render in the HTML. Deploy _hod_recent_forms.html and hod_overview.js together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py::test_recent_forms_follow_the_selected_department tests/test_hod_department_selector.py::test_single_department_hod_gets_that_department_only tests/test_hod_department_selector.py::test_recent_filters_mirror_overview_before_limit tests/test_recent_forms_filters.py tests/test_form_tickets.py` passed 14 tests. `node --check feedback_system/static/js/hod_overview.js` passed. Local Chrome with synthetic data verified initial hiding, status, search, category, clearing selections and submitting only visible forms.

## Multi-form HOD tickets

HOD Recent Forms offers row checkboxes and Select all visible for compatible open or closed forms. Filtering clears hidden selections. GET /hod/form-tickets/new previews the selected forms. POST checks CSRF, department and timetable permissions, state and pending requests for every item. One shared action and reason create one ticket per department and one admin alert per ticket. The existing Dean review page lists each item. Approval applies all items in the ticket in one transaction before running status hooks. Existing single-form requests remain supported.

Deploy the updated Python, templates and hod_overview.js together and restart for additive migration 54 (nullable batch_id and index). SQLite verification with `python -m pytest -o addopts="" -q --tb=short tests/test_form_tickets.py tests/test_close_phase.py tests/test_form_deadline_change.py tests/test_recent_forms_filters.py tests/test_recent_forms_search_close.py` passed 25 tests including grouped closure, reopening, deadline changes and rollback on stale state. `node --check feedback_system/static/js/hod_overview.js` passed. Local Chrome verified selecting two forms and narrowing via search submitted only the visible ID. Synthetic two-department submission produced two pending tickets with mocked alerts. Live PostgreSQL and mail delivery were not tested.

## HOD Recent Forms dashboard filters

The HOD dashboard and Recent Forms share Department and Semester choices. Either pair submits the dashboard filters. Changing department clears semester. Recent Forms applies semester within the existing department and timetable scope before the 50-row limit, including snapshot-only semester numbers. The All defaults still show the latest accessible forms. Deploy hod.py, hod_dashboard.html and _hod_recent_forms.html together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py tests/test_hod_overview_auto_filter.py tests/test_recent_forms_filters.py tests/test_recent_forms_search_close.py tests/test_form_tickets.py` gave 25 passes including the new 51-row regression test and one existing score-band #bands link failure. On unchanged 47a33ec, `python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py` reproduced that failure with 8 passes. Flask/SQLite tests only, no live browser check.

## HOD form tickets and Dean review

Recent Forms links to /hod/forms/<id>/ticket and /hod/form-tickets. An HOD can request a deadline change or closure for an open form, or reopening with a future deadline for a closed or expired form. One pending request per HOD and form is allowed. The Dean reviews requests under /dean/form-tickets and posts a decision to /dean/form-tickets/<id>. Each new ticket triggers an informational email to each distinct valid DELETE_OTP_EMAIL recipient after commit. Configure MAIL_USER and MAIL_APP_PASSWORD for delivery. A failed send logs a warning and leaves the ticket pending for Dean review. Existing direct Dean controls are unchanged.

Deploy the Python files and templates together. App startup runs additive migration 53 before handling requests. Scope checks cover the HOD timetable, Dean-managed forms and assigned HODs. Decisions use the lifecycle lock, audit entries and CSRF protection. Approval rechecks status, deadline and reopening eligibility. Ticket reopening preserves the original snapshot. Reject stale requests so the HOD can submit an updated one.

SQLite verification with `python -m pytest -o addopts="" -q --tb=short tests/test_form_tickets.py tests/test_close_phase.py tests/test_form_deadline_change.py tests/test_recent_forms_filters.py tests/test_recent_forms_search_close.py` passed all 24 tests with mocked ticket email delivery, including duplicate suppression and failed delivery. Running test_form_deadline_change.py before test_close_phase.py produced a phase reopening failure, also reproduced on unchanged a324672 with `python -m pytest -o addopts="" -q --tb=short tests/test_form_deadline_change.py tests/test_close_phase.py` (9 passed, 1 failed). The tests share a database. No live PostgreSQL or browser verification.

## Dean request form: department for Phase-I

On Dean > Actions > Request a feedback form, choosing Phase-I shows a Department section (select all plus one checkbox per department). Unticking a department hides and disables its semesters. Phase-II hides the section and is unchanged. The form posts dept_scope with the department list only while Phase-I is chosen; the server then keeps only semesters of the chosen departments and requires at least one, ignoring departments the Dean was not offered. Posts without dept_scope keep every department. active_term_options now also returns branch_name. Deploy dean.py, dean_requests.py and dean_request_form.html together. No migration.

- `python -m pytest -q -p no:cacheprovider tests/test_dean_request_form.py tests/test_dean_request_tracking.py` passed 15 tests, including the new department test.
- tests/test_app.py: three test_role_login_uses_landing_modal_on_get_and_failure cases (hod, dean, admin) fail identically with and without this change. test_import_built_full_academic_structure passed alone, with and without it, but failed once in a full-suite run with -x (branch count 20, expected 16); not investigated.
- A full-suite run exceeded 10 minutes and did not finish. The Phase-I script was not exercised in a browser. SQLite only.

## Admin profile photo controls

Hide Skip for now for admins in photo_manage.html. Keep Back to photos, the post-save return path and other roles unchanged. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_admin_teacher_directory.py tests/test_admin_teacher_emails.py` passed 7 tests, including a photo page with next=/admin/photos. Full suite and live site untested.

## Missing teacher details

Admin Teachers can filter by missing email, missing photo, either or both while retaining search and department scope. Blank, invalid and example addresses use the Teacher Emails classification. The existing photo lookup includes legacy files. No change to imports or schema.

`python -m pytest -o addopts="" -q --tb=short tests/test_admin_teacher_directory.py tests/test_admin_teacher_emails.py tests/test_admin_dashboard_filter.py tests/test_admin_teacher_assignments.py` passed all 13 tests. Chrome checked the filtered directory at 320, 375, 930 and 1280 px with synthetic accounts. Full suite and PostgreSQL untested.

## Admin Photos shortcut

Moved Photos from the Admin header to Quick Actions immediately after Teachers. The existing staff photo list remains campus-wide. Deploy base.html and admin_dashboard.html together. No migration.

`python -m pytest -o addopts="" -q --tb=short tests/test_admin_dashboard_filter.py tests/test_admin_no_pagination.py` passed 6 tests. No browser or full suite run.

## Unified Teacher Import

Admin Teachers and Photos open /admin/teachers/import with Add or Update selected. Both and Add use the same six-column template, one sheet, up to 5,000 rows, the normal request limit and 64 MiB expanded workbook limit. They commit as a batch. Combined mode matches by employee code, updates active teachers only and preserves existing names. Existing photos and non-placeholder email replacements require opt-in. Nonblank designations update automatically.

Update retains the legacy /admin/photos/import handler and multi-sheet support with per-row results, including staff photo matching for HOD and Dean. Valid records can be saved independently. Deploy admin.py, teacher_master.py, photos.py, the templates and teacher-import.css together. No migration.

- `python -m pytest -o addopts="" -q --tb=short tests/test_teacher_master.py` passed 12 tests.
- `python -m pytest -o addopts="" -q --tb=short tests/test_teacher_master.py tests/test_photos_phase1.py tests/test_admin_teacher_emails.py tests/test_photo_import_missing_list.py tests/test_photo_import_no_limit.py tests/test_admin_teacher_directory.py tests/test_admin_teacher_assignments.py tests/test_faculty_directory.py` passed 86, skipped 7. Optional pdfplumber unavailable.
- Chrome checked switching between all modes at 1280 and 375 px on local rendered pages. SQLite only. Full suite, live uploads and PostgreSQL not tested.

## Admin teacher toolbar

The vacancies and faculty details links now match the Import teachers button. All three stack on phones. Deploy admin_teachers.html and admin-teachers.css together. Routes unchanged.

`python -m pytest -o addopts="" -q --tb=short tests/test_admin_teacher_directory.py tests/test_admin_no_pagination.py tests/test_admin_teacher_assignments.py` passed 3 tests. Local Chrome checked 320, 375, 930 and 1280 px with sample accounts. Full suite and live deployment untested.

## Admin assignment rooms

Room No. follows Period in Admin teacher assignments. Lab and Second Faculty rooms fall back to the session room. Combined roles show distinct rooms once. Missing rooms display a dash. Deploy services.py and admin_teacher_detail.html together. No migration.

- `python -m pytest -o addopts="" -q --tb=short tests/test_admin_teacher_assignments.py` passed 1 test.
- `python -m pytest -o addopts="" -q --tb=short (Get-ChildItem tests/test_admin_teacher*.py).FullName tests/test_admin_dashboard_filter.py tests/test_admin_no_pagination.py` passed 13 tests. SQLite only. Full suite, browser and PostgreSQL untested.

## Admin teacher directory

Admin Teachers groups each name and employee code with a lazy-loaded portrait or initials. Clicking a portrait opens the uncropped image from the existing authenticated endpoint. Stats, leave/replacement and photo management are under More. Deploy the updated template, admin.py, photos.py and admin-teachers.css/js together. No migration.

- `python -m pytest -o addopts="" -q --tb=short tests/test_admin_teacher_directory.py` passed 1 test.
- `python -m pytest -o addopts="" -q --tb=short (Get-ChildItem tests/test_admin*.py).FullName tests/test_photos_phase1.py tests/test_app.py::test_teacher_search_admin` passed 65 tests.
- Local Chrome checked the rendered page with synthetic accounts and a sample image at 320, 375, 930 and 1280 px, including opening the viewer, closing with Escape or Close, and opening More. No live data, PostgreSQL or full suite run.

## Admin teacher assignment roles

Admin Teachers now counts distinct sessions and subjects for Main, Lab and confirmed Second Faculty, including department searches. Assignments groups roles per session and uses existing eligibility counts. Available labs display the confirmed lab instructor when present, otherwise the main teacher. This is display only. No scoring, form ownership, dashboard counter or schema changes.

- `python -m pytest -o addopts="" -q --tb=short tests/test_admin_teacher_assignments.py` passed 1 test including mixed roles, department filtering, eligible counts and removed assignments.
- `python -m pytest -o addopts="" -q --tb=short (Get-ChildItem tests/test_admin*.py).FullName tests/test_profile_and_second_views.py` passed 32 tests, 9 skipped. The expanded mixed-role check also passed separately. SQLite only. Full suite, browser and live data untested.

## Admin navigation

Removed the secondary tab row from 33 People, Forms, Reports and Academics templates. Keep the main header, page actions, back links and unarchive notice. Deploy templates and admin-theme.css together. No route or database changes.

- `python -m pytest -o addopts="" -q --tb=short tests/test_admin_no_pagination.py` passed 1 test.
- `python -m pytest -o addopts="" -q --tb=short (Get-ChildItem tests/test_admin*.py).FullName` passed all 30 tests.
- Jinja parsed the 33 templates and base.html. No browser or full application suite run.

## Admin password resets removed

Removed Reset password from both student and teacher lists and deleted the shared admin POST route. Direct requests return 404. Sign-in and self-service recovery are unchanged. Deploy admin.py and both list templates together. No migration or existing password changes.

- `python -m pytest -o addopts="" -q --tb=short tests/test_student_flow_changes.py -k admin` passed 2 tests, 5 deselected.
- `python -m pytest -o addopts="" -q --tb=short tests/test_student_flow_changes.py (Get-ChildItem tests/test_admin*.py).FullName tests/test_default_password_c11.py tests/test_forgot_password_authenticator.py` passed 53 tests, 14 skipped for retired sign-in flows and disabled teacher access. Full suite and PostgreSQL untested.

## Raw Report logo

Each Raw Report sheet centres the Aditya University logo over the table. Row 2 shows the department and semester, phase and academic year heading. Row 3 has pale blue column labels and repeats on later printed pages. Individual ratings and comments remain separate.

## Raw report grouping

Raw Report merges matching faculty and class details across responses. Phase labels merge only within the same phase. Select Repeat details for sorting and filtering to download unmerged rows.

## Dean raw report

Dean Teacher Reports offers a consolidated Raw Report Excel download or separate faculty and subject sheets. It uses the existing department, phase and type filters. Each row represents one form response. Rating labels include stored marks. Comments may contain identifying information entered by the respondent.

## Faculty details by score band

Dean Faculty Performance shows summary counts and bands on Apply. Selecting a band shows its faculty. Selecting it again or choosing Hide faculty details returns to the summary.

## Summary report headings

Dean and HOD all-band previews, downloads and filenames use the semester, phase and academic year without the TLP all score bands suffix. Filtered exports retain their band labels.

## Dean action tracker navigation

The Dean Improvement Action Tracker uses the main navigation only. The three task buttons remain below its title.

## Dean overview link placement

All four Dean Quick Action pages place Back to Overview above the title, aligned left. The shared Suggestions template keeps the link exclusive to the Dean.

## Suggestion print headings and category order

Suggestion exports repeat column labels on later print pages. The title prints once per sheet. Categories sort A to Z within each timetable, in the picker and on category tabs.

## Suggestion row borders

Dean and Admin suggestion tables have horizontal and vertical separators. Excel exports use dark borders on all four sides of each header and data cell, with a heavier line below column labels.

## Suggestions Excel button

The Suggestions to Management toolbar highlights Download Excel with a green fill and a download icon for Dean and Admin. Filters and the download dialog are unchanged.

## Teacher report order

Dean and HOD score band downloads and previews rank teachers by Overall Percentage ascending across selected departments. Equal scores retain alphabetical order. Missing scores come last.

## Department picker alignment

Dean and HOD Excel and PDF score band dialogs now lay out department checkboxes from left to right. All departments stays on its own line.

## A4 suggestion reports

The shared Dean and Admin suggestion export gives extra width to descriptions, reduces excess row spacing and sets the print area on every A4 portrait sheet.

## Dean suggestion updates

Admin and Dean suggestion status changes no longer create student inbox entries, including bulk changes. See [verification](PHASE_HANDOFFS/README.md#dean-suggestion-updates).

## E-mail theme (all e-mails, including teacher mail)

Every message sent through `mailer.send_email()` is shown in one themed card: top colour bar, small "TL FEEDBACK" label, navy title, cream body, footer line and the sun picture. The card lives in `feedback_system/mailer.py` (`card`, `para`, `button`, `code_box`, `details_box`, `notice_html`). Plain-text-only and old-style HTML messages are wrapped automatically, so a new e-mail needs no extra work: pass the text (and optionally HTML built with those helpers). Deletion-code e-mails use the red variant (`danger=True`). The score-band e-mail sent to teachers (Dean and HOD) uses the same card; its old navy header is gone.

Codes and temporary passwords select in one tap or double-click (`user-select:all`) with a hint line, because mail apps cannot run a real Copy button. There is deliberately no "Copy code" button or copy icon: a button that opens another page was tried and rejected (the code must be copyable inside the same e-mail), and a picture that looks like a button but does nothing is misleading. a picture that looks like a button but does nothing is misleading. Use `details_box(rows, copy=True)` or `code_box()` for anything a person must copy.

- `python -m pytest -o addopts='' -q tests/test_mailer.py` passes, including `test_every_email_is_wrapped_in_the_theme_card`.
- Already failing before this change and unrelated: `test_import_built_full_academic_structure` (when run with other files), `test_role_login_uses_landing_modal_on_get_and_failure` (3 cases), `test_logout_requires_csrf_and_revokes_one_session`.

## Teacher photo upload size

Individual uploads and both Excel import paths check each teacher photo before re-encoding. Set `TEACHER_PHOTO_MAX_KB=100` in the application environment. Missing, invalid and nonpositive values default to 100 KB. The shared `PHOTO_MAX_KB` ceiling still applies. Restart or redeploy after a change. No migration or changes to stored photos, workbook limits or permissions. The live environment was not changed.

- `python -m pytest -o addopts='' -q tests/test_photos_phase1.py tests/test_teacher_master.py -k 'photo_limit or oversize_rejected' --tb=short` passed 4, deselected 37.
- `python -m pytest -o addopts='' -q tests/test_photos_phase1.py tests/test_teacher_master.py tests/test_photo_import_no_limit.py -k 'photo_limit or oversize_rejected or upload_replace_and_serve or excel_import or import_reads_place_in_cell or test_photo_import_no_limit or independent_teachers' --tb=short` passed 13, deselected 31.

## Student dashboard details

Deploy student_dashboard.html and student-theme.css together. The roll and Details button remain in the existing anonymous-session blur area. A native dialog groups the existing academic fields. This changes visibility only. No database changes.

- `/tmp/dfenv/bin/python -m pytest -o addopts='' -q tests/test_student_dashboard_archived_term.py -k details --tb=short` passed 1, deselected 4.
- `/tmp/dfenv/bin/python -m pytest -o addopts='' -q tests/test_student_dashboard_archived_term.py tests/test_student_flow_changes.py tests/test_student_phase_flow.py --tb=short` passed 10, skipped 4 and failed 3.
- On a clean archive of f3994b3, `/tmp/dfenv/bin/python -m pytest -o addopts='' -q tests/test_student_phase_flow.py -k 'phase_page_shows or one_submit or missing_answer' --tb=short` reproduced all three failures (one redirect and two missing CSRF tokens), with 3 deselected.
- Chromium at 333 and 1280 pixels passed open, long department wrapping, Close, Escape and focus return checks using synthetic data.

## Dean Quick Action filters

Overview links prefill matching fields on full pages. Performance receives HOD, department and semester. Teacher Report receives department when reports exist. Publication receives HOD within the working department. Suggestions receives department and semester. Faculty type, phase and Apply remain manual. Deploy the three changed templates together. No migration or permission changes.

`/tmp/dfenv/bin/python -m pytest -o addopts="" -q --tb=short tests/test_dean_*.py tests/test_student_complaints.py` passed 181 and skipped 12. The new test uses a synthetic teacher report to show the download filter. Live deployment was not tested.


## Sign-in section

Removed the introductory paragraph. The heading and four sign-in buttons remain in the template. `python -m pytest -o addopts='' -q tests/test_feedback_story.py --tb=short` passed one test. Login flows were unchanged and not exercised.

## Landing page privacy wording

A short summary and three points cover faculty reports, the browser-only ID, separate completion tracking and identifying details in comments. Only the wording changed.

- `python -m pytest -o addopts='' -q tests/test_feedback_story.py tests/test_anonymity_card.py tests/test_teacher_report.py -k 'feedback_story or anonymity_card or closed or anonymous or excludes_open' --tb=short` passed 4 tests with 46 deselected.
- `python -m pytest -o addopts='' -q tests/test_feedback_story.py tests/test_teacher_report.py::test_pdf_has_all_categories_but_no_students_open_or_other_teachers --tb=short` passed one and skipped the PDF check because pdfplumber was unavailable. A temporary pypdf extraction found both sample comments and excluded the sample roll and open subject. The full assertion failed because the expected Main Faculty Feedback heading was absent. No report changes.


## Landing page scroll animation

At widths up to 560px the workflow uses 64-76px icons, 28px gaps and a 25px moving illustration. Edge previews at 320, 390 and 476px showed no horizontal overflow. The five feedback steps rise into view once over 1.2 seconds each. Edge checks at 1200px and 540px confirmed the 22.5-second loop with 4.5 seconds per step. Desktop cards enter in sequence and mobile cards appear as they reach the viewport. The entrance waits for a scroll event. With reduced motion or JavaScript disabled, the content stays visible. Edge fixtures covered initial load, simulated scrolling at 1200px and 390px, and reduced motion. `python -m pytest -o addopts='' -q tests/test_feedback_story.py --tb=short` passed one test. Live deployment was not checked.


## 2026-12-18 - E-mail to students when the HOD opens forms

When a HOD first opens (draft to open) feedback forms, each eligible student gets one "Your feedback matters" e-mail per semester. It greets the student by **roll number** (`Dear 23B21A0512,`), never the name, and shows the earliest deadline's date in college time. It fires from the three wizard routes in `hod_feedback.py`, `POST /hod/forms/publish-selected` and `POST /hod/forms/<id>/status` (draft to open only). Reopening a closed form and anything the Administrator opens do **not** mail. Recipients follow `services.notify_form_published`; a student who already submitted is skipped. New: `form_open_mail.py`, `mailer.forms_opened_email` and `mailer.callout`, `services.format_deadline_date`. Sending is capped at 25 seconds and stops after five failures in a row; students left over are counted (`left`) and the existing "Email pending students" button reaches them. Publishing never fails because of mail. The JSON of those routes gained a `mail` key (counts only; the wizard page does not show it yet) and the audit log records counts only. No migration, no new dependency, no template or CSS change. Details: `docs/PHASE_HANDOFFS/FORM_OPEN_EMAIL_HANDOFF.md`.

- `python -m pytest -o addopts='' -q tests/test_form_open_mail.py tests/test_form_open_mail_wizard.py` passed 23 (21 message, recipient, failure and route-wiring tests on synthetic data; 2 end-to-end wizard tests on the real timetable import).
- Full suite, `python -m pytest -q --no-header`, run on this change and on a clean worktree of `0c83215`: 35 failures and 221 skips on both, with the identical set of failing tests (compared by name), so none come from this change. Passes: 1576 on `0c83215`, 1597 with the 21 tests of `tests/test_form_open_mail.py` (the wizard test file was added after that run and was run separately, above). The failures include `test_import_built_full_academic_structure` (passes alone on both trees; fails only after other files) and the `test_teacher_report.py` and login-modal failures already recorded above.
- Rendered the HTML in headless Chrome and compared it with the approved design: same card, deadline box, button and footer.
- Not done: a real SMTP send, and the live deployment.

## 2026-12-16 - Landing page step descriptions shortened

The five descriptions under the "You speak. We listen." icons use the shorter wording again (for example "Your browser makes a random code." and "The department sends a report to the Dean."). Only `partials/feedback_story.html` and the matching assertion in `tests/test_feedback_story.py` changed. Icons, rail, headings and animation are unchanged. No backend, route or migration change. No visual browser check; live deployment not checked.

## 2026-12-16 - Landing page heading made two-tone

The "You speak. We listen." heading in `#how` now shows "You speak." in navy (`#12286b`) and "We listen." in the brand orange, via a new `.how-accent` span. Only `landing.html` and `static/css/landing.css` changed. Icons, rail, copy and step titles are unchanged. No backend, route or migration change. No visual browser check; live deployment not checked.

- `python -m pytest -o addopts='' -q tests/test_feedback_story.py tests/test_anonymity_card.py --tb=short` passed 3 tests. `git diff --check` passed.

## 2026-12-16 - Landing page "How your feedback leads to change" in orange

The section heading, the rail joining the five steps, the active-step glow and the step titles now use the college orange instead of navy and gold. Only `static/css/landing.css` changed: the heading rule is scoped to `#how`, and two text tones (`--orange-text` `#C94E0A` for resting titles, `--orange-deep` `#A33C04` for the lit title) keep the 17px titles legible on white, because the brand `#F57025` is too light for small text. The icon artwork inside the circles is unchanged. No backend, route or migration change. Not committed or deployed; no visual browser check.

- `python -m pytest -o addopts='' -q tests/test_feedback_story.py tests/test_anonymity_card.py --tb=short` passed 3 tests. `git diff --check` passed.

## Landing page feedback animation

Five illustrated steps show the anonymous ID, submission, department report, Dean review and HOD action. The gold envelope flap stays behind the sheet until it folds shut. Moving artwork shrinks within the gap between icons. Edge checks covered eight frames at 390px and 981px. The department compiles a chart and sends the report to the Dean. These are visual changes only. The animation shows the example `17 04 07` in three spaced pairs. Actual anonymous IDs still use six randomly generated digits. No sign-in, submission or data changes. The pause control was removed. Edge checks at 390px and 1160px confirmed the sealed envelope and the report in transit. Live deployment was not checked.

- `python -m pytest -o addopts='' -q tests/test_feedback_story.py --tb=short` passed 1 test.
- `python -m pytest -o addopts='' -q tests/test_anonymity_card.py tests/test_admin_init_login.py --tb=short` passed 10 tests.

## Landing page sign-in buttons

The two buttons share sizing and stack through 560px. Links and login behavior are unchanged. Edge verified equal dimensions at 320, 390, 560, 561, 650 and 1280px in a local layout fixture.

`python -m pytest -o addopts='' -q tests/test_app.py -k landing --tb=short` on this change and baseline 5ae9cfc produced 3 failures at test_app.py line 102 (expected inline openLogin calls), 1 teacher skip and 49 deselected. Live site not checked.

## Admin, HOD and Dean dropdowns

A role-specific rule in app.css replaces the chart-only rule below. Enabled selects use the hand pointer in both cursor modes. A local Edge fixture verified both modes for all five roles, including unchanged text fields and disabled selects. Live deployment was not checked.

`python -m pytest -o addopts='' -q tests/test_admin_dashboard_filter.py tests/test_dean_dashboard_counts.py tests/test_hod_dashboard_unique_counts.py tests/test_hod_department_progress.py --tb=short` passed all 24 tests.

## Feedback progress dropdowns

The Department, Semester, Timetable and Phase selectors now use the hand cursor on HOD and Dean progress charts. Only the chart CSS changed. The initial isolated check missed the global cursor override in app.css. The scoped rule now uses !important to override it. Edge checks with the rendered chart and page styles reproduced the I-beam before the fix and confirmed the pointer afterward on HOD Overview, HOD Pending and Dean Overview in both cursor modes. Text inputs kept the I-beam. Chrome did not start. All 14 tests passed with `python -m pytest -q tests/test_hod_department_progress.py --tb=short`.

## Dean navigation

Removed Performance, Teacher Reports, Publication and Suggestions to Management from the Dean header in base.html. Overview Quick Actions and direct URLs remain available. No route, permission or database changes.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_{hod_scope,teacher_reports,quick_actions_inline}.py -k 'nav or quick_actions' --tb=short` passed 18, deselected 39.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_{hod_scope,teacher_reports,quick_actions_inline,dashboard_counts}.py tests/test_student_complaints.py --tb=short -rs` passed 86 with no skips.
## Dean Overview Quick Actions

Teacher Report, Publication and Suggestions to Management use their existing routes inside Overview. The panel loads fresh data and binds the report and complaint controls on each render. Semester releases and complaint status changes use the same CSRF-protected forms and display the redirected result inline. Downloads retain native behavior. Deploy the templates and static files together, including the new dean_teacher_reports CSS and JS. No migration.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_quick_actions_inline.py tests/test_bulk_complaint_status.py tests/test_dean_teacher_reports.py --tb=short` passed 41.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_*.py tests/test_*complaint*.py tests/test_semester_release.py --tb=short -rs` passed 213 without skips.
- `PYTHONPATH=.:tests:/tmp/pgdeps python /tmp/qa_browser.py` passed in local Chromium with synthetic records and publication email stubbed. The temporary script checked report search, sorting and faculty picker, complaint filters, tabs, individual and bulk statuses, Excel dialog and publishing without leaving Overview.
## Dean publication by semester

The standalone page and Overview Publication panel require an authorised HOD selection before rendering departmental data. Each department shows a centered heading and separate semester rows. The phase-wide publish endpoint was removed. Prior phase releases remain revocable. The HOD picker filters the view, while publication and notices still cover the department's assigned HODs for that semester and phase. Deploy Dean routes, templates and static assets together. No database migration.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_semester_release.py tests/test_dean_{hod_scope,dashboard_counts,removed_hod_departments,quick_actions_inline}.py --tb=short` passed 48 after updating old publication expectations and fixing test collection errors.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_*.py tests/test_semester_release.py tests/test_hod_release*.py --tb=short -rs` passed 177 including legacy revocation, no skips.
- `PYTHONPATH=.:tests:/tmp/pgdeps python /tmp/check_pub.py` local synthetic Chromium smoke test passed selection, cancellation and clearing in both views. The temporary script is outside the repository.
- `node --check feedback_system/static/js/dean_release.js` and `node --check feedback_system/static/js/dean_quick_actions.js` passed.

## Apply performance filters

Dean performance requires five selections and Apply. Department and semester choices refresh without scoring. Editing any selection hides stale results. Deploy dean_performance.html, dean-theme.css and dean_performance_filters.js together. No migration.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_performance_interactions.py -k 'filter_order or requires_all' --tb=short` passed 2, deselected 33.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_{performance_interactions,band_downloads,bulk_result_popup,dashboard_counts,hides_archived_performance,hod_scope,request_tracking,quick_actions_inline}.py tests/test_band_excel_summary_layout.py --tb=short -rs` passed 104 with three existing publication and email failures in test_dean_hod_scope.py, no skips.
- `node --check feedback_system/static/js/dean_performance_filters.js` and temporary Chromium check `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/apply_ui.py` passed for Overview and standalone Apply, including inline results and Excel download. Synthetic data only. Production and full suite unverified.

## Dean performance filter order

The shared performance template shows five dropdowns. HOD, department and semester precede faculty type and phase. Changing either of the last two preserves semester. Deploy dean_performance.html, dean_performance_filters.js and dean-theme.css together. No backend changes or migration.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_performance_interactions.py -k 'filter_order or requires_all' --tb=short` passed 2, deselected 33.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_{performance_interactions,band_downloads,bulk_result_popup,dashboard_counts,hides_archived_performance,hod_scope,request_tracking,quick_actions_inline}.py tests/test_band_excel_summary_layout.py --tb=short -rs` passed 104 with the same three existing publication and email failures in test_dean_hod_scope.py. No skips.
- Temporary Chromium check `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/dropdown_ui.py` passed at 320, 390, 768, 1024 and 1440px with subpixel rounding tolerance. Desktop filtering, result popup and Excel download passed. Synthetic data only, no production or full-suite check.

## Dean performance filter selection

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_quick_actions_inline.py --tb=short` passed 8. `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/inline_ui.py` (temporary Chromium check) passed filter, result modal, score band, Excel download, reset and close with the Overview URL unchanged. `node --check feedback_system/static/js/dean-performance.js` and `node --check feedback_system/static/js/dean_quick_actions.js` passed.

/dean/performance requires explicit category, phase, HOD, department and semester choices before scoring or rendering results. All and Both phases count when chosen. Teacher Performance in Quick Actions keeps filter submissions and band navigation inside Overview. The standalone page remains accessible. Partial links prefill known choices. Download controls are hidden until ready. Existing direct report endpoints and permissions are unchanged. Deploy the templates, Python, dean_performance_filters.js, dean-performance.js and dean_quick_actions.js together. No schema change.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_performance_interactions.py -k 'requires_all or grid_and_band or performance_category' --tb=short` passed 3, deselected 31 after updating fixtures to explicitly select filters.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_{performance_interactions,band_downloads,bulk_result_popup,dashboard_counts,hides_archived_performance,hod_scope,request_tracking,quick_actions_inline}.py tests/test_band_excel_summary_layout.py --tb=short -rs` passed 103 after inline integration (102 before) with 3 failures and no skips. Clean dedf0de passed 101 with the same three phase publication and email failures in test_dean_hod_scope.py.
- `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/filter_ui.py` (temporary Chromium check) passed Quick Actions, sequential selection, band navigation and clearing semester. `node --check feedback_system/static/js/dean_performance_filters.js` passed. Synthetic SQLite only. Full suite, PostgreSQL and production unverified.

## Teacher Master Import

After requiring photos, `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_teacher_master.py --tb=short` passed 8 and `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_teacher_master.py tests/test_photos_phase1.py tests/test_admin_teacher_emails.py tests/test_photo_import_missing_list.py --tb=short -rs` passed 45 with no skips.

Admin → Teachers → Teacher Master Import (/admin/teachers/import) uses the existing blank employee photo XLSX template. Use a single sheet with unchanged headings, up to 5,000 rows within the configured upload size. Employee ID, name and official email are required. Each new teacher requires an embedded JPEG or PNG. A missing photo rejects the whole batch with the row number. Designation is optional. Existing teacher IDs are skipped. Duplicate IDs or emails in the sheet and conflicting accounts block the batch. The admin-only CSRF-protected import creates records before enrolment, without passwords sent, student data or changes to faculty sign-in. Match employee IDs exactly in later timetables.

Back up before deploying. Run startup migration 51 before serving imports or timetable deletion. The users.teacher_master flag protects newly created master records from unused-account cleanup. Existing records default to zero. No backfill or new dependencies. Synthetic SQLite tests only. PostgreSQL, production and the full suite were not tested.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_teacher_master.py --tb=short` passed 6 initially and 7 after adding photo rollback coverage.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_teacher_master.py tests/test_hod_semester_import.py tests/test_import_delete.py tests/test_photos_phase1.py tests/test_admin_teacher_emails.py tests/test_photo_import_missing_list.py --tb=short -rs` passed 72 initially, then 73 with no skips.
- `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/master_ui.py` (temporary Chromium check) confirmed navigation and control widths at 1440px and 390px. Uploads were tested through Flask.

## Student progress after archiving Semester 3

Retained the archive exclusion already in c9d161a for /student/ and /student/progress. Extended the promotion regression through Semester 4 with the same academic year as Semester 3. Counts start fresh, archived submissions remain stored and other active enrolments remain eligible. No migration. Synthetic SQLite only, no production or full suite check.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py -k fresh --tb=short` passed 1, 20 deselected before merging.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py tests/test_student_dashboard_archived_term.py tests/test_student_deadline_ticker.py tests/test_student_portal_theme.py tests/test_hod_department_progress.py --tb=short -rs` passed 60, failed 1, no skips. Before merging the same command without test_student_dashboard_archived_term.py passed 55 with the same failure.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_student_portal_theme.py -k feedback_categories_on_forms_and_history_tabs --tb=short` reproduced the 302 instead of 200 on clean c9d161a (1 failed, 18 deselected).

## HOD progress by phase

On /hod/ and /hod/pending, All phases shows separate Phase 1 and Phase 2 charts with a common scale and individual Excel links. A student counts as submitted once per group after any eligible submission within that phase. Unclassified forms are excluded from the comparison. Individual phase filters, Dean reporting and direct legacy combined Excel URLs retain their prior scope. No migration required. Deploy the HOD Python, template and CSS together.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_department_progress.py --tb=short` passed 13.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_department_progress.py tests/test_hod_archived_overview.py tests/test_hod_overview_teacher_reports_card.py tests/test_hod_publish_progress.py tests/test_dean_dashboard_counts.py tests/test_hod_dashboard_unique_counts.py --tb=short -rs` passed 26 with no skips.
- `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/phase_ui.py` (temporary Chromium check using synthetic SQLite data) verified side-by-side at 1440px and stacked at 390px on /hod/pending. No live deployment, PostgreSQL or full suite testing.

## 2026-12-15 - Student dashboard hides archived semesters

`/student/` and `/student/progress` no longer count or list forms of an archived semester, so Pending, Submitted and Closed start afresh after a student moves to the next semester. `services.student_forms` gains `include_archived` (default `True`, so every other caller is unchanged); the two student pages pass `False`, using the existing `semester_lifecycle.archived_term_clause`. Nothing is deleted, and restoring the term brings its forms back. No migration required. A student whose only term is archived sees the empty state until the next timetable is imported.

`python -m pytest -o addopts= -q tests/test_student_dashboard_archived_term.py` passed 4 tests; the dashboard and progress tests fail when the student.py change is reverted. `tests/test_student_portal_theme.py` stub updated to accept the new keyword. Four tests fail identically on clean HEAD (test_student_microsoft_login logout markup, three in test_student_phase_flow, test_feedback_categories_on_forms_and_history_tabs). The full suite was not run to completion.

## 2026-12-15 - Dean Overview shortcuts

Quick Actions now appears once at the bottom of Dean Overview, after HOD Publication Monitoring. It remains available when there is no department data. Teacher Performance, Teacher Report, Publication and Suggestions to Management link to the existing Dean navigation destinations. The dashboard data, permissions and page filters are unchanged. No migration required.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_dean_dashboard_counts.py --tb=short` passed 17 tests, including requests to all four pages. The tests also check for a single Quick Actions heading and removal of the old row.

## Dean HOD removal and employee ID reuse

After CSRF and typed-name confirmation, /dean/hods/<id>/remove deletes an exclusive HOD account only when all its departments are directly assigned to the Dean. Otherwise it unlinks only. The shared Admin cleanup runs in the same transaction, removes login secrets and private question sets and preserves feedback and separate faculty rows. Existing Admin confirmation code checks remain. Re-import creates fresh credentials. No migration or retroactive deletion. Deploy Python and dean_hods.js together. Check legacy duplicate IDs with Admin before any cleanup.

Synthetic SQLite verification only. No live data, browser, PostgreSQL or full suite checks.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_add_one_hod.py -k 'remov' --tb=short` passed 6, deselected 6 before adding rollback and scope cases.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_add_one_hod.py tests/test_dean_school_import.py tests/test_dean_hod_scope.py tests/test_dean_removed_hod_departments.py tests/test_hod_dean_delete_references.py tests/test_hod_dean_mail_delete.py --tb=short -rs` initially 65 passed, finally 66 passed, 3 failures each time, no skips.
- Clean 460ebb7 with `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_dean_hod_scope.py --tb=short` passed 18 and reproduced all three phase publication and email failures.
- `node --check feedback_system/static/js/dean_hods.js` and `git diff --check` passed.

## 2026-12-15 - Dean pending student dialog

The Close form uses data-no-loader to avoid triggering the navigation logo. The dean_pending_preview test passed and headless Chrome checks at 390px and 1440px confirmed Close and Escape leave the loader hidden.

Pending Students opens a modal on Overview with an independently scrollable timetable list and a fixed Close button. PDF and Excel links remain optional. No backend or migration changes.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_dean_dashboard_counts.py tests/test_pending_form_filters.py --tb=short` passed 21 tests. A headless Chrome check with synthetic roll numbers at 390px and 1440px verified modal opening, scroll containment, Close, Escape and focus return.

## 2026-12-15 - Pending students on Dean Overview

The chart now loads the selected group's roll numbers below both charts on the Dean Overview. Close clears the panel. The same Overview link works without JavaScript. The previous standalone URL redirects to Overview. PDF and Excel remain optional and Dean-only. No migration required.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_dean_dashboard_counts.py tests/test_pending_form_filters.py --tb=short` passed 21 tests. Node syntax and simulated open, close and focus checks passed. Browser appearance was not verified.

## B.Tech semester progression

HOD /hod/import now offers optional B.Tech identification and continuation from an archived class. Use the same active rolls with the next timetable, then open new Phase 1 forms for those sessions. Archiving alone creates no enrolments. Semesters 1–2, 3–4, 5–6 and 7–8 share a year within each pair. Semester 8 supports explicit whole-class graduation, cleared on restore. Manual import remains available. /student/ prefers live enrolments and shows the inferred four-year batch for tagged timetables. Existing data is not automatically reclassified or repaired. Batch inference assumes uninterrupted progression.

Back up before deploying and run the normal startup migrations (50 adds timetables.is_btech and semester_lifecycle.graduated, both default zero). Verify on staging before rollout. Only synthetic SQLite data was used. No production changes.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py -k 'fresh or graduation' --tb=short` passed 3, deselected 18.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py tests/test_hod_import_listing.py tests/test_semester_lifecycle.py tests/test_student_deadline_ticker.py tests/test_student_flow_changes.py tests/test_student_phase_flow.py --tb=short -rs` passed 69, skipped 9 (5 require isolated PostgreSQL, 4 retired setup), failed 3 in student_phase_flow (redirect and missing CSRF tokens).
- On clean 76a1686, `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_student_deadline_ticker.py tests/test_student_flow_changes.py tests/test_student_phase_flow.py --tb=short` reproduced those three failures, 8 passed, 4 skipped.
- Local Chromium smoke check via temporary script `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/btech_ui.py` passed semester 1→2 and 2→3 autofill and manual year editing. Full suite not run.

## 2026-12-15 - Dean pending student preview

The Dean chart links to /dean/pending/students for the selected group. The page shows pending roll numbers per timetable and links to PDF and Excel for the same filters. Students pending in two timetables appear in both sections. All three views share the Dean scope and private no-store responses. HOD access remains aggregate only. No migration required.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_dean_dashboard_counts.py tests/test_pending_form_filters.py --tb=short` passed 21 tests on SQLite. No production or visual check was performed.

## 2026-12-15 - Dean dashboard chart layout

The progress and completion cards share the existing two-column r1 layout above 980px and stack at smaller widths. No migration required. `python -m pytest -o addopts= -q tests/test_dean_dashboard_counts.py tests/test_hod_department_progress.py --tb=short` passed 15 tests. Browser layout was not visually verified.

## 2026-12-15 - Timetable progress workbook

The shared Dean and HOD progress workbook labels Submitted, Total Students, Remaining and Submitted % under each timetable. Remaining equals total eligible students minus submitted students, matching the separate Pending sheet. Existing download permissions and filters are unchanged. No migration required.

`python -m pytest -o addopts= -q tests/test_dean_dashboard_counts.py tests/test_hod_department_progress.py --tb=short` passed 15 tests on SQLite, including both export routes and a two-timetable workbook.

## Dean-only pending student lists

Supersedes earlier download permissions. Both dashboards show charts, four filters and aggregate Excel summaries. Only Deans can download roll lists at /dean/pending/students.pdf or /dean/pending/students.xlsx within their dashboard scope. The chart links to group and combined PDFs. HOD roll-list URLs including legacy teacher PDFs return 403. Deploy the routes and shared template together. No migration needed.

Chromium verified dashboard links at 390px and 1440px. Focused SQLite tests passed 72 with 5 skipped. PostgreSQL and the full suite were not run.

`PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,dean_dashboard_counts,hod_department_selector,pending_form_filters,dean_removed_hod_departments,pending_all_categories,deadline_and_pending,hod_category_pdf,pending_search}.py tests/test_dean_hod_scope.py::test_dashboard_has_one_view_link_per_hod_with_teachers_anchor tests/test_dean_hod_scope.py::test_out_of_scope_records_are_not_reachable tests/test_dean_hod_scope.py::test_non_dean_roles_are_refused --tb=short`

## Dean progress chart and summary

The Dean dashboard shares the HOD chart and four filters. The year selector now sits above dashboard totals. Department, semester, timetable comparison and phase refine the chart and GET /dean/progress.xlsx within the Dean's dashboard scope. Only aggregate counts are available. HOD-only pending links and permissions are unchanged. Deploy Python, templates and CSS together. No migration needed.

Verified in Chromium at 390 and 1440 pixels. The following SQLite test command passed 37 tests, including access controls. Full suite and PostgreSQL not run.

`PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,dean_dashboard_counts,hod_department_selector,pending_form_filters,dean_removed_hod_departments}.py tests/test_dean_hod_scope.py::test_dashboard_has_one_view_link_per_hod_with_teachers_anchor tests/test_dean_hod_scope.py::test_out_of_scope_records_are_not_reachable tests/test_dean_hod_scope.py::test_non_dean_roles_are_refused --tb=short`

## HOD progress defaults

Supersedes the four required selections. Missing or cleared filters default to all authorized departments, semesters, timetables and phases. All phases counts each eligible student once per group and any eligible submission counts as submitted. Downloads follow the chart. No migration required.

PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py --tb=short passed 53 with 5 skipped. Chromium verified initial defaults and department switching. Full suite and PostgreSQL not run.

## 2026-12-15 - HOD progress filters

The Overview progress panel and /hod/pending wait for explicit department, semester, timetable and phase choices. All and Compare are intentional selections. Partial links, including legacy form-only links, show filters without counts. The PDF and Excel routes return 404 for incomplete selections. No migration is needed.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_pending_form_filters.py tests/test_hod_department_selector.py tests/test_pending_all_categories.py --tb=short` ran with 26 passed and 4 skipped.

## HOD timetable pending PDF

The chart's group and combined pending links now use GET /hod/pending/students.pdf. Each timetable starts on a new page, without teacher, subject, category, notes or footer. Each page contains that section's members pending in the selected chart group. Students in multiple sections can appear on multiple pages. Missing rolls are omitted. The legacy XLSX route shares the section grouping. Progress summary remains Excel. No migration required.

PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py passed 53 with 5 skipped. Verified a rendered synthetic PDF. Full suite and PostgreSQL not run.

## Download Pending buttons

Each chart group with pending students now has a direct Download Pending link under its label. The two combined downloads remain available. No backend or migration changes. Chromium verified alignment and both group downloads at 390px and 1440px. PYTHONPATH=.:tests:/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_department_progress.py tests/test_pending_form_filters.py passed 13 tests. Full suite not rerun.

## HOD pending student downloads

Below the chart, the progress summary and pending roll numbers have separate Excel links. GET /hod/pending/students.xlsx reuses the chart filters and HOD scope. The optional group selects one chart bar group. Compare timetables for separate timetable files. The response disables caching and excludes names and feedback content. Students without a roll number are omitted. Deploy the Python files, template and CSS together. No migration required.

PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py passed 52 with 5 skipped. Chromium checked 390px and 1440px layouts. PostgreSQL and the full suite were not run for this change.

## Pending progress phase filter

Department comes first and follows the HOD dashboard scope. Phase 1 and Phase 2 replace individual form options. Old form links select their phase. The chart and workbook default to Phase 2 when available, otherwise Phase 1. Forms without a recognized phase field or phase title are excluded. No migration required.

PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py passed 51 with 5 skipped. Chromium verified department switching, both phase choices and the filtered download link. The full suite and PostgreSQL were not rerun for this change.

## HOD pending progress and Excel summary

The Pending submissions panel and /hod/pending now show the progress chart only. This supersedes the previous teacher search, roll list and access-code controls. The teacher PDF and access routes remain unchanged. The chart uses published forms, counts a student once per group and treats any eligible submission in that group as submitted. Session timetables enforce HOD allocations even on forms spanning several timetables. Select one timetable or compare all. A student on two timetables can count in both bars.

GET /hod/pending/progress.xlsx uses the same department, pg_sem, pg_tt and pg_phase filters. The first sheet shows submitted, eligible and percent by department and timetable. Green starts at 80%, yellow at 75%, and lower values are red. The Pending sheet contains counts only. Deploy the Python modules, templates and static JS together. No migration or new dependencies. PostgreSQL was not run.

With PYTHONPATH=/tmp/pgdeps, python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py passed 51 with 5 skipped. Chromium verified tab visibility, comparison and a single timetable using synthetic data. The earlier python -m pytest -o addopts='' -q run collected the old UI assertions and reported 1502 passed, 226 skipped and 32 failed. The focused run covers the 11 superseded pending UI failures.

Re-running the other 21 test IDs with python -m pytest -o addopts='' -q $(cat /tmp/remaining) on both the working tree and a clean archive of e01d602 produced the same 19 failures and 2 passes. /tmp/remaining contained the FAILED node IDs excluding test_deadline_and_pending, test_hod_department_selector and test_pending_* modules. The full suite was not rerun after updating the UI tests.


## 2026-12-14 — Teaching faculty as Dean

Admin CSV import accepts an active teacher's employee ID and matching official email for a separate Dean login. HOD and Dean accounts cannot share the same employee ID. No migration needed. PostgreSQL was not tested.

23 SQLite tests passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_dean_school_import.py tests/test_dean_add_one_hod.py tests/test_hod_dean_preview.py tests/test_admin_access_codes.py`.

## 2026-12-14 — Adding teaching faculty as HOD

Dean single entry and CSV import accept one active teacher with the same employee ID. Use the teacher's official email if present. Separate accounts retain role-specific credentials and teaching records. No migration needed.

SQLite checks passed. PostgreSQL was not run.

- 24 passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_dean_add_one_hod.py tests/test_dean_school_import.py tests/test_edit_hod_details.py tests/test_hod_dean_preview.py`
- 17 passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_admin_access_codes.py tests/test_hod_dean_mail_delete.py tests/test_hod_dean_second_faculty.py`

## 2026-12-14 - Dean and HOD import email

Admin and Dean account imports reuse an authenticated SMTP connection per batch and send one private message per new user. The eight-second cutoff was removed. After a rejection the next recipient gets a fresh connection. The import reports SMTP acceptance and retains the one-time fallback for unconfirmed messages. No schema or configuration change is required.

The mailer includes Date and Message-ID headers. For Outlook delivery issues, check the sender's bounce report and ask the recipient's Microsoft 365 administrator for a message trace. SMTP acceptance alone cannot confirm inbox placement. Sending remains synchronous and large or slow imports may still exceed the host's request timeout.

SQLite and simulated SMTP checks passed (11 tests across test_mailer, test_dean_school_import, test_hod_dean_mail_delete and test_hod_dean_preview). Live mailbox delivery was not tested.

## 2026-12-14 — Manual HOD semester selection

Removed the archived-class selector and automatic year override. Existing requests carrying a promotion token still receive server validation. No migration is required. Chromium confirmed the year stays editable when selecting Semester 2 after archiving Semester 1.

32 passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py tests/test_hod_import_listing.py tests/test_hod_import_delete_term.py`.

## 2026-12-14 - HOD blank semester workbook

HODs can download an empty Excel workbook per assigned department above the import form. GET /hod/import/template/<branch_id>.xlsx uses the existing HOD scope and returns only headers. No migration is needed. The SQLite template test passed, including department restrictions and checking a filled workbook without saving it. The existing timetable ownership test failed once before the edit and passed on a focused rerun.

## 2026-12-13 — HOD import deletion

On /hod/import, select one active department, year and semester and confirm deletion. POST /hod/import/delete rechecks scope, selected timetables, forms and dependencies under lock. Empty open and draft forms are removed with the import. Saved student drafts, submissions, responses, results, closed forms and cross-term forms block deletion. Accounts stay intact. A single-department workbook can be uploaded again after its term is removed. No migration required.

SQLite checks passed in two overlapping runs. PostgreSQL and production were not verified.

## 2026-12-13 — Dean publication phase divider

The Dean publication table separates Phase 1 and Phase 2 with a vertical rule that becomes horizontal on stacked phone layouts. The change is limited to the release table in the Dean stylesheet. All nine semester-release tests passed. See the Dean UI handoff for browser checks.

## 2026-12-13 — Dean teacher report link

The Dean Teacher Reports page no longer shows the public link, its copy button or the teacher download switch. The HOD panel remains available. Report search, sorting and PDF controls passed local browser checks. Five focused tests passed. See the teacher report handoff. No migration is needed.

## 2026-12-13 — Dean publication button alignment

Both phase columns on the Dean publication page now align the status badges and action buttons across department and semester rows. The phone layout labels each phase beside its action. Publishing behavior and permissions are unchanged. Chrome checks passed at eight widths. The related test run had 37 passes and three failures that also reproduced on unchanged main at af7b858. See the Dean UI handoff.

## 2026-12-15 — Public teacher report and pending pages switched off

`/teacher-report` and `/teacher-pending` now refuse everyone with "This page is no longer available." (HTTP 403), before any Emp ID or access code is checked, whatever the HOD switches say. The master switch is `teacher_report.PUBLIC_PAGES_ENABLED`, off unless the environment variable `TEACHER_PUBLIC_PAGES=1` is set, so the pages can be brought back without code changes. The HOD Teacher Reports page hides its "Teacher report link" card (link, ON/OFF badge, allow/stop button) while the switch is off. Stored HOD switches, permanent codes, HOD access-code slip routes and Dean/HOD report downloads are untouched. No migration.

Tests: `tests/conftest.py` turns the master switch on for the existing tests (they cover the dormant code); new `tests/test_teacher_public_pages_off.py` checks the default (both pages refuse GET and POST, HOD card hidden, card shown when switched on). The same three `tests/test_teacher_report.py` failures listed below still fail and also fail on the unchanged code. Full suite, SMTP, PostgreSQL and browser checks were not run.

## 2026-12-15 — Access code e-mail sending removed

Teachers are no longer e-mailed their access code, by the photo import or by Admin. Admin → Photos → **Teacher emails** (`/admin/photos/teacher-emails`) now only lists and edits teacher addresses. The permanent code, the public report and pending pages that use it, and the HOD access-code PDF and ZIP are unchanged by owner decision. No migration. Details are in [ADMIN_TEACHER_PHOTOS_HANDOFF](PHASE_HANDOFFS/ADMIN_TEACHER_PHOTOS_HANDOFF.md). The entries below dated 2026-12-13 describe the earlier sending behavior.

Verified: `tests/test_admin_teacher_emails.py`, `test_permanent_access_code.py`, `test_pending_access_codes.py`, `test_report_pdf_no_access_footer.py`, `test_deadline_and_pending.py`, `test_dean_teacher_reports.py`, `test_hod_unpublished_downloads.py`, `test_photos_phase1.py` and `test_photo_import_no_limit.py` pass. In `tests/test_teacher_report.py` three tests fail (`test_pdf_has_all_categories_but_no_students_open_or_other_teachers`, `test_student_form_shows_marks_for_the_new_scale`, `test_comments_pdf_lists_written_comments_only_and_respects_the_filter`); the same three fail on the unchanged commit, so they predate this change and their cause was not investigated. The full suite did not finish within a 10-minute limit. SMTP, PostgreSQL and browser checks were not run.

## 2026-12-13 — Teacher email corrections and access code resends

Admin → Photos → Teacher emails & access codes supports editing a teacher address, checking the last successful send in IST and confirming individual or selected sends. The permanent code stays the same. The photo importer replaces missing and example addresses with valid ones and offers a separate checkbox for replacing other addresses. It skips example addresses in uploads and keeps automatic sends to one per teacher.

All 48 targeted tests passed. A local PostgreSQL test and a Chrome check with simulated email also passed. See the admin teacher photos handoff. Deploy the application and static assets together. No migration is needed.

## 2026-12-13 — PostgreSQL photo import results

The admin photo import now leaves the integer audit entity ID empty for a batch. Individual uploads and removals log the employee’s numeric user ID. This fixes the PostgreSQL error that stopped the results page from loading after the photos had already been processed. No migration is needed.

The failure was reproduced on an isolated PostgreSQL 17.11 database. The corrected route returned HTTP 200 for 32 synthetic teachers. All 41 targeted SQLite tests passed. See the admin teacher photos handoff for details.

## 2026-12-13 — Template downloads for teacher photos

Admin → Photos → Import offers blank Excel and CSV templates. The six columns are S.No, Emp.Code, Emp.Name, Photo, Designation and Email. Older workbooks with a Time Table column still work. Only Excel workbooks can carry the pictures for this upload. The existing importer and access code behavior are unchanged. No database migration is needed.

All 34 photo tests passed after removing Time Table. See the admin teacher photos handoff for verification details.

## 2026-12-13 — HOD imported data summary

The HOD import page now shows expandable semester summaries with distinct subject, main faculty, second faculty and student counts. The newest semester opens by default. Archived semesters also open so HODs can select them for unarchive requests. Archive eligibility and department and timetable permissions are unchanged.

The import and lab workbook checks passed on SQLite (29 tests). The six listing tests passed again after adding coverage for shared second faculty and restricted timetable access. See the HOD semester import handoff for commands and preview checks. No migration or new dependency is required.

## 2026-12-13 — Admin dashboard counters count active data only

The eight tiles on the Admin dashboard (Students, Teachers, Branches, Timetables, Class sessions, Feedback forms, Open forms, Submissions) no longer include anything in an archived semester. `services.dashboard_stats` now skips archived terms for timetables and class sessions (`archived_term_clause`) and archived terms' feedback forms, open forms and their submissions (`archived_form_clause`), for the whole college and for the Dean / department filter. A student, teacher or branch is left out only when all of its timetable data is archived; accounts with no timetable data yet still count, so the numbers are unchanged when nothing is archived. Restoring a semester brings its numbers back. The `published` counter (not shown on the tiles) is unchanged. No schema or route change.

Tests: `tests/test_dashboard_active_only.py` (3) and `tests/test_admin_dashboard_filter.py` (4) passed; `-k "dashboard or lifecycle or archive or admin_home or stats"` passed with some tests skipped. Not run: the full suite, PostgreSQL.

## 2026-12-13 — Permanent teacher access code, emailed from the photo import

Each teacher now has ONE stored, random access code for the public report page and the public pending-students page. It replaces the code that used to be calculated from the teacher's departments (and so changed when forms appeared in another department). It is created the first time it is needed (`teacher_report.permanent_code`); `teacher_report.teacher_code` returns it and keeps its old signature, so the HOD and Dean pages that print codes are unchanged. Codes that were already handed out keep working (the public check still accepts the calculated ones). What a code can open is unchanged: only departments whose HOD switched the link ON, and only phases the Dean has published.

The Admin photo import accepts an **optional Email column** (headers such as Email, Email ID, Mail ID, Gmail). A row's email is saved only when the teacher has none on file (`email_verified` stays 0, so the existing first-login confirmation still applies); if the teacher already has a different email it is kept and the code goes there. An invalid email, or one used by another account, is reported and not saved. Each teacher is emailed their code once (`teacher_access_codes.emailed_at`); a blank Email cell changes and sends nothing, and the photo still imports. The result page lists emails saved, codes emailed, rows without email, rejected and failed sends.

Migration **48** adds `teacher_access_codes(user_id, code UNIQUE, created_at, emailed_at, emailed_to)` (additive). It deliberately has no foreign key to `users` so account removal and `USER_REFERENCES` are unchanged; the two import clean-ups delete a removed teacher's leftover code row. New: `access_code_email` in `mailer.py`, `apply_emails_and_send_codes` in `photos.py`, `tests/test_permanent_access_code.py`. Changed: `schema.py`, `teacher_report.py`, `photos.py`, `mailer.py`, `import_data.py`, `hod_import_delete.py`, `admin_photos_import.html`, `tests/test_teacher_report.py` (one assertion now compares with the stored code).

Tests: `tests/test_permanent_access_code.py` 6 passed; `tests/test_import_delete.py tests/test_teacher_report.py tests/test_photos_phase1.py` — 3 failures that also fail on unmodified `main` (`test_teacher_report.py::test_pdf_has_all_categories_but_no_students_open_or_other_teachers`, `::test_student_form_shows_marks_for_the_new_scale`, `::test_comments_pdf_lists_written_comments_only_and_respects_the_filter`); `tests/test_pending_form_filters.py` (5) and `tests/test_release_new_phase.py::test_migration_converts_existing_release_to_covered_phases_only` also fail on unmodified `main`; `test_dean_teacher_reports.py test_hod_unpublished_downloads.py test_deadline_and_pending.py test_pending_access_codes.py test_hod_import_delete_term.py test_hod_import_listing.py test_faculty_directory.py` all passed. Not run: the full suite, PostgreSQL, real SMTP delivery. Deploy: the migration runs at start-up; mail needs the existing `MAIL_USER` / `MAIL_APP_PASSWORD`.

## 2026-12-13 — Edit HOD details (Dean/Admin) and HOD self-edit of name and email

Dean and Admin HOD lists have an **Edit** pop-up for employee ID, name, email, designation and departments (`admin.update_hod_details`; a Dean only edits their own HODs and only their own departments; an email change resets onboarding). On the HOD Profile page an HOD can edit their own name and email (`/hod/profile/details`): the name saves at once; a new email needs a code sent to the current email AND a code sent to the new one. New routes: `/dean/hods/<id>/edit`, `/admin/accounts/hod-dean/<id>/edit`, `/hod/profile/details`, `/hod/profile/email/verify`, `/hod/profile/email/cancel`. No schema change. Tests: `tests/test_edit_hod_details.py` (6) and `tests/test_hod_profile_edit.py` (7) passed; a related-tests run passed except `test_phase5b_verification.py::TestCSubmissionAndDAnonymity::test_independent_submission_duplicate_and_anonymity`, which also fails on unmodified `main`. These entries were written after the changes were pushed (commits e402927, 255fa16, 6cce314).

## 2026-12-12 — HOD unarchive requests, archive/unarchive e-mails, Admin notification

A HOD can still archive their own semester but cannot unarchive it. The Import and Archive page now shows **Request unarchive** (optional reason) for archived semesters, or the request's state (waiting / rejected with the Administrator's comment). The Administrator gets a notification banner and a live count badge, and decides on the new **Unarchive requests** page (`/admin/semesters/requests`). **Approve** restores the semester through `lifecycle.restore_term` in the same transaction as the decision; **Reject** keeps it archived. Every active HOD of the department is e-mailed when a semester is archived or unarchived (by a HOD or the Administrator); the requesting HOD is e-mailed the decision (no duplicate for the requester). A direct Administrator restore closes any pending request for that semester. E-mail is sent after commit; a failed delivery never undoes the change and is reported to whoever acted.

Migration **47** adds `semester_unarchive_requests` (additive; no foreign keys to `users`, so `USER_REFERENCES` is unchanged; one pending request per semester via a partial unique index). New: `unarchive_requests.py`, `admin_unarchive_requests.html`, `js/admin_unarchive_notice.js`; changed: `hod.py`, `admin.py`, `mailer.py`, `schema.py`, `__init__.py`, `base.html`, `hod_import.html`, `partials/admin_section_nav.html`, three CSS files. No new dependency.

Tests: `python -m pytest -o addopts="" -q tests/test_unarchive_requests.py` — 28 passed; three deliberate mutations (approve not restoring, wrong HOD scope, decision route open to HODs) each made the matching test fail. Earlier baseline `tests/test_hod_import_listing.py tests/test_hod_semester_import.py tests/test_semester_lifecycle.py tests/test_mailer.py tests/test_hod_archived_overview.py` — 60 passed, 5 skipped (before the change; not re-run afterwards). **Not done:** a complete full-suite run. One full run stopped at `tests/test_app.py::test_import_built_full_academic_structure` (20 branches vs 16 expected); it passes on its own on both this branch and unmodified `main`, so it looks state-dependent, but the cause was not investigated. SMTP delivery, PostgreSQL and browser rendering were not tested. Deploy: the migration runs automatically at start-up; mail needs the existing `MAIL_USER` / `MAIL_APP_PASSWORD`.

## 2026-12-12 — Percentage heading names the phase

When a teacher download holds one phase, the "Total Percentage" heading now reads **Phase-I %** or **Phase-II %** (score-band Excel, PDF and preview, and the single-phase Excel Summary report; HOD and Dean). A file that mixes both phases keeps "Total Percentage" and relies on the Phase column; the combined Phase-I & II report is unchanged. Score-band file names also carry the phase (e.g. `score_band_all_ECE_phase1_teachers.xlsx`). Tests: `tests/test_band_excel_summary_layout.py`, `tests/test_summary_excel.py`, `tests/test_hod_band_downloads.py`, `tests/test_dean_band_downloads.py` — 51 passed, 1 failed (`test_hod_downloads_a_sheet_laid_out_like_the_college_summary`, an openpyxl paper-size int/str check that also fails on unmodified main; with that line removed in a temporary copy the rest passes).

## 2026-12-12 — Phase column on by default in teacher downloads

The Teachers by Score Band download (Excel, PDF and preview, HOD and Dean) and the Excel Summary report (HOD and Dean) now include a **Phase** column by default, right after Semester, so each row says whether it is Phase-I or Phase-II (**Phase-I & II** in the combined report). It was an optional, unticked extra before; it can still be unticked in the column picker, and the heading line already named the phase. Default layout is now eleven columns, so columns after Semester moved one place right and the affected tests were updated. No schema, route or scoring change. Command: `python -m pytest -o addopts="" -q tests/test_band_excel_summary_layout.py tests/test_summary_excel.py tests/test_hod_band_downloads.py tests/test_dean_band_downloads.py tests/test_band_portrait_heading.py tests/test_band_form_name_filter.py`. Two failures were already present on unmodified `main` and are unrelated: `test_summary_excel.py::test_hod_downloads_a_sheet_laid_out_like_the_college_summary` (an openpyxl paper-size int/str comparison; with that one assertion removed in a temporary copy the rest of the test, including the Phase column, passes) and `test_band_form_name_filter.py::test_band_data_filters_by_form_name`.

## 2026-12-11 — Show student progress after anonymous-ID logout

After a student selects **Log out of anonymous ID**, the app clears the temporary anonymous-mode state and opens the existing progress page instead of the dashboard. The student remains signed in; progress counts and pending feedback are read from the existing student form status. No schema or answer-data changes. The focused end-to-end regression `python -m pytest -o addopts="" -q tests/test_feedback_gate_stepc.py::test_submit_then_log_out_of_the_anonymous_id` passed (1 passed). The broader `python -m pytest -o addopts="" -r s tests/test_feedback_gate_stepc.py tests/test_student_complaints.py` run had 23 failures, 17 passed, and 1 skipped; failures occurred in student form setup/access, redirecting to `/student/anonymous-id` before the logout assertions. `git diff --check` passed.

## 2026-12-11 — Label the HOD import page for archiving

The HOD navigation item and page heading now read **Import and Archive**. Import behavior and existing per-department archive controls are unchanged; no archived feedback summary, route, or navigation page was added. Verified with `python -m pytest -o addopts="" -r s tests/test_hod_import_listing.py tests/test_hod_semester_import.py tests/test_hod_timetable_scope.py`.

## 2026-12-11 — Use dynamic Dean details in the HOD email signature

The phase-publication email signature now uses the publishing Dean's profile name and email instead of the hard-coded name from the supplied image. It displays “Dean-Student Activities,” the Aditya University logo, the five supplied accreditation marks, and a generated QR code linked to `https://www.adityauniversity.in`. The old fixed signature image is no longer used; QR generation uses the already-declared `segno` dependency. Verified with `python -m pytest -o addopts="" -r s tests/test_mailer.py tests/test_dean_hod_scope.py` — 22 passed; `git diff --check` passed.

## 2026-12-11 — Add Dean signature image to phase-release email

The automatic HOD publication notice now includes the supplied Dean signature graphic inline below the results link, using a CID-related PNG so mail clients do not need to fetch an external image URL. Shared SMTP mail support accepts optional inline images; existing attachments and text-only messages are unchanged. Verified with `python -m pytest -o addopts="" -r s tests/test_mailer.py tests/test_dean_hod_scope.py` — 22 passed; `git diff --check` passed. Live SMTP and mail-client rendering were not tested.

## 2026-12-11 — Email HODs when Dean publishes phase results

Publishing a department phase now sends each active HOD assigned to that department an email notice with a link to HOD results. The notice contains no teacher scores; missing/failed deliveries are reported to the Dean while publication remains in effect, and repeat publish submissions do not resend notices. No schema change. Verified with `python -m pytest -o addopts="" -r s tests/test_dean_hod_scope.py tests/test_release_new_phase.py::test_new_phase_removes_release_and_old_phase_does_not tests/test_release_new_phase.py::test_new_form_revokes_only_its_phase_release` — 23 passed; `git diff --check` passed. SMTP delivery, PostgreSQL, and production behavior were not tested. The full `tests/test_release_new_phase.py` run has a pre-existing migration fixture error: its synthetic v43 database lacks `audit_log`, required by migration 45.

## 2026-12-11 — Department-wise Feedback Progress chart on the HOD Overview

The HOD Overview now has the same Eligible / Submitted / Pending bar chart the Dean dashboard shows, in a compact card with Semester and Feedback Form filters (`pg_sem`, `pg_form`, kept separate from the Overview's own filters; all academic years are included). It follows the HOD's own departments, timetable scope and the Department selector. Counting rules match the Dean chart: published forms only, each student counted once per bar, submissions from students who were not eligible are ignored, and answers are never read. New files: `_hod_progress_chart.html`, `css/hod_progress_chart.css`, `js/hod_progress_chart.js` (external script because the CSP blocks inline handlers). Code: `_department_progress` in `hod.py`. No schema change. Tests: `tests/test_hod_department_progress.py` (5 passed). Known: `tests/test_hod_ready_to_publish.py` has 3 failures that also occur on unmodified main; root cause not investigated.

## 2026-12-11 — Teacher report page matches the landing page

The public teacher report page uses the same design as the pending page. Both extend `templates/partials/faculty_public_base.html`. Form fields and routes are unchanged.

## 2026-12-11 — No Emp ID in the pending-students PDF

The Faculty Name row of the pending-students PDF (HOD and teacher downloads) now shows the name only, and the roll number grid no longer draws empty boxes after the last roll number. A note below the grid tells students why their roll number is listed and that feedback is anonymous. Access-code slips still show the Emp ID, and the downloaded file name is unchanged.

## 2026-12-11 — Teacher pending page matches the landing page

`/teacher-pending` (sign-in, closed and results views) now uses the landing page header, fonts, colours and answer-sheet card, with roll numbers in a grid. It also shows the landing page's rotating sun and footer; the footer now lives in `templates/partials/landing_footer.html` and is shared by both pages. Styles are in `static/css/teacher_pending.css`; routes, form fields and authorization are unchanged. Teacher-report and pending tests: 57 passed, 5 skipped, 1 failed (`test_student_form_shows_marks_for_the_new_scale`, a student-form template assertion already noted below).

## 2026-12-11 — Copy button for the teacher pending link

On the HOD Pending page the teacher pending-list link now sits in its own read-only box with a **Copy link** button, and is no longer repeated inside the explanatory sentence. The click handler is in the existing `static/js/hod_pending_search.js` (CSP-safe, no inline script). No route, authorization or schema change.

## 2026-12-10 — Make Dean HOD removals authoritative

HOD removal now commits assignment deletion and Dean-specific exclusions together. It excludes all HOD account rows sharing the selected employee ID, so a duplicate legacy account cannot leave the same HOD visible; both the My HODs list and dashboard also honor exclusions over stale assignment rows. The HOD can still be explicitly re-added. Focused Dean/HOD regressions passed (88 tests); the duplicate-account, stale-assignment, and re-add test file passed (`python -m pytest -o addopts="" -r s tests/test_dean_add_one_hod.py` — 6 passed). No schema change.

### Follow-up — CSP-safe HOD removal confirmation

The My HODs Remove form now uses a same-origin external script instead of an inline `onsubmit` handler. The app's CSP allows scripts from `'self'` but not inline event handlers, so the prior name-confirmation code could be blocked when CSP enforcement is enabled; the server then rejected the empty confirmation and kept the HOD listed. Existing typed-name confirmation and server-side validation are preserved. Verified with `python -m pytest -o addopts="" -r s tests/test_dean_add_one_hod.py` and `node --check feedback_system/static/js/dean_hods.js`.

## 2026-12-10 — Exclude archived data and removed HODs from Dean dashboard

Dean dashboard data now omits archived forms and archived-term requirements from its active metrics and related summaries. A Dean's explicit HOD removal is persisted per Dean so the legacy branch-scope fallback does not re-add that HOD; historical `dean.hod_removed` audit records backfill the exclusions, and adding the HOD again clears the exclusion. Admin account deletion cleans up exclusion rows. Migration 45 adds the exclusion table; the app factory applies it through the existing migration runner. The user-reference inventory includes both exclusion-table foreign keys. Verified with `python -m pytest -o addopts="" -r s tests/test_dean_dashboard_counts.py tests/test_dean_add_one_hod.py tests/test_dean_hod_scope.py tests/test_dean_school_import.py tests/test_dean_action_assignment.py tests/test_dean_bulk_result_popup.py tests/test_dean_request_tracking.py tests/test_hod_dean_delete_references.py tests/test_import_delete.py` — 88 passed; `git diff --check` passed. PostgreSQL and browser checks were not performed.

## 2026-12-10 — Hide archived terms from Dean Actions count check

The Dean Actions form-count report now omits archived terms and archived forms instead of displaying them as read-only history. Active terms remain available, including when archived and active terms both have request records. Archived database records are retained; no schema change. Verified with `python -m pytest -o addopts="" -r s tests/test_dean_request_tracking.py tests/test_dean_action_assignment.py tests/test_dean_dashboard_counts.py` — 26 passed; `git diff --check` passed. PostgreSQL, browser, and production checks were not run.

## 2026-12-10 — Remove archived feedback summary from HOD Import

Removed the archived feedback summary, faculty breakdown, filters, and archived-report link from the HOD Import page. Archived records remain stored, and imported-term status/archive controls are unchanged. No schema change. Verified with `python -m pytest -o addopts="" -r s tests/test_hod_archived_overview.py tests/test_hod_semester_import.py tests/test_hod_timetable_scope.py` — 27 passed; `git diff --check` passed.

## 2026-12-10 — Hide archived forms from HOD Form Management

The HOD Form Management list, summary counts, and subject filter now exclude forms associated with archived semesters, including legacy forms linked through sessions. This fixes archived forms still appearing as closed in the active form list; underlying records are retained. Verified with `python -m pytest -o addopts="" -r s tests/test_hod_archived_overview.py tests/test_recent_forms_filters.py tests/test_recent_forms_search_close.py tests/test_form_deadline_change.py` — 22 passed. No schema change.

## 2026-12-09 — Hide archived records from active HOD results

Archived forms and teachers are excluded from the Overview's Score Band and Feedback Results panels, their filters, HOD performance-result routes, HOD comparison pages/PDFs, and HOD teacher reports; direct result detail and bulk publish also reject archived forms. The separate archived feedback summary is no longer shown on HOD Import (2026-12-10 follow-up). Verified with `python -m pytest -o addopts="" -r s tests/test_hod_archived_overview.py tests/test_hod_band_downloads.py tests/test_hod_category_pdf.py tests/test_hod_hides_archived_terms.py tests/test_hod_timetable_scope.py tests/test_hod_feedback_second_and_results.py tests/test_comparison.py tests/test_dean_bulk_result_popup.py` — 54 passed, 1 skipped (`pdfplumber` unavailable). Shared teacher-report compatibility run: 45 passed, 16 skipped (`pdfplumber` unavailable), 1 failed in the unrelated `test_student_form_shows_marks_for_the_new_scale` template assertion. No schema change.

## 2026-12-09 — Archived summary on HOD Import page

The HOD dashboard is labeled **Overview** (not Active Data). The archived semester/category/faculty summary is embedded on the HOD Import page, with existing HOD scope and read-only behavior. The separate Archived Data page, route, and navigation item were removed; archived terms remain excluded from dashboard counts. No schema change. Focused verification: `python -m pytest -q tests/test_hod_archived_overview.py tests/test_hod_semester_import.py tests/test_hod_timetable_scope.py` — 25 passed. Browser and PostgreSQL checks were not performed. See `PHASE_HANDOFFS/HOD_ARCHIVED_DATA_HANDOFF.md`.

## 2026-12-09 — HOD active and archived data overview

The HOD navigation now separates Active Data from a read-only Archived Data page. Active dashboard counts and recent forms exclude archived terms. Archived counts remain available by feedback category, faculty, and semester, and the archive page links to the existing archived history reports. No schema change. Focused HOD tests passed (11); 33 lifecycle tests passed and five PostgreSQL-only cases were skipped. The unfiltered lifecycle suite still has one failure in the existing HOD/Dean history-scope test; see `PHASE_HANDOFFS/HOD_ARCHIVED_DATA_HANDOFF.md`.

## 2026-12-09 — Admin desktop theme

All 40 dedicated admin templates now mark their page heading. Forms, reports, people and academic pages link directly to related screens. The signed-in admin pages use the shared university typography, navigation, cards and tables. Chromium opened 24 admin destinations at 1440 px with a local SQLite database. All 17 tests in the admin login, recovery, student complaints and pagination checks passed.

**Last updated:** 2026-12-10

## 2026-12-08 — Quick Actions follow the dashboard department

With a department chosen and Apply clicked, Quick Actions open Subjects, Teachers, Students, Create form, Bulk create, Manage forms, Tracking, Results and Reports already narrowed to that department (`?branch_id=`). Subjects and Teachers gained a `branch_id` filter; Create form and Bulk create preselect the branch. Reset clears it. A Dean chosen without a department still narrows only the dashboard tiles and lists. Read-only, no schema change. Tests: `tests/test_admin_dashboard_filter.py` passes; the full suite already had failures and errors in this sandbox before the change.

## 2026-12-08 — Admin dashboard Dean and department filter

The Admin dashboard can be narrowed by Dean and department. Tiles, Recent forms and Awaiting publication follow the choice; Quick Actions and other pages do not. Read-only, no schema change.

## 2026-12-08 — Dean dashboard duplicate button

Removed the Suggestions to Management button from the Dean dashboard. The top navigation link remains. Template-only change.

## 2026-12-09 — Full-suite test repair and verification

The full SQLite suite completed with **1,256 passed, 247 skipped, 0 failed, and 0 errors** (1,503 collected; 992.03 seconds). Command, environment, verified causes of the previous failures, and skip categories are recorded in the [test baseline handoff](PHASE_HANDOFFS/TEST_BASELINE_HANDOFF.md).

The fixes align test helpers and fixtures with the current Microsoft sign-in flow, disabled teacher portal, Dean release/publication gates, and existing report/export output. Retired email-reminder and automatic-publish tests are explicitly skipped; active routes and authorization checks remain tested. `requirements-dev.txt` includes the `pypdf` dependency used by PDF tests. No production authentication, authorization, schema, or migration behavior changed. PostgreSQL and live external identity-provider/mail flows were not exercised in this SQLite run.

Follow-up test cleanup replaced the obsolete skipped cases in `tests/test_account_setup.py` with active recovery-role and routing tests. Focused regression command: `py -m pytest --tb=short tests\test_account_setup.py tests\test_admin_recovery.py tests\test_forgot_password_authenticator.py tests\test_disabled_sign_in.py tests\test_student_email_code_login.py tests\test_student_microsoft_login.py` — **109 passed, 2 skipped** in 126.29 seconds. The full suite was not rerun after this focused test-only update.

## 2026-12-09 — Dean request-mail log and form count check

Branch `dean-request-tracking`. Migration 42 adds `dean_request_mails`. Both Dean-to-HOD mail routes (`request_feedback_form`, `performance_bands_email_hod`) log one row per HOD. The request page has a Semester picker (non-archived terms only). Dean > Actions shows published forms / assignments per HOD, phase and type, with the missing list. Lab items are sessions marked Lab Available (keyed on the session, per CRITICAL_RULES); `lab_faculty_assignments` is still used elsewhere for display and setup counts, not by this check. A request with no current semester, or an archived one, is refused and nothing is mailed.

Tests: `tests/test_dean_request_tracking.py` (6 tests) passes on SQLite; its first 5 also passed on PostgreSQL 16 before the latest main was merged in. The full suite was compared only against the earlier main (a07857f): same 303 failures and 304 errors on both. Against the latest main the Dean test files show no new failures. Not checked in a browser. Deployment: run the app so migration 42 applies.

## 2026-12-07 — One-click logout

The navigation and error-page Logout buttons submit a CSRF-protected POST and return to the public landing page. Existing session revocation still applies. The confirmation page was removed, and GET /logout returns 405. No schema or deployment configuration changes.

A seeded HOD smoke check verified the header form, redirect, and session clearing. `python -m pytest -o addopts='-p no:cacheprovider' -q tests/test_student_microsoft_login.py tests/test_student_email_code_login.py` passed all 83 tests.

## 2026-12-07 — Report column selection order

Report previews and downloads follow checkbox selection order across score bands, Faculty Details, Excel Summary, and Suggestions to Management. See the [layout handoff](PHASE_HANDOFFS/BAND_EXCEL_SUMMARY_LAYOUT.md#column-selection-order-2026-12-07).

## 2026-12-07 — HOD Teacher Reports downloads

Removed the Suggestions to Management PDF and Excel buttons from the HOD Teacher Reports page. See the [teacher report handoff](PHASE_HANDOFFS/TEACHER_REPORT_HANDOFF.md#hod-suggestions-download-buttons-2026-12-07).

## 2026-12-07 — College email fallback

The student dialog offers Microsoft first and an independent six-digit email code as a fallback. The fallback uses the existing mail service and schema. It checks the current roster, preserves Microsoft bindings and requires a fresh code in the requesting browser. See the [sign-in handoff](PHASE_HANDOFFS/STUDENT_EMAIL_CODE_LOGIN_HANDOFF.md#email-otp-fallback).

## 2026-12-07 — Direct Microsoft sign-in

Students can establish their directory binding on first sign-in using the college's exclusive roll-based sign-in name. Microsoft Graph provisioning is optional. Schema 37 stores the binding. See the [student sign-in handoff](PHASE_HANDOFFS/STUDENT_EMAIL_CODE_LOGIN_HANDOFF.md#directory-provisioning).

## 2026-12-06 — Microsoft-only student sign-in

Schema 37 requires college directory provisioning before student sign-in, including reconciliation of earlier mailbox-created bindings. The student login and recovery callbacks now use the validated tenant and object IDs. Email-code login and trusted-cookie session creation have been retired. Existing feedback Authenticator and form rules continue to apply. See the [provisioning and rollout instructions](PHASE_HANDOFFS/STUDENT_EMAIL_CODE_LOGIN_HANDOFF.md#directory-provisioning) before deployment.

## 2026-12-06 — Student Microsoft sign-in security fixes

Local changes based on main `1991f1d` add migration 36, college mailbox proof for the first Microsoft link, immutable tenant/object identity checks, signed token validation, shared-IP lockout isolation and individual session revocation. The [student sign-in handoff](PHASE_HANDOFFS/STUDENT_EMAIL_CODE_LOGIN_HANDOFF.md) records the mocked tests and rollout requirements. Live Entra testing is pending.

## 2026-12-06 — Lifecycle concurrency on 8d62e41

PostgreSQL form-row locks now coordinate submissions, closure and archive summary calculation. Imports, term transitions and form writes share the lifecycle transaction lock. Required archive and restore audit events commit atomically with their state changes. Promotion/restore and import/archive synchronization address suspected races. The test procedure and transaction boundaries are in the [semester lifecycle handoff](PHASE_HANDOFFS/SEMESTER_LIFECYCLE_HANDOFF.md).

The lifecycle suite passed all 39 PostgreSQL cases and all 34 applicable SQLite cases. Five PostgreSQL concurrency cases skip on SQLite. The broader comparison found no new unresolved failures against 8d62e41. See the lifecycle handoff for baseline limitations.

## 2026-12-06 — Import integrity and PostgreSQL archive fixes

Verified against the changes based on main `c26fead`. Separate imports now check a student's existing timetable for the same year and semester. Validation includes all Second Faculty codes on lab rows. PostgreSQL archive lists and new audit entries now use the correct academic year and actor. Schema stays at v35.

The completed full SQLite rerun detected **zero new regressions** against `c26fead`. It recorded **742 passed, 263 pre-existing failures, 304 pre-existing errors and 55 skipped tests**. Every baseline test retained its previous outcome. Six new passing cases raised the pass count from 736 to 742.

The focused suite passed **47/47 on SQLite and 47/47 on PostgreSQL 17.11**. The admin workbook retry test was added after full-suite collection and passed separately on both backends. The 742 passes exclude that case. Each backend also completed 2,400 serial submissions across semesters 3–7 and a populated v34 → v35 upgrade. See the [semester handoff](PHASE_HANDOFFS/SEMESTER_LIFECYCLE_HANDOFF.md) for reproduction, coverage and pending work.

### Earlier project context
**Repository:** `manikantasai17746-arch/FEEBACK_ADITYAUNIVERSITY.IN`  
**Documentation branch:** `docs/ai-agent-knowledge-base`  
**Source baseline inspected:** GitHub `main` at `78c3cb9baa38b1e0168e9d4be2e63953e80216cd` (latest commit observed during preparation).

## 1. Current state

- 2026-12-02 (branch `faculty-directory-pdf-excel`, not merged, not pushed): HOD, Dean and Admin can download a department "Faculty Details" list (name, photo, designation, courses with times taught) as PDF and Excel (one sheet per department). Times taught = distinct (academic year, semester) terms in imported timetables. The photo import sheet also reads an optional Designation column. No migration. [Details and test results](PHASE_HANDOFFS/FACULTY_DIRECTORY_HANDOFF.md)

- 2026-12-01 (branch `summary-excel-column-selection`, not merged): the HOD / Dean Excel summary lets the user pick which columns to download. [Details and test results](PHASE_HANDOFFS/SUMMARY_EXCEL_HANDOFF.md)

- 2026-11-30 (branch `main` working tree, not committed, not deployed): the HOD Overview has a Department selector above the four tabs (Recent Forms, Pending submissions, Teachers by Score Band, Feedback Results). It lists only the HOD's own departments and narrows every tab and the banner counts; the Feedback Results "Branch" box was removed. No migration. [Handoff and test results](PHASE_HANDOFFS/HOD_DEPARTMENT_SELECTOR_HANDOFF.md)
- 2026-11-29 (branch `student-email-code-login`, not deployed, not pushed): after typing the college mail ID, students choose an e-mailed 6-digit code or Microsoft; the code screen has an unticked-by-default "Trust this device for 30 days". Migrations v30/v31 (additive; v31 repairs a missing trusted-device table on databases already stamped v30). [Handoff and test results](PHASE_HANDOFFS/STUDENT_EMAIL_CODE_LOGIN_HANDOFF.md)
- 2026-11-29 follow-up: students no longer have a Password menu or signed-in password-change route; Security lets them replace an authenticator after verifying its current app code. Lost-device recovery remains separate.
- 2026-11-29 recovery follow-up: student lost-device recovery now uses a backup code, college e-mail code, or Microsoft verification without requesting or changing a password. Staff recovery password requirements remain unchanged.

- 2026-11-28 (branch `teacher-report-pdf`, not deployed): per-teacher PDF report replaces HOD publishing. [Teacher report handoff](PHASE_HANDOFFS/TEACHER_REPORT_HANDOFF.md)

- HOD Pending submissions opens a teacher’s pending roll numbers in a scrollable dialog. [Browser checks and regression results](PHASE_HANDOFFS/PENDING_SEARCH_HANDOFF.md#pending-roll-number-dialog)

- On 2026-11-25 the HOD Overview semester and category filters began updating Teachers by Score Band in place. Desktop and mobile Chrome kept the page at the same scroll position. [Verification and deployment](PHASE_HANDOFFS/HOD_SCORE_BAND_FILTERS.md)

- A HOD or Dean changing a complaint's status creates an unread notification for the student who filed it. [Complaint notification verification](PHASE_HANDOFFS/STUDENT_COMPLAINTS_HANDOFF.md#status-updates-in-the-student-inbox)

- The student inbox displays unread notices. Marking one as read removes its row and updates the unread count. [Verification](PHASE_HANDOFFS/STUDENT_FEEDBACK_NOTIFICATIONS_HANDOFF.md#unread-only-inbox)

- Student forms now use a two-line comment box and a compact star rating on phones. [Verification](PHASE_HANDOFFS/STUDENT_FORM_CATEGORY_HANDOFF.md#compact-comment-section)

- The student form shows a square faculty photo or initials and a single row of smaller rating options. On phones the portrait now measures 64px in default text mode. [Layout checks and test results](PHASE_HANDOFFS/STUDENT_FORM_CATEGORY_HANDOFF.md#square-faculty-photo-and-single-row-ratings)

- On 2026-11-25 the student feedback form gained a shorter introduction and deadline. The teacher and subject appear above an expandable “Class details” section. [Verification and deployment](PHASE_HANDOFFS/STUDENT_FORM_CATEGORY_HANDOFF.md#shorter-student-form-introduction)

- On 2026-11-25, the mobile student dashboard began grouping pending forms by title. Each group shows its next deadline and expands to list the teachers, subjects, feedback types and individual deadlines. [Implementation and verification](PHASE_HANDOFFS/STUDENT_FORM_CATEGORY_HANDOFF.md#pending-feedback-grouped-by-title-on-phones)

  Phone layouts also keep the individual cards visible when an older page omits the grouped list. Two pending forms were checked in both layouts.

  Grouped cards on phones use an orange folded corner, orange left-edge marks and the sample answer sheet’s paper shadow. The summary reserves space for the Details control.

- On phones, available feedback-history categories share one row of equal-width links. Each lists its pending, submitted and closed counts. [History row verification](PHASE_HANDOFFS/STUDENT_FORM_CATEGORY_HANDOFF.md#mobile-feedback-history-row)

- Dean Performance now filters faculty cards, totals, score bands and follow-ups by feedback category (All, Main Faculty, Lab Faculty or Second Faculty).

- Phases 3, 4, and 5B have handoff/verification documentation in the repository.
- Phase 6 is in planning / Checkpoint 0 review. No Phase 6 application implementation was started in the inspected baseline.
- Invalid login submissions from the landing-page role modal now re-render the landing page, reopen the selected modal, preserve non-secret identifiers, and show all flashed messages in that modal. No schema change.
- Focused verification: `pytest -q tests/test_app.py -k 'invalid_landing_modal_login or admin_login_rejects_bad_credentials or admin_login_success'` — 7 passed.
- Teacher Assignment Setup now includes a read-only, teacher-scoped eligible-student preview with search and pagination beside each editable room field. It reads active `session_students` records only and does not change room, assignment, student, or feedback data.
- Preview verification: focused assignment setup tests — 4 passed; JavaScript syntax check passed. The browser UI module was not runnable in this environment because its Playwright/Chromium dependency was unavailable.
- HOD Pending submissions now has a client-side search box (emp ID, name, subject); see `docs/PHASE_HANDOFFS/PENDING_SEARCH_HANDOFF.md`. No schema change. Verified: `tests/test_pending_search.py` (2 passed) plus `test_pending_all_categories.py` and `test_recent_forms_search_close.py` pass; `test_deadline_and_pending.py::test_hod_forms_displays_saved_deadline` fails identically on untouched HEAD (pre-existing). Run with a stub for `pyotp`, which was not installable in the build sandbox; browser UI not run.
- HOD Form Management rows now have a "Change deadline" dialog with "This form only" (existing `/hod/forms/<id>/deadline` route) and "All Phase N forms" (new `/hod/forms/deadline-phase` route; draft/published only, closed untouched) and show the deadline as formatted local time; see `docs/PHASE_HANDOFFS/FORM_DEADLINE_CHANGE_HANDOFF.md`. No schema change. Verified: `tests/test_form_deadline_change.py` (6 passed); the previously failing `test_hod_forms_displays_saved_deadline` now passes; full run (excluding authenticator/lost-device/recovery tests, which need the real `pyotp`) shows no failure that is not also present on the previous HEAD. Browser UI not run.
- HOD My Actions rebuilt: stat cards, "Assigned to me by Dean" / "Raised by me for Dean" tabs, status chips, discussion thread, and a new "+ New action for Dean" form (`/hod/actions/new`; teacher/form optional and re-checked against the HOD's own departments, 403 otherwise). Buttons: Send reply, Start working (Open to In progress, Dean-assigned only), Mark as resolved (the Dean closes). Migration v29 is additive: `improvement_actions.raised_by_role`, `improvement_actions.closed_at` (`completed` with no `closed_at` = resolved, awaiting confirmation; existing completed rows are back-filled as closed), `improvement_action_log.kind`. Dean side: saving an action as `completed` closes it, a typed note is logged as a reply, `dean.action_update` is audited, and the Dean list marks HOD-raised actions. Every HOD reply/status change/raise is audited. No e-mail is sent to the Dean for HOD-raised actions (open decision). Verified: `tests/test_hod_raise_action.py` (14 passed); full suite 907 passed, 9 failed, same 9 failures as the previous HEAD (authenticator QR/lost-device/auto-publish tests; `pyotp` was stubbed because it could not be installed). Browser-checked at 1280px and 375px.
- Dean > Actions > Send feedback review requests: each row's "View result" now opens the existing Dean result popup (`dean.performance_result`) over the page instead of navigating to the full-page report. The link carries both `teacher_id` and `form_id` (`data-result-url`), so a Main/Lab/Second Faculty form of the same subject opens its own form; the `href` to `dean.performance_detail` stays as the no-JavaScript fallback. The dialog host moved into a shared partial (`_dean_result_dialog_host.html`, placed outside the review `<form>`), included by both Faculty Performance and this page, and both load `static/js/dean-performance.js`. Shared JS tweaks: focus returns to the clicked link with `preventScroll` (scroll position is kept), and only the latest click may open the popup. No schema, scoring or route change. Verified: `tests/test_dean_bulk_result_popup.py` (7 passed), `tests/test_dean_performance_interactions.py` (32 passed), plus a real-Chrome run at 1280x560 and 390x844 (84 checks: correct form per row incl. an ACTION OPEN row, draft letter/priority/due date/tick/scroll preserved, no POST or navigation, x/Close/Escape/Print, focus return, no-JS fallback, Faculty Performance popup unchanged). Full suite in this sandbox: 803 passed, 156 failed, 14 errors; all failures/errors are authenticator/login tests that need the real `pyotp`/`segno` (not installable here; `pyotp` was stubbed outside the repo) and the same set fails on the untouched code.
- Dean > Actions: each row now has a Delete button (confirm prompt) for any action in the Dean's departments, including actions a HOD raised. New `POST /dean/actions/<id>/delete` (`dean.action_delete`): same scope as Edit (403 outside the Dean's departments, 404 if missing), CSRF-protected, removes the action and its `improvement_action_log` rows, and writes a `dean.action_delete` audit entry. Permanent delete; no schema change. Verified: 5 new tests in `tests/test_dean_action_assignment.py`; `test_dean_action_assignment`, `test_hod_raise_action`, `test_dean_bulk_result_popup` and `test_dean_performance_interactions` all pass (65); real-Chrome check of the button, cancel and confirm.
- The documentation branch was created from the observed `main` commit. Before merging, check whether `main` has advanced.

## 2. Completed phase evidence

### Phase 3 — Teacher Assignment Setup
Source: `PHASE_3_HANDOFF.md`.
- Teacher setup wizard for subjects/sections, room configuration, lab availability, review/save.
- Reuses `teacher_subject_settings`; migration v21 adds `lab_status` and index.
- No-Lab guard prevents setting No Lab while a confirmed lab-faculty assignment exists.
- Handoff reports 51 service tests and 5 browser/UI tests passed in that phase.
- Historical full-suite comparison: untouched ZIP 187 passed, 11 failed, 12 errors; modified tree 243 passed, 11 failed, 12 errors, with same failing/erroring set.

### Phase 4 — Second Faculty Assignment
Source: `feedback_system/PHASE_4_HANDOFF.md`.
- Audited and extended existing Second Faculty module.
- Assignment is per session and identified by assignment row ID.
- Assignment/replacement requires Lab Available; No Lab or unconfigured lab blocks assignment.
- Soft removal preserves assignment history.
- Handoff reports 52 unittest tests passed and a Chromium smoke check at 1280px and 375px.
- Handoff says pytest/full suite and several HOD/Admin/UI checks were not run in that phase.

### Phase 5B — Feedback categories and safety verification
Source: `feedback_system/PHASE_5B_VERIFICATION_REPORT.md`.
- Verifies Main, Second, and Lab ownership and availability matrix.
- Uses shared category scope/eligibility and publication snapshot.
- Reports 12 Phase 5B verification tests and 52 Phase 4 tests passed.
- Follow-up safety fixes add 9 regression tests, fix comment-order correlation, and prevent legacy status routes from moving submitted category forms back to draft.
- No migration was added in the Phase 5B safety follow-up; report says schema v23/v24 were untouched.
- Full pytest suite, PostgreSQL concurrency, and some browser checks remained pending in that report.

## 3. Verified test baseline + Module A (2026-11-13)

| Command | Result |
|---|---|
| Full pytest after baseline test fixes | **334 passed, 1 skipped, 0 failed, 0 errors** |
| `tests/test_hod_feedback_main.py` | **7 passed** |

Baseline fixes were tests-only (password-change gate, HOD onboarding seed, shared-DB pollution, v21 assertion, tile text). Module A adds HOD Main Faculty Feedback (`hod_feedback` blueprint). Schema remains **v24**.

Handoffs: `docs/PHASE_HANDOFFS/TEST_BASELINE_HANDOFF.md`, `docs/PHASE_HANDOFFS/MODULE_A_MAIN_FEEDBACK_HANDOFF.md`.

## 3c. Module C — Lab Feedback + HOD nav (2026-11-13)

- Lab module on `hod_feedback` blueprint; only Lab Available sessions.
- HOD nav redesign + Overview category counts.
- Tests: `test_hod_feedback_lab.py` 8 passed. Schema v24.
- Handoff: `docs/PHASE_HANDOFFS/MODULE_C_LAB_AND_NAV_HANDOFF.md`.

## 3d. Module B + Results tabs (2026-11-13)

- Second Faculty HOD module; results tabs Main/Second/Lab; completion & scoring via scoring.py.
- Tests: test_hod_feedback_second_and_results.py 8 passed.
- Handoff: docs/PHASE_HANDOFFS/MODULE_B_RESULTS_HANDOFF.md

## 3e. Category PDF reports (2026-11-13)

- Per-category HOD PDF downloads at `/hod/results/{main,second,lab}.pdf`.
- Reuses reports.py; filters match results UI; HOD scope only.
- Tests: test_hod_category_pdf.py 5 passed.
 
## 3f. Latest reported test baseline from earlier Phase 6 planning notes

The latest Checkpoint 0 inspection report supplied during planning reports:

| Test command | Reported result |
|---|---|
| Phase 5B verification + Phase 5B safety fixes + Second Faculty Phase 4 unittest modules | 73 tests, OK |
| Full pytest suite | 315 passed, 12 failed, 12 errors |

The Checkpoint 0 report says 12 failures/errors appear around login requests returning 302 where tests expect 200/403, including `test_app.py`, `test_multi_round.py`, `test_teacher_scoping.py`, `test_hod_dean_second_faculty.py`, and `test_photos_phase1.py`. It suspects first-login/onboarding redirects but explicitly has **not confirmed the root cause**.

It also reports a stale assertion in `test_assignment_setup_phase3.py::test_migration_v21…`: the test expects schema version 21 while current schema is reported as v24.

These results are reported, not independently rerun as part of this documentation task. Do not call the failures harmless. Re-run and investigate before claiming a current baseline.

## 3f. Final verification (2026-11-13)

- Full suite re-run after Overview assertion fix (accepts "Overview" on HOD home).
- Behavioral checks: same person main+second, multi-assignment second employee,
  main submission does not touch second, duplicate prevention, role gates, anonymity view.
- Migration on populated DB copy: v24 → v24, **no data loss**.
- Browser: HOD login rendered at mobile (~375) and desktop (~1280); module routes
  verified HTTP 200 under HOD session in earlier run (server-side).
- Deployment: docs/DEPLOYMENT.md

## 3g. Student Authenticator (TOTP) — Checkpoint 1 (schema and crypto core)

- Status: implemented in working copy; awaiting user's local `pytest` run and approval for Checkpoint 2.
- Schema: migration **v25** (additive): `student_authenticators`, `student_backup_codes`, `feedback_forms.auth_required` (default 0; existing forms backfilled to 0).
- Code: `feedback_system/authenticator.py` (service only), `services.save_form` rule (new forms ON, explicit OFF allowed, lock once non-draft).
- Tests: `tests/test_authenticator_core.py`, 47 cases. Sandbox harness result: 47 passed (stand-in pytest/pyotp; see handoff §8). Full suite and PostgreSQL not run here.
- Migration 17 is present; an earlier "missing v17" report was incorrect.
- Handoff: `docs/PHASE_HANDOFFS/AUTHENTICATOR_CP1_HANDOFF.md`.

## 3h. Authenticator recovery — all-roles upgrade, Checkpoint 1 (service layer) — 2026-11-17

- Status: service layer done and tested; **documentation complete; Checkpoint 2 not started and awaiting explicit approval.**
- Scope: `feedback_system/authenticator.py` and `feedback_system/mailer.py` only, plus `tests/test_authenticator_recovery_cp1.py`. No routes, templates, schema (still v25) or data changes. Nothing is user-visible yet.
- Added: backup-code count and regeneration, recovery verifier under its own `otpreset:` rate-limit key, lost-device reset, `security_notice` e-mails (5 events, no secrets).
- Rule verified and tested: a normal password reset (TOTP or backup code) never removes or disables the authenticator; only lost-device recovery and the admin reset do.
- Tests (2026-11-17, review sandbox, real pyotp, SQLite): `pytest tests/test_authenticator_recovery_cp1.py tests/test_authenticator_core.py tests/test_authenticator_notices_stepe.py tests/test_authenticator_setup_stepb.py` — 119 passed. Earlier session reported full suite 633 passed excluding `tests/test_student_default_password.py` (cannot import: `TEST_STUDENT_PASSWORD` missing from `tests/helpers.py`; pre-existing, unfixed); not re-run for this documentation step. PostgreSQL not run.
- Pending / not implemented: session invalidation after reset and its v26 migration (not written, not approved; schema is v25); the Admin lost-authenticator recovery script (procedure documented only).
- Open decisions: email fallback for users with no authenticator, rollout/enforcement timing, fixing the admin reset-password route that does not restrict target role (outside this scope).
- Guide: `docs/AUTHENTICATOR_RECOVERY.md`. Handoff: `docs/PHASE_HANDOFFS/AUTHENTICATOR_CP1_HANDOFF.md` §15.

## 3i. Authenticator all-roles upgrade, Checkpoint 2 (enrollment) — 2026-11-18

- Status: implemented and tested; **Checkpoint 3 not started, awaiting explicit approval.** No migration (schema v25).
- Added: enrollment for Student/Teacher/HOD/Dean/Admin with password re-entry (students keep the e-mailed code), QR setup, one-time backup codes, `/account/security`, per-role enforcement with grace dates (`AUTHENTICATOR_ENFORCE_ROLES`, `AUTHENTICATOR_GRACE_UNTIL`). Default enforcement is students only (unchanged). Admin enforcement is disabled until Admin recovery exists.
- Tests (2026-11-18, SQLite, real pyotp/segno): full suite excluding `tests/test_student_default_password.py` — 675 passed (633 + 42 new); that module still cannot be imported (pre-existing). Two Step B/E test files were updated for the new password step. PostgreSQL not run.
- Still pending / not implemented: session invalidation and migration v26 (not written, not approved); Admin lost-authenticator recovery script; password recovery and lost-device recovery (Checkpoint 3); admin reset for teacher/HOD/Dean (Checkpoint 4).
- Handoff: `docs/PHASE_HANDOFFS/AUTHENTICATOR_CP1_HANDOFF.md` §16.

## 3j. Authenticator all-roles upgrade, Checkpoint 3 (lost-device recovery) — 2026-11-18

- Status: implemented and tested; **Checkpoint 4 not started, awaiting explicit approval.** No migration (schema v25). Normal password reset unchanged.
- Added: `/lost-phone` for Student/Teacher/HOD/Dean (ID + current password + one backup code); Admin recovery by verifying both registered recovery e-mails (`/admin/lost-authenticator`); atomic once-only removal of the authenticator and all backup codes; forced re-enrollment at next sign-in for every role (marker = `pending` row with `enrolled_at` set); per-account and per-IP limits; audit entries; `lost_device_reset` e-mails.
- Tests (2026-11-18, temporary SQLite database, real pyotp/segno): `pytest tests --ignore=tests/test_student_default_password.py` — **714 passed** (675 + 39 new), exit code 0, in a second full run. The first full run had one failure, `tests/test_assignment_setup_ui.py::test_t32_loading_error_and_success_states`: a timing-dependent browser test that also fails about 1 run in 14 on the untouched original zip, and passed on re-run (alone and with its whole file). Unrelated to this work, not fixed. `tests/test_student_default_password.py` still cannot be imported (`TEST_STUDENT_PASSWORD` missing; pre-existing).
- Pending / not implemented: session invalidation and migration v26 (not written, not approved; schema is v25); Admin enforcement (`ADMIN_ENFORCEMENT_ALLOWED=False`, owner decision); authenticator-based password reset; admin reset of teacher/HOD/Dean authenticators (Checkpoint 4). PostgreSQL and a live mail server not tested.
- Handoff: `docs/PHASE_HANDOFFS/AUTHENTICATOR_CP1_HANDOFF.md` §17.

## 3k. Forgot password with authenticator, Checkpoint A (2026-11-19)

Owner decisions: authenticator code first, then backup code, then (Checkpoint B, not built yet) a college-mailbox proof to reset a lost authenticator; roles = Student, Teacher, HOD, Dean (not admin); mailbox proof = Microsoft sign-in first, emailed code as fallback.

**Done (Checkpoint A):** `/forgot-password` and `/forgot-password/reset` (`auth.py`, `_check_reset_code`). An account with an ACTIVE authenticator resets its password with an app code or an unused backup code; no email is sent and the authenticator and other codes stay (uses `verify_recovery_code`, key `otpreset:<id>`, replay-safe). Accounts without one keep the emailed 6-digit code. Same page and message for unknown, enrolled and not-enrolled IDs; one error message for every failure including lockout. HOD and Dean added to the page and "Forgot password?" links added to their login pages. Admin unchanged.
**Tests:** `tests/test_forgot_password_authenticator.py` (new); `test_normal_password_reset_keeps_the_authenticator` in `test_authenticator_lost_device_cp3.py` rewritten (it expected an emailed code for an enrolled student). Full suite: 742 passed.
**Not done (Checkpoint B):** no phone and no backup codes, using Microsoft sign-in or emailed code to remove the authenticator, then new password, new QR, confirm code, new backup codes. This reverses the Checkpoint 1 rule "never email alone as an authenticator reset" for non-admin roles; needs the owner's approval of the design first.
**Deploy:** no migration, no new environment variable.

## 3l. Lost-device recovery, Checkpoint B1: recovery lock engine (2026-11-19)

Engine only; no route uses it yet (B2 wires the new e-mail-code flow and the existing `/lost-phone` page, B3 adds Microsoft/Google, B4 docs and regression).
**Done:** `feedback_system/recovery_lock.py`. 5 wrong recovery codes within 15 minutes lock lost-device recovery for 2 hours (`reclock:<id>` in `login_attempts`), auto-unlock by time. Student/Teacher/HOD/Dean only; every function is a no-op for Admin. Separate keys, so sign-in, the sign-in authenticator check and forgot-password (Checkpoint A) are never blocked. Audit: `user.recovery_locked` (at the 5th wrong code), `user.recovery_blocked` (first refused attempt of a lock), `user.recovery_unlocked` (written lazily on the next attempt after expiry, with the expiry time; there is no background job). IP caps `recstart-ip` (10/15 min) and `reccode-ip` (15/h); per-account e-mail cap `recmail` (3/h).
**Settings (all optional):** `RECOVERY_MAX_ATTEMPTS=5`, `RECOVERY_LOCK_SECONDS=7200`, `RECOVERY_FAILURE_WINDOW_SECONDS=900`, `RECOVERY_IP_START_MAX=10`, `RECOVERY_IP_CODE_MAX=15`, `RECOVERY_MAIL_MAX=3`.
**Known trade-off:** someone who knows an ID can lock that account's lost-device recovery for 2 hours (never its login); per-IP caps limit this.
**Tests:** `tests/test_recovery_lock_b1.py`. **Deploy:** no migration; settings optional.

## 3m. Lost-device recovery, Checkpoint B2: no phone and no backup codes, e-mailed code (2026-11-19)

**Done:** `/lost-phone/no-codes` and `/lost-phone/no-codes/verify` in `lost_device.py` for Student, Teacher, HOD, Dean (Admin excluded and unchanged). An e-mailed 6-digit code goes to the confirmed address only if the account exists, has an ACTIVE authenticator, is not recovery-locked and is under the 3-per-hour mail cap; the browser sees the same page either way. Code + new password in one submit; on the right code the authenticator and all backup codes are removed atomically (`apply_lost_device_reset`), the password is changed, a notice e-mail is sent (`lost_device_reset_mailbox`), and the next sign-in is forced into authenticator setup, which asks for the confirming code and issues 10 new backup codes. Wrong e-mailed codes count toward the 2-hour recovery lock (B1). The existing `/lost-phone` backup-code page now also uses the lock and the per-IP code limit (wrong passwords there do not count toward the 2-hour lock). Checkpoint A files are unchanged. Admin recovery is unchanged.
**Tests:** `tests/test_lost_device_mailbox_b2.py` (new); `test_recovery_lock_b1.py` updated (only `lost_device.py` may use the lock). **Deploy:** no migration, no new environment variable. **Next:** B3 Microsoft/Google sign-in recovery.

## 3n. Dean UI redesign (2026-11-22) — status: implemented through checkpoint 4, review pending

Dean pages use the new theme (`static/css/dean-theme.css`) and nav (`base.html`, Dean branch). Student Complaints is in the nav on all eight pages (desktop and the mobile menu); the dashboard shortcut, text-size controls, theme toggle, Profile, Security and Logout are kept. No schema change, no new dependency. Details, tests and limits: `docs/PHASE_HANDOFFS/DEAN_UI_HANDOFF.md`.

- HOD scoping is now timetable-aware (`dean._hod_owns`): two HODs in one department and semester see only their own teachers on Performance, the score bands and the HOD name on each card; the Dean's bulk "review request" assigns the action to the owning HOD (it previously chose the first HOD of the department). The scoring rows now also carry `timetable_id` (additive).
- Dashboard and Publication list one row per (department, HOD); View opens `dean.performance?branch_id=&hod_id=#teachers`. Performance has the `#teachers` anchor and a filtered-view banner.
- Secondary pages: sub-navigation and tables no longer widen the page at 390px.
- Result popup, Mail teacher dialog, "Email HOD about ticked teachers", optional improvement actions from both mail flows and the print/PDF fix are implemented on the Performance band page (`dean.performance_result`, `dean.performance_bands_send`, `dean.performance_bands_email_hod`, `static/js/dean-performance.js`, `_dean_result_dialog.html`). Teacher mails, HOD assignment notices and HOD review mails are counted separately.
- Checkpoint 4 (2026-11-22, rebuilt from the previous agent's notes because its checkpoint-4 source was never attached): when an action is created but its HOD's assignment e-mail fails, `performance_bands_send` now returns `hod_notify_failed` and a warning (level `warning`); the action is kept. New `scripts/dean_ui_harness.py` (Chromium + recording mail transport + A4 PDF inspection) and pytest test `test_hod_assignment_notice_failure_is_warned_not_hidden`.
- Tests (2026-11-22, Python 3.12.3, **real pytest 9.2.0**, real pyotp/segno/psycopg/pglast, Flask 3.1.3; command `python -m pytest -p no:cacheprovider -rfE --junitxml=...` from the repository root, untouched baseline and working tree run separately):
  - `tests/test_dean_hod_scope.py` 18 passed; `tests/test_dean_performance_interactions.py` 31 passed (both new, synthetic data, no workbook).
  - Browser/print harness: 52/52 (26 at 1280 px, 26 at 390 px). Negative controls: on the checkpoint-3 `dean.py` it scores 50/52 (only the HOD-notice warning check fails at both widths); on a print CSS that hides `<main>` (my reconstruction of the old rule, not the original) the PDF has 0 characters and the PDF checks fail.
  - Full suite, untouched baseline: 165 failed, 456 passed, 34 skipped, 261 errors (916 tests). Working tree: 165 failed, 505 passed, 34 skipped, 261 errors (965 tests). The failing/erroring test IDs are **identical** (426, same failure/error type per test); the 49 additional tests exist only in the working tree and all pass. Cause of the shared failures: the supplied source has no operational timetable workbook, so fixtures that need imported students/class sessions find nothing (`TypeError: 'NoneType' object is not subscriptable`, `RuntimeError: No class_sessions in test DB; AUTO_IMPORT required`, etc.). Those tests are **unverified**, not passing.
  - Correction: the earlier note "427 failing (166 F + 261 E)" was not reproduced; this environment gives 426 (165 F + 261 E) on both trees. The one-test difference is unexplained and was not investigated; the baseline and working-tree sets match each other either way.
- Not verified: anything needing real imported timetables (`test_dean_action_assignment` - 6 failures that also fail on the untouched baseline, `test_hod_timetable_scope`, `test_student_portal_theme`, authenticator/photo suites), PostgreSQL, real e-mail delivery (mailer replaced by a recording transport), a real OS print dialog (`window.print` is stubbed; the PDF is produced with Chromium `page.pdf()` after the real button adds `rd-printing`).
- Open decision, not applied: dark mode, the Send button and the active comment-filter pill (white on `#3B82D6`) measure 3.93:1, below WCAG AA 4.5:1. Candidate CSS is in the Dean UI handoff.

## 3o. Semester lifecycle and archive (2026-12-06) — schema v35

Semester archive/restore per department term, safe repeatable import with rollback, and HOD/Dean semester history. A term with no `semester_lifecycle` row is active. Verified: `tests/test_semester_lifecycle.py` 26 passed; full suite identical to pristine (267 failed / 304 errors in both, caused by the missing timetable workbook). Open decision: `ENFORCE_ARCHIVE_BEFORE_PROMOTION` (default off). Details, limitations and operating steps: `docs/PHASE_HANDOFFS/SEMESTER_LIFECYCLE_HANDOFF.md`.

## 4. Phase 6 — planned, not implemented

Proposed modules:
1. Main Faculty Feedback.
2. Second Faculty Feedback.
3. Lab Feedback.
4. Overview/statistics and HOD navigation.
5. Regression tests and handoff.

Proposed checkpoints:
- Checkpoint 0: inspection and plan only.
- Checkpoint 1: Main Faculty module.
- Checkpoint 2: Second Faculty module.
- Checkpoint 3: Lab module.
- Checkpoint 4: overview and navigation.
- Checkpoint 5: regression tests and handoff.

The Phase 6 Checkpoint 0 report says no source files were changed. It proposed a new `feedback_system/hod_feedback.py` blueprint, templates, scoped CSS, CSP-safe JS, and tests. These are proposals, not implemented functionality.

### Decisions recorded in the Phase 6 planning discussion

- Make Main form conflict behavior consistent across new and legacy creation paths; inspect compatibility before changing.
- Backward-compatible optional `phase=None` support in `category_forms.create_form` was recommended so Phase 1/2 are stored and validated; inspect and verify before implementation.
- Reuse the existing HOD question-set system; do not silently bypass the rule that questions come from question sets.
- Deadline field is optional.
- New Phase 6 pages are HOD-only; preserve existing Admin functionality.
- HOD eligibility preview may show eligible student names/rolls only in the authorized preview; never associate identities with anonymous answers.
- Test SQLite concurrency; document PostgreSQL concurrency if untested.
- Treat 315/12/12 as a temporary reported baseline; preserve 315 passes, add no failures/errors, and investigate login redirects rather than assuming they are test-harness-only.
- Read Phase 3 and Phase 4 handoffs fully and relevant Phase 5 docs before coding.

**Approval gate:** Do not begin Checkpoint 1 until outstanding handoff review and baseline verification are complete and the user explicitly approves Checkpoint 1. Do not start later checkpoints without separate approval.

## 5. Known unresolved items

- Root cause of login/onboarding-related pytest failures/errors is unconfirmed.
- Stale migration-v21 test assertion needs a deliberate test-maintenance decision.
- PostgreSQL concurrency behavior has not been established by the cited Phase 5B report.
- Some historical phase reports record tests that could not be run in their original environments.
- A standalone Phase 5A handoff was not found at the expected path during repository inspection; Phase 5A details are also described in Phase 5B verification and current source.

## 6. How to update this file

After each approved checkpoint/phase, update actual commit/branch, implemented files/routes/schema changes, exact tests and results, known failures and confirmed/unconfirmed causes, migration/deployment notes, approvals, and next checkpoint. Never replace an old test result without recording command, environment, and date.

## Authenticator and feedback code (C1.1 to Final)

Completed, each as a separate patch with focused tests:

- C1 / C1.1 / C1.2: encrypted TOTP secrets, replay protection, backup codes, atomic lockout counter, H1/H2/M1/M3 fixes.
- C1.1 default password: detection from the stored hash; students are not forced to change the shared default. **2026-11-29 follow-up:** student password changes through the signed-in menu/route are disabled; the Security page offers authenticator replacement after current-code verification.
- Step A: a confirmed student e-mail is locked; only an administrator can clear it.
- Step B: authenticator setup after the e-mail step, proved by a code e-mailed to the registered address; secret shown only with that proof, never stored in the session.
- Step C: the authenticator code is required before a form marked "Authentication Required" can be opened or submitted; verified for the login session only.
- Step D: the choice is on the admin builder, the admin bulk screen, the HOD builder and the HOD category screens; default ON; locked once published.
- Step E: administrator reset of a student's authenticator; e-mail notices when an app is set up or reset (no secret or code in any notice).
- Final: decode errors fail closed; digest-keyed cipher cache; concurrent first-time enrollment; missing-key warning; default-on tests for bulk creation, `create_forms_for_session`, and the legacy HOD save.

Known limits (not yet closed):

- A student still on the shared default can be taken over by anyone who knows it (the change is now optional, by decision). The college-email rule, the Microsoft tenant check and the authenticator reduce this; they do not remove it.
- Pending setups never expire (needs a migration).
- Admins can clear a student's e-mail but not a teacher's.
- Verified state lasts for the login session (logout, a new login, 30 minutes idle, or 8 hours).

Verification status: each patch was applied to a clean repository with `git apply` and checked with `git diff --check`. The sandbox runner does not run pytest, so the full suite must be run on the developer's machine. PostgreSQL migration execution is not verified.

## Student sign-in flow (current)

1. Students sign in with Microsoft or an e-mailed code (see the newer sign-in section below). Legacy password login remains available. No forced password change; students cannot change passwords from the signed-in Password page.
2. First login, no e-mail on file: **Continue with Microsoft** (students never see Google). The Microsoft account must equal `<roll in lower case>@STUDENT_EMAIL_DOMAIN` (default `adityauniversity.in`), e.g. `26b21cs073@adityauniversity.in`. Microsoft for students only works when `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET` and a tenant GUID in `MICROSOFT_TENANT_ID` are set.
3. **Try another way**: a box for the college e-mail only (same `<roll>@domain` rule); a 6-digit code is sent to it.
4. After either proof, the authenticator QR code is shown straight away (no second code, no password prompt). A student who already has the college e-mail on file can use Continue with Microsoft instead of the e-mailed code.
5. Admin keeps two recovery e-mails; student, teacher, HOD and Dean have one e-mail. Teachers keep Google and Microsoft.

Set `STUDENT_EMAIL_DOMAIN=` (empty) to switch the college-email rule off.

## Student portal restyle and ordering (2026-11-20)

On 2026-11-25 the student theme gained smaller headings, dashboard counters and reading text at widths up to 560px. Browser measurements and test results are in the [student form handoff](PHASE_HANDOFFS/STUDENT_FORM_CATEGORY_HANDOFF.md#mobile-typography-2026-11-25).

The mobile dashboard also displays Pending, Submitted and Closed in a single three-column row.

At phone widths each entry under Waiting for your feedback displays its form title, such as Phase 1. Available titles open the form. Locked titles follow the existing submission order. Wider screens retain the detailed pending card.

The student Change password page previously used compact field spacing, headings and safety tips at widths up to 560px. Since 2026-11-29, its student menu entry is removed and direct requests redirect to Security; the [student UI handoff](PHASE_HANDOFFS/STUDENT_FORM_CATEGORY_HANDOFF.md#compact-change-password-page) is historical.

The My Feedback header now uses a 20px title, 13px introduction and 12px student details at the default mobile text setting. Roll and year share the first row, the department spans the middle row, and timetable and academic year share the last row.

Verified changes (branch `teacher-ui-landing-style`):
- `static/css/student-theme.css` (new, loaded only for role `student` in `base.html`, every rule scoped to `body.role-student`). Same fonts, sizes, weights and tokens as `teacher-theme.css`; light and dark via the existing `html.dark-mode` switch. Covers My Feedback, the feedback form, Notifications, Change password and the email / authenticator / backup-code setup pages.
- `base.html`: student nav gets `active` states and the sun/moon theme toggle.
- `student_dashboard.html`: page head with eyebrow and info chips. Stat-tile markup is unchanged.
- `student_notifications.html`: rewritten to extend `base.html`. It previously extended a template (`student_base.html`) that does not exist in the repo, so the page could not render.
- Students see one neutral "Waiting for your feedback" list (no Main/Lab/Second labels). By the owner's decision, the "Your feedback history" section below it does have Main / Lab / Second tabs (`?cat=`), so history shows the category. Lab and Second forms stay locked until the earlier form of the same session is submitted (`services.feedback_locked`, enforced in `student.view_form` and `services.submit_feedback`). A missed form that has closed does not block later ones.
- Tests: `tests/test_student_portal_theme.py` (new) and `tests/test_hod_feedback_lab.py::test_lab_submission_does_not_complete_main` updated for the order rule.

Limitations: the full suite was run with stand-in `pyotp`/`segno` modules because package installs were unavailable; 3 authenticator tests fail identically with and without these changes. The authenticator QR and backup-code pages were not screenshotted (they reuse the same scoped classes).

## Recovery pages, setup redirect and loading screen (2026-11-20)

- `static/css/recovery-theme.css` (new): restyles the signed-out forgot-password, reset-password, lost-phone and admin recovery pages (body class `recovery`, same fonts/sizes/tokens as the teacher and student themes). Templates only add the stylesheet link and body class; forms and routes are unchanged.
- `auth.render_backup_codes`: after a student finishes authenticator setup (`reason == 'enrolled'`) the "I have saved my codes" button goes to My Feedback; other roles and later regenerations still go to Account security. The codes are still shown exactly once.
- `static/js/loader.js` + `static/css/loader.css` (new): a spinner screen shown while a student or signed-out page is loading after a link click or form submit. It waits 120 ms (no flash on fast pages), never stays more than 12 s, and is hidden on back/forward. Loaded only for students and signed-out pages.
- Tests: `tests/test_student_portal_theme.py`.

## Star rating on student comments
- A student who writes a comment (text answer) must also give 1-5 stars for it; blank comments need no stars.
- Stored as `comment_stars` on `feedback_responses` and legacy `answers` (migration 26; view `anonymous_answers` now also exposes it). No student id is stored with it.
- Not done yet: showing stars / grouping comments (Positive, Neutral, Needs improvement) for HOD and Dean.

## Landing-page logo animation (2026-11-20)

The public landing header, headline, sign-in area and sample answer card now use smaller type and tighter spacing on phones up to 560px wide. See the [mobile landing layout handoff](PHASE_HANDOFFS/LANDING_LOGO_HANDOFF.md#compact-mobile-landing-layout).

The same phone breakpoint now compacts the submission steps, privacy rules, role picker and contact footer. Their section headings use 22px type and their descriptions use 14px at the default browser text size.

The mobile sample receipt reserves a slot beside its text for the smaller stamp. The statistics banner sizes to its content with an 80px logo and an 18px headline at the default text setting.

The public feedback statistics banner displays the approved gold Aditya University logo to the left of the live counts on desktop and above them on phones. The entrance starts when the logo scrolls into view. The [landing-page logo handoff](PHASE_HANDOFFS/LANDING_LOGO_HANDOFF.md) records verification and deployment details.

## Shared sign-in and rotating portal loader (2026-11-20)

The role sign-in URLs render the landing-page form for the requested role. The new loader uses the rotating university logo in the Student, Teacher, HOD, and Dean portals and on signed-out pages. See the [sign-in and loader handoff](PHASE_HANDOFFS/LANDING_LOGO_HANDOFF.md#shared-sign-in-and-rotating-loader).

## Faculty photos on student feedback forms (2026-11-20)

The teacher verification card uses the shared employee photo service for uploaded photos and bundled portraits. Photos display in a square frame, with an initials badge when a portrait is unavailable. See the [faculty photo handoff](PHASE_HANDOFFS/STUDENT_FORM_PHOTO_HANDOFF.md).

## Category headings on student feedback forms (2026-11-20)

An open student form identifies itself as Main Faculty Feedback, Lab Feedback, or Second Faculty Feedback above the faculty name. See the [category heading handoff](PHASE_HANDOFFS/STUDENT_FORM_CATEGORY_HANDOFF.md).

## Loading between student feedback forms (2026-11-20)

Submitting feedback keeps the university loader active through the navigation to the next form. The arriving form displays the loader until it finishes loading. See the [loader handoff](PHASE_HANDOFFS/LANDING_LOGO_HANDOFF.md#loading-between-student-feedback-forms).

## Student feedback notifications (2026-11-20)

On 2026-11-25 the phone inbox gained compact, expandable titles. Students can tap a title to see the message, deadline, time and available actions. See the [mobile inbox verification](PHASE_HANDOFFS/STUDENT_FEEDBACK_NOTIFICATIONS_HANDOFF.md#mobile-inbox-density).

Publishing Main Faculty, Lab, or Second Faculty feedback records notices for eligible students. My Feedback and Notifications check for outstanding forms during their final 24 hours and record one reminder per form. See the [notification handoff](PHASE_HANDOFFS/STUDENT_FEEDBACK_NOTIFICATIONS_HANDOFF.md).

## Student Complaints (2026-11-21)

My Feedback offers an optional college issue report after the student completes their eligible published forms. HODs review their departments' complaints, and Deans review complaints across departments. Both can update statuses. See the [Student Complaints handoff](PHASE_HANDOFFS/STUDENT_COMPLAINTS_HANDOFF.md).

## Review and delete imported timetables (2026-11-21)

Admin → Import now lists every imported workbook (file, semester, academic year, import time and what that semester currently holds). **Delete…** removes the imported timetables, class sessions, enrollments, eligibility rows and legacy assignments for that semester + academic year, forgets the file record so a corrected workbook can be imported again, and removes student/teacher accounts that nothing else references. It reuses the HOD/Dean deletion safeguard: a 6-digit code is e-mailed to `DELETE_OTP_EMAIL` (10-minute expiry, 5 attempts) and must be entered on a confirmation page.

Decisions and limits:
- Imports are not tagged per file, so deletion is scoped to semester + academic year; if several files were imported for the same pair, all are removed together (the list warns about this).
- An import is **locked** (no code is sent, deletion is refused) while feedback forms (including archived), submissions, responses, published results, second-faculty/lab assignments, teacher room settings, HOD allocations or complaints depend on it. The check is repeated when the code is submitted.
- No schema change. Accounts are only deleted if absent from `import_data.USER_REFERENCES`; `tests/test_import_delete.py` fails if a new table references `users.id` and is not listed.
- Verified: `tests/test_import_delete.py` (8 tests, pass). Full suite compared against the original zip in an environment lacking `pyotp`, `segno` and `psycopg`: no new failures (authenticator/QR tests fail identically before and after; one browser UI test is flaky in both). PostgreSQL was not exercised; the SQL is portable but untested there.

## First-login order for Teacher / HOD / Dean (2026-11-21)

One-time setup now runs **photo → new password → confirm e-mail → authenticator app → Teacher Assignment Setup (teachers only)**; HOD/Dean use their existing onboarding page as the e-mail step and have no Assignment Setup. `users.first_login_complete` now means "photo step done" for all three roles; HOD/Dean who already finished onboarding are treated as photo-done. Every step page refuses to be opened ahead of an earlier pending step. The authenticator step appears only for roles in `AUTHENTICATOR_ENFORCE_ROLES` (default: students only). No schema change. See the [First-login order handoff](PHASE_HANDOFFS/FIRST_LOGIN_ORDER_HANDOFF.md).

- Tests (SQLite, real pyotp/segno, branch `feature/first-login-order`): `tests/test_first_login_phase2.py` 20 passed, `tests/test_account_setup.py` 10 passed. Full run `pytest tests --ignore=tests/test_student_default_password.py`: 855 passed, 3 failed, identical on untouched `main` (`test_authenticator_lost_device_cp3.py::test_every_failure_looks_the_same_to_the_browser[teacher]`, `test_deadline_and_pending.py::test_hod_forms_displays_saved_deadline`, `test_lost_device_sso_b3.py::test_start_page_shows_buttons_only_when_available`); not caused by this change and not fixed. PostgreSQL and the browser (Playwright) UI tests were not exercised.


## HOD timetable-level scope fix (2026-11-21)

An HOD who claimed only some timetables (`hod_allocations.timetable_id`) was shown department-wide data: the Main Faculty card counted every timetable of the branch (e.g. 111 instead of 19 for CSE Sem 3 T1-General) and the Main/Lab/Second Faculty lists showed every section (2501AI06: 17 sections / 1135 students instead of 3 / 212). Scope was resolved by branch only.

Fix: `security.scoped_timetable_ids()` / `timetable_scope_sql()` return the HOD's claimed timetables (`None` = no restriction for admin/dean and for HODs without allocation rows, so the legacy department-scope fallback is unchanged). Applied to the HOD dashboard counters and category overview (`hod.py`), the Main/Lab/Second list queries, and the per-session/assignment scope checks used by preview and create (`hod_feedback.py`). No schema change.

Not covered (still branch-scoped, follow-up needed): score bands / performance pages, results, comparison and complaint views for HODs.

Tests: `tests/test_hod_timetable_scope.py` (3 pass; fail on the original code). HOD/Dean related suites pass. Full run: same 3 failures as on untouched `main` (listed above); PostgreSQL not exercised.

## HOD Main Faculty create flow (2026-11-21)

New create page `/hod/feedback/main/create` (`main_create.html`, `static/js/hod_feedback_main.js`, `hfc-*` classes in `hod_feedback.css`, routes in `hod_feedback.py`): Select (list "Select" opens it with only that teacher/section, "Show all teachers" lists the subject with nothing selected) -> Preview (eligible students, first 8 per section, "Go to bottom") -> Questions (shared/own question sets, per-form trash, extra questions, Phase 1/Phase 2/Custom name, deadline, instructions, authenticator checkbox, "Edit sets" popup with autosave; editing a shared phase set creates the HOD's own copy via `/hod/api/question-sets/customise-shared`) -> Confirm (Save as draft -> `/hod/forms`, Publish now -> `/hod/` overview). Timetable scope (`security.scoped_timetable_ids`) applies to the list, preview and create. No schema change.

Verified in Chromium (Playwright, seeded HOD with one allocation, CSE Sem 3 T1-General: 19 sections, 7 subjects, 2501AI06 = 3 teachers / 212 students): Select, Show all teachers, Select/Unselect all, Preview, Go to bottom, trash/extras, Edit sets (customise, autosave, Reset, Duplicate, Delete, New set + rename), Phase 2 blocked while Phase 1 is draft/open, Back buttons, draft and publish redirects, out-of-scope session rejected (preview 403, create 409). Only console errors: Google Fonts blocked in the sandbox.

Bugs found by that walk-through and fixed:
- Question sets/presets were embedded in a single-quoted `data-` attribute with `|safe`; an apostrophe ("teacher's", Phase 2) truncated the JSON so the page had no question sets. Now autoescaped in double quotes.
- `app.js` turns every `[data-back]` into `history.back()`; the wizard Back buttons left the page. Renamed to `data-hf-back`.
- `body.role-hod .btn` out-ranked `.hfc-orange/.hfc-outline/.hfc-danger`; selectors raised. `.hfc-banner[hidden]` was overridden by `display:flex`.
- The Edit sets dialog sat under the site header's stacking context; it is moved to `<body>`.
- Preview read `name` that `eligible_students()` does not return; Main preview now looks names up (imported students have name == roll, shown once). Selection order now follows the table.

Tests: `tests/test_hod_timetable_scope.py` (+3: JSON attribute, no `data-back`, preview names), `tests/test_hod_teacher_picker.py` (Main list link assertion updated to the new create page).

Known / not done:
- `lab_create.html` and `second_create.html` also use `[data-back]` (same history.back clash); `api_lab_preview` / `api_second_preview` also return blank names. Out of scope, not changed.
- Closing "Edit sets" clears the per-form trash exclusions (indices can shift).
- Score bands, performance, results, comparison and complaint pages for HODs remain branch-scoped, not timetable-scoped.
- Test environment: `pyotp` and `segno` were not installable here; a local RFC 6238 stand-in for `pyotp` was used outside the repo.

## HOD Recent Forms: search and close-before-deadline (2026-11-21)

- **Search:** the shared Recent Forms table (`templates/_hod_recent_forms.html`, used by the HOD overview and `/hod/forms`) has a live search box. It matches employee ID, subject code, subject name and faculty name, combines with the All/Draft/Open/Closed chips, updates the chip counts, highlights the match, and "Select all drafts" / "Publish selected" only act on visible drafts (checkboxes of hidden rows are cleared). Client-side only; the dashboard still loads its latest 50 forms.
- **Close only before the deadline:** an open form past its deadline shows a disabled "Close feedback" with "Deadline passed — closes automatically". `hod.py` passes `deadline_passed` per form; the page also re-checks every 30 s so a page left open flips the button. `category_forms.close()` and `change_status()` now refuse a manual close after the deadline (`ScopeError('deadline_passed', ..., 409)`), via `services.deadline_passed`. This applies to every caller of those functions, including the Admin status route. The existing lazy sweep (`services.close_expired_forms`) still closes expired forms by itself.
- **Unchanged:** no schema change, no new dependency, Reopen/Publish behaviour.
- **Tests:** new `tests/test_recent_forms_search_close.py` (4 tests). `pytest` could not be installed in the build sandbox (no network), so the new tests and 12 related existing modules were run with a small stand-in runner, identical results before and after the change. Run `pytest -q` on your machine for the real suite. A headless-Chromium check of the page behaviour was run separately.
- **Files:** `feedback_system/category_forms.py`, `feedback_system/hod.py`, `feedback_system/templates/_hod_recent_forms.html`, `feedback_system/static/js/hod_overview.js`, `feedback_system/static/css/hod-overview.css`, `tests/test_recent_forms_search_close.py`.

## HOD Pending submissions: Main, Second Faculty and Lab Faculty forms (2026-11-21)

- The "Feedback form" dropdown on `/hod/pending` (also embedded in the HOD overview "Pending submissions" tab) is now grouped into **Main / Second Faculty / Lab Faculty Feedback**, and each entry shows the faculty name when the form title does not already contain it. The selected form shows its category badge. Previously all categories were listed but looked identical (for example several "Phase 1 · 2501CS10" entries).
- Fix: `services.pending_by_teacher()` for a **second-faculty form** now counts only that form's own `second_faculty_assignment_id`. Before, a session with several confirmed second faculty listed all of them under every second form.
- Files: `feedback_system/hod.py`, `feedback_system/services.py`, `feedback_system/templates/hod_pending.html`, `tests/test_pending_all_categories.py`. No schema change.
- Not changed: the pending-roll PDF and reminder e-mail still use the form title only. (Superseded by the section below.)

## HOD Pending submissions: one e-mail per teacher (2026-11-21)

- Problem: reminders were sent per form, so a teacher who is Main faculty, Lab faculty and/or Second faculty got a separate e-mail (and PDF) for each form.
- Now `/hod/pending/<fid>/email` sends each teacher **one** e-mail with **one** PDF covering every OPEN form (Main / Second / Lab) of the HOD's department where that teacher still has pending students. "Email all teachers" is therefore department-wide and de-duplicated per teacher; the per-row "Email PDF" button sends that teacher's combined e-mail too. A teacher with a single pending form gets the previous single-form wording and PDF.
- Combined PDF: `reports.build_pending_rolls_pdf_combined` (one section per form, roll numbers only). The row "PDF" link previews exactly what the e-mail attaches (open forms); for a closed form it still shows that form only. Reminders remain open-form-only, and the 100-teacher limit now counts teachers, not forms.
- UI (`hod_pending.html`): the button count is the number of distinct teachers, a hint explains the combined e-mail, and each row lists the other forms the e-mail also covers. Existing markup the older tests match is unchanged.
- Closed forms and forms past their deadline are no longer listed on `/hod/pending` (only open, unexpired forms are), are never included in a reminder e-mail, and the e-mail route refuses them (`services.deadline_passed`). A direct `?form_id=` link to a hidden form falls back to an open form; another department's form still returns 403/404. Test: `test_expired_and_closed_forms_are_hidden_and_not_e_mailed`.
- Files: `feedback_system/hod.py` (`_teacher_pending_sections`, `_pending_pdf`, `_email_pending`, `pending`, `pending_pdf`, `pending_email`), `feedback_system/reports.py`, `feedback_system/templates/hod_pending.html`, `tests/test_pending_all_categories.py` (+4 tests). No schema change, no new dependency.
- Tests (2026-11-21, SQLite, temporary stand-ins for `pyotp`/`segno` kept outside the repo because installs were unavailable): `pytest tests --ignore=tests/test_student_default_password.py` gave 885 passed, 3 failed; the 3 failures are the same ones that fail on untouched `main` (`test_authenticator_lost_device_cp3.py::test_every_failure_looks_the_same_to_the_browser[teacher]`, `test_deadline_and_pending.py::test_hod_forms_displays_saved_deadline`, `test_lost_device_sso_b3.py::test_start_page_shows_buttons_only_when_available`); the deadline one was re-run on the original code and fails there too. The final pytest summary line was lost when the run was interrupted, so the counts come from the saved progress marks. PostgreSQL and browser UI tests were not run.
- Limitations: the page now evaluates pending counts for every open form of the department on each render (one `pending_by_teacher` call per open form) to show the combined count; not measured on a large production database. Clicking "Email all" twice still sends a second e-mail per teacher (no sent-history is stored; adding one needs a migration). Timetable-level HOD scope is still not applied on this page (unchanged).

## Dean Multi-round Comparison matches the HOD page (2026-11-22)

- `/dean/comparison` now has the same layout as `/hod/comparison`: Semester pills, category pills (All / Main / Second / Lab Faculty), the "Teachers by Score Band" tabs with teacher cards (photo, subject, response count, score) and a **Compare performance** button per teacher, then the existing "All teachers" table. Because a Dean oversees several departments, it also has **Department** and **HOD** filter pills, and each card shows the teacher's department and HOD.
- New route `GET /dean/comparison/rounds/<teacher_id>` reuses `hod._round_rows`, `hod._chart_geometry` and the `round_comparison` module (no parallel implementation) and renders the shared `hod_round_comparison.html`, whose back link and title now follow the current blueprint. Scope always comes from `_dean_branches`; an unknown or out-of-scope `branch_id` / `hod_id` is ignored, and a teacher with no rounds in scope returns 404.
- Bands reuse `_dean_band_data` (the same data as the Dean Performance page). The HOD e-mail form is deliberately NOT copied: e-mailing teachers/HODs stays on Dean Performance.
- Files: `feedback_system/dean.py`, `templates/dean_comparison.html`, `templates/_dean_comparison_bands.html` (new), `templates/_comparison_index.html` (hidden branch/hod inputs in the search form), `templates/hod_round_comparison.html`, `static/js/dean_comparison.js` (new), `tests/test_comparison.py` (+3 tests). No schema change, no new dependency.
- Tests (2026-11-22, SQLite): 10 related files (`test_comparison`, `test_round_comparison`, `test_dean_*`, `test_hod_dean_*`, `test_multi_round`) gave 104 passed. The full suite was started but not completed in this session (too slow), so it is unverified; `test_authenticator_lost_device_cp3.py::test_every_failure_looks_the_same_to_the_browser[teacher]` fails the same way on untouched `main`. PostgreSQL and real-browser tests were not run; the page was only checked as a static render with sample data.

## HOD Teachers by Score Band: Excel and PDF downloads (2026-11-26)

- Each band panel on the HOD overview ("Teachers by Score Band"), on `/hod/comparison` and on `/hod/performance/bands` now has **Download this list: Excel / PDF**; the overview and comparison pages also have **Download all bands**. The links carry the current category, semester (and, on the bands page, branch / form / timetable / subject) filters.
- New route `GET /hod/performance/bands/download.<xlsx|pdf>?band=<key|all>` (`hod.performance_bands_download`). It re-parses the filters server-side, reuses `_band_data` (same rows and HOD branch scope as the screen), and writes an audit entry (`hod.band.download`). Unknown format or band returns 404; non-HOD users are blocked by `role_required('hod')`.
- Contents: one row per teacher card (teacher x subject), highest score first: teacher, employee code, subject code/name, category, responses, score, email. No student identity or answer text. Excel has an "All bands" sheet plus one sheet per non-empty band; PDF is landscape A4 with one table per band.
- Files: `feedback_system/hod.py`, `feedback_system/reports.py` (`build_band_list_pdf`, `build_band_list_xlsx`), templates `_hod_bands.html`, `hod_dashboard.html`, `hod_comparison.html`, `hod_performance_bands.html`, `tests/test_hod_band_downloads.py` (4 tests). No schema change, no new dependency (openpyxl and reportlab already required).
- Tests (2026-11-26, SQLite, empty stand-ins for `pyotp`/`segno` kept outside the repo because installs were unavailable): `tests/test_hod_band_downloads.py` gave 4 passed. The full suite in that sandbox had 481 failing or erroring tests both with and without this change (missing imported timetable data and the stand-ins), and none are new. PostgreSQL and real-browser checks were not run; the PDF was checked as a rendered image with sample data only.

## Score band PDF: optional notice to teachers (2026-11-26)

- Clicking a **PDF** download on the score-band lists opens a dialog asking for an optional notice (max 1000 characters). **Download PDF** prints the notice in a box under the header; **Skip** downloads without one; **Cancel** closes the dialog. Excel downloads are unchanged. Without JavaScript the PDF link still downloads directly.
- Server: `GET /hod/performance/bands/download.pdf?...&notice=<text>`; control characters are stripped, the text is cut to 1000 characters and escaped when drawn. Files: `static/js/band_pdf_notice.js` (new), `hod.py`, `reports.py` (`notice` argument), the four band templates, `tests/test_hod_band_downloads.py` (+2 tests). No schema change, no dependency.
- Tests: `tests/test_hod_band_downloads.py` and `tests/test_hod_category_pdf.py` gave 11 passed (SQLite, stand-ins for `pyotp`/`segno` outside the repo). The dialog itself was not exercised in a real browser (only `node --check` on the script).

## Timetable import: Lab / Second Emp / Room No (2026-11-27)
- `import_data.py` now reads optional columns `Lab` (YES/NO), `Second Emp.Code`, `Second Emp.Name`, `Room No`. Workbooks without them import exactly as before.
- Per teaching section it fills `teacher_subject_settings` (room, `lab_status` available/none) and, for lab sections, a confirmed `second_faculty_assignments` row (`source='import'`). Second Faculty accounts are created if missing. No schema change.
- Existing room/lab values are never overwritten; re-importing is idempotent. Second Faculty equal to Main Faculty is skipped.
- Admin import page shows the new counts; `admin.py` passes the extras and includes them in the duplicate-file fingerprint (old workbooks keep their old fingerprint).
- Tests: `tests/test_import_lab_room_second.py` (4 tests, passed via a manual runner; pytest and some dependencies were not installable offline, so the full suite was NOT run).

## Anonymous feedback pages (2026-11-28, not yet deployed)

For forms marked "Authentication Required":
- The code-accepted screen no longer shows the name or roll number, and hides the account menu.
- The form page has no account menu or student details.
- Submitting goes to `/student/anonymous/submitted` (no automatic next form).
- `POST /student/anonymous/logout` clears `feedback_code_ok`, so the next protected form asks for a
  code again, then shows `/student/progress`.

Forms without the requirement behave as before. No schema change or new dependency.
Tests: new cases in `tests/test_feedback_gate_stepc.py`; run with a synthetic timetable and temporary
`pyotp`/`segno` stand-ins, so rerun with the real packages and workbook before deploying.

## Student e-mailed code sign-in and trusted devices (2026-11-29)

Supersedes the older "Student sign-in flow (current)" text above (students already signed in with Microsoft only). Details: [handoff](PHASE_HANDOFFS/STUDENT_EMAIL_CODE_LOGIN_HANDOFF.md).

- After the college mail ID is typed: **Email me a 6-digit code** or **Continue with Microsoft**. Only an active student's own `<roll>@<STUDENT_EMAIL_DOMAIN>` gets a code; every well-formed college mail ID sees the same page and message. Limits: sending 5 per mail ID / 20 per IP, checking 10 / 40, per 15 minutes; the existing code rules (10 min, 5 guesses, 60 s between sends) apply.
- **Trust this device for 30 days**: opt-in, unticked, warns about shared computers; HttpOnly cookie, only a SHA-256 hash stored, at most 5 per student, removable under Account security, revoked on authenticator reset or deactivation. A trusted sign-in does not grant the authenticator-setup proof and does not skip the authenticator code on protected forms.
- Schema v30 (new table `student_trusted_devices`); additive migration v31 repairs that table if a database was already recorded at v30 without it. No new dependency or setting. Needs working `MAIL_USER` / `MAIL_APP_PASSWORD`.
- Owner decision recorded: a college mailbox alone may sign a student in (no Microsoft sign-in required for the code path). Passkeys not built.

**Tests (2026-11-29, SQLite, Python 3.12, real pytest 9.1.1; `pyotp` and `segno` were not installable here, so throwaway stand-ins kept outside the repository were used; the repository contains no timetable workbook):**
- `python -m pytest -q tests/test_student_email_code_login.py tests/test_student_mail_hint.py tests/test_student_microsoft_login.py tests/test_import_delete.py`: 71 passed (38 in `test_student_email_code_login.py`, 1 new and 1 rewritten in `test_student_mail_hint.py`).
- Full suite `python3 -m pytest -q -p no:cacheprovider -rfE --ignore=tests/test_student_default_password.py tests`, run on an untouched copy of `main` and on this branch before the v31 repair regression test was added (counts taken from the progress marks, because both logs lack pytest's final summary line): `main` 457 passed, 258 failed, 307 errors, 34 skipped (1056 tests); branch 489 passed, 258 failed, 307 errors, 34 skipped (1088 tests). The 565 failing/erroring test IDs are identical on both; they are **unverified, not passing** (most need imported timetable data that this checkout does not contain). The 32 additional tests all pass.
- Browser (headless Chrome, 390 px and 1280 px, real server, mail captured): mail ID, choice, code, trust, signed in; after logout, typing the mail ID signed straight in; no JavaScript errors.
- `python -m pytest -q tests/test_student_email_code_login.py`: 38 passed, covering v31 migration repair, student password-change blocking, and student authenticator replacement.
- Broader legacy regression command `python -m pytest -q tests/test_default_password_c11.py tests/test_student_portal_theme.py tests/test_authenticator_enroll_cp2.py tests/test_authenticator_lost_device_cp3.py tests/test_authenticator_notices_stepe.py`: 4 failed and 56 errors. Fixtures in this checkout lack the seeded student/staff records these modules require, so those legacy cases remain unverified.
- Not run: PostgreSQL, a real mail server, the real `pyotp`/`segno`.

### Missing student record at sign-in (2026-11-29)

Students whose verified Microsoft email has no matching active roll number now see a message directing them to their department. The email-code page also gives next steps if a code never arrives. The change requires an application deployment and no migration. The three local sign-in test modules passed all 67 tests. The broader run stopped at five account-setup failures, with one skip. See the [student sign-in handoff](PHASE_HANDOFFS/STUDENT_EMAIL_CODE_LOGIN_HANDOFF.md#missing-student-record-during-sign-in-2026-11-29) for commands and failure details.

### Pending-students PDF layout (2026-11-29)

`reports.build_pending_rolls_pdf` and `build_pending_rolls_pdf_combined` now share one layout in `feedback_system/reports.py` that matches the faculty feedback report: university logo, a black-bordered table (Faculty Name / Subject / Section / Feedback / Deadline / Students pending) and the roll numbers in a bordered grid. The combined PDF gives each form its own page. Function signatures and the data passed by `hod._pending_pdf` are unchanged; roll numbers only, no names or answers. No schema change, no new dependency.

Verified: both builders produce valid PDFs from sample data (59 rolls, two forms, empty list) and the first page was inspected as an image. **Not verified:** `tests/test_pending_all_categories.py` skipped all 7 tests (no second-faculty data) and `tests/test_deadline_and_pending.py` errors on the missing seeded records in this checkout, so the HOD preview/e-mail routes were not exercised. The Section row shows the timetable code (for example `Time Table-1`), not the full `I SEM_Phase-I_...` label, because the pending data does not carry semester or phase.

### Faculty access-code slips (2026-11-29)

HOD pending page (`/hod/pending`) gains two downloads: `/hod/pending/access-codes.pdf` (one PDF of cut-out slips, 12 per page on the first page: name, Emp ID, access code, subjects; the public link is in the page header) and `/hod/pending/access-codes.zip` (one one-page PDF per teacher). Codes are the existing `teacher_report.pending_code` values, so nothing is stored. Scope is the HOD's own departments' open forms; teachers without an Emp ID are left out. Each page carries only that teacher's code; the page text tells the HOD to send each teacher their own page. No schema change or new dependency.

Verified: `tests/test_pending_access_codes.py` (2 passed: one page per teacher, empty list builds); both routes called with stubbed data returned a 2-page PDF and a 2-file ZIP; the first page was inspected as an image. **Not verified:** the routes with real HOD login, real database rows or the template buttons in a browser (this checkout has no seeded users).

### HOD pending page: filter by feedback form name (2026-11-29)

`/hod/pending` no longer has the long per-form dropdown (`Phase 1 · 2504MC01 · <faculty> (1252) — Open ...`). The **Feedback form** filter now lists the feedback form names that have an open form (Main / Second / Lab Faculty Feedback) plus "All feedback forms" (`?category=main|second|lab`; default all). The table lists every open, not-yet-expired form of the chosen category, one row per teacher per form, with a new **Feedback form** column (name, form title, deadline). The semester filter still narrows it. `?form_id=` links still work and show that one form. Per-row PDF links use that row's form; the PDF itself is unchanged. No schema change, no new dependency; `_pending_form_groups` was removed (no other users).

Verified: the real template rendered with stand-in data for All / one category / `?form_id=` / unknown category / semester filters (rows, form column, selected options and PDF links as expected). **Not verified:** a browser, or `tests/test_pending_all_categories.py`, `tests/test_pending_search.py` and `tests/test_deadline_and_pending.py` (they skip or error in this checkout: no seeded users or second-faculty data). The two assertions in `test_pending_all_categories.py` that checked the old dropdown were rewritten for the new filter and have not been run; other tests in that file still call the removed e-mail routes and were already stale.

**Addendum (2026-11-29): Form name filter.** Next to **Feedback form**, `/hod/pending` also has **Form name** (`?form_name=`): the names the forms were created with (Phase 1, Phase 2, a custom name). Its options come from the open forms of the chosen Feedback form, so it never offers a name that shows nothing; an unknown name is ignored. Both filters combine with each other and with the semester filter; `?form_id=` links still show that one form. Verified with `tests/test_pending_form_filters.py` (5 passed, stand-in data, temporary test database). Not verified in a browser or against real forms.

### Teachers by Score Band Excel: Feedback Summary Report layout (2026-12-01)

The Excel downloads of **Teachers by Score Band** (HOD `/hod/performance/bands/download.xlsx` and Dean `/dean/performance/bands/download.xlsx`) now use the same layout as the Feedback Summary Report: logo banner, `DEPARTMENT OF ...` line, and the columns S.no / Staff Name / Employee ID / Subject Name / Semester / Branch-Section / Total Eligible Students / Responded Students / Total Percentage / Overall Percentage, with S.no, name, ID and Overall Percentage merged over each teacher's rows. The sheet writer was extracted from `summary_excel.build_workbook` into `_write_sheet`, so both reports share it. Sheets stay `All bands` plus one per non-empty band; the filter lines and time stamp moved under the table. Rows are the same rows as on screen (same score, same band); teachers are listed A-Z. Second / Lab rows add the category after the subject. Email is an optional column (off by default; it is still in the PDF). The PDF is unchanged. The Excel buttons now open a dialog with a checkbox per column (plus optional Email) and a live preview before downloading (`/hod|dean/performance/bands/preview`, `cols=` on the download). No schema change, no new dependency. See [BAND_EXCEL_SUMMARY_LAYOUT.md](PHASE_HANDOFFS/BAND_EXCEL_SUMMARY_LAYOUT.md).

### Excel Summary Report: Phase-I & II report (2026-12-01)

`/hod|dean/summary-excel` gains a **Phase-I & II** report option (key `<ay>|<semester>|both`), offered only for a semester and academic year that have closed forms in both phases; it is listed after the single-phase options, so existing choices and their order are unchanged. In that report the *Total Percentage* column is replaced by **Phase-I %**, **Phase-II %** and **Subject Overall** (mean of the two phases, rounded half-up to 2 places; a phase with no responses or no form is shown as `-` and left out of the mean). The teacher's **Overall Percentage** is the existing mean (`teacher_report.overall_average`) of the Subject Overall values. Rows are paired by teacher, feedback type, subject and section; *Total Eligible* is the larger of the two phases and *Responded* is Phase-I's (Phase-II's when only that phase has the row). Question-wise columns are not produced for this report. Single-phase reports are unchanged. Code: `summary_excel._combined_rows`, `_mean2`, `_BOTH_COLUMNS`. The Teachers by Score Band Excel (`band_excel.py`) is not changed. No schema change, no new dependency.

Verified: `python -m pytest -p no:cacheprovider tests/test_summary_excel.py`: the 5 new tests pass (mean rounding, when the report is offered, phase pairing, workbook columns/merges, single-phase layout unchanged). 3 tests in that file were already failing before this change (`test_rows_match_the_report_numbers_and_skip_open_forms`, `test_feedback_type_ticks_are_respected`, `test_eligible_students_come_from_the_class_list_and_never_fall_below_responded`: they expect the subject `Maths` where lab rows are now named `Maths Lab`); they were not fixed here. `tests/test_band_excel_summary_layout.py`, `test_hod_band_downloads.py`, `test_dean_band_downloads.py` give the same result with and without this change (1 existing failure, `test_teacher_cannot_download`). **Not verified:** a real database with Phase-I and Phase-II forms, a browser, or opening the file in Excel.

## Feedback confirmation by college email

Enrolled students can choose **Email me a code instead** on the protected feedback confirmation page. A new single-use code goes to the verified roster address, is bound to this browser session, and expires after ten minutes. An email sign-in still requires separate feedback confirmation. Both email steps rely on possession of the same mailbox. Configure the existing SMTP sender for delivery. No migration is needed.

Local verification passed 96 student authentication regression tests per engine on SQLite and PostgreSQL with simulated providers. End-to-end probes on both engines opened the requested form and recorded exactly one completion and one response group after two simultaneous submissions.

Email feedback verification now plays the existing acceptance animation after successful verification and keeps the email entry screen available after an invalid code. The animation uses an independently generated display ID. An isolated Chrome check exercised a rejected code, retry, accepted animation, and navigation. The two targeted SQLite feedback email tests passed.

## 2026-12-07 — Dean student complaints export

The Dean handles student complaints and status updates. The HOD navigation and
complaint routes were removed. Students continue to submit complaints through
the existing form. The Dean's Excel download uses the reference workbook's
logo, semester headings and yellow department bands. It keeps the selected
filters and includes readable complaint details without listing student identities.

`python -m pytest -o addopts='-p no:cacheprovider' -q tests/test_student_complaints.py`
passed all four tests covering submission, status notifications, access, filters,
and workbook layout. The change requires no migration.

The Dean's Student Complaints download now offers a column picker with a preview
of up to 50 complaints. The workbook contains all filtered rows with columns in
selection order. The four complaint tests passed, and headless Chromium at 390px
verified the dialog, filter preservation, and the downloaded workbook.

## Optional issue reporting after feedback

Students can submit or skip a college issue after completing their last pending feedback form. The dashboard also offers the complaint form below the feedback totals at any time for enrolled students. Dashboard complaints require a fresh authenticator code or an email code sent to the verified college address. The optional report offered immediately after the final feedback submission can be submitted without another code. Existing feedback verification and complaint retry protection still apply.

Student complaint categories now include Hostel, Bus transport, Ragging on the bus, and Ragging on campus.

Bus complaints now request the bus number, and campus ragging complaints request the campus name. Students can also select Ragging (general) without specifying a location.

The bus number is optional for Bus transport and Ragging on the bus. Campus name remains required for Ragging on campus.

## Admin Student Complaints page

Admins now have a Student Complaints page at `/admin/student-complaints` with the same table, Excel download (category picker and one sheet per category) and status updates as the Dean's page. The page uses the existing complaint service, so both roles share one implementation; only the URLs and the notification wording differ. Admin status changes notify the student with "The administration updated your ... complaint". The Dean's wording is unchanged.

The Admin page also has a Status filter. The Dean's page does not show it, so Dean behaviour is unchanged, although the complaint query now accepts a `status` parameter for both roles.

Teachers and HODs cannot access the page. Teachers are not loaded as signed-in users by `current_user()`, so they are redirected to the admin login. Students and Deans receive 403.

No database migration was needed.

Verified with `python -m pytest -q tests/test_admin_student_complaints.py tests/test_student_complaints.py` (15 passed). Broader scope (admin, dean, student, auth test files, 26 files) produced the same set of failing and erroring tests as the original commit `d53b48b`; those failures pre-date this change and come from missing test data (for example, expected academic-import counts). The full suite was not completed in this run.

Deployment: no migration or new configuration.

## Bulk complaint status changes (Dean and Admin)

Both Student Complaints pages now have checkboxes on each row, a select-all box, and a "Mark as" control. "Update selected" changes only the ticked complaints that are visible under the current filters. "Update all matching filters" changes every complaint matching the filters, after a confirmation prompt. Each changed complaint notifies its student, using the same wording as single updates ("The Dean…" or "The administration…"). Unknown or hidden ids are ignored, and the whole change runs in one transaction.

Routes: `POST /dean/student-complaints/bulk-status` and `POST /admin/student-complaints/bulk-status`, both calling `complaints.bulk_update_status`. Client script: `static/js/complaints_bulk.js`. No migration is needed.

Not included yet: pagination for very large lists. Each filtered request still returns all matching rows on one page.

Verified with `python -m pytest -q tests/test_bulk_complaint_status.py tests/test_student_complaints.py tests/test_admin_student_complaints.py` (20 passed). The wider admin, dean, student, auth, and bulk test files (`tests/test_admin*`, `tests/test_dean*`, `tests/test_student*`, `tests/test_auth*`, `tests/test_bulk*`) produce the same failing and erroring tests as the original commit `d53b48b`, so no new failures were introduced.

## Archived student complaints

Resolved complaints are archived. Migration 38 adds a nullable `student_complaints.archived_at` column and an index on it. Existing resolved complaints are archived by the migration. The change is additive and needs no other schema change.

Setting a complaint to Resolved, whether from the single-row control or a bulk action, sets `archived_at`. Changing it to Pending or In Progress clears it. Both the Dean and Admin pages now default to an Active view and provide an Archived tab with counts. The Excel download follows the selected tab. Active exports exclude archived complaints; Archived exports contain only them. The status filter and bulk controls work within whichever tab is open.

Existing tests were updated where they assumed resolved complaints stayed on the main list.

Verified with `python -m pytest -q tests/test_archive_complaints.py tests/test_admin_student_complaints.py tests/test_bulk_complaint_status.py tests/test_student_complaints.py` (24 passed). The wider admin, dean, student, auth, bulk, and archive test files show the same failing set as the original commit `d53b48b`, so no new failures were introduced.

Deployment: run the app against the database so migration 38 applies. PostgreSQL SQL was reviewed through `pg.to_postgres`, but it has not been run against a live PostgreSQL database.

## HOD semester import

HODs can check and import semester timetable workbooks for their own departments at `/hod/import`; delete stays Admin only. No migration. Details: `PHASE_HANDOFFS/HOD_SEMESTER_IMPORT_HANDOFF.md`.

## Student complaints: only after finishing a phase, once per phase

The "Report a College Issue" form is no longer on the student dashboard. It is offered only on the page shown right after the student submits their last open feedback form (`/student/completed/complaint`, or the anonymous "submitted" page), and only if the student has not already used that phase's complaint.

Rules (`complaints.eligible_phase`): the phase is the latest of Phase 2 / Phase 1 with at least one submitted form for the student's current semester, and no open unsubmitted form is left. One complaint is allowed per student, semester and phase: one after Phase 1, then one after Phase 2. Forms with no phase (custom titles) do not unlock a complaint. `POST /student/complaints` re-checks eligibility on the server, so a hand-made request is redirected to the dashboard with a warning.

Migration 39 adds a nullable `student_complaints.phase` column and a partial unique index on `(student_user_id, semester_id, COALESCE(academic_year_id, 0), phase) WHERE phase IS NOT NULL`. Complaints filed before this change keep `phase` NULL and are untouched. The insert uses `ON CONFLICT DO NOTHING`, so a duplicate is ignored.

Tests: `tests/test_student_complaints.py` was updated; two new tests cover "only after the phase is finished, once" and "Phase 2 allows one more". Verified with `python -m pytest -q tests/test_student_complaints.py` (14 passed). Other test files fail in this sandbox identically with and without this change (the shared test DB has no imported students or sessions); the failure set was compared and is unchanged. Migration 39 SQL parses as PostgreSQL via pglast but has not been run on a live PostgreSQL database.

Deployment: run the app so migration 39 applies.

## Student is logged out after finishing all feedback

When a student has no open feedback left and has finished the complaint step, the app logs them out of their account (`student.finish_session`, which uses `logout_user`, so the anonymous-mode flags are cleared too). This happens when:

- the last form is submitted and no complaint is offered (no Phase 1 / Phase 2 complaint left to use);
- the complaint is submitted (`complaints.submit`);
- the student presses "Skip for now and log out" (`POST /student/finish`, refused while feedback is still open);
- the student presses "Log out of anonymous ID" with nothing left to fill in (`POST /student/anonymous/logout`). While forms are pending it still goes to the progress page.

The browser script `anonymous_session.js` now clears the stored anonymous ID when the Logout or skip form is submitted (the old handler targeted a link that no longer exists), so a stale ID cannot blur the dashboard on the next login.

Tests: `tests/test_student_complaints.py` (18 tests) was updated and extended. `tests/test_feedback_gate_stepc.py::test_submit_then_log_out_of_the_anonymous_id` was edited for the new behavior, but that file fails in this sandbox identically with and without the change (403 on form pages even with the sample workbook loaded), so the edit has not been run. Other student-related test files show the same failure set before and after.

## Summary report preview and PDF (2026-12-08)
- HOD and Dean column box: live preview, column position numbers, PDF download (built from the Excel workbook).
- tests/test_summary_excel.py: 3 failures also present before this change (not fixed here). Not checked in a browser or on Vercel.

## Dean schools: admin imports a school, the Dean chooses departments (2026-12-09)
- Admin Dean CSV now uses `school_code, school_name` instead of `department_codes` (the old `department_codes` CSV still works for legacy Deans). A school code already in use must keep the same school name.
- A Dean's HOD CSV may name any `department_codes` (optional `department_names`, aligned with `|`). A department that does not exist is created under the Dean's school; an existing one with no school is claimed. A department of another school, or one already used by another Dean's HODs, is rejected for that row. Each imported department is also added to the Dean's own `user_department_scopes`, so existing Dean pages see it without other code changes.
- Migration 43 (additive): `users.school_code`, `users.school_name`, `branches.school_code`, plus two indexes. `current_user()` now also returns `school_code` / `school_name`. Existing Deans have NULL school and behave as before.
- Files: `admin.py` (`run_account_import`, template CSV, Dean list), `dean.py` (HOD import, template), `security.py`, `schema.py`, `admin_hod_dean.html`, `dean_hods.html`.
- Tests: `tests/test_dean_school_import.py` (5 tests, all pass). Across the dean/hod/admin/schema/import test files, 30 tests fail identically on `main` and on this branch (no new failures). They need the sample workbook, which the app looks for as `III_semester_Student_timetable_detailed_report.xlsx` while the repository file is named `III semester Student timetable detailed report (3).xlsx`; that cause was confirmed for the timetable tests, not checked for every one of the 30. The full suite did not finish within the sandbox time limit, so files outside that group were not run.
- Not verified: migration 43 on a live PostgreSQL database; the pages in a browser. Limitation: a Dean only sees a new department in the department picker once its HOD has an allocation (same as before); the HOD list shows them immediately.
- Deployment: run the app so migration 43 applies.

## Timetable workbook file name is now recognised (2026-12-09)
- `feedback_system/__init__.py`: `DEFAULT_XLSX` is found by `_default_xlsx_path()`, which returns the first existing file of `DEFAULT_XLSX_NAMES`: `III_semester_Student_timetable_detailed_report.xlsx` (documented name, wins when both exist), then `III semester Student timetable detailed report (3).xlsx` (the name in this repository). If neither exists the documented path is kept. `FEEDBACK_XLSX` still overrides it. No file was renamed or deleted.
- Effect to be aware of: with the file now found, the first start on an empty database (`AUTO_IMPORT` is on by default) imports it, as the README describes. A database that already has assignments is not touched. The earlier workaround (setting `FEEDBACK_XLSX`) is no longer needed.
- Tests: `tests/test_default_xlsx_path.py` (5 tests, pass). Before this change 30 tests in the dean/hod/admin/schema/import files failed because no workbook was found; now 1 of them still fails (`test_hod_ready_to_publish.py::test_download_main_pdf_uses_the_result_popup_layout`, a PDF text-layout assertion that fails the same way without the workbook).
- Remaining failures in the chunked full-suite run (9 in total, all failing identically with the workbook hidden via `FEEDBACK_XLSX=/nonexistent/none.xlsx`, so not caused by this change): that PDF test; `test_summary_excel.py::test_hod_downloads_a_sheet_laid_out_like_the_college_summary`; `test_teacher_report.py::test_pdf_has_all_categories_but_no_students_open_or_other_teachers` and `::test_comments_pdf_lists_written_comments_only_and_respects_the_filter` (report-layout assertions); and 5 tests in `test_assignment_setup_ui.py` (Playwright timeouts in this sandbox; the whole file takes about 160 seconds to fail).
- Not verified: Windows, PostgreSQL, Vercel. The suite was run in separate chunks on one CPU, not with `-n 4`.

## Dean first-login HOD selection removed (2026-12-09)

Email verification now completes dean onboarding. Deans add existing HODs or import new ones from My HODs afterward. A dean returning to the old selection or preview page with an already verified email continues to the dashboard. Existing assignments are preserved and draft selections are discarded. The standard first-login and authenticator gates still apply.

The SQLite regression run passed with `python -m pytest -q tests/test_first_login_phase2.py tests/test_dean_school_import.py tests/test_dean_hod_scope.py`. The first-login tests cover both new and previously verified deans, an invalid code, and access to My HODs without an assignment. Teacher portal cases are skipped by the existing suite. Deploy the application changes through the usual release process. No migration is required.

## 2026-12-10 — Dean dashboard hides departments with no active HOD

A Dean who has added or removed HODs now sees only departments that still have an active (non-excluded) HOD in the dashboard table, chart, totals and the publication summary. Previously the Dean's own department scopes kept a removed HOD's department on screen as a row with no HOD. When no HOD is left, the dashboard shows a "No HODs to show" message. A Dean who never managed HODs is unchanged. No schema change. `tests/test_dean_add_one_hod.py` previously asserted the old behaviour (department rows kept with a blank HOD) and was updated.

Verification: `tests/test_dean_*.py` and `tests/test_hod_dean_*.py` pass (new `tests/test_dean_removed_hod_departments.py` included). The full suite was not run. Known unrelated failures seen on an untouched checkout: `test_band_form_name_filter.py::test_band_data_filters_by_form_name` and `test_app.py::test_import_built_full_academic_structure` (when run after earlier files). The Dean department picker still lists the old departments. PostgreSQL and browser checks were not performed.

## 2026-12-10 — Removed-HOD departments hidden from every Dean department list

The Dean's department scope (`security._load_scoped_branches`) now drops departments that have no active, non-excluded HOD for a Dean who has added or removed HODs. This removes them from the dashboard department picker, the Publication page (publish-phase list and summary) and the Teacher Reports department filter, which all read that scope. A Dean who never managed HODs is unchanged. No schema change. Verified: `tests/test_dean_*.py` subset (removed-HOD, add-one-HOD, HOD scope, dashboard counts, teacher reports, school import, performance interactions) — 86 passed, 12 skipped. Full suite, PostgreSQL and browser checks were not run.

## 2026-12-10 — Dean can add a removed HOD again

Removing a HOD disables the login but keeps the account, so re-entering the same employee ID in Add one HOD or the CSV import was rejected as "already exists". `run_account_import` now takes an optional `reuse_existing` callback; the Dean routes pass one that matches only a HOD **this Dean** removed (exclusion row, no current assignment). That account is reactivated, department scopes are topped up, the exclusion is cleared and the HOD is re-linked, keeping the old password (no new credentials issued). A HOD removed by another Dean, or any other existing employee ID, is still rejected. Fully blank CSV lines are now ignored instead of reported as "invalid employee_id". No schema change. Verified: Dean add-one/school-import/removed-department tests and the HOD/Dean import tests — 46 and 41 passed. Full suite, PostgreSQL and browser checks were not run.

## 2026-12-10 — Dean views hide archived-term data

Dean Faculty Performance (cards, bands, summary), band downloads and e-mail, result/detail pages, teacher stats, action pre-fill, Comparison (including its PDFs) and Teacher Reports now drop forms of terms the HOD archived, using the same `archived_form_clause` rules as the HOD views. Direct result links also reject archived forms; the shared stats page filters current scores only when opened by a Dean, leaving Admin behavior unchanged. The Dean Historical page still shows archived terms on purpose. No schema change. Focused verification: `python -m pytest -o addopts="" -r s tests/test_dean_hides_archived_performance.py tests/test_comparison.py` — 11 passed; `test_comparison.py` fixture stubs `hod._hod_active_score_rows`. The wider Dean/HOD/band suite was started but stopped before completion; no complete result is available. PostgreSQL and browser checks were not run.
## One HOD with several departments (2026-12-13)

In My HODs, use **Add department** for each additional code and optional name, then submit **Add HOD** once. The first code is primary for a new account. The same form also accepts comma- or pipe-separated codes. Restoring a removed HOD now adds newly created departments to the HOD and Dean scopes. See the [Dean UI handoff](PHASE_HANDOFFS/DEAN_UI_HANDOFF.md) for the 28 passing tests and local browser checks.

## Google SEO for tlfeedback.adityauniversity.in (2026-12-16)

Added `feedback_system/seo.py` (`/robots.txt`, `/sitemap.xml`, `X-Robots-Tag`) and description, canonical, Open Graph and JSON-LD tags on the landing page. Only `/` on the `SITE_URL` host (default `https://tlfeedback.adityauniversity.in`) is indexable; all other pages and hosts send `noindex, nofollow`. Optional env vars: `SITE_URL`, `GOOGLE_SITE_VERIFICATION` (Search Console HTML-tag token). No schema change, no new dependencies.

Verification: `tests/test_seo.py` — 4 passed. `tests/test_app.py tests/test_feedback_story.py` — 46 passed, 5 skipped, 3 failed, the same counts as before the change (`test_role_login_uses_landing_modal_on_get_and_failure` for hod, dean, admin). Full suite, PostgreSQL and the live deployment were not checked.

## Admin profile photo page tidy-up (2026-12-18)

`photo_manage.html` (Admin edit page, `/photos/manage/<emp_code>`): the **Save photo** button is now **Update photo** and sits to the right of the file chooser; **View in teacher emails**, **Remove photo** and the bottom **Back to photos** link were removed; an Admin-only **Back to teachers** link at the top of the page always goes to `/admin/teachers` (a plain link, not `data-back`, which `app.js` turns into browser-history back). The `admin_delete` route is unchanged, only its button is gone from this page. No schema change. `tests/test_admin_teacher_directory.py` and `tests/test_photos_phase1.py` were updated for the new buttons.

Verification: `python3 -m pytest tests/test_admin_teacher_directory.py tests/test_photos_phase1.py -q` — 34 passed. The full suite was started but did not finish within the 10-minute limit, so no complete result exists; a `-x` run stopped at the already-documented `test_app.py::test_import_built_full_academic_structure` failure (20 branches vs 16 expected), unrelated to this change. Browser and PostgreSQL checks were not performed.

## HOD working department

Overview saves an authorized selection in the signed session. Choose All my departments to clear it. The overview picker keeps its full list. Other HOD operations use the intersection with current assignments and applicable Dean releases. Archived terms cannot cause form creation to fall back to another department. Report links carrying a previous department return 403 after switching. Deploy Python, templates and hod_overview.js together. No migration for this fix. Tests used synthetic SQLite data. Production data and deployment were not verified.

- `python -m pytest -o addopts="" -q --tb=short tests/test_hod_*.py tests/test_teacher_report*.py` during development recorded 306 passes, 12 failures and 5 skips. Seven failures also occurred on 4a13ed6, covering foreign key inventory, Dean shortcuts, three results UI/PDF tests, semester promotion and student rating markup.
- `python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py tests/test_hod_feedback_department.py tests/test_hod_picker_archived.py tests/test_teacher_report_department.py tests/test_hod_overview_auto_filter.py tests/test_hod_overview_teacher_reports_card.py tests/test_hod_raise_action.py tests/test_hod_department_progress.py tests/test_hod_feedback_lab.py tests/test_hod_feedback_main.py tests/test_admin_shared_questions.py` after integrating cd80237 recorded 107 passes and two failures. Dean shortcuts also failed on the original checkout. The phase test assumed that navigation clears the department, so it now checks persistence and explicitly resets the picker.
- `python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_progress.py::test_hod_all_phases_keeps_counts_and_exports_separate tests/test_hod_feedback_lab.py::test_lab_submission_does_not_complete_main tests/test_hod_feedback_main.py::test_main_submission_does_not_complete_second_or_lab` passed all three after that test update. The complete broad suite was not rerun.

## HOD question sets by faculty category

Main and Second offer Phase 1 and Phase 2 shared questions. Lab offers Lab and CRT. The three wizards apply this filter on initial load, after a reset and at submission, including private overrides identified by base_key. Independent HOD sets remain available. The dropdown hides empty Common questions. Deploy hod_feedback.py and hod_feedback_main.js together. No migration is needed. Live deployment was not tested.

All 87 tests passed with `python -m pytest -o addopts="" -q --tb=short tests/test_hod_feedback_department.py tests/test_hod_feedback_wizard_second_lab.py tests/test_hod_feedback_main.py tests/test_hod_feedback_lab.py tests/test_hod_timetable_scope.py tests/test_question_sets.py tests/test_admin_shared_questions.py`. The JavaScript passed `node --check feedback_system/static/js/hod_feedback_main.js`.

## Admin Reports & exports page removed (2026-12-19)

Removed the Admin **Reports & exports** page: the `admin.reports` route (`/admin/reports`, now 404), `admin_reports.html`, the **Reports** tab in the Admin header (`base.html`) and the **Reports & exports** Quick Action on the Admin dashboard. Kept on purpose: the two PDF routes (`/admin/reports/submitted-students.pdf`, `/admin/reports/not-submitted-students.pdf`), which the Admin dashboard's own PDF form still uses, and `admin.tracking_export` (CSV), which the Tracking page uses. No schema change.

Verification: `tests/test_app.py` and `tests/test_admin_dashboard_filter.py` pass (new `test_admin_reports_page_is_removed` checks the 404, the missing nav/shortcut and that the dashboard PDF form remains). Related report/PDF/tracking/dashboard test files were also run: the only failures are three in `tests/test_teacher_report.py` (`test_pdf_has_all_categories_but_no_students_open_or_other_teachers`, `test_student_form_shows_marks_for_the_new_scale`, `test_comments_pdf_lists_written_comments_only_and_respects_the_filter`), which fail identically on the untouched checkout, so they are not caused by this change and their root cause was not investigated. The full suite, PostgreSQL and browser checks were not run.

## Teacher leave page shows Second Faculty and Lab (2026-12-19)

The Admin "Mark on leave or left" table (`admin_person_teacher.html`) now has **Second Faculty** and **Lab** columns per class, from the new `people_service.class_extras()` (confirmed Second Faculty, `lab_status`/`lab_available`, room). A note explains that both move with the class to the replacement. Also fixed in `_open_class_for`: if the replacement teacher already had a never-configured `teacher_subject_settings` row for that class, the Lab status and room are now copied from the old class (previously only copied when no row existed). Second Faculty duties of the leaving teacher are still removed as before. No schema change.

Verification: `tests/test_people_status.py`, `tests/test_admin_teacher_directory.py` and `tests/test_app.py` pass (3 new tests: Lab and Second Faculty follow the replacement, unset replacement setting, page shows the columns). The full suite, PostgreSQL and browser checks were not run.

## Admin Suggestions to Management matches the Dean page (2026-12-19)

`staff_complaints.html` (shared by `/admin/student-complaints` and `/dean/student-complaints`): the Admin page now looks and behaves like the Dean page. It loads `dean-theme.css` and adds `role-dean` to the body for Admin only (the theme is scoped to `body.role-dean`), with a small page-only override that drops the admin title bar and tinted filter bar; it has a "Back to Dashboard" link and the Dean's **Customize** Excel export button. The Admin status controls were removed from the page (status filter, select-all checkbox column, Status column and per-row Update, the "Mark as" bulk bar and `complaints_bulk.js`), so Admin is read-only like Dean. `complaints.staff_list` no longer passes `can_update_status` or the status/bulk endpoints.

Decision / limitation: the Admin POST routes `/admin/student-complaints/<id>/status` and `/admin/student-complaints/bulk-status` and `complaints.update_status` / `bulk_update_status` were deliberately left in place (no UI reaches them now); remove them separately if statuses should no longer be changeable at all. No schema change.

Verification: `tests/test_bulk_complaint_status.py`, `test_complaint_dean_scope.py`, `test_admin_student_complaints.py`, `test_archive_complaints.py`, `test_student_complaints.py` and `test_app.py` pass after updating three tests that asserted the old Admin controls. Four Dean tests (`test_dean_quick_actions_inline.py::test_standalone_pages_load_their_own_scripts`, and three in `test_dean_hod_scope.py`) fail identically on the untouched checkout and were not investigated. Admin and Dean pages were rendered and compared in headless Chromium. The full suite, PostgreSQL and the live site were not checked.

## Archiving a semester archives its Suggestions to Management (2026-12-19)

`semester_lifecycle.archive_terms` now sets `student_complaints.archived_at` for every still-active suggestion belonging to the archived term (academic year + semester + branch, found through the suggestion's timetable), in the same transaction as the archive. They move to the Archived tab on both the Dean and Admin pages, which read the same `archived_at` filter. Already-archived (e.g. resolved) suggestions keep their own date, other terms are untouched, nothing is deleted, and a refused or rolled-back archive changes nothing. The audit entry notes how many suggestions moved, and `archive_terms` results include `suggestions_archived`. No schema change.

Limitations: suggestions of semesters that were already archived before this change are not back-filled. Restoring a semester does not move its suggestions back to Active (they cannot be told apart from ones resolved earlier). Since Admin has no status controls any more (see the entry above), this is now the main way suggestions get archived.

Verification: `tests/test_semester_lifecycle.py` (incl. 2 new tests), `tests/test_archive_complaints.py` (incl. a new Dean + Admin test), `test_student_complaints.py`, `test_complaint_dean_scope.py`, `test_bulk_complaint_status.py`, `test_admin_student_complaints.py` pass. `tests/test_unarchive_requests.py::test_admin_is_notified_only_while_a_request_is_waiting` fails identically on the untouched checkout (nav badge assertion), not investigated. Full suite, PostgreSQL and browser checks were not run.

## 2026-12-10 — Admin "Feedback forms" restyled like the Dean's Recent Forms

`/admin/forms` now uses the Dean Recent Forms layout: one card, status chips with counts (All / Draft / Open / Closed / Archived), a search box (title, subject, teacher emp ID), Department / Semester / Timetable / Feedback form / Form name filters, and a scrolling Form / Type / Sections / Status / Action table. It reuses `hod-overview.css` and `hod_overview.js` (client-side filtering, confirm dialog, Change deadline dialog); the only shared-file change is that the script's chip counter also counts `archived`. Admin actions are unchanged and still post to the existing admin routes: Edit, Publish/Reopen, Close, Archive (confirm dialog), Change deadline, Delete, Restore, bulk "Delete selected" (now selects only the rows currently shown), Bulk create, Create feedback form. "Show deleted forms" replaces the old include-deleted checkbox and still works server-side. `admin.forms()` now also supplies each form's teachers, section count and eligible-student count. No schema change, no new route. Verified: new `tests/test_admin_forms_recent_style.py` (4 passed); admin dashboard/no-pagination/search-close/Dean recent-forms/HOD overview tests pass; checked in headless Chromium (chips, search, confirm and deadline dialogs, no script errors). Known unrelated failures on an untouched `main`: 8 tests in `tests/test_recent_forms_filters.py` (`pending_ticket_count` undefined in the test harness) and `test_app.py::test_import_built_full_academic_structure` when run after earlier files. Full suite, PostgreSQL and a real-device check were not run. The old server-side filter query strings (`q`, `status`, `branch_id`, `semester_id`) are still accepted but the page no longer has controls for them.

## 2026-12-10 — Admin can review Form tickets for the whole university

Admin now has `/admin/form-tickets` (list of every department's HOD tickets: pending first, then decided) and `POST /admin/form-tickets/<id>` (Approve selected / Reject), reachable from a new "Form tickets (N pending)" button on Admin → Feedback forms. It is the Dean's flow reused, not a copy: `form_tickets._decide` now holds the approval/rejection logic for both roles (same stale-form checks, deadline rules, status writes, audit entries and HOD e-mail; the mail says "Admin <name>" instead of "Dean <name>"). `_tickets` gives an admin every branch with no Dean/HOD ownership filtering; the HOD and Dean pages and rules are unchanged. `form_tickets.html` takes the back link, decision URL and reviewer name from the route, and the note on a decided ticket reads "Admin's note" or "Dean's note" by who reviewed it. The pending-count context processor now also serves admins. No schema change. The existing ticket e-mail to admin inboxes and linked Deans is unchanged. Verified: new `tests/test_admin_form_tickets.py` plus `test_form_tickets.py`, `test_admin_forms_recent_style.py`, `test_dean_recent_forms_page.py`, `test_hod_overview_auto_filter.py` — 22 passed. Full suite, PostgreSQL and a browser check of the new page were not run. Limitation: if the Admin decides a ticket first, the Dean can no longer act on it, and the other way round.

## 2026-12-10 — Admin Feedback forms: Edit button removed

The per-row Edit button is gone from `/admin/forms`. The `/admin/forms/<id>/edit` route itself is unchanged (a failed Publish still redirects there to show what is missing). Verified: `tests/test_admin_forms_recent_style.py`, `test_admin_form_tickets.py`, `test_admin_dashboard_filter.py` — 15 passed. Full suite and browser check not run.

## Student details dialog styling

Deploy student_dashboard.html and student-theme.css together. The dialog uses the login sun and both close controls. No route, privacy or schema changes.
- python -m pytest -o addopts= -q --tb=short tests/test_student_dashboard_archived_term.py ran 6 tests, all passed.
- python -m pytest -o addopts= -q --tb=short tests/test_student_flow_changes.py tests/test_student_phase_flow.py recorded 6 passes, 4 skips and 3 failures (phase page, one submit, missing answer). The earlier handoff lists the same failures. No fresh baseline or full suite run.

## Student dashboard submitted history

Deploy student_dashboard.html, base.html and student-theme.css together. Submitted rows stack at 800px and below. The versioned stylesheet also wraps long desktop names. No route, authorization, data or schema changes.
- python -m pytest -o addopts= -q --tb=short tests/test_student_dashboard_archived_term.py tests/test_student_portal_theme.py recorded 23 passes and 2 failures before the final desktop CSS adjustment.
- python -m pytest -o addopts= -q --tb=short tests/test_student_portal_theme.py -k 'current_menu_item or feedback_categories_on_forms' reproduced both failures on clean a0ce882 (17 deselected). Security menu highlighting and a phase redirect remain unresolved.
- Headless Chrome with synthetic rows confirmed no horizontal overflow and visible View links at 320, 390, 768, 820 and 1100px after the final change. Full suite and live site not tested.

## Automatically read completed feedback notices

Deploy feedback_system/services.py and feedback_system/student.py together. No migration or manual backfill is needed. A successful single or phase submission updates unread published and deadline notices in the submission transaction. Opening /student/notifications reconciles earlier submissions before counting unread rows. Only matching student and form completion records are used. Pending forms, unrelated notices and other students are unaffected. Anonymous answers and access controls are unchanged.

- python -m pytest -o addopts= -q --tb=short tests/test_student_portal_theme.py -k 'submission_reads or mark_as_read' passed 2, deselected 18.
- python -m pytest -o addopts= -q --tb=short tests/test_student_portal_theme.py tests/test_comment_stars.py tests/test_student_dashboard_archived_term.py tests/test_hod_feedback_lab.py passed 39, failed 2, no skips or errors. Security menu highlighting and the form redirect (302 instead of 200) also failed on clean a0ce882 in the previous verification. SQLite only. Full suite and live deployment untested.

## HOD comparison by department, faculty role and phase

Deploy the HOD templates, static CSS and JS, analytics, reports, scoring and HOD route changes together. No migration. The department picker uses the shared HOD working selection and shows released departments only. Reset clears the selection. In All faculty, each teacher heads a list of subjects split by faculty role. Role labels disappear with a category filter. Each expanded score band groups entries by teacher while retaining assignment counts, scores and individual mail selections. Trend counts refer to subject results. Phase 1 and Phase 2 use recorded phase metadata or recognized titles. Other forms retain their titles. Semester release processing now preserves the explicit phase filter. No change to student anonymity or scoring formulas.

- python -m pytest -o addopts= -q --tb=short tests/test_hod_department_selector.py::test_comparison_department_scope tests/test_comparison.py tests/test_semester_release.py passed 23 tests.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_round_comparison.py tests/test_score_bands.py tests/test_overall_band_rows.py tests/test_hod_band_downloads.py tests/test_dean_no_active_semester_notice.py tests/test_band_form_name_filter.py tests/test_hod_department_selector.py tests/test_semester_release.py tests/test_release_new_phase.py tests/test_hod_release_notice.py -rs passed 85, failed 2, skipped 1 (pdfplumber unavailable), no setup errors.
- On clean local clones of 33721d8, python -m pytest -o addopts= -q --tb=short tests/test_band_form_name_filter.py::test_band_data_filters_by_form_name reproduced the empty form list and python -m pytest -o addopts= -q --tb=short tests/test_release_new_phase.py::test_migration_converts_existing_release_to_covered_phases_only reproduced the missing audit_log table.
- node --check feedback_system/static/js/hod_comparison.js passed. Headless Chrome rendered the synthetic Flask page at 320, 390 and 1280 px with no horizontal overflow. Trend toggling and score-band expansion worked. SQLite only. Full suite, live deployment and email delivery untested.

## Compact HOD comparison matrix

The HOD comparison index groups scores by teacher, subject, role and timetable. Desktop teacher names and codes span the visible rows and are vertically centered after trend filtering. Phase change uses the latest score in each numbered phase. A missing numbered counterpart shows Single phase. Legacy-only rows retain chronological comparison. The white score cards count distinct teachers within each band while exports and mail retain assignment rows. Detail and PDF views still use their previous subject grouping. Deploy the templates, Python, CSS and JS together. No migration or permission changes.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py passed 12.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_round_comparison.py tests/test_score_bands.py tests/test_overall_band_rows.py tests/test_hod_band_downloads.py tests/test_dean_no_active_semester_notice.py tests/test_band_form_name_filter.py tests/test_hod_department_selector.py tests/test_semester_release.py tests/test_release_new_phase.py tests/test_hod_release_notice.py -rs passed 86, failed 2 and skipped 1. The form-name filter returned an empty list and the migration fixture lacked audit_log. Both previously reproduced on 33721d8. Missing pdfplumber skipped one PDF check.
- node --check feedback_system/static/js/hod_comparison.js and git diff --check passed. After the CSS centering adjustment Chrome verified desktop alignment, filtering and score card expansion with synthetic data at 1280px and responsive behavior at 390px and 320px. No full suite, PostgreSQL or live deployment check.

### Timetable column

The comparison matrix shows the saved timetable code beside Subject, falling back to the current timetable code. Mobile rows include a Timetable label. Different saved codes are kept separate. No migration. Repeated both pytest commands above with the same results (12 focused passes, 86 broader passes, two existing failures and one PDF skip). Headless Chrome verified synthetic timetable codes, teacher alignment, trend filtering and band expansion at 1280, 390 and 320 px.

### Timetable filter

The HOD Comparison page lists active timetable codes for the selected department scope and semester, respecting HOD allocations. Changing department or semester clears the selection. Search, category tabs, detail pages and downloads preserve the code. Shared forms use the existing section scoring helper. Matching codes in several departments are included when all departments are selected. No migration.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py -k 'comparison' passed 14, deselected 14.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_round_comparison.py tests/test_score_bands.py tests/test_overall_band_rows.py tests/test_hod_band_downloads.py tests/test_dean_no_active_semester_notice.py tests/test_band_form_name_filter.py tests/test_hod_department_selector.py tests/test_semester_release.py tests/test_release_new_phase.py tests/test_hod_release_notice.py -rs tests/test_hod_timetable_scope.py passed 96, failed 2 (previously reproduced form-name filter and audit_log migration fixture failures), skipped 1 (missing pdfplumber). No setup errors.
- node --check feedback_system/static/js/hod_comparison.js passed. Synthetic Chrome checks verified the submitted filter value, semester reset and layout at 320, 390 and 1280 px. Full suite, PostgreSQL and live site untested.

### Dean teacher comparison graphs

Dean teacher names now open the existing HOD phase charts in Main, Lab, Second order. Both views use their own navigation and PDF endpoints. Dean department and HOD choices stay within assigned branches. Faculty category narrows the list and charts. PDF generation and rounds reports are unchanged. Deploy both route modules and comparison templates together. No migration.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -rs passed 21.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_round_comparison.py tests/test_score_bands.py tests/test_overall_band_rows.py tests/test_hod_band_downloads.py tests/test_dean_no_active_semester_notice.py tests/test_band_form_name_filter.py tests/test_hod_department_selector.py tests/test_semester_release.py tests/test_release_new_phase.py tests/test_hod_release_notice.py -rs tests/test_hod_timetable_scope.py passed 104, failed 2 (existing form-name filter and missing audit_log migration fixture), skipped 1 (missing pdfplumber).
- Verified rendered HTML with Flask tests. Live deployment, PostgreSQL and the full suite were not checked.

### Dean comparison overview

The Dean index inherits the HOD comparison matrix and replaces the photo panels and standalone phase selector with side-by-side phase columns. HOD and department selectors remain Dean-scoped. Teacher names open charts, with Stats and Compare performance under the name. Band counts use unique teachers per band in the filtered table. Dean PDF and chart requests validate timetable selection. Both portals use the comparison script for band and trend selection. Deploy routes, templates, JS and CSS together. No migration.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py -rs passed 30 on the final version.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_round_comparison.py tests/test_score_bands.py tests/test_overall_band_rows.py tests/test_hod_band_downloads.py tests/test_dean_no_active_semester_notice.py tests/test_band_form_name_filter.py tests/test_hod_department_selector.py tests/test_semester_release.py tests/test_release_new_phase.py tests/test_hod_release_notice.py -rs tests/test_hod_timetable_scope.py tests/test_dean_hides_archived_performance.py tests/test_dean_hod_scope.py passed 124, failed 5, skipped 1 before the final browser interaction fix. Existing failures cover the form-name filter, missing audit_log in a migration fixture and three Dean overview expectations. Missing pdfplumber caused the skip.
- python -m pytest -o addopts= -q --tb=short tests/test_dean_hod_scope.py -k "dashboard_has_one_view or same_department_and_semester or overview_prefills" on clean b9f231a reproduced all three Dean overview failures (19 deselected).
- node --check feedback_system/static/js/hod_comparison.js passed. Chrome rendered synthetic Dean data at 1280 and 390 px. A band selection narrowed three results to one, combining a trend updated the PDF link and clearing restored three. Full suite, PostgreSQL and deployment untested.

### Comparison results require a filter

HOD and Dean comparison indexes skip profile and score-band queries on initial visits and Reset. A valid department, academic year, semester, timetable or Dean HOD selection enables results on Apply. A remembered department, search and category alone do not activate results. Changing a dropdown hides previous results. Existing detail and PDF endpoints retain their authorization rules. Deploy both route modules, the shared template and comparison JS together. No migration.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py::test_comparison_department_scope -rs passed 24.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_round_comparison.py tests/test_score_bands.py tests/test_overall_band_rows.py tests/test_hod_band_downloads.py tests/test_dean_no_active_semester_notice.py tests/test_band_form_name_filter.py tests/test_hod_department_selector.py tests/test_semester_release.py tests/test_release_new_phase.py tests/test_hod_release_notice.py -rs tests/test_hod_timetable_scope.py tests/test_dean_hides_archived_performance.py tests/test_dean_hod_scope.py passed 126, failed 5 (same form-name, audit_log fixture and three Dean overview failures above), skipped 1 (pdfplumber unavailable).
- node --check feedback_system/static/js/hod_comparison.js and git diff --check passed. Chrome verified the initial Dean screen and hiding prior results on dropdown change with synthetic data. No live deployment or PostgreSQL verification.

### Dean teacher lookup across departments

The Dean comparison page accepts an exact employee ID or partial name, case-insensitive. Find teacher starts a fresh search across the signed-in Dean's assigned departments, independent of the dashboard department. Empty searches do not enable results. Charts and PDF links carry the lookup. Separate assignments by department, academic year, semester, timetable and role, showing department and available HOD names. Existing eligibility limits results to closed, scored, unarchived feedback. HOD portal behavior unchanged. Deploy analytics.py, dean.py and both comparison index templates together. No migration.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -k 'teacher_lookup or waits_for_selection' passed 3, deselected 21.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_dean_hides_archived_performance.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hod_scope.py tests/test_hod_department_selector.py tests/test_round_comparison.py tests/test_score_bands.py -rs passed 87, failed 3 (previously reproduced Dean dashboard links, department and semester labels, and quick-action defaults). No skips or setup errors.
- git diff --check passed. Flask test data covered repeated class names, out-of-scope rows, chart and PDF links. Browser, live deployment, full suite and PostgreSQL untested.

### Individual teacher downloads and comparison filters

HOD and Dean comparison tables now have one accessible PDF download icon beside each grouped teacher. It links to the existing role-specific single-teacher report with the page filters. Band and trend tiles still apply to the overall export. The Academic year dropdown is removed on both comparison pages. Existing year-specific URLs remain supported. Deploy the shared comparison template, stylesheet and script together. No migration or access changes.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -k teacher_download_icon passed 2, deselected 24. Inspected PDF text for two synthetic teachers per role.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs initially passed 69 with one assertion counting the tooltip and accessible name as visible text. After checking the visible link and single icon separately, 70 passed. After removing the dropdown, 70 passed again with no skips.
- node --check feedback_system/static/js/hod_comparison.js and git diff --check passed. Browser download, production, PostgreSQL and full suite untested.

### Wider comparison frame

Above 850 px the HOD and Dean comparison indexes use a 1600 px outer limit and 18% timetable column. Teacher chart layout and mobile rules stay unchanged. Deploy hod-comparison.css and hod_comparison.html together. No route, schema or permission changes.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py passed 26.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs passed 70 with no skips.
- Synthetic Dean Chrome checks measured 1568, 1233 and 343 px result frames at 1920, 1280 and 390 px without page overflow. Live site and full suite untested.

### Dean Compare performance detail

The Dean rounds route now uses dean_round_comparison.html and dean-rounds.css. Cards follow Main, Lab, Second order, with a bar for a single result, a chart for multiple results and expandable score and question history. Recorded phase labels take precedence over round numbers. Rank and peer averages still use publication order. Dean comparison filters and search scope carry into the report and back link. Existing release checks and HOD layout remain. Deploy dean.py, both Dean comparison templates and the new CSS together. No migration.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -k dean_round_comparison_page passed 1, deselected 25.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs passed 70, no skips.
- Chrome previews of synthetic single-score cards at 1440 and 390 px showed no page overflow. git diff --check passed. Live site, PostgreSQL and full suite untested.

### Dean comparison dropdowns

GET /dean/comparison?options_only=1 returns authorized department, active feedback semester and timetable choices without fetching profiles. The Dean form clears dependent selections, cancels stale requests and waits for Apply before showing results. Existing HOD allocation checks narrow results, teacher charts and comparison PDFs. Deploy dean.py, analytics.py, hod.py, comparison templates and hod_comparison.js together. No migration.

- python -m pytest -o addopts= -q --tb=short tests/test_dean_hod_scope.py -k comparison passed 2, deselected 21.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs passed 70, no skips.
- node --check feedback_system/static/js/hod_comparison.js and git diff --check passed. Local Chrome with synthetic Flask data verified switching between HODs sharing a department and semester, restoring both timetables on All HODs, and no results before Apply. PostgreSQL, full suite and production untested.

## Admin historical score import template

GET /admin/old-scores/template.xlsx requires admin access and downloads one blank sheet with the eight canonical history_import.COLUMNS headers. Employee code and batch use text formatting. Deploy admin.py, history_import.py and admin_old_scores.html together. No migration or new dependency.

- python -m pytest -o addopts= -q --tb=short tests/test_old_scores_import.py -k 'blank_template or admin_only' passed 2, deselected 15.
- python -m pytest -o addopts= -q --tb=short tests/test_old_scores_import.py tests/test_admin_teacher_directory.py tests/test_admin_teacher_assignments.py tests/test_dean_teacher_reports.py -rs initially passed 35, skipped 12 (missing pdfplumber), failed 1 because the new test assumed an empty session database. Changed the assertion to compare the before and after counts.
- python -m pytest -o addopts= -q --tb=short tests/test_old_scores_import.py -rs passed all 17 after the test correction. Verified the attachment, headers, anonymous rejection and filled template check with no database changes. The broader run was not repeated. Production and PostgreSQL untested.

### Historical score template header

Column C and the admin upload instructions now use Teacher Name. Older Teacher headers remain valid. Deploy history_import.py and admin_old_scores.html together. No migration.

- python -m pytest -o addopts= -q --tb=short tests/test_old_scores_import.py -k 'blank_template or check_import_reimport' passed 2, deselected 15.
- python -m pytest -o addopts= -q --tb=short tests/test_old_scores_import.py tests/test_admin_teacher_directory.py tests/test_admin_teacher_assignments.py -rs passed 21. Verified the generated header row locally. Live deployment untested.

### Dean Stats historical phase graphs

The Dean teacher stats view displays imported scores first, by subject, program, semester and academic year. Current feedback follows separately. Both use the comparison SVG macro, preserving missing phases and numeric zero. Score history expands per subject, source, program and semester. Existing yearly charts, forms and tables remain under Details. Existing access requires current teacher records in scope. Historical rows still match by employee code. No schema changes. Deploy admin.py, stats templates, hod_comparison_teacher.html, _phase_graph.html and dean-stats.css together.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -k dean_stats_year_graphs passed 1, deselected 26.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs tests/test_old_scores_import.py passed 88, no skips.
- Chrome with synthetic data at 1440 and 390 px showed two and one columns respectively. Score history opened and the page fit both widths. git diff --check passed. Full suite, PostgreSQL and production untested.

### Combined Dean graphs and optional Faculty Type

Supersedes the separate imported and current card layout. Deploy migration 56 through normal startup before serving the updated admin import and Stats routes. It adds historical_faculty_scores for typed records without changing historical_scores. Deploy schema, import_data, history_import, admin, stats and template changes together. The import reference guard also includes two missing form_tickets references.

Faculty Type is optional in column I. Accept Main, Lab or Second. Blank values use the original import key. Reimporting a different type adds a distinct record. An older untyped row remains until explicitly removed. Dean Stats groups by normalized subject and role and labels inferred roles when only one role exists. Otherwise untyped data stays unspecified. Phase scores remain separate by year, source, department and semester. Current forms of the same type within those groups are averaged. Existing Dean access rules remain.

- python -m pytest -o addopts= -q --tb=short tests/test_old_scores_import.py passed 18 before adding upgrade coverage.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -k 'dean_stats_year_graphs or dean_type_matching' passed 2, deselected 26.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs tests/test_old_scores_import.py tests/test_hod_dean_delete_references.py passed 108, failed the user reference registry test for two missing form ticket fields. python -m pytest -o addopts= -q --tb=short tests/test_hod_dean_delete_references.py -k user_references_lists_every_foreign_key_to_users reproduced the failure then passed after the registry correction, 18 deselected.
- python -m pytest -o addopts= -q --tb=short tests/test_old_scores_import.py -k 'upgrade_preserves or live_faculty' passed 2, deselected 18.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs tests/test_old_scores_import.py passed 92, no skips. Chrome checked synthetic combined graphs and current form drilldown at 1440 and 390 px. SQLite upgrade from 55 tested. PostgreSQL, production and full suite untested.

### Dean year-by-year graph

The shared subject and faculty type cards now plot academic years chronologically with Phase 1, Phase 2 and Overall series. For each year, average available results within a phase, then average available phases equally. Missing phases remain gaps and zero is retained. The headline shows the latest annual average. Individual entries remain in the table. Migration 56 and the optional Excel column described above still apply.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -k "dean_stats_year_graphs or dean_type_matching or annual_scores" passed 3, deselected 26.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs tests/test_old_scores_import.py passed 93 with no skips. Chrome previews of synthetic data verified three years at 1440 and 390 px without horizontal overflow. Longer series can scroll within the chart. No production or PostgreSQL run.

### Dean Stats single-subject annual line

The Dean Stats selector shows one subject and faculty type at a time. A green line plots the overall score by academic year. The expandable history retains the phase scores and current feedback form links. The vertical scale adapts to available scores. No scoring, permission or database changes. Deploy admin.py, both Stats templates, dean-stats.css and dean_stats.js together.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -k "dean_stats_year_graphs or dean_type_matching or annual_scores" passed 3, deselected 26.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs tests/test_old_scores_import.py passed 93. No skips or errors.
- node --check feedback_system/static/js/dean_stats.js and git diff --check passed. After adjusting axis labels, Chrome verified the selector, history and five synthetic years at 390 and 1440 px. Long histories can scroll horizontally. Live site and full suite untested.

### Dean Stats score colors

On /dean/teachers/<id>/stats, green marks the latest scored year, orange the previous scored year and black older scores. Each segment uses its destination year's color. History ranks scored phases separately within each subject and role. Undated data stays black. Deploy admin.py, both Stats templates and dean-stats.css together. No schema, permission, scoring or Compare performance route changes.

- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py -k "dean_stats_year_graphs or annual_scores" passed 2, deselected 27.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_hod_department_selector.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py -rs tests/test_old_scores_import.py passed 93 with no skips or errors.
- Headless Chrome verified five synthetic years at 390 and 1440 px, selector and history. Full suite, dark mode and production unverified.

### Copy symbols in HTML email

Shared code boxes and HOD/Dean onboarding credentials now show a decorative copy symbol outside each selectable value. Use the mail app's Copy action. No scripts, extra links, plain text changes, migrations or authentication changes. Deploy mailer.py for new messages.
- python -m pytest -o addopts= -q --tb=short tests/test_mailer.py tests/test_student_email_code_login.py tests/test_hod_dean_mail_delete.py tests/test_admin_change_email.py tests/test_form_open_mail.py tests/test_form_open_mail_wizard.py -rs passed 64 with no skips or errors before final spacing adjustment.
- python -m pytest -o addopts= -q --tb=short tests/test_mailer.py passed 4 after spacing adjustment. Checked sample HTML at 390px in Chrome. No live inbox or full suite verification.

### HOD invitation after email correction

Admin HOD edit, Dean assigned HOD edit and admin photo email edits rotate the temporary password for active HODs with incomplete onboarding and must_change_password=1 on a changed address. Save the hash and clear stale reset codes before sending only to the new address. Personal passwords are preserved. Existing role, scope and CSRF checks apply. Admin or Dean can choose Edit → Resend login details → Save changes for an already corrected address or failed delivery. A failed send leaves the old password invalid. No automatic backfill. SMTP acceptance does not confirm delivery.
Deploy admin.py, photos.py, dean.py, both HOD list templates, the shared dialog and hod_edit.js together. Existing mail settings apply. No migration (schema 56).
- python -m pytest -o addopts= -q --tb=short tests/test_edit_hod_details.py tests/test_admin_change_email.py passed 11 before transaction cleanup.
- python -m pytest -o addopts= -q --tb=short tests/test_edit_hod_details.py tests/test_admin_change_email.py tests/test_dean_add_one_hod.py tests/test_dean_school_import.py tests/test_admin_hod_dean_page_layout.py tests/test_hod_dean_mail_delete.py tests/test_mailer.py tests/test_admin_teacher_emails.py -rs passed 48 after cleanup with no skips or errors.
- node --check feedback_system/static/js/hod_edit.js and git diff --check passed. Tests used SQLite and mocked mail. Live SMTP, PostgreSQL, browser UI and full suite unverified.

### Copy buttons for email credentials and OTPs

Gmail cannot run a clipboard action inside standard HTML mail. New HTML messages link to GET /email-copy. Pressing a button redeems the link once via CSRF-protected POST. The same page can copy both login fields. Clipboard denial selects the text for manual copy. The plain message and standard authentication checks remain unchanged.

Deploy auth.py, mailer.py, email_copy.py, schema.py, email_copy.html, email-copy.css and email_copy.js together. Startup migration 57 adds email_copy_links and an expiry index. Configure APP_BASE_URL to the trusted HTTPS portal origin. Vercel falls back to VERCEL_PROJECT_PRODUCTION_URL or VERCEL_URL. Without a trusted HTTPS base, mail still contains selectable text. Existing emails are unaffected.

Treat the link as confidential. Anyone with the full fragment can redeem it before first use or expiry. Only encrypted values and a key digest are stored. Lifetime is 10 minutes for account details and the stated lifetime for OTPs. Redemption deletes the row. Unused expired rows are purged on later issuance. Link expiry is independent of the underlying code/password, and copying never validates a code. No real messages sent.
- python -m pytest -o addopts= -q --tb=short tests/test_email_copy.py tests/test_mailer.py -rs tests/test_edit_hod_details.py tests/test_hod_dean_mail_delete.py tests/test_student_email_code_login.py tests/test_admin_change_email.py tests/test_admin_init_login.py tests/test_email_lock_stepa.py passed 64, skipped 1 retired email-lock race at test_email_lock_stepa.py:90.
- python -m pytest -o addopts= -q --tb=short tests/test_email_copy.py tests/test_mailer.py -rs passed 9 including subsequent isolated SQLite v56 upgrade, repeated migration and Vercel fallback tests.
- node --check feedback_system/static/js/email_copy.js and git diff --check passed. Local Chrome at 390px with simulated clipboard verified exact synthetic values, denied access and clearing. Actual Gmail, production SMTP, PostgreSQL and full suite unverified.

### CRT question set restricted to Main Faculty

Supersedes the earlier HOD question sets by faculty category mapping. Main offers Phase 1, Phase 2 and CRT. Lab offers Lab only. Second offers Phase 1 and Phase 2. The HOD creation wizards, refreshed lists and submission checks use the same mapping, including customized shared sets with a base key. Independent sets, existing forms, permissions and responses are unchanged. Deploy feedback_system/hod_feedback.py and reload open builders. No migration.
- python -m pytest -o addopts= -q --tb=short tests/test_hod_feedback_department.py -k "question_sets or saves_selected_questions" passed 7, deselected 34.
- python -m pytest -o addopts= -q --tb=short tests/test_hod_feedback_department.py tests/test_hod_feedback_wizard_second_lab.py tests/test_hod_feedback_main.py tests/test_hod_feedback_lab.py tests/test_hod_timetable_scope.py tests/test_question_sets.py tests/test_admin_shared_questions.py -rs passed 90 with no skips or errors.
- git diff --check passed. Live site and full suite untested.

### Suggestions stay active across semester archives

Supersedes the earlier automatic archive policy. Semester archiving leaves management suggestions untouched and reports zero suggestions moved. Admin and Dean lists, counts and Excel exports use resolution status. Pending and in-progress suggestions from older archives are active again without modifying old timestamps. Resolved suggestions remain archived. No change to access scope, student identity exposure or permissions. Deploy complaints.py and semester_lifecycle.py together. No migration.
- python -m pytest -o addopts= -q --tb=short tests/test_archive_complaints.py -rs passed 6.
- python -m pytest -o addopts= -q --tb=short (Get-ChildItem tests/test_*complaint*.py).FullName tests/test_semester_lifecycle.py tests/test_hod_hides_archived_terms.py tests/test_hod_semester_import.py -rs passed 110, skipped 5 requiring isolated PostgreSQL and failed 2. The obsolete semester suggestion assertion was updated. The other failure, test_student_fresh_phase_after_promotion, expects contiguous Academic year text that the dashboard renders in separate dt and dd elements.
- python -m pytest -o addopts= -q --tb=short tests/test_semester_lifecycle.py -k suggestions -rs passed 1, deselected 44. python -m pytest -o addopts= -q --tb=short tests/test_semester_lifecycle.py -k suggestion -rs passed both including the updated assertion, deselected 43.
- python -m pytest -o addopts= -q --tb=short tests/test_hod_semester_import.py::test_student_fresh_phase_after_promotion reproduced the same failure in a temporary git archive of unchanged 71eb18f. Dashboard unaffected by this patch. git diff --check passed. Full suite and live data untested.

### Admin OTP deletion of one department semester

Admin dashboard → Semester archive → Delete opens GET /admin/semesters/<token>/delete for a listed active or archived department, year and semester. Includes HOD imports. The legacy import registry has no reliable uploader or department column, so this is term-wide regardless of importer. POST send requires an explicit keep/discard decision and matching preview digest. POST delete requires the same admin session and OTP issued to DELETE_OTP_EMAIL for that snapshot and choice. Lifecycle lock and recheck precede permanent deletion. Mail failure, conflicting scores, cross-term forms or a stale preview stop removal. Existing restricted HOD import removal and regular archive behavior are unchanged.

Removal includes forms, drafts, submissions, responses, publications, management suggestions of every status, term assignments, enrollments, timetables and lifecycle records. User accounts, audit history, independent historical scores and other terms stay. Shared upload fingerprints stay until the last timetable of that year/semester is removed. The keep option stores only available Phase 1/2 aggregate percentages in historical_faculty_scores using existing scoring and separate teacher, department, year, semester, subject and faculty type. Individual answers and comments are not retained. Deploy admin.py, semester_delete.py, admin_dashboard.html, admin_semesters.html and admin_semester_delete.html together. Existing SMTP settings and DELETE_OTP_EMAIL required. No migration (schema 57).

- python -m pytest -o addopts= -q --tb=short tests/test_admin_semester_delete.py -rs initially 2 passed and 2 failed (missing legacy subject snapshot and missing fixture department). After fixes and rollback coverage 5 passed. Final run with history conflict coverage and extra scope guards 6 passed.
- python -m pytest -o addopts= -q --tb=short tests/test_admin_semester_delete.py tests/test_hod_import_delete_term.py tests/test_import_delete.py tests/test_semester_lifecycle.py tests/test_archive_complaints.py tests/test_old_scores_import.py -rs 87 passed, 5 skipped requiring isolated PostgreSQL (FFS_TEST_PG_ADMIN_URL). Started before final guards and conflict test.
- git diff --check passed. Synthetic local Chrome preview at 390 and 1200 px. Live mail, production data, full suite and PostgreSQL untested.

### Automatic suggestion archiving by semester
Supersedes "Suggestions stay active across semester archives". Admin and Dean tabs, counts and filtered Excel exports follow the linked timetable's department, academic year and semester, including previously archived terms. Restore returns unresolved suggestions to Active. Resolved items stay archived. Unlinked suggestions follow resolution status alone. Added year and description filters. No migration, status edits or changes to OTP deletion. Deploy the updated application and restart. Live data and full suite untested.

- python -m pytest -o addopts= -q --tb=short tests/test_archive_complaints.py tests/test_semester_lifecycle.py -k "complaint or suggestion" -rs — 8 passed, 43 deselected before adding the final restore test.
- python -m pytest -o addopts= -q --tb=short (Get-ChildItem tests/test_*complaint*.py).FullName tests/test_semester_lifecycle.py tests/test_admin_semester_delete.py -rs — 96 passed, 5 skipped requiring isolated PostgreSQL (FFS_TEST_PG_ADMIN_URL).

### PostgreSQL follow-up for 8677545
Ran python -m pytest -o addopts= -v --tb=short tests/test_semester_lifecycle.py::test_postgres_lifecycle_lock_order -rs with FFS_TEST_PG_ADMIN_URL set to an isolated temporary local PostgreSQL 17.11 instance. All 5 previously skipped cases passed in 24.07s (close, archive_summary, strict_promotion, target_import, create_form). The earlier 96 passes were a separate run. No live database access or application changes.

### Mounted email links
OTP and credential copy links and staff invitation login URLs include the configured mount once when Flask already supplies it. Existing trusted HTTPS copy base and redemption checks remain unchanged. Deploy and restart, then request fresh email. No migration. Live college configuration and delivery untested.
- python -m pytest -o addopts= -q --tb=short tests/test_email_copy.py -rs — 8 passed.
- python -m pytest -o addopts= -q --tb=short tests/test_email_copy.py tests/test_mailer.py tests/test_hod_dean_mail_delete.py tests/test_student_email_code_login.py -rs — 45 passed, 1 failure in test_import_emails_credentials before import because the fixture had no branch.
- Added a synthetic branch to that test. python -m pytest -o addopts= -q --tb=short tests/test_hod_dean_mail_delete.py -rs — 2 passed. Full suite untested.

### HOD opening notices across separate publishes
Deploy form_open_mail.py and schema.py together and restart workers for startup migration 58. Unique claims group Main, Lab and Second by student, academic year, semester and phase. Unphased forms share a custom bucket. Mixed-phase batches still send once with the earliest deadline in that batch. Eligibility, manual reminders and in-app notifications are unchanged. Earlier sends cannot be backfilled. Claims store IDs and phase, cascade on permanent form or user deletion, and commit before SMTP. Failed sends release claims. If a worker dies after reservation an unsent message may be suppressed. Use pending reminders for recovery.
- python -m pytest -o addopts= -q --tb=short tests/test_form_open_mail.py -rs passed 24 on SQLite. Passed 24 again via pytest.main(['-o','addopts=','-q','--tb=short','tests/test_form_open_mail.py','-rs']) with the fixture URL pointed at temporary PostgreSQL 17.
- python -m pytest -o addopts= -q --tb=short tests/test_form_open_mail.py tests/test_form_open_mail_wizard.py tests/test_mailer.py tests/test_admin_semester_delete.py tests/test_email_copy.py -rs passed 42 and skipped 2 missing sessions. Added synthetic timetable fallback, then python -m pytest -o addopts= -q --tb=short tests/test_form_open_mail_wizard.py -rs passed both. Mocked email. Full suite, college deployment and live SMTP untested.

### Dean employee ID lookup for archived semesters
The Dean comparison teacher field accepts a complete, unique employee code (case insensitive) to include archived terms across assigned departments. Name and partial searches retain active-term rules. Archived assignments are labelled. The matching teacher chart, rounds, PDF and Stats links retain the lookup. Stats filters imported history by assigned department code or name for exact lookup. HOD and ordinary Dean performance views remain unchanged. The lookup requires existing scored feedback. Deleted records and imported-only teachers are outside this change. Deploy dean.py, admin.py and templates/dean_comparison.html together and restart. No migration.
- python -m pytest -o addopts= -q --tb=short tests/test_dean_hides_archived_performance.py -rs initially passed the existing test, then 1 passed and 1 failed because the assertion also examined the timetable dropdown. After restricting the assertion to results, 2 passed.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py tests/test_old_scores_import.py -rs passed 79 with no skips after adding the archived label and fully archived department scenario. Synthetic SQLite, mocked score calculation in the new test. Full suite, PostgreSQL and live college data untested.

## Admin teacher pages hide archived semesters (2026-12-22)

Assignments and directory session/subject counts skip archived semesters; restoring brings them back. No data is deleted and no migration is needed. Test: tests/test_admin_hides_archived_assignments.py.

### Admin archived assignments, Dean review emails and HOD card labels
Applied the three supplied patches on 5568930. Admin assignment lists and counts hide archived terms until restored. Dean review emails group scores by teacher in HTML, keeping the plain text version. HOD score cards identify Main, Lab and Second Faculty. Dean exact employee ID archive access tests passed. No schema change. Deploy services.py, dean.py and templates/_hod_bands.html together and restart workers.
- python -m pytest -o addopts= -q --tb=short tests/test_admin_hides_archived_assignments.py tests/test_dean_hod_review_email_table.py tests/test_hod_band_card_category.py -rs passed 3.
- python -m pytest -o addopts= -q --tb=short tests/test_admin_hides_archived_assignments.py tests/test_dean_hod_review_email_table.py tests/test_hod_band_card_category.py tests/test_admin_teacher_assignments.py tests/test_dean_performance_interactions.py tests/test_dean_request_tracking.py tests/test_dean_hides_archived_performance.py tests/test_score_bands.py tests/test_hod_band_downloads.py tests/test_dean_band_downloads.py tests/test_mailer.py -rs passed 86, failed 3, skipped 1 because pdfplumber was unavailable.
- python -m pytest -o addopts= -q --tb=short tests/test_dean_performance_interactions.py::test_apply_shows_summary_and_only_selected_band_opens_cards tests/test_dean_performance_interactions.py::test_performance_requires_all_choices_before_scoring tests/test_hod_band_downloads.py::test_teacher_cannot_download -rs reproduced the same three failures in a temporary git archive of unchanged 5568930. Two Dean UI assertions expect different form markup and prompt text. The HOD download test lacks an active teacher fixture.
- SQLite with temporary FEEDBACK_DB, AUTO_IMPORT=0 and database URLs cleared. No live SMTP, PostgreSQL, browser or full-suite run.

### HOD dashboard form phase filter
Applied add-form-phase-filter.patch alongside the three prior local patches. All form phases shows separate results. Both phases combines available Phase 1 and Phase 2 scores per teacher, subject, timetable and category. The filter also applies to score-band downloads and teacher email selection. Deploy hod.py, hod_dashboard.html and _hod_bands.html together. No migration.
- python -m pytest -o addopts= -q --tb=short tests/test_band_form_name_filter.py tests/test_hod_band_card_category.py -rs initially passed 4 and failed 1 legacy form-name test because synthetic scores had no form records. Mocking _hod_active_scores for the synthetic rows gave 5 passes on rerun.
- python -m pytest -o addopts= -q --tb=short tests/test_band_form_name_filter.py tests/test_hod_band_card_category.py tests/test_overall_band_rows.py tests/test_hod_archived_overview.py tests/test_score_bands.py tests/test_admin_hides_archived_assignments.py tests/test_dean_hod_review_email_table.py tests/test_dean_hides_archived_performance.py -rs passed 31 with no skips. Temporary SQLite, git diff --check clean. No live email, browser, PostgreSQL or full suite verification.

### Admin semester totals and mixed ticket decisions
Admin dashboard counts now use active timetables, distinct enrolled students, assigned Main/Lab/Second teachers, participating branches, active sessions and associated forms. Unassigned directory entries no longer inflate totals with or without filters. OTP deletion, account retention and historical percentages are unchanged.
HOD, Dean and Admin ticket pages summarize visible form decisions and show row outcomes. Mixed batches show approved/rejected counts. Approval applies a new deadline only to selected forms. Separate messages go to the requesting HOD per nonempty outcome after commit. Existing mixed decisions display correctly without sending retroactive messages.
Deploy feedback_system/services.py, feedback_system/form_tickets.py and feedback_system/templates/form_tickets.html together and restart workers. No migration. Local synthetic data with mocked mail. Full suite, browser, college database and SMTP delivery untested.
- python -m pytest -o addopts= -q --tb=short tests/test_dashboard_active_only.py tests/test_admin_semester_delete.py -rs passed 9.
- python -m pytest -o addopts= -q --tb=short tests/test_dashboard_active_only.py tests/test_admin_semester_delete.py tests/test_admin_dashboard_filter.py tests/test_admin_teacher_assignments.py tests/test_admin_hides_archived_assignments.py tests/test_dean_hides_archived_performance.py -rs passed 18 on SQLite.
- python -m pytest -o addopts= -q --tb=short tests/test_partial_form_tickets.py -rs passed 2.
- python -m pytest -o addopts= -q --tb=short tests/test_partial_form_tickets.py tests/test_form_tickets.py tests/test_admin_form_tickets.py tests/test_close_phase.py tests/test_form_deadline_change.py -rs passed 26 on SQLite using a synthetic FEEDBACK_XLSX from the HOD import test helper.
- python -m pytest -o addopts= -q --tb=short tests/test_dashboard_active_only.py tests/test_admin_semester_delete.py tests/test_partial_form_tickets.py -rs passed 11 with FFS_TEST_PG_ADMIN_URL pointing at a disposable local PostgreSQL 17 instance.

### Dean contact email signature

Dean correspondence to HODs and teachers includes a profile-based inline signature and a plain-text contact. The QR contains a locally generated vCard with Aditya University and the feedback portal. No phone field exists. OTP and Admin mail remain unsigned. Deploy dean_signature.py and static/img/dean-sun.png with the updated mailer, dean and form_tickets modules. No migration.

Isolated SQLite checks with synthetic data
- python -m pytest -o addopts= -q --tb=short tests/test_dean_hod_scope.py::test_publishing_phase_emails_its_hods_once tests/test_partial_form_tickets.py tests/test_mailer.py -rs — 7 passed.
- python -m pytest -o addopts= -q --tb=short tests/test_dean_hod_scope.py::test_publishing_phase_emails_its_hods_once tests/test_partial_form_tickets.py tests/test_mailer.py tests/test_dean_signature.py tests/test_dean_performance_interactions.py::test_mail_teacher_only -rs — initially 9 passed and one test expected adjacent ORG and URL fields despite TITLE. Corrected the assertion and reran, 10 passed.
- python -m pytest -o addopts= -q --tb=short tests/test_dean_hod_scope.py::test_publishing_phase_emails_its_hods_once tests/test_partial_form_tickets.py tests/test_mailer.py tests/test_dean_signature.py tests/test_dean_performance_interactions.py tests/test_dean_request_tracking.py tests/test_dean_request_form.py tests/test_dean_action_assignment.py tests/test_form_tickets.py tests/test_admin_form_tickets.py tests/test_dean_hod_review_email_table.py -k "mail or email or ticket or signature or publishing_phase or request_goes" -rs — 39 passed, 47 deselected, no skips or errors.
- QR decoded at widths 1440, 584, 500, 390 and 320 pixels using zxing-cpp after increasing QR size. Mock SMTP only. No live client or physical device check.
Reduced the Dean signature QR tile from 456 to 396 px and inset its frame. Sample vCard verified with zxing-cpp at 1440, 584, 500, 390 and 320 px after resizing. python -m pytest -o addopts= -q tests/test_dean_signature.py tests/test_mailer.py -rs passed 6 tests with no skips. No migration or live mail test.
Reference layout supersedes prior QR dimensions. Reduced tile to 220 px above full accreditation strip. Sample vCard decoded at 1440, 906 and 584 px, failed at 500, 390 and 320 px, so zoom may be needed. python -m pytest -o addopts= -q tests/test_dean_signature.py tests/test_mailer.py -rs passed 6 with no skips. No migration.

### Shared department codes for different study years

School Deans use My HODs to choose Years 1–4 when adding a HOD (POST /dean/hods/add-one), or supply the optional allowed_years CSV column on /dean/hods/import (e.g. 2|3|4). Blank keeps an unsplit department. For an existing sole HOD, expand the department on My HODs and save the years first (POST /dean/hods/<hod_id>/years/<branch_id>, Dean only, CSRF, ownership and record checks). A different school Dean can then enter the same public code with disjoint years. The first name is retained. One year grouping per Dean per public department, recurring each academic year. Multiple departments can be assigned together. Legacy Deans without school codes retain their existing workflow.

Deploy the module, routes, templates and schema together. Use normal startup migrations through v59 on SQLite or PostgreSQL before serving requests. Back up first. New department_years and department_labels preserve separate branch IDs for authorization. No automatic reassignment of previous enrollments, alias codes or history. Do not assume a numeric suffix denotes a year. Mixed existing years that cannot be split without moving records, and orphaned assignments after a Dean account deletion, need administrator review. Internal branch keys may appear in administrative or older raw reports.

Both HODs use the same sheet name on /hod/import. At a handoff use a normal upload under the receiving HOD, with the correct semester and academic year. The archived class picker stays inside the original scope. Student identity, archive requirements, term conflicts and unrelated transfer protection remain in place. HOD template and semester options follow ownership. The locked importer validates the destination again. No production data, live accounts or SMTP exercised.

Verification with synthetic data, isolated SQLite unless indicated
- python -m pytest -o addopts= -q tests/test_department_years.py --tb=short -rs passed 3 on SQLite and 3 on disposable PostgreSQL 17 via FFS_TEST_PG_ADMIN_URL. Earlier runs passed 2 before the third test was added. The first three-test run had one fixture failure due to a missing required designation header. Corrected the CSV fixture and reran.
- python -m pytest -o addopts= -q tests/test_dean_add_one_hod.py tests/test_dean_school_import.py --tb=short -rs passed 21.
- python -m pytest -o addopts= -q tests/test_hod_semester_import.py tests/test_hod_import_listing.py tests/test_dean_hod_scope.py --tb=short -rs passed 46, failed 4.
- python -m pytest -o addopts= -q tests/test_hod_semester_import.py::test_student_fresh_phase_after_promotion tests/test_dean_hod_scope.py::test_dashboard_has_one_view_link_per_hod_with_teachers_anchor tests/test_dean_hod_scope.py::test_same_department_and_semester_rows_are_told_apart tests/test_dean_hod_scope.py::test_overview_prefills_quick_action_filters --tb=short -rs reproduced all four failures on an unchanged git archive of cd30a07. They concern the student academic-year label and Dean dashboard links, timetable labels and quick action filters.
- python -m pytest -o addopts= -q tests/test_department_years.py tests/test_dean_add_one_hod.py tests/test_dean_school_import.py tests/test_edit_hod_details.py tests/test_hod_semester_import.py tests/test_hod_import_listing.py tests/test_dean_hod_scope.py tests/test_dean_removed_hod_departments.py --tb=short -rs passed 81, failed 6 (before adding the CSV test). The four listed above and two removed-HOD dashboard expectations failed.
- python -m pytest -o addopts= -q tests/test_dean_removed_hod_departments.py --tb=short -rs on unchanged cd30a07 passed 4 and reproduced both additional failures involving Dept RC on /dean/. No skips or test errors in these runs. Full repository suite not run.

### Study year handoff after archiving
Dean My HODs (POST /dean/hods/<hod_id>/years/<branch_id>) now ignores archived terms and deleted records when releasing years. Active terms still block removal and identify the semester. The original branch retains archived feedback. A different Dean may claim a released year and import a fresh academic term with the common sheet name. Import checks prevent recreating the same archived public department, semester and academic year under the new branch. Restoring the historical semester requires returning that year to its original allocation first. No change to role checks, CSRF, or record ownership. Deploy the updated Python files and dean_hods.html together on schema 59. No new migration, production access or alias conversion.

Synthetic verification
- python -m pytest -o addopts= -q tests/test_department_years.py::test_archived_first_year_stays_with_original_dean --tb=short -rs passed 1.
- python -m pytest -o addopts= -q tests/test_department_years.py tests/test_semester_lifecycle.py tests/test_hod_import_listing.py tests/test_hod_semester_import.py::test_continue_archived_class --tb=short -rs passed 51 with 5 PostgreSQL-only skips on SQLite.
- python -m pytest -o addopts= -q tests/test_department_years.py tests/test_semester_lifecycle.py::test_import_into_archived_term_is_refused --tb=short -rs passed 5 with FFS_TEST_PG_ADMIN_URL on disposable PostgreSQL 17.
- python -m pytest -o addopts= -q tests/test_semester_lifecycle.py::test_postgres_lifecycle_lock_order --tb=short -rs passed all 5 skipped cases on disposable PostgreSQL 17. No failures or errors in these runs. Full repository suite not run.

### Public department labels in Admin
Admin HOD / Dean Accounts, allocation chips, dashboard selectors and shared timetable, student and form queries use public department codes. The HOD edit dialog labels year assignments separately and resolves distinct values to branch IDs on the server. Existing permission checks remain in place. Deploy updated admin.py, services.py and the two templates together on schema 59. No data rewrite or new migration. Stored historical snapshots and raw exports were not rewritten. No live server check.
- python -m pytest -o addopts= -q tests/test_department_years.py::test_admin_shows_public_codes_and_edits_correct_hod --tb=short -rs passed 1 on SQLite and 1 on isolated PostgreSQL 17 with FFS_TEST_PG_ADMIN_URL.
- python -m pytest -o addopts= -q tests/test_admin_hod_dean_page_layout.py tests/test_edit_hod_details.py tests/test_department_years.py tests/test_dashboard_active_only.py --tb=short -rs passed 21 on SQLite. No failures, errors or skips. Full repository suite not run.

### Semester-specific Admin student directory

GET /admin/students lists each student account once. The branch filter and count use the latest unarchived timetable, falling back to the newest archived one. Account status is separate. GET /admin/students/<uid> limits timetable, feedback and progress to the selected enrollment. Invalid or unrelated timetable IDs return 404. No migration or data changes. Deploy the service, admin route and templates together.

Verified locally with synthetic data. No failures or skips in these runs. Full suite and college deployment untested.
- SQLite, 2 passed — python -m pytest -o addopts= -q tests/test_admin_students_ui.py --tb=short -rs
- SQLite, 18 passed including those 2 — python -m pytest -o addopts= -q tests/test_admin_students_ui.py tests/test_student_dashboard_archived_term.py tests/test_dashboard_active_only.py tests/test_department_years.py tests/test_semester_lifecycle.py::test_history_is_term_labelled_and_includes_archived tests/test_semester_lifecycle.py::test_history_pages_respect_role_scope --tb=short -rs
- Temporary PostgreSQL 17, 1 passed — python -m pytest -o addopts= -q tests/test_admin_students_ui.py::test_semester_picker_and_single_student_row --tb=short -rs

### Admin creation of shared question sets

GET /admin/question-sets?key=new opens the editor. Admin-only POST /admin/question-sets creates or revises sets with CSRF and revision checks. Names are unique across shared sets. The faculty type chosen at creation applies to new HOD category forms and overrides. Built-in CRT stays Main only, Lab stays Lab only. Existing forms and private copies remain intact. Deploy admin.py, services.py, hod_feedback.py and admin_question_sets.html together. Custom sets use keyed JSON in the existing revision table. No migration needed.

- Temporary PostgreSQL 17 — python -m pytest -o addopts= -q tests/test_admin_shared_questions.py --tb=short -rs — 2 passed.
- SQLite — python -m pytest -o addopts= -q tests/test_admin_shared_questions.py tests/test_question_sets.py tests/test_hod_feedback_department.py tests/test_admin_students_ui.py --tb=short -rs — first 45 passed and 10 failed due to missing branch in test setup. After adding a synthetic fallback branch 55 passed, no skips.
- Node via stdin checked publish states with a mocked DOM. Initial harness failed to extract the script on Windows. Corrected extraction passed. git diff --check passed with line ending warnings. Full suite, browser and live college server untested.

### Admin department form creation

/admin/forms/new now replaces the old creation page with active Dean, assigned HOD and department selectors and shared HOD category cards. Existing draft editing remains. Admin-only /admin/forms/department/<dean_id>/<hod_id>/<department_id>/... routes reuse all three HOD creation workflows, revalidate assignments, use HOD allocations and deadlines, and record the signed-in Admin as creator and audit actor. Admin sees published shared sets only. Deploy routes, templates, CSS and JS together. No migration.

- python -m pytest -o addopts= -q tests/test_admin_department_forms.py --tb=short -rs — one pass each on SQLite and disposable PostgreSQL 17, including all three publish paths with mail mocked. PostgreSQL passed again after the final template changes.
- python -m pytest -o addopts= -q tests/test_admin_department_forms.py tests/test_hod_feedback_department.py tests/test_admin_shared_questions.py tests/test_admin_dashboard_filter.py tests/test_form_auth_stepd.py::test_new_form_page_starts_with_department_selection tests/test_admin_students_ui.py --tb=short -rs — 52 passed on SQLite before final styling and HOD link cleanup. No skips, errors or failures.
- node --check feedback_system/static/js/hod_feedback_main.js and git diff --check passed. Full suite, browser rendering and live deployment untested. Local Python Playwright was unavailable.

### Admin teacher status layout

/admin/people/teachers/<uid> uses responsive class cards and status history, with replacement input enabled and required when Replace is selected. Existing Admin authorization, confirmation, CSRF, leave and reassignment handlers remain unchanged. Deploy admin_person_teacher.html and css/admin_teacher_status.css together. No schema change.

- python -m pytest -o addopts= -q tests/test_people_status.py --tb=short -rs — 15 passed.
- python -m pytest -o addopts= -q tests/test_people_status.py tests/test_admin_teacher_assignments.py tests/test_admin_students_ui.py --tb=short -rs — 18 passed including the 15 above. No skips or failures.
- Local headless Chrome with synthetic records verified the replacement input and horizontal fit at desktop and in a 390px frame. git diff --check passed. Full suite, PostgreSQL and live deployment were not tested for this UI update.

### Replacement teacher preview

Admin teacher status shows the matched active teacher's name, employee ID and existing authenticated photo URL. Missing photos use the existing initials fallback. Deploy the template and admin_teacher_status.css together. No backend or schema change.
- python -m pytest -o addopts= -q tests/test_people_status.py::test_replacement_photo_choices --tb=short -rs — 1 passed.
- python -m pytest -o addopts= -q tests/test_people_status.py tests/test_admin_teacher_assignments.py tests/test_admin_students_ui.py --tb=short -rs — 19 passed including the above, no skips or failures.
- Chrome 390px synthetic preview checked lowercase input, clearing an invalid match, switching actions and the initials response embedded locally. Live photos, PostgreSQL and full suite untested.

### Admin Quick Actions

Removed the Bulk create forms shortcut from admin_dashboard.html. Admin Forms still links to /admin/forms/bulk. Deploy the template only. No route, permissions or database changes.
- python -m pytest -o addopts= -q tests/test_admin_dashboard_filter.py::test_quick_actions_follow_department_and_reset_clears_it --tb=short -rs — 1 passed.
- python -m pytest -o addopts= -q tests/test_admin_dashboard_filter.py tests/test_dashboard_active_only.py tests/test_admin_department_forms.py --tb=short -rs — 9 passed including the above. No failures or skips. Local SQLite only. Full suite and live deployment untested.

### Admin deleted forms

GET /admin/forms?include_deleted=1 now requests deleted_only from list_forms. Other callers retain include_deleted semantics. The deleted list keeps search and filters and shows Deleted and the existing Admin CSRF-protected Restore action only. Deploy admin.py, services.py, admin_forms.html and hod_overview.js together. No migration.
- python -m pytest -o addopts= -q tests/test_admin_deleted_forms.py --tb=short -rs — 1 passed on SQLite and 1 on disposable PostgreSQL 17.
- python -m pytest -o addopts= -q tests/test_admin_deleted_forms.py tests/test_admin_dashboard_filter.py tests/test_admin_department_forms.py tests/test_dashboard_active_only.py tests/test_admin_shared_questions.py --tb=short -rs — 12 passed on SQLite including the focused test. No skips or failures.
- node --check feedback_system/static/js/hod_overview.js and git diff --check passed. Full suite, browser and deployment untested.

### Permanent deletion of one deleted form

The deleted list now offers Restore and Delete permanently. Admin-only GET and POST /admin/forms/<fid>/permanent-delete require review and a separate emailed OTP for deletion. The server rechecks the deletion snapshot under lock, removes form dependencies and logs the operation in one transaction. Existing classes and unrelated forms remain. Deploy admin.py, services.py, admin_forms.html and admin_form_purge.html with DELETE_OTP_EMAIL and working mail. No migration.
- python -m pytest -o addopts= -q tests/test_admin_deleted_forms.py --tb=short -rs — 2 passed each on SQLite and disposable PostgreSQL 17.
- python -m pytest -o addopts= -q tests/test_admin_deleted_forms.py tests/test_admin_dashboard_filter.py tests/test_admin_department_forms.py tests/test_dashboard_active_only.py tests/test_admin_shared_questions.py --tb=short -rs — 13 passed on SQLite including the two focused tests. No failures or skips. git diff --check passed. Mock mail and synthetic data only. Full suite and live delivery untested.

## HOD/Dean forgot password by e-mail OTP (2026-12-23)

- `/forgot-password` now e-mails a 6-digit OTP to HOD and Dean even when an authenticator is set up; app and backup codes are not accepted for their reset. Student/Teacher and Admin flows are unchanged. Sign-in authenticator checks are unchanged.
- HOD/Dean OTP requests are capped at 5 per hour. No migration.
- Student cases in the related tests need the roster spreadsheet, which is not in the repository.

- 2026-12-23: HOD/Dean forgot password now asks for the account e-mail instead of the employee code; the OTP is sent only if the e-mail matches one active account of that role.

## Create-form wizard keeps its place on refresh (2026-12-25)

`static/js/hod_feedback_main.js` (one script for the Theory, Lab and Second Faculty create pages, HOD and Admin): refreshing the page on Preview, Questions or Confirm used to drop back to Select with nothing ticked, because only finished steps were kept in `sessionStorage`. The wizard now also saves its draft per feedback type in the browser tab (`ffDraft:<owner>:<overview>:<kind>`: ticked sections, current step, question set, left-out questions, extra questions, form name, deadline, instructions, authenticator-app switch) after every click or edit, and puts it back after a **reload** (Navigation Timing type `reload`). Opening the page from a link always starts clean, so an old half-finished form never reappears; the draft is cleared when the step is finished or published. The final "Preview of all forms" of a guided run is restored the same way (`ffReview:` flag). If the section list changed or the department differs, the saved draft is ignored and the page starts at Select. Nothing is sent to the server; no schema or route change.

Verification: reproduced and fixed in headless Chromium against the HOD Second Faculty create page (imported a 4-subject timetable): refresh on every step 1–4 and on the final preview keeps the step, selection, question set, phase, deadline and extra question; a fresh link starts at Select. New source test `tests/test_hod_batch_create.py::test_wizard_keeps_its_place_when_the_page_is_refreshed` passes. Five tests in `test_hod_feedback_wizard_second_lab.py` (`test_dean_deadline_is_inherited_and_locked[main|lab|second]`), `test_hod_feedback_main.py::test_non_hod_blocked` and `test_hod_feedback_department.py::test_dashboard_links_carry_the_shared_department` fail identically on the untouched checkout (they need the sample timetable workbook, which is not in this checkout) and were not investigated. The Main and Lab pages share the script but were not exercised in the browser. Full suite and PostgreSQL were not run.

## 2026-12-25 — Teacher import: photos from a folder
- Update-teachers import page (`/admin/photos/import`) has a new "Photos from a folder" card: pick a folder (or files) of JPEG/PNG named by employee code (`12354.jpg`). The browser uploads in batches of ≤3 MB / 40 files to `POST /admin/photos/import/folder` (admin only, JSON per file: saved/replaced/skipped/unmatched/invalid; "Replace existing photos" option). The Excel keeps the same columns and can leave Photo blank; embedded Excel photos still work.
- Tests: `tests/test_photo_import_folder.py` passes; `test_photo_import_no_limit.py` passes. `tests/test_photos_phase1.py` has 20 failures that are identical with these changes stashed (pre-existing, not investigated). Browser upload script (`static/js/photo_folder_import.js`) not exercised in a real browser; full suite not run.

## Employee verification export (2026-12-25)
Admin > Teachers > "Download all employees (Excel)" (`/admin/teachers/verify.xlsx`) lists every imported employee (code, name, designation, email, email status, photo, account active, classes, subjects) with blank "College check" and "Correction" columns. It follows the page's search and department filter. Read-only, no migration, audit entry written. Tests: `tests/test_teacher_master.py` (passes with the related teacher tests). Not run against PostgreSQL.

Update (2026-12-25): the employee verification Excel now also embeds each employee's photo in column D (same picture embedding as the photo template). Test: `tests/test_teacher_master.py`.

## Add one Dean from a form (2026-12-25)
Admin > HOD & Dean accounts > Import tab now has "Add one Dean" (`POST /admin/accounts/hod-dean/add-dean`). It builds a one-row CSV and runs it through `run_account_import`, so validation, temporary password and e-mail are the same as the CSV import. No migration. Tests: `tests/test_dean_school_import.py`.

## 2026-12-25 — Dean "Add one HOD": study years per department
- Each department row now has its own Year 1–4 ticks (previously one shared block applied to every department), so one HOD can have e.g. BCA Year 1 and MCA Year 2. The page JS writes them into a hidden `department_years` field per row; the server turns them into `allowed_years` as `CODE:1|2;CODE2:3` (`department_years.parse_by_code`). The plain `2|3|4` CSV value still applies to every code. Without JavaScript the form cannot set years (the Add department button is JS-only already).
- Tests: `tests/test_department_years.py`, `test_dean_add_one_hod.py`, `test_dean_school_import.py` pass (incl. 2 new). Not exercised in a real browser; full suite not run. `test_dean_removed_hod_departments.py` has 2 failures that also occur without this change.

## 2026-12-25 — Study years up to 6 (5- and 6-year programmes)
- Dean ticks decide: the Add one HOD form and the My HODs year editor now offer Year 1–6 (`department_years.MAX_STUDY_YEARS`); semesters 9–12 are created when first imported (timetable and history import accept semester 1–12; the Admin import dropdown lists 1–12). Departments nobody ticks beyond Year 4 behave as before.
- Migration 62 rebuilds `department_years` without the 1–4 CHECK (SQLite path run in tests; **PostgreSQL migration not run**).
- HOD "promote to next semester" now continues past Semester 8 only for departments that have Year 5+ assigned (`department_years.last_semester`). B.Tech graduation stays Semester 8 only.
- Tests: `test_department_years.py` (new test for Year 5), `test_dean_add_one_hod.py`, `test_dean_school_import.py` pass. `test_app.py` (19) and `test_hod_semester_import.py` (1) fail the same with and without this change; full suite not run; not tried in a browser.

## Appreciation letters (Above 90% band, Dean only)

The Dean score-band dialog shows "Appreciation letters" with a Phase 1 / Phase 2 choice only when Above 90% is the sole ticked band. `/dean/performance/bands/download.docx` fills `feedback_system/assets/appreciation_letter.docx` (A4 portrait, one page per teacher and form), dated on download (IST) with the dean's school code. HOD has no letter download. No migration or new dependency. Tests: `tests/test_band_appreciation_letters.py`. `test_teacher_cannot_download` fails with and without this change. Full suite, PostgreSQL and live deployment untested.

## Appreciation letters: preview, PDF and Word

The "Appreciation letters" button now opens `/dean/performance/bands/letters` (preview, Dean only) with
Download PDF (`.../letters.pdf`) and Download Word (`.../download.docx`). The preview and PDF are built
from the Word template with ReportLab; no new dependency or migration. The PDF uses Times fonts, so
non-Latin characters in names would not render. Live deployment untested.

## Need-improvement letters (Below 75% band, HOD only)

Same flow as the appreciation letters (preview, PDF, Word), filling `assets/improvement_letter.docx`;
HOD routes are `/hod/performance/bands/letters`, `letters.pdf` and `download.docx`, limited to the
HOD's own departments and released phases. Appreciation letters stay Dean only. No migration.

## 2026-12-28 — STUDENT_MAILS switch (stop all mail to students)
- New env variable `STUDENT_MAILS` (`on`/`off`; `mailer.student_mails_enabled()`). **When unset it is OFF on the live site** (SMTP quota ≪ student count) and ON under tests. Off stops: form-opened notices (incl. queued jobs), pending-feedback reminders (HOD gets a "switched off" notice), student e-mail login codes (landing hides "Try another way"; Microsoft sign-in only) and student suggestion/feedback e-mail codes. Staff, Dean and HOD mail is unaffected.
- Tests: `tests/test_student_mails_switch.py`, `test_form_open_mail*.py`, `test_hod_pending_reminder.py` pass; full suite not run; not tried on the live site.
- Also muted for students when off: authenticator change/reset notices and security notices (backup codes regenerated, lost-device reset; `mailer.mute_for`). **Deliberately NOT muted: the lost-device recovery code mail** (`lost_device._send_mailbox_code`), because a student who lost their phone and backup codes would have no way back in; students use Microsoft sign-in otherwise.
- Also muted for students when off: the first-login e-mail confirmation code (`verify_email`) and the authenticator-setup code (`_send_code` in `auth.py`); both pages offer Microsoft sign-in instead. Staff codes are unchanged.

## 2026-12-28 — Admin switch for student e-mails
- Dashboard card turns student e-mails on/off (`POST /admin/student-mails`, admin only, audited). The saved choice overrides `STUDENT_MAILS`; until one is saved the variable still applies.
- Migration 66 adds `mail_settings`.
- Related mail/login tests run; 2 failures also occur without this change (`test_student_can_replace_authenticator_after_current_code_and_reenroll`, `test_migration_soft_deletes_only_hod_drafts`). Full suite and live PostgreSQL not tested.

## 2026-12-28 — Student e-mails per department (Admin dashboard)
- New table `mail_departments` (migration 67) and a "Which departments?" box under the Admin's Student e-mails switch. Ticked departments' students may be e-mailed; none ticked = every department (previous behaviour). The global on/off still wins.
- Enforced via `mailer.student_mail_ok(student_id)` / `branch_mail_ok(branch_id)` / `mail_branch_ids()`: form-opened notices (by the form's class department), HOD pending reminders (HOD's selected department), student e-mail login code, first-login and authenticator-setup codes, suggestion/feedback codes, security/authenticator notices, and the "reset authenticator without e-mail" path. A student outside the chosen departments behaves exactly as when mails are off (Microsoft sign-in). A student's department = the department of their class timetables; a student in several departments is mailed if any is chosen.
- Tests: `tests/test_student_mails_switch.py` (incl. new department test), `test_form_open_mail*.py`, `test_hod_pending_reminder.py` pass; `test_student_email_code_login.py` has 1 failure that also occurs without this change. The form-opened filter and HOD reminder department check have no dedicated test; PostgreSQL and live site not checked; full suite not run.
