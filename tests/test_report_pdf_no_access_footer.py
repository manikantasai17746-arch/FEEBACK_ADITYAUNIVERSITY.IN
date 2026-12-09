"""Teacher report PDFs (Dean and HOD downloads) carry no access code, Emp ID line or link footer."""
from io import BytesIO

from pypdf import PdfReader

from feedback_system import teacher_report


def _report(**extra):
    entry = {'department': 'CSE', 'subject': 'DBMS', 'section': 'CSE-3-A', 'students': 1,
             'average': 90.0, 'tables': [], 'comments': ['Good']}
    return {'name': 'Dr. Rao', 'emp_code': '6705', 'entries': [entry], **extra}


def _text(data):
    return '\n'.join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)


def test_pdf_has_no_access_code_footer_even_if_code_is_supplied():
    data = teacher_report.build_pdf([_report(access_code='ACVLL-T2PZM',
                                             url='https://example.test/teacher-report')])
    text = _text(data)
    assert 'Suggestions (1)' in text
    for gone in ('ACVLL-T2PZM', 'Access code', 'Keep this code private',
                 'To download your report online', 'example.test'):
        assert gone not in text
