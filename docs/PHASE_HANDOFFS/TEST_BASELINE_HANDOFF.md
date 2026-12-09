# Test Baseline Handoff — Full-suite repair follow-up

## Historical baseline

The 2026-11-13 baseline recorded **334 passed, 1 skipped, 0 failed, 0 errors** after the initial test-only fixes. It used schema v24 and is retained here as historical evidence; it is not the current suite size or schema version.

## Current verification — 2026-12-09

- Branch: `hod-import-delete-before-phase1`, HEAD `622543e`.
- Environment: Windows, Python 3.12.10, SQLite, local timetable workbook configured through `FEEDBACK_XLSX`.
- Command (PowerShell):

  ```powershell
  $env:FEEDBACK_XLSX = (Resolve-Path -LiteralPath '.\III semester Student timetable detailed report (3).xlsx').Path
  py -m pytest -n 4 --tb=short
  ```

- Result: **1,256 passed, 247 skipped, 0 failed, 0 errors**; 1,503 tests collected; 992.03 seconds.
- The result files already present in the worktree (`test-results.txt` and `test-results.xml`) were preserved and were not used as output targets for this run.
- No production authentication, authorization, schema, or migration behavior was changed. The `pypdf` test dependency was declared in `requirements-dev.txt`; PostgreSQL and live external identity-provider/mail flows were not exercised.

## Focused follow-up — account recovery tests

After the full-suite run above, the eight skipped legacy cases in `tests/test_account_setup.py` were removed. The module now tests supported recovery-role options, rejects unsupported teacher/unknown roles without sending mail or creating reset state, preserves the separate Admin recovery redirect, and checks current login-page links. The current Microsoft sign-in, student email-code sign-in, password recovery, authenticator recovery, and disabled teacher access remain covered in their existing test modules.

- Command: `py -m pytest --tb=short tests\test_account_setup.py tests\test_admin_recovery.py tests\test_forgot_password_authenticator.py tests\test_disabled_sign_in.py tests\test_student_email_code_login.py tests\test_student_microsoft_login.py`
- Result: **109 passed, 2 skipped, 0 failed** in 126.29 seconds.
- The full suite was not rerun after this focused test-only cleanup; therefore the full-suite totals above are from the immediately preceding test set.

## Failure causes and disposition

| Failure cause observed during triage | Resolution |
|---|---|
| npm commands were suggested for a Python repository with no `package.json`; initial pytest collection also lacked `pypdf`. | Use `py -m pytest`; declare `pypdf>=3.0` in `requirements-dev.txt`. |
| Tests importing roster data did not configure the local workbook. | Set `FEEDBACK_XLSX` to the workbook path before running pytest. |
| Student SSO tests reused an Admin session, so the simulated Microsoft callback rejected the account switch and later requests were forbidden. | `login_student()` now clears/logs out the prior session before simulating Microsoft sign-in. |
| Tests expected student password sign-in, a separate first-login email-code setup flow, or teacher portal/password access. | Current-flow tests use Microsoft sign-in and the college email; tests for intentionally retired flows have explicit skip reasons. Authorization-denial tests use a blocked legacy teacher session; disabled teacher-portal feature tests are skipped. |
| HOD results and score-band routes returned 403 because synthetic data had no Dean release/publication rows. | Seed release and result-publication records in relevant test fixtures; production gates remain unchanged. |
| Tests expected category labels or old subject text in PDFs/Excel that use the current report layout. | Assert the current report contents (including `Maths Lab`) and visible fields; keep checks for filtering, scope, response data, and anonymity. |
| The HOD/Dean account-import test submitted an HOD row to an endpoint that currently imports Dean accounts only. | Make the fixture match the endpoint’s supported Dean role and use a unique synthetic identity. |
| Pending-page tests expected email-reminder controls/routes that no longer exist. | Skip only the four email-reminder-specific cases with an explicit retirement reason; retain active pending-list/PDF coverage. |
| Automatic publication is disabled; HODs publish results manually. | Skip the obsolete threshold-publication test; retain tests for the helper and manual unpublish behavior. |
| A Windows source inspection used the platform-default text encoding. | Read the Python source with explicit UTF-8. |
| A pending-page stand-in omitted `branch_id`, which the report helper requires. | Add branch information to the mocked result rows. |
| Lab and Main Excel assertions treated the subject labels as identical. | Assert Main `Maths` and Lab `Maths Lab` separately. |
| Lost-device tests assumed teacher recovery, student password reset, and a generic test mailbox. | Align expectations with current provider eligibility, passwordless student recovery, and the roster-derived college address. |

## Skips and remaining limits

The 247 skips are reported as one total by the verified command above; a per-reason breakdown was not captured in that run. Explicit skip categories in the suite include intentionally disabled teacher-portal or retired sign-in/setup flows, retired pending-email/automatic-publish features, unavailable seeded combinations (such as Second Faculty assignments), browser tests without Chromium, and PostgreSQL-only tests without `FFS_TEST_PG_ADMIN_URL`. These are not claims of feature verification: the skipped behaviors remain outside this SQLite run.

Use the current sign-in, report-publication, and feature gates as the source of truth when adding tests. Do not remove a skip without restoring a supported product flow or replacing it with a current-behavior regression test.
