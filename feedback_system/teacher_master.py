"""Admin-only creation of faculty records before timetable import."""
import io
import secrets
from zipfile import ZipFile

from openpyxl import load_workbook

from . import db, mailer, photos
from .security import hash_password


class InvalidWorkbook(ValueError):
    pass


def read_teachers(raw):
    with ZipFile(io.BytesIO(raw)) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > 64 * 1024 * 1024:
            raise InvalidWorkbook('Workbook too large. Split the teachers across smaller files.')
    book = load_workbook(io.BytesIO(raw), keep_links=False)
    if len(book.worksheets) != 1:
        raise InvalidWorkbook('Use one worksheet per upload.')
    sheet = book.worksheets[0]
    if sheet.max_row > 5001 or sheet.max_column > 6:
        raise InvalidWorkbook('Use the six template columns and up to 5,000 teacher rows.')
    if tuple(c.value for c in sheet[1]) != photos.EMPLOYEE_COLUMNS:
        raise InvalidWorkbook('Use the column headings from the downloaded template.')
    images = photos._incell_images(raw).get(sheet.title, {})
    for image in sheet._images:
        anchor = image.anchor._from
        row = anchor.row + 1
        if anchor.col != 3 or row in images or row < 2:
            raise InvalidWorkbook(f'Row {row}: place one photo in the Photo column.')
        images[row] = image._data()

    records = []
    codes, emails = set(), set()
    for n, cells in enumerate(sheet.iter_rows(min_row=2, max_col=6), 2):
        _, emp, name, photo, designation, email = [
            str(c.value).strip() if c.value is not None else '' for c in cells]
        picture = images.pop(n, None)
        if not any((emp, name, photo, designation, email, picture)):
            continue
        code = photos.normalize_emp(emp)
        address = mailer.clean_email(email).lower()
        if not code or not name or len(name) > 120 or len(designation) > 120:
            raise InvalidWorkbook(f'Row {n}: check employee ID, name and designation.')
        if not address or photos._example_address(address):
            raise InvalidWorkbook(f'Row {n}: enter a valid official email.')
        if code in codes or address in emails:
            raise InvalidWorkbook(f'Row {n}: duplicate employee ID or email in this file.')
        codes.add(code)
        emails.add(address)
        if photo and not picture:
            raise InvalidWorkbook(f'Row {n}: insert a JPEG or PNG in the Photo column.')
        if picture:
            ok, msg, data, mime, ext = photos.validate_and_process(
                picture, max_bytes=photos.teacher_photo_max_kb() * 1024)
            if not ok:
                raise InvalidWorkbook(f'Row {n}: {msg}')
            picture = (f'employee_photos/{code}.{ext}', mime, data, len(data))
        records.append((n, code, name, designation, address, picture))
    if images or not records:
        raise InvalidWorkbook('Add a teacher on each photo row and include at least one teacher.')
    return records


def import_teachers(records, actor_id):
    conn = db.get_db()
    accounts, pictures = [], []
    skipped = 0
    try:
        owners, teachers = set(), set()
        emails = set()
        for u in conn.execute('SELECT role, username, emp_code, email FROM users'):
            if u['role'] == 'teacher' and u['emp_code']:
                teachers.add(u['emp_code'].strip().upper())
            for key in (u['username'], u['emp_code']):
                if key:
                    owners.add(key.strip().upper())
            if u['email']:
                emails.add(u['email'].strip().lower())
        # Faculty password sign-in is retired. Do not issue a shared password.
        disabled_password = hash_password(secrets.token_urlsafe(32))
        for n, code, name, designation, email, picture in records:
            if code in teachers:
                skipped += 1
                continue
            if code in owners or email in emails:
                raise InvalidWorkbook(f'Row {n}: employee ID or email belongs to another account.')
            if not picture:
                raise InvalidWorkbook(f'Row {n}: photo required. Insert a JPEG or PNG in the Photo column.')
            accounts.append((code, code, name, designation, email, disabled_password))
            pictures.append((code, *picture, actor_id))
        if accounts:
            conn.executemany("""INSERT INTO users(role, username, emp_code, name, designation, email,
                                 password_hash, teacher_master) VALUES('teacher', ?, ?, ?, ?, ?, ?, 1)""",
                             accounts)
        if pictures:
            # Never replace a previously stored photo. A conflict rolls back the batch.
            conn.executemany("""INSERT INTO employee_photos
                (emp_code, filename, mime, data, size_bytes, uploaded_by) VALUES(?,?,?,?,?,?)""",
                             pictures)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return len(accounts), skipped
