"""Teachers by Score Band PDF + Excel: one-line report heading, A4 portrait, 12 pt."""
import io

from openpyxl import load_workbook
from pypdf import PdfReader

from feedback_system import band_excel as be

TITLE = 'Teachers by Score Band \u2014 Above 90% (89.6 \u2013 100%)'
HEADING = 'III Sem Phase-I Feedback Summary Report(2024-25)  TLP above 90 %'


def _row(tid, name, subject, section, score):
    return dict(teacher_user_id=tid, teacher_name=name, teacher_emp_code=str(6000 + tid),
                subject_name=subject, category='main', section=section, eligible=50,
                valid_responses=20, overall_score=score, semester='III',
                academic_year='2024-25', phase='phase1', form_id=1)


def _bands():
    rows = [_row(1, 'ALLAM BALAJI VAMSI', 'Digital Computer Fundamentals', 'BCA III SEM - Time Table-1', 93.33),
            _row(2, 'TANISHA KULSHRESHTHA', 'Python Programming', 'MCA III SEM - Time Table-2', 94.35)]
    return [dict(key='above90', label='Above 90% (89.6 \u2013 100%)', rows=rows)]


def test_band_phrase():
    assert be._band_phrase(TITLE) == 'above 90 %'
    assert be._band_phrase('Teachers by Score Band \u2014 All score bands') == 'all score bands'
    assert be._band_phrase('x \u2014 Above 90% (89.6 \u2013 100%) / Below 90% (74.6 - 89.5%)') \
        == 'above 90 % / below 90 %'


def test_report_heading_matches_the_college_format():
    rows = be.band_sheet_rows(_bands()[0]['rows'])
    assert be.report_heading(rows, TITLE) == HEADING
    # Parts that do not exist are left out rather than printed empty.
    assert be.report_heading([], TITLE) == 'Feedback Summary Report  TLP above 90 %'


def test_pdf_is_a4_portrait_with_the_heading_even_with_many_columns():
    for cols in (None, list(be.ALL_COLUMN_KEYS[:-1])):
        reader = PdfReader(io.BytesIO(be.build_band_summary_pdf(
            _bands(), TITLE, ['HOD scope: BCA III SEM'], cols, generated_at='2026-12-07 06:31 UTC')))
        box = reader.pages[0].mediabox
        assert round(float(box.width)) == 595 and round(float(box.height)) == 842   # A4 portrait
        text = ' '.join(reader.pages[0].extract_text().split())
        assert ' '.join(HEADING.split()) in text      # extracted text has single spaces
        assert 'HOD scope' not in text and 'Generated' not in text      # no lines under the table
        # department line sits between the logo and the heading
        assert text.index('DEPARTMENT OF BCA III SEM, MCA III SEM') < text.index(' '.join(HEADING.split()))


def test_excel_is_a4_portrait_12pt_with_the_heading():
    book = load_workbook(io.BytesIO(be.build_band_workbook(_bands(), TITLE)))
    for ws in book.worksheets:
        assert ws['A1'].value.startswith('DEPARTMENT OF ') and 'Applicable' not in ws['A1'].value
        assert ws['A2'].value == HEADING
        assert ws['A2'].font.size == 12 and ws['A2'].font.b
        assert ws['A3'].font.size == 12 and ws['B4'].font.size == 12
        assert ws.page_setup.orientation == 'portrait'
        assert int(ws.page_setup.paperSize) == 9          # A4


def test_single_phase_ranks_across_departments_by_teacher_mean():
    bands = _bands()
    bands[0]['rows'].append(_row(1, 'ALLAM BALAJI VAMSI', 'Lab', 'BCA III SEM - Time Table-2', 99))
    columns = be.DEFAULT_COLUMN_KEYS + ('overall',)
    sheet = load_workbook(io.BytesIO(be.build_band_workbook(bands, TITLE, columns=columns))).active
    assert [sheet['I4'].value, sheet['I5'].value] == [94.35, 96.17]
    assert [sheet['A4'].value, sheet['A5'].value, sheet['A6'].value] == [1, 2, None]
    pdf = PdfReader(io.BytesIO(be.build_band_summary_pdf(bands, TITLE, columns=columns)))
    text = pdf.pages[0].extract_text()
    assert text.index('94.35') < text.index('96.17')


def test_all_bands_heading_matches_summary_in_preview_excel_and_pdf(monkeypatch):
    monkeypatch.setattr(be, 'enrich_band_rows', lambda bands: bands)
    title = 'Teachers by Score Band — All score bands'
    bands = _bands()
    for row in bands[0]['rows']:
        row.update(semester='I', academic_year='2026-27')
    expected = 'I Sem Phase-I Feedback Summary Report(2026-27)'
    assert be.preview_payload(bands, title)['heading'] == expected
    sheet = load_workbook(io.BytesIO(be.build_band_workbook(bands, title))).active
    assert sheet['A2'].value == expected
    pdf = PdfReader(io.BytesIO(be.build_band_summary_pdf(bands, title)))
    text = pdf.pages[0].extract_text()
    assert expected in text and 'TLP' not in text and 'all score bands' not in text.lower()
    for row in bands[0]['rows']:
        row.update(semester='III', phase='phase2', academic_year='2027-28')
    assert be.preview_payload(bands, title)['heading'] == 'III Sem Phase-II Feedback Summary Report(2027-28)'
