# HOD Overview score-band filters

On 2026-11-25, starting from `main` at `2149a76`, the category and semester links in `feedback_system/templates/hod_dashboard.html` gained a shared fragment target. Previously each click loaded a new document and the browser had no target for `#bands`.

`feedback_system/static/js/hod_overview.js` now fetches the linked dashboard and updates only the score-band panel. It transfers keyboard focus to the refreshed filter, records the selection in browser history, and cancels superseded requests. The panel reuses its existing score-band and email-selection controls. `feedback_system/static/css/hod-overview.css` reserves a viewport of space for the panel so an empty result can still support the current scroll position.

The request uses the existing HOD-authorized `GET /hod/` and its department-scoped scores. The browser stores filter choices in the URL. Deploy the template, script and stylesheet together through the normal application release. The release requires no migration.

## Verification

- A temporary local Flask fixture used SQLite and synthetic score rows. `uv run --offline --no-project --with-requirements requirements-dev.txt python -X utf8 .verify_hod.py` drove Chrome at 1440 × 850 and 390 × 844. Both retained their document and scroll offset across category and semester changes, including an empty result. The filter row varied by up to two CSS pixels on desktop and stayed at the same coordinate on mobile. Focus, Back/Forward, select-all after refresh and rapid successive semester selections passed.
- `node --check feedback_system/static/js/hod_overview.js` passed.
- `uv run --offline --no-project --with-requirements requirements-dev.txt python -X utf8 -m pytest -q tests/test_recent_forms_search_close.py tests/test_comparison.py --tb=line -rs -o addopts=` gave 10 passed and 4 skipped. The four skips required more class sessions in their fixture.
- `uv run --offline --no-project --with-requirements requirements-dev.txt python -X utf8 -m pytest -q tests --maxfail=5 --tb=line -rs -o addopts=` stopped at five failures in `tests/test_account_setup.py`. Four fixture lookups returned no user and one teacher request redirected to login instead of photo setup. One browser module skipped because Python Playwright was unavailable. The remaining tests did not run.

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
