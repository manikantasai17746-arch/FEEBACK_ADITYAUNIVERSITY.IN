"""The default timetable workbook is found under either of its two file names."""
import os

from feedback_system import DEFAULT_XLSX, DEFAULT_XLSX_NAMES, _default_xlsx_path


def _touch(folder, name):
    path = os.path.join(folder, name)
    open(path, 'wb').close()
    return path


def test_documented_name_is_used_when_present(tmp_path):
    documented = _touch(tmp_path, DEFAULT_XLSX_NAMES[0])
    assert _default_xlsx_path(str(tmp_path)) == documented


def test_repository_file_name_is_found(tmp_path):
    repo_name = _touch(tmp_path, DEFAULT_XLSX_NAMES[1])
    assert _default_xlsx_path(str(tmp_path)) == repo_name


def test_documented_name_wins_when_both_exist(tmp_path):
    _touch(tmp_path, DEFAULT_XLSX_NAMES[1])
    documented = _touch(tmp_path, DEFAULT_XLSX_NAMES[0])
    assert _default_xlsx_path(str(tmp_path)) == documented


def test_missing_workbook_keeps_the_documented_path(tmp_path):
    assert _default_xlsx_path(str(tmp_path)) == os.path.join(str(tmp_path), DEFAULT_XLSX_NAMES[0])


def test_the_workbook_in_this_repository_is_recognised():
    assert os.path.exists(DEFAULT_XLSX)
