# Dean UI handoff (2026-11-22)
## Dean Quick Action filters

Overview links prefill matching fields on full pages. Performance receives HOD, department and semester. Teacher Report receives department when reports exist. Publication receives HOD within the working department. Suggestions receives department and semester. Faculty type, phase and Apply remain manual. Deploy the three changed templates together. No migration or permission changes.

`/tmp/dfenv/bin/python -m pytest -o addopts="" -q --tb=short tests/test_dean_*.py tests/test_student_complaints.py` passed 181 and skipped 12. The new test uses a synthetic teacher report to show the download filter. Live deployment was not tested.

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

## 2026-12-14 — Teaching faculty as Dean

Admin CSV import accepts an active teacher's employee ID and matching official email for a separate Dean login. HOD and Dean accounts cannot share the same employee ID. No migration needed. PostgreSQL was not tested.

23 SQLite tests passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_dean_school_import.py tests/test_dean_add_one_hod.py tests/test_hod_dean_preview.py tests/test_admin_access_codes.py`.

## 2026-12-14 — Adding teaching faculty as HOD

Dean single entry and CSV import accept one active teacher with the same employee ID. Use the teacher's official email if present. Separate accounts retain role-specific credentials and teaching records. No migration needed.

SQLite checks passed. PostgreSQL was not run.

- 24 passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_dean_add_one_hod.py tests/test_dean_school_import.py tests/test_edit_hod_details.py tests/test_hod_dean_preview.py`
- 17 passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_admin_access_codes.py tests/test_hod_dean_mail_delete.py tests/test_hod_dean_second_faculty.py`

## 2026-12-13 — Phase divider

The Dean publication table in `dean-theme.css` uses a theme-aware divider between phases, leaving the department heading rows intact. On stacked layouts the divider runs below Phase 1. No publishing logic, permissions or schema changed.

- `python -m pytest -o addopts= -q tests/test_semester_release.py` passed all nine tests.
- Local preview checks with `python ../../work/preview_release.py` and `node ../../work/check_release.cjs` passed at eight widths from 320 to 1200 pixels in light and dark mode. Chrome verified divider placement, button alignment, horizontal fit and opening and cancelling the confirmation dialog. The full suite and production were not tested for this CSS change.

## 2026-12-13 — Phase button alignment

The release table in `dean_publication.html` and its scoped `dean-theme.css` rules align the phase controls. Compact layouts place the status above the button or label each phase separately. Deploy both files together. No migration, permission, notification or publishing logic changes.

- `python ../../work/preview_release.py` and `node ../../work/check_release.cjs` used a local synthetic preview. Chrome verified matching button positions and widths within each phase, zero horizontal overflow, and dialog open/cancel at 320, 390, 540, 620, 768, 960, 1012 and 1200 pixels.
- `python -m pytest -o addopts= -q tests/test_semester_release.py tests/test_dean_hod_scope.py tests/test_dean_removed_hod_departments.py tests/test_dean_dashboard_counts.py` had 37 passes and 3 failures. The release and notification tests expect publication while the fixture creates open forms. The route blocks publication while forms remain open.
- On an unchanged archive of af7b858, `python -m pytest -o addopts= -q --tb=short tests/test_dean_hod_scope.py -k "phase_publications or publishing_phase or phase_release_reports"` reproduced all three failures with 18 deselected. The full suite and production were not tested.

Status: implemented through checkpoint 4 (2026-11-22); **needs review and a run against the real timetable data before merge**. No schema change, no new dependency, no push or deploy. Checkpoint 4's source was never attached by the previous agent: the HOD-notification warning and the browser harness were **rebuilt from its notes**, then verified against the actual source.

## 2026-12-11 — Use dynamic Dean details in the HOD email signature

The publication notice now displays the publishing Dean's profile name and valid email address, plus the “Dean-Student Activities” role, instead of the fixed name/address embedded in the supplied image. It uses the existing university logo, the five supplied accreditation marks, and a CID-embedded QR PNG generated by `segno`; scanning the QR opens `https://www.adityauniversity.in`. The fixed signature image is no longer used. No new dependency.

Verification: `python -m pytest -o addopts="" -r s tests/test_mailer.py tests/test_dean_hod_scope.py` — **22 passed**; `git diff --check` passed.

## 2026-12-11 — Add Dean signature image to phase-release email

The HOD result-publication notice now embeds the provided Dean signature image after the results link and sign-off. The PNG is attached as a CID-related inline image, rather than loaded from a public URL. `mailer.send_email` accepts optional inline images while retaining the existing attachment and text-only behavior. No database or dependency changes.

Verification: `python -m pytest -o addopts="" -r s tests/test_mailer.py tests/test_dean_hod_scope.py` — **22 passed**; `git diff --check` passed. Mail-client rendering and live SMTP delivery were not tested.

## 2026-12-11 — Email HODs when Dean publishes phase results

The Dean's phase Publish action now emails each active HOD assigned to that department after the phase is newly published. Each notice links to the HOD results page and identifies the published department and phase without including teacher scores. HOD scope honors Dean assignments/removals and department allocations/scopes. Failed or missing email addresses are shown to the Dean; the result remains published, and duplicate publish submissions do not resend notices. Unpublishing then publishing again sends a fresh notice. No schema or dependency change.

Verification: `python -m pytest -o addopts="" -r s tests/test_dean_hod_scope.py tests/test_release_new_phase.py::test_new_phase_removes_release_and_old_phase_does_not tests/test_release_new_phase.py::test_new_form_revokes_only_its_phase_release` — **23 passed**; `git diff --check` passed. A prior full `tests/test_release_new_phase.py` invocation exposed a pre-existing migration-fixture error: the synthetic v43 database lacks `audit_log`, required by migration 45. SMTP delivery, PostgreSQL, browser, and production behavior were not tested.

## Scope delivered

The Dean Performance category selector works with the department, HOD, year, semester and score band filters. Category-specific mail and review requests use the same scope. Verified with the 50 Dean Performance interaction and HOD scope tests.

| Area | Change |
|---|---|
| Theme / nav | `static/css/dean-theme.css` (preview theme), `templates/base.html` Dean nav: Overview, Performance, Comparison, Actions, Publication, **Student Complaints**, My HODs, Profile, theme toggle + A-/A/A+, Security, Logout. The nav is shared by all eight pages and the mobile hamburger menu. Authorization on `dean.student_complaints` unchanged. |
| Dashboard | Rebuilt to the preview with real data; hero "Student Complaints" shortcut kept; one row per (department, HOD); rows of the same department and semester are told apart by timetable code. |
| Performance | `id="teachers"` anchor (View links land on the list), filtered-view banner with "Show all departments", band card HOD name fixed, link "Send review requests to HODs" (existing bulk-action service) beside the existing e-mail composer (existing `mailer`). |
| Publication | One row per (department, HOD) with that HOD's own form counts; View links carry `branch_id`, `hod_id` and `#teachers`. |
| Comparison, Actions, My HODs, Analytics, Historical | Their markup already matched the preview; added scoped CSS: sub-navigation chips, tables scroll inside their card at <=760px (no page-wide horizontal scroll at 390px). |
| Result popup, mail dialogs, actions | `dean.performance_result` popup (scores, category bars, question table, anonymous comments with rating-based filters, no Flagged filter, print only the comments shown), per-card Mail teacher dialog, Email HOD about ticked teachers, optional improvement action per delivered teacher (owner = the teacher's HOD or the HOD picked for one teacher). **Checkpoint 4:** if the HOD's assignment e-mail fails the action is kept and the result carries `hod_notify_failed` and a warning. |
| HOD scoping | `dean._band_hods` now returns `timetable_ids` and `whole_dept`; `dean._hod_owns` is the single ownership rule used by Performance, bands, band cards and `_row_hod` (bulk review requests). `scoring.faculty_scores_for_branches` rows gain `timetable_id`. |

## Verified
- `pytest tests/test_dean_hod_scope.py` : 18 passed. Two HODs in one department and semester with different timetables: each Dashboard/Publication View link opens exactly that HOD's teachers (2 vs 3), band cards name the right HOD, a department or HOD of another Dean is ignored, teachers of another Dean are not reachable, non-Dean roles are refused, bulk review requests reach the owning HOD, Student Complaints is in the nav of all eight pages. Mutation checks: restoring the old triple-only matching makes 3 (nav/bands) and 1 (review request) of these tests fail.
- Together with `test_dean_dashboard_counts`, `test_student_complaints`, `test_hod_dean_second_faculty`: 34 passed.
- (Earlier checkpoint, superseded by the checkpoint 4 run below) Full suite baseline vs tree was reported as 427 identical failures (166 F, 261 E); that count was not reproduced on 2026-11-22.
- Browser (Chromium via Playwright, synthetic data): all eight pages plus Student Complaints at 1280 and 390px, no horizontal page scroll at 390px; hamburger opens and lists Student Complaints on every page; theme toggle and text size toggle work on every page.
- Checkpoint 4 (2026-11-22; Python 3.12.3, real pytest 9.2.0, real pyotp/segno/psycopg/pglast, Chromium via Playwright 1.63, recording mail transport, synthetic data):
  - `tests/test_dean_performance_interactions.py` 31 passed, including `test_hod_assignment_notice_failure_is_warned_not_hidden` (fails on the checkpoint-3 `dean.py`, passes now).
  - `python scripts/dean_ui_harness.py` : 52/52 (1280 px and 390 px). Mixed case, 5 ticked teachers (1 send returns False, 1 raises): teacher mail 3 delivered / 2 failed; 3 actions, only for delivered teachers; 3 HOD assignment notices (Alpha 1, Beta 2). Alpha's notice failing: teachers 3, actions 3, Beta notices 2, Dean sees a warning. Also actions off, repeat send skips open actions, identical re-submit replayed, dialogs fit the viewport, Escape/Close, and the open popup printed to a real A4 PDF (text, size, ink, only filtered comments, no page chrome). `--root PATH` runs it against another checkout.
  - Negative controls: checkpoint-3 `dean.py` -> 50/52 (only the HOD-notice warning check); print CSS hiding `<main>` (**my reconstruction**, the checkpoint-1 CSS was not available) -> 0-character PDF, PDF checks fail.
  - Full suite, untouched baseline vs working tree: 165 F + 261 E on both (426 identical test IDs, same type each); baseline 456 passed / 34 skipped, working tree 505 passed / 34 skipped (49 new tests, all pass). Cause: no timetable workbook in the supplied source, so those tests are unverified. The earlier "427 (166 F)" figure was **not reproduced** (426 here; difference not investigated).

## Not verified / open
- Real timetable data, PostgreSQL, real e-mail delivery (mailer not configured here).
- Not exercised: a real OS print dialog (`window.print` is stubbed in the harness), a real SMTP server (recording transport only), PostgreSQL, real timetable data. The harness covers the Performance band page and result popup only.
- Dean Actions list shows rows with `branch_id IS NULL` to every Dean (pre-existing, not changed).
- `console error` for `fonts.googleapis.com` comes from the stylesheet and is blocked in the offline sandbox; it is not new.
- Dark mode: Actions page checked once (readable); other pages only confirmed that the toggle works. The previous agent reported (unverified by me) that on the popup and mail dialog the Send button and the active filter pill are white on `#3B82D6`, 3.93:1, below AA. **Not changed - needs a decision.** Candidate (not applied): `html.dark-mode body.role-dean .rd-btn.p, html.dark-mode body.role-dean .rd-filters button.on { background: var(--tt-blue-deep); border-color: var(--tt-blue-deep); }`. Also reported, untouched: shared Dean `btn-accent` 2.9-3.4:1 and `btn-ok` 2.12:1 (dark) on the inline composer.

## Run the harness
`pip install playwright pdfplumber pypdfium2 && playwright install chromium`, then `python scripts/dean_ui_harness.py` from the repository root. It creates its own temporary SQLite database, never contacts SMTP, and exits non-zero on any failed check.

## Deploy
Static CSS/templates/Python only. No migration.

## 2026-12-09 — Phase-specific HOD result publication

The Dean's Publication and department Performance pages now publish or unpublish Phase 1 and Phase 2 independently. Migration 44 copies each existing department release to the phases whose forms were already published at that release time. HOD result tables, score bands, teacher reports, comparisons, history, PDFs, and direct result-detail links are limited to the phases published for each department; opening a new form after a phase release revokes that phase's release until the Dean publishes it again.

Focused SQLite checks: `tests/test_dean_hod_scope.py::test_phase_publications_are_independent_and_gate_hod_results`, `tests/test_release_new_phase.py`, `tests/test_hod_department_selector.py`, `tests/test_hod_access_switch_gate.py`, and `tests/test_hod_feedback_second_and_results.py`.

## 2026-12-10 — Dean dashboard active data and removed HODs

The Dean dashboard now excludes archived forms and archived-term requirements from active counts and dependent dashboard summaries. When a Dean removes an HOD, a Dean-specific exclusion persists that choice even when the roster falls back to branch-based discovery; re-adding the HOD clears the exclusion. Migration 45 creates `dean_hod_exclusions` and backfills prior removals from `audit_log`. Admin deletion removes related exclusion rows, and both user foreign keys are included in `import_data.USER_REFERENCES`. The app factory applies the additive migration through the existing migration runner. No feedback or HOD account data is deleted by dashboard filtering or exclusion.

Verification: `python -m pytest -o addopts="" -r s tests/test_dean_dashboard_counts.py tests/test_dean_add_one_hod.py tests/test_dean_hod_scope.py tests/test_dean_school_import.py tests/test_dean_action_assignment.py tests/test_dean_bulk_result_popup.py tests/test_dean_request_tracking.py tests/test_hod_dean_delete_references.py tests/test_import_delete.py` — **88 passed**. `git diff --check` passed. PostgreSQL, browser, and production-database checks were not performed.

Deployment: deploy with the existing migration runner enabled; it applies schema migration 45 at application startup. Review the migration backfill and confirm the hosted database backup/restore procedure before deployment.

## 2026-12-10 — Dean Actions count check hides archived data

The Form count check on `/dean/actions` now offers and counts only active terms. Archived terms are omitted even when their request-mail records remain, and forms with archived status no longer count as published. Archived records are retained; no schema change. Verified with `python -m pytest -o addopts="" -r s tests/test_dean_request_tracking.py tests/test_dean_action_assignment.py tests/test_dean_dashboard_counts.py` — 26 passed; `git diff --check` passed. PostgreSQL, browser, and production checks were not run.

## Follow-up — exclusion precedence for HOD removal

The Dean-specific exclusion now takes precedence over any lingering assignment row in both My HODs and the dashboard roster. Removing an HOD deletes assignments and upserts exclusions in one transaction for all HOD account rows sharing that employee ID, preventing duplicate legacy accounts from leaving the same HOD visible. Explicit re-add clears the exclusion and restores visibility. This does not delete the HOD accounts or their feedback.

Verification: the focused Dean/HOD suite passed (**88 passed**); after adding duplicate-account, stale-assignment, rendered-page, and re-add assertions, `python -m pytest -o addopts="" -r s tests/test_dean_add_one_hod.py` passed (**6 passed**). PostgreSQL and browser checks were not performed.
### Follow-up — CSP-safe removal confirmation

The My HODs removal form now loads `static/js/dean_hods.js` from the same origin. This replaces the inline `onsubmit` handler, which is not permitted by the app's CSP (`script-src 'self' 'nonce-…'`) when CSP enforcement is enabled. The external handler retains the typed-name prompt and only submits the confirmation when the entered name matches; the route still performs its existing server-side check.

### Follow-up — departments of removed HODs leave the dashboard

`dean._dashboard_data` now drops departments that have no active HOD when the Dean manages HODs (`_dean_manages_hods`), and returns `None` when none remain; `dashboard()` and `publication()` handle that. Open item: the working-department picker still lists those departments.

## 2026-12-10 — Dean active views exclude archived-term feedback

Dean Performance rows and bands, result/detail routes (including direct `form_id` links), current live scores on teacher stats, action pre-fill, Comparison and its PDFs, and Teacher Reports now exclude forms whose terms are archived. The implementation reuses `hod._hod_active_score_rows` and the existing `exclude_archived` options. Admin stats and the Dean Historical page retain their existing behavior. No schema change.

Verification: `python -m pytest -o addopts="" -r s tests/test_dean_hides_archived_performance.py tests/test_comparison.py` — **11 passed**. The wider Dean/HOD/band suite was started but stopped before completion. PostgreSQL, browser and production checks were not run.
## 2026-12-13 — Multiple departments on Add one HOD

On baseline `4506cab`, the Dean form and `dean_hods.js` now support adding and removing department rows. `POST /dean/hods/add-one` keeps names aligned with codes, collapses duplicate codes, and sends a single account through the existing import checks. The shared import function assigns departments to both new and restored accounts. A department belonging to another school rejects the entire account. Deploy the Python, template, JS and CSS changes together. No migration is required.

- `python -m pytest -o addopts= -q tests/test_dean_add_one_hod.py -k 'multiple_department_rows or removed_hod_can_be_added_again_with_add_one or rejects_department_of_another_school'` passed 3 tests with 7 deselected.
- `python -m pytest -o addopts= -q tests/test_dean_add_one_hod.py tests/test_dean_school_import.py tests/test_edit_hod_details.py tests/test_dean_removed_hod_departments.py tests/test_hod_dean_preview.py` passed all 28 tests on SQLite.
- `python ../../work/check_dept_ui.py` used a temporary local Chrome harness at 1280 and 390 pixels. Adding four rows and removing the second produced three aligned pairs, including a blank middle name. Submitting those values to the Flask test client showed all three departments on one HOD. The full suite, live PostgreSQL, production and real email delivery were outside this check.
