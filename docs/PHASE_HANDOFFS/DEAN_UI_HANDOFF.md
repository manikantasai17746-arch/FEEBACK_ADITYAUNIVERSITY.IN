# Dean UI handoff (2026-11-22)

Status: implemented through checkpoint 4 (2026-11-22); **needs review and a run against the real timetable data before merge**. No schema change, no new dependency, no push or deploy. Checkpoint 4's source was never attached by the previous agent: the HOD-notification warning and the browser harness were **rebuilt from its notes**, then verified against the actual source.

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
