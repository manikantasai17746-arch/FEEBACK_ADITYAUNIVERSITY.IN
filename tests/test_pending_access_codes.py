"""Access-code slips PDF: one page per teacher, no other teacher's code on a page."""
import re

from feedback_system import reports


def _pages(pdf):
    return len(re.findall(rb'/Type\s*/Page[^s]', pdf))


def test_one_page_per_teacher():
    teachers = [{'name': 'A', 'emp_code': '1', 'code': 'AAAAA-AAAAA', 'subjects': ['S1']},
                {'name': 'B', 'emp_code': '2', 'code': 'BBBBB-BBBBB', 'subjects': []},
                {'name': 'C', 'emp_code': '3', 'code': 'CCCCC-CCCCC', 'subjects': ['S2', 'S3']}]
    pdf = reports.build_access_code_pdf(teachers, 'https://example.test/teacher-pending')
    assert pdf[:5] == b'%PDF-' and _pages(pdf) == 3
    single = reports.build_access_code_pdf(teachers[:1], 'https://example.test/x')
    assert _pages(single) == 1


def test_empty_list_still_builds():
    assert reports.build_access_code_pdf([], 'https://example.test/x')[:5] == b'%PDF-'


def test_sheet_packs_many_teachers_per_page():
    teachers = [{'name': f'T{i}', 'emp_code': str(1000 + i), 'code': f'CODE{i:02d}-AAAAA',
                 'subjects': ['Subject']} for i in range(12)]
    one_page = reports.build_access_code_sheet_pdf(teachers, 'https://example.test/x')
    assert one_page[:5] == b'%PDF-' and _pages(one_page) == 1
    many = reports.build_access_code_sheet_pdf(teachers * 2, 'https://example.test/x')
    assert _pages(many) == 2          # 24 slips on 2 pages, not 24 pages
    assert reports.build_access_code_sheet_pdf([], 'https://example.test/x')[:5] == b'%PDF-'
