# Phase Handoffs and Verification Reports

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

    python -m pip check
    python -m pytest -n 4 --dist loadfile -o addopts="-p no:cacheprovider" -q --tb=short tests/test_local_readiness.py tests/test_dean_recent_forms_page.py tests/test_dean_hod_scope.py::test_non_dean_roles_are_refused tests/test_dean_hod_scope.py::test_out_of_scope_records_are_not_reachable tests/test_student_microsoft_login.py::test_logout_requires_csrf_and_revokes_one_session tests/test_login_lockout_atomic.py::test_lock_engages_at_exactly_the_threshold tests/test_authenticator_core.py::test_verify_second_factor_accepts_once_then_rejects_replay tests/test_semester_lifecycle.py::test_archive_is_all_or_nothing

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

## Optional I/L course type in timetable imports

Migration 63 adds `class_sessions.course_type`. The import accepts `Course Type` on student or Second Faculty sheets and stores only I/L. Blank, T, O and Z follow legacy behavior; re-import clears old I/L when the current value is not I/L. The separate Lab YES/NO switch still controls Lab and Second Faculty availability. L suppresses Main/Theory feedback; when Lab is available, Lab and each confirmed Second Faculty assignment are eligible, and the L Second form uses the same Lab question set. Generated HOD templates add optional I/L dropdowns. Updated importer, category scope/form creation, HOD overview/wizard, and Admin/HOD import guidance. Python compilation and Jinja template compilation passed; tests not run.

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

Deploy raw_report.py with the existing static/img/aditya-logo.png. No migration. `python -m pytest -o addopts="" -q --tb=short tests/test_dean_raw_report.py` passed 4 tests. Verified the logo anchor, heading row, panes, filters and grouped cells in generated workbooks. The full suite and native Excel print preview were not run.

## Raw report grouping

Raw Report merges matching faculty and class details across responses. Phase labels merge only within the same phase. Select Repeat details for sorting and filtering to download unmerged rows.

Deploy raw_report.py, dean.py and dean_teacher_reports.html together. No migration. `python -m pytest -o addopts="" -q --tb=short tests/test_dean_raw_report.py` passed all 4 tests on SQLite, including both layouts, phase boundaries and unmerged output. The full suite and PostgreSQL were not tested.

## Dean raw report

Dean Teacher Reports offers a consolidated Raw Report Excel download or separate faculty and subject sheets. It uses the existing department, phase and type filters. Each row represents one form response. Rating labels include stored marks. Comments may contain identifying information entered by the respondent.

Deploy raw_report.py, dean.py and dean_teacher_reports.html together. No migration. GET /dean/teacher-reports/raw.xlsx checks Dean scope and excludes open, deleted and archived forms. Group keys remain inside SQL. Rows are shuffled per form and session. No student identity fields or timestamps are exported.

- `python -m pytest -o addopts="" -q --tb=short tests/test_dean_raw_report.py` passed 3 tests.
- `python -m pytest -o addopts="" -q --tb=short tests/test_dean_teacher_reports.py tests/test_dean_quick_actions_inline.py` passed 29 tests with 12 skipped.
- Chrome checks at 375 and 1440 pixels passed. SQLite tested locally. PostgreSQL and the full suite were not run.

## Faculty details by score band

Dean Faculty Performance shows summary counts and bands on Apply. Selecting a band shows its faculty. Selecting it again or choosing Hide faculty details returns to the summary.

Deploy dean_performance.html. No migration.

- `python -m pytest -o addopts="" -q --tb=short tests/test_dean_performance_interactions.py tests/test_dean_hod_scope.py tests/test_dean_dashboard_counts.py tests/test_dean_hides_archived_performance.py tests/test_dean_band_downloads.py` passed 67 tests and failed 3.
- `python -m pytest -o addopts="" -q --tb=short tests/test_dean_hod_scope.py -k "dashboard_has_one_view or same_department_and_semester or overview_prefills"` reproduced all three failures on unchanged 1079125 (overview links, timetable labels and filter preselection).
- `python -m pytest -o addopts="" -q --tb=short tests/test_dean_hod_scope.py::test_only_selected_hods_teachers_appear_after_selecting_bands tests/test_dean_performance_interactions.py::test_apply_shows_summary_and_only_selected_band_opens_cards` passed both tests after strengthening the HOD filter check. The full suite was not run.

## Summary report headings

Dean and HOD all-band previews, downloads and filenames use the semester, phase and academic year without the TLP all score bands suffix. Filtered exports retain their band labels.

Deploy band_excel.py without a migration. `python -m pytest -o addopts="" -q --tb=short -rs tests/test_band_portrait_heading.py tests/test_hod_band_downloads.py tests/test_dean_band_downloads.py` passed 23 tests. One optional PDF column test skipped because pdfplumber was unavailable. The new preview, workbook and PDF heading checks passed. The full suite was not run.

## Dean action tracker navigation

The Dean Improvement Action Tracker uses the main navigation only. The three task buttons remain below its title.

Deploy the updated dean_actions.html template. `python -m pytest -o addopts="" -q --tb=short tests/test_dean_quick_actions_inline.py tests/test_dean_action_assignment.py` passed 26 tests. The full suite was not run.

## Dean overview link placement

All four Dean Quick Action pages place Back to Overview above the title, aligned left. The shared Suggestions template keeps the link exclusive to the Dean.

Deploy the four templates and Dean theme together. `python -m pytest -o addopts="" -q --tb=short tests/test_dean_quick_actions_inline.py tests/test_admin_student_complaints.py` passed 15 tests. Local Chrome checks at 375 and 1440 pixels verified matching left edges and a gap above each heading. The full suite was not run.

## Suggestion print headings and category order

Suggestion exports repeat column labels on later print pages. The title prints once per sheet. Categories sort A to Z within each timetable, in the picker and on category tabs.

`python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py tests/test_admin_student_complaints.py -k "export or excel or suggestion"` passed 11 tests with 20 deselected. Verified all 45 suggestions and print title ranges on three sheets. Native print preview and the full suite were not run. Redeploy the app and template together.

## Suggestion row borders

Dean and Admin suggestion tables have horizontal and vertical separators. Excel exports use dark borders on all four sides of each header and data cell, with a heavier line below column labels.

Deploy the app, template and CSS together. No migration. Verified all four borders on 150 cells, 45 original rows across three sheets and A4 settings. The 11 export and suggestion tests above passed again with the full grid. `python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py::test_suggestion_export_uses_a4_width_and_wraps_long_text tests/test_student_complaints.py::test_staff_can_download_complaints_as_excel tests/test_admin_student_complaints.py` passed 4 tests after correcting a variable name in the new assertion. The full suite and native Excel print preview were not run.

## Suggestions Excel button

The Suggestions to Management toolbar highlights Download Excel with a green fill and a download icon for Dean and Admin. Filters and the download dialog are unchanged.

Local Chrome checks confirmed both themes. `python -m pytest -o addopts="" -q --tb=short tests/test_admin_student_complaints.py tests/test_student_complaints.py::test_staff_can_download_complaints_as_excel` passed all 3 tests. The full suite was not run. Deploy the template and CSS together.

## Teacher report order

Dean and HOD score band downloads and previews rank teachers by Overall Percentage ascending across selected departments. Equal scores retain alphabetical order. Missing scores come last.

The preview calculates all matching teacher groups before applying its display limit. Large previews may take longer. Redeploy the app without a migration.

- `python -m pytest -o addopts="" -q --tb=short tests/test_band_side_by_side.py tests/test_band_excel_summary_layout.py tests/test_band_portrait_heading.py` passed 28 tests.
- `python -m pytest -o addopts="" -q --tb=short tests/test_band_portrait_heading.py` passed 5 tests including the added single-phase ordering case. Visually checked a generated PDF.
- `python -m pytest -o addopts="" -q --tb=short tests/test_dean_band_downloads.py tests/test_hod_band_downloads.py` initially had 15 passes, two failures and one skip. Updated HOD tests for ascending scores and current default columns. The same command with `-rs` then passed 17 with one skipped because pdfplumber is unavailable. The full suite was not run.

## Department picker alignment

Dean and HOD Excel and PDF score band dialogs now lay out department checkboxes from left to right. All departments stays on its own line.

Deploy the updated band_scope_picker.js. No schema changes. Local Chrome checks with sample departments verified alignment, no horizontal overflow and selected department IDs at 1280, 390 and 320 pixels for both themes (three, two and one per row). The live site was not tested.

`python -m pytest -o addopts="" -q --tb=short tests/test_dean_band_downloads.py tests/test_hod_band_downloads.py -k scope` passed 4 tests with 14 deselected. The full suite was not run.

## A4 suggestion reports

Apply the patch to e733e48 and redeploy. No database changes. Regenerate existing exports to pick up the new layout. Excel fits each sheet to one page across and allows additional pages vertically.

- `python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py -k "export or excel"` passed 8 tests with 19 deselected before the new regression test was added.
- `python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py::test_suggestion_export_uses_a4_width_and_wraps_long_text tests/test_student_complaints.py::test_export_has_one_sheet_per_branch_in_time_table_order` passed both tests.
- Verified the supplied workbook retained all three sheets, logos and cell values. Native Excel print preview and the full suite were not run.

## Dean suggestion updates

Admin and Dean status updates no longer create student notifications. Single and bulk actions still update status, archives and audit records. Existing inbox entries remain. The inbox description now omits complaint updates. Deploy without a migration.

Verification on the local checkout based on fe15499

- `python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py::test_complaint_status_updates_are_silent tests/test_admin_student_complaints.py tests/test_bulk_complaint_status.py` passed all 9 cases.
- `python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py tests/test_archive_complaints.py tests/test_complaint_dean_scope.py tests/test_student_portal_theme.py::test_notifications_page_renders_and_lists_items tests/test_student_portal_theme.py::test_mark_as_read_removes_only_the_selected_notification` passed all 39 cases. The full suite was not run.

Earlier Dean-only verification follows for reference.

Verification on the local checkout based on fa9b2fd

- `python -m pytest -q -o addopts="" --tb=short -k complaint` ran 46 passing tests with 1 skipped and 1805 deselected.
- `python -m pytest -o addopts="" -q --tb=short tests/test_student_complaints.py::test_complaint_status_notifications_by_role tests/test_bulk_complaint_status.py::test_filtered_scope_changes_only_matching_rows tests/test_bulk_complaint_status.py::test_admin_updates_ticked_complaints_and_notifies_students` passed all four cases.
- `python -m pytest -o addopts="" -q --tb=short tests/test_student_portal_theme.py tests/test_hod_dean_delete_references.py` passed 37 tests with one failure on the history tabs test.
- `python -m pytest -q -o addopts="" --tb=short tests/test_student_portal_theme.py::test_feedback_categories_on_forms_and_history_tabs` reproduced the same 302 instead of 200 at line 227 on unmodified fa9b2fd. The full suite was not run.

## E-mail to students when the HOD opens forms

Students get one opening email per academic year, semester and phase, addressed by roll number, when a HOD first opens forms (wizards, bulk publish, draft to open). Sending is time-capped and never blocks publishing. Requires migration 58. See [FORM_OPEN_EMAIL_HANDOFF.md](FORM_OPEN_EMAIL_HANDOFF.md) for where it fires, what is deliberately not mailed, limits and verification.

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


## Sign-in section

Removed the introductory paragraph. The heading and four sign-in buttons remain in the template. `python -m pytest -o addopts='' -q tests/test_feedback_story.py --tb=short` passed one test. Login flows were unchanged and not exercised.

## Landing page privacy wording

A short summary and three points cover faculty reports, the browser-only ID, separate completion tracking and identifying details in comments. Only the wording changed.

- `python -m pytest -o addopts='' -q tests/test_feedback_story.py tests/test_anonymity_card.py tests/test_teacher_report.py -k 'feedback_story or anonymity_card or closed or anonymous or excludes_open' --tb=short` passed 4 tests with 46 deselected.
- `python -m pytest -o addopts='' -q tests/test_feedback_story.py tests/test_teacher_report.py::test_pdf_has_all_categories_but_no_students_open_or_other_teachers --tb=short` passed one and skipped the PDF check because pdfplumber was unavailable. A temporary pypdf extraction found both sample comments and excluded the sample roll and open subject. The full assertion failed because the expected Main Faculty Feedback heading was absent. No report changes.


## Landing page scroll animation

At widths up to 560px the workflow uses 64-76px icons, 28px gaps and a 25px moving illustration. Edge previews at 320, 390 and 476px showed no horizontal overflow. The five feedback steps rise into view once over 1.2 seconds each. Edge checks at 1200px and 540px confirmed the 22.5-second loop with 4.5 seconds per step. Desktop cards enter in sequence and mobile cards appear as they reach the viewport. The entrance waits for a scroll event. With reduced motion or JavaScript disabled, the content stays visible. Edge fixtures covered initial load, simulated scrolling at 1200px and 390px, and reduced motion. `python -m pytest -o addopts='' -q tests/test_feedback_story.py --tb=short` passed one test. Live deployment was not checked.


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

## Admin desktop styling

All 40 dedicated admin templates now mark their page heading. Forms, reports, people and academic pages link directly to related screens. The admin layout loads `feedback_system/static/css/admin-theme.css` through `base.html`. The dashboard adds a dedicated summary grid. Desktop browser checks covered navigation and rendering on 24 destinations. Individual workflows on every page were outside that visual check.

## HOD Active and Archived Data

Active dashboard counts and active result views exclude archived semesters. The separate archived-feedback summary was removed from the HOD Import page; imported-term status and archive controls remain. There is no separate Archived Data page or navigation item. See `HOD_ARCHIVED_DATA_HANDOFF.md` for scope, behavior, and verification.

This directory indexes phase documentation. Existing handoff files remain in their historical locations; do not move, rename, or delete them without approval.

## Existing repository documents

| Phase | Document | Coverage |
|---|---|---|
| Earlier HOD/Dean foundation | `IMPLEMENTATION_REPORT.md` | Historical implementation inventory, role/scope scaffolding, HOD/Dean/Second Faculty integration. Migration and test counts are historical. |
| Phase 3 | `PHASE_3_HANDOFF.md` | Teacher Assignment Setup, rooms, lab status, v21 migration, routes/service behavior, tests, limitations. |
| Phase 4 | `feedback_system/PHASE_4_HANDOFF.md` | Second Faculty assignment model, No-Lab guard, soft removal, tests, limitations. |
| Phase 5B | `feedback_system/PHASE_5B_VERIFICATION_REPORT.md` | Category ownership, eligibility, anonymity verification, safety fixes, test gaps. |
| Recent Forms search + close rule | `RECENT_FORMS_SEARCH_CLOSE_HANDOFF.md` (this folder) | Search box and close-only-before-deadline rule in the HOD Recent Forms table. |
| Pending submissions search | `PENDING_SEARCH_HANDOFF.md` (this folder) | Search box (emp ID, name, subject) in the HOD Pending submissions table. |
| Change form deadline | `FORM_DEADLINE_CHANGE_HANDOFF.md` (this folder) | "Change deadline" button and dialog on HOD Recent Forms / Form Management rows. |
| Score-band Excel layout | `BAND_EXCEL_SUMMARY_LAYOUT.md` (this folder) | HOD/Dean Teachers by Score Band Excel now in the Feedback Summary Report layout. |

## Missing / not located during inspection

- `PHASE_0/1/2_HANDOFF.md` was reported missing by Phase 3; it points to `tests/PHASE1_NOTES.md` and `tests/PHASE2_NOTES.md` as partial equivalents.
- A standalone Phase 5A handoff was not found at `feedback_system/PHASE_5A_HANDOFF.md`. Check the current tree before assuming no related notes exist.
- `PHASE_5_VERIFICATION_PENDING.md` was reported absent in the Phase 5B verification report.

## Phase handoff template

For each new approved phase/checkpoint, document:
1. Goal and scope.
2. Source baseline (branch + commit).
3. Requirements and decisions/approvals.
4. Files added/modified.
5. Routes/APIs and behavior.
6. Database/schema/migration changes (or explicitly none).
7. Security, authorization, privacy, and anonymity checks.
8. Tests run: exact commands, environment, passed/failed/skipped/errors.
9. Manual/browser checks and viewport sizes.
10. Known limitations, unresolved issues, and deployment instructions.
11. Next checkpoint and approval status.

Keep old reports as historical evidence. Add a dated follow-up rather than silently rewriting prior reports when later work changes the facts.

## Authenticator (TOTP) 2FA

- Checkpoint 1 (schema and crypto core): `AUTHENTICATOR_CP1_HANDOFF.md`
- Recovery service layer (all-roles upgrade, Checkpoint 1): `AUTHENTICATOR_CP1_HANDOFF.md` §15
- Enrollment for all five roles (all-roles upgrade, Checkpoint 2): `AUTHENTICATOR_CP1_HANDOFF.md` §16
- Lost-device recovery (all-roles upgrade, Checkpoint 3): `AUTHENTICATOR_CP1_HANDOFF.md` §17
- Design and operations guide (secret, backup codes, recovery, roles, configuration): `../AUTHENTICATOR_RECOVERY.md`
- First-login order for Teacher / HOD / Dean (photo → password → e-mail → authenticator → Assignment Setup): `FIRST_LOGIN_ORDER_HANDOFF.md`

## Student sign-in

- E-mailed 6-digit code and "Trust this device" after typing the college mail ID (migration v30): `STUDENT_EMAIL_CODE_LOGIN_HANDOFF.md`

## Dean UI

- Dean pages redesign, HOD timetable scoping, tests and open items: `DEAN_UI_HANDOFF.md`

## HOD semester import

- HOD check/import page, department restriction and tests: `HOD_SEMESTER_IMPORT_HANDOFF.md`

## HOD working department

Overview saves an authorized selection in the signed session. Choose All my departments to clear it. The overview picker keeps its full list. Other HOD operations use the intersection with current assignments and applicable Dean releases. Archived terms cannot cause form creation to fall back to another department. Report links carrying a previous department return 403 after switching. Deploy Python, templates and hod_overview.js together. No migration for this fix. Tests used synthetic SQLite data. Production data and deployment were not verified.

- `python -m pytest -o addopts="" -q --tb=short tests/test_hod_*.py tests/test_teacher_report*.py` during development recorded 306 passes, 12 failures and 5 skips. Seven failures also occurred on 4a13ed6, covering foreign key inventory, Dean shortcuts, three results UI/PDF tests, semester promotion and student rating markup.
- `python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_selector.py tests/test_hod_feedback_department.py tests/test_hod_picker_archived.py tests/test_teacher_report_department.py tests/test_hod_overview_auto_filter.py tests/test_hod_overview_teacher_reports_card.py tests/test_hod_raise_action.py tests/test_hod_department_progress.py tests/test_hod_feedback_lab.py tests/test_hod_feedback_main.py tests/test_admin_shared_questions.py` after integrating cd80237 recorded 107 passes and two failures. Dean shortcuts also failed on the original checkout. The phase test assumed that navigation clears the department, so it now checks persistence and explicitly resets the picker.
- `python -m pytest -o addopts="" -q --tb=short tests/test_hod_department_progress.py::test_hod_all_phases_keeps_counts_and_exports_separate tests/test_hod_feedback_lab.py::test_lab_submission_does_not_complete_main tests/test_hod_feedback_main.py::test_main_submission_does_not_complete_second_or_lab` passed all three after that test update. The complete broad suite was not rerun.

## HOD question sets by faculty category

Main and Second offer Phase 1 and Phase 2 shared questions. Lab offers Lab and CRT. The three wizards apply this filter on initial load, after a reset and at submission, including private overrides identified by base_key. Independent HOD sets remain available. The dropdown hides empty Common questions. Deploy hod_feedback.py and hod_feedback_main.js together. No migration is needed. Live deployment was not tested.

All 87 tests passed with `python -m pytest -o addopts="" -q --tb=short tests/test_hod_feedback_department.py tests/test_hod_feedback_wizard_second_lab.py tests/test_hod_feedback_main.py tests/test_hod_feedback_lab.py tests/test_hod_timetable_scope.py tests/test_question_sets.py tests/test_admin_shared_questions.py`. The JavaScript passed `node --check feedback_system/static/js/hod_feedback_main.js`.

## Student details dialog styling

Deploy student_dashboard.html and student-theme.css together. The dialog uses the login sun and both close controls. No route, privacy or schema changes.
- python -m pytest -o addopts= -q --tb=short tests/test_student_dashboard_archived_term.py ran 6 tests, all passed.
- python -m pytest -o addopts= -q --tb=short tests/test_student_flow_changes.py tests/test_student_phase_flow.py recorded 6 passes, 4 skips and 3 failures (phase page, one submit, missing answer). The earlier handoff lists the same failures. No fresh baseline or full suite run.

## Student dashboard submitted history

Deploy student_dashboard.html, base.html and student-theme.css together. Submitted rows stack at 800px and below. The versioned stylesheet also wraps long desktop names. No route, authorization, data or schema changes.
- python -m pytest -o addopts= -q --tb=short tests/test_student_dashboard_archived_term.py tests/test_student_portal_theme.py recorded 23 passes and 2 failures before the final desktop CSS adjustment.
- python -m pytest -o addopts= -q --tb=short tests/test_student_portal_theme.py -k 'current_menu_item or feedback_categories_on_forms' reproduced both failures on clean a0ce882 (17 deselected). Security menu highlighting and a phase redirect remain unresolved.
- Headless Chrome with synthetic rows confirmed no horizontal overflow and visible View links at 320, 390, 768, 820 and 1100px after the final change. Full suite and live site not tested.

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

### Dean employee ID lookup for archived semesters
The Dean comparison teacher field accepts a complete, unique employee code (case insensitive) to include archived terms across assigned departments. Name and partial searches retain active-term rules. Archived assignments are labelled. The matching teacher chart, rounds, PDF and Stats links retain the lookup. Stats filters imported history by assigned department code or name for exact lookup. HOD and ordinary Dean performance views remain unchanged. The lookup requires existing scored feedback. Deleted records and imported-only teachers are outside this change. Deploy dean.py, admin.py and templates/dean_comparison.html together and restart. No migration.
- python -m pytest -o addopts= -q --tb=short tests/test_dean_hides_archived_performance.py -rs initially passed the existing test, then 1 passed and 1 failed because the assertion also examined the timetable dropdown. After restricting the assertion to results, 2 passed.
- python -m pytest -o addopts= -q --tb=short tests/test_comparison.py tests/test_dean_no_active_semester_notice.py tests/test_dean_hides_archived_performance.py tests/test_round_comparison.py tests/test_score_bands.py tests/test_old_scores_import.py -rs passed 79 with no skips after adding the archived label and fully archived department scenario. Synthetic SQLite, mocked score calculation in the new test. Full suite, PostgreSQL and live college data untested.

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

### Admin department form cards and guided creation

The Admin department form page shows its three category status cards in three columns on wide screens, collapsing to two and then one at smaller widths. Per-card Create Form links are replaced by one right-aligned Create Form button. It starts the same guided Theory → Lab → Second Faculty run as the HOD dashboard, carrying the selected Dean, HOD and department into the existing shared wizard. The wizard previews all selected forms and publishes them together. Admin wizard Show list links open the matching HOD-style assignment list, scoped to the selected Dean, HOD and department, with Admin-safe create/select links. No migration. Tests were not run for this UI change.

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
