# Admin teacher photos (college Excel import) — handoff

## Blank templates, 2026-12-13

Admins can download `/admin/photos/import/template.xlsx` or `/admin/photos/import/template.csv`
above the upload form. Both files contain S.No, Emp.Code, Emp.Name, Photo, Designation and Email.
The reader matches employees by Emp.Code and ignores the Time Table column in older workbooks.
The workbook formats Emp.Code as text and makes room for pictures. CSV is for preparing text fields.
Save it as an Excel workbook and add photos before uploading. Downloads do not send email or modify accounts.
No migration or new dependency is needed.

### Template checks

- After removing Time Table, `python -m pytest -o addopts= -q tests/test_photos_phase1.py tests/test_photo_import_missing_list.py tests/test_photo_import_no_limit.py` passed all 34 tests, including the six-column template and older photo sheets. Both downloaded files had identical headers.
- The following broader and focused checks ran before the column removal.
- `python -m pytest -o addopts= -q tests/test_photos_phase1.py tests/test_photo_import_missing_list.py tests/test_photo_import_no_limit.py tests/test_faculty_directory.py tests/test_permanent_access_code.py` passed 70 tests. Seven PDF checks skipped because the optional pdfplumber package was unavailable.
- `python -m pytest -o addopts= -q tests/test_photos_phase1.py -k "photo_templates or only_admin_can_reach"` passed both tests with 28 deselected. The Excel test adds a picture, an employee code with leading zeros, a designation and an email, then uses the existing reader.
- Chrome displayed the buttons at 320, 390 and 1160 pixels. Both files downloaded through the Flask test client.
- The full application suite and PostgreSQL were not run.

## What changed
- **Admin → Photos** (`/admin/photos`): list of teachers/HODs/Deans with photo status, search and
  "with / without photo" filter, per-row **Add / Replace** (existing `photos.manage` page) and **Remove**.
- **Admin → Photos → Import** (`/admin/photos/import`): upload the college sheet (`.xlsx`, columns
  S.No, Emp.Code, Emp.Name, Photo, optional Designation and Email). Each embedded picture is matched to its row, then to the
  user by `Emp.Code`, and saved through the existing `photos.save_photo` (JPG/PNG check, resize,
  EXIF strip). Optional "Replace photos that already exist". The result page lists added / replaced /
  skipped / unknown Emp.Code / rejected / rows without a picture. Several sheets per file are read.
- **Teachers can no longer choose their own photo**: `photos.can_manage` is false for a teacher's own
  code; the profile page and the first-login photo step (`/setup/photo`) are read-only and the step now
  just shows the photo and continues. `/photos/me` sends teachers to `/profile`.
- HOD/Dean own-photo upload and HOD on-behalf upload for teachers of the HOD's departments are unchanged.
- No schema change (reuses `employee_photos`). New audit actions: `photo.import`, `photo.delete`.

## Files
`feedback_system/photos.py`, `auth.py` (`setup_photo`), templates `admin_photos.html`,
`admin_photos_import.html`, `setup_photo.html`, `profile.html`, `photo_manage.html`,
`admin_teachers.html`, `base.html` (admin nav "Photos").
Tests: `test_photos_phase1.py`, `test_first_login_phase2.py`, `test_profile_and_second_views.py`.

## Limits / notes
- The admin photo import is exempt from the application's global upload size limit.
- Only pictures anchored to a row with an Emp.Code are used; floating pictures not on a listed row are ignored.
- Emp.Codes with no active teacher/HOD/Dean account are reported, never created.
- Legacy `static/img/teachers/<code>.jpg` still shows when no stored photo exists.
