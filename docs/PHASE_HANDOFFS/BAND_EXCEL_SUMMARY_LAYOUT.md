# Score-band Excel in the Feedback Summary Report layout

## Goal
Make the HOD and Dean "Teachers by Score Band" Excel look like the Feedback Summary Report Excel (reference sheet supplied by the requester).

## Changes
- `feedback_system/summary_excel.py`: `_write_sheet(ws, heading, subtitle, rows, notes=None)` extracted from `build_workbook` (output of the Summary Report unchanged). New `enrich_band_rows(bands)` (adds `section`, `eligible`, `semester` to copies of the band rows; counts only), `band_sheet_rows`, `build_band_workbook`.
- `feedback_system/reports.py`: `build_band_list_xlsx` now delegates to `build_band_workbook` (same signature). The PDF builder is untouched.
- `feedback_system/hod.py`, `feedback_system/dean.py`: the `xlsx` branch of `performance_bands_download` passes `enrich_band_rows(bands)`. Filters, scope checks, audit and file names are unchanged.
- Tests: `tests/test_band_excel_summary_layout.py` (new); `test_unit_pdf_and_xlsx_builders` in `tests/test_hod_band_downloads.py` updated to the new columns.

## Decisions
- One row per band row (teacher x form), so the score and band always match the screen. The Summary Report splits by section; the band list does not, because a section's score could fall in a different band. A form covering several sections shows them joined with `; `.
- Overall Percentage = mean of that teacher's rows on the sheet (`teacher_report.overall_average`).
- Teachers A-Z (as in the reference) instead of lowest score first.
- Category is appended to the subject for Second / Lab rows; the reference has no category column and the same teacher and subject can appear in several categories.
- Email column dropped from the Excel only.

## Deploy
Application deploy only. No migration.

## Column picker and preview (2026-12-01)
Every "Excel" button of Teachers by Score Band (HOD: `_hod_bands.html`, `hod_performance_bands.html`; Dean: `dean_performance.html`) now has class `js-band-xlsx` and opens a dialog (`static/js/band_excel_picker.js`, loaded next to `band_pdf_notice.js` on the four pages that show the bands):
- a checkbox per column (the ten standard ones are ticked; **Email** is optional and off); Select all / Clear / Standard columns; Download is disabled when nothing is ticked;
- a live preview table (merged teacher cells, bold Overall Percentage) that reloads as boxes change;
- **Download Excel** goes to the existing `download.xlsx` URL with `cols=`; the choice is remembered until the page reloads. Without JavaScript the link downloads the standard columns directly.

Server side:
- `cols` (comma-separated keys, `sno,staff,emp,subject,semester,section,eligible,responded,total,overall,email`) is read by `performance_bands_download` (HOD and Dean) through `summary_excel.pick_columns`: unknown names are ignored, sheet order is fixed, and nothing valid gives the standard ten columns.
- New `GET /hod/performance/bands/preview` and `GET /dean/performance/bands/preview` (same view function, `fmt='preview'`): JSON built by `summary_excel.preview_payload` from the same filters, scope checks and rows as the download. No audit entry (read only). The first 25 teachers (A-Z) are returned (`truncated` says if there are more); the file always has all of them.
- `_write_sheet` takes `columns`; the banner spans the chosen columns; S.no / Staff Name / Employee ID / Overall Percentage / Email are merged per teacher.
- The PDF downloads and their notice dialog are unchanged.

Verified: `tests/test_band_excel_summary_layout.py` (11 tests); a live-server run in headless Chromium for HOD and Dean (open dialog, untick/tick columns, preview, remembered choice, disabled Download, truncation note, merged cells, downloaded file headers and rows, PDF dialog still opens).

## Merge note (2026-12-01)
Merged after the Excel summary gained its own column picker. The band code described above as living in
`summary_excel.py` is in `feedback_system/band_excel.py`; `summary_excel.py` is unchanged, so the two reports do
not share a sheet writer. Also fixed: no one-cell merge when a single column is ticked.

## Optional columns (2026-12-01, branch `band-excel-extra-columns`)
Added to the picker, preview and file, unticked by default: Score Band, Feedback Type, Not Responded Students,
Response Rate %, Subject Code, Department, Academic Year, Phase and Question-wise Scores (one column per question
wording, from the band row's own `criteria`). Known limitation, present before this change: with the Time Table
filter, scores cover only that timetable but Branch-Section and eligible students cover every section of the form,
so Not Responded / Response Rate are affected too.

**2026-12-01 label change:** Second and Lab faculty subjects in the score-band Excel and preview now read
"<subject> Lab" (not repeated if the name already ends in "Lab"), replacing "(Lab Faculty)" / "(Second Faculty)".
The score-band PDF now uses the same "<subject> Lab" wording (2026-12-01).

## Column selection order (2026-12-07)

Score-band, Faculty Details, Excel Summary, and Suggestions to Management column
pickers send columns in the order they are ticked. For example, clearing the
score-band picker and selecting S.no, Phase, and Staff Name puts those columns
in the same order in the preview, PDF, and Excel. Unchecking removes the column
from the order. Rechecking appends it. Select all appends remaining columns in
the listed order, and Standard columns restores the original sequence where
available. The existing role and department filters still apply. No migration
or dependency change is required.

- Headless Chromium verified click order, rechecking and reopening the three
  preview dialogs, and ordered form data for the Excel Summary combined report.
- `python -m pytest -o addopts='-p no:cacheprovider' -q tests/test_band_excel_summary_layout.py tests/test_band_portrait_heading.py tests/test_hod_band_downloads.py tests/test_dean_band_downloads.py tests/test_faculty_directory.py tests/test_summary_excel.py tests/test_suggestions_excel.py` reported 88 passes and four failures (one HOD teacher-login CSRF test and three Excel Summary subject-name assertions). All four failures reproduced on baseline `a3c3c45`.
- `python -m pytest -o addopts='-p no:cacheprovider' -q tests/test_faculty_directory.py::test_preview_and_cols_respect_scope` passed with the reordered workbook header assertion.
- `python -m pytest -o addopts='-p no:cacheprovider' -q -x` stopped at the existing missing student fixture in `test_student_confirms_email_with_code` after one skip.
