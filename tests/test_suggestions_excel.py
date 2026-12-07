from io import BytesIO

from openpyxl import load_workbook

from feedback_system import management_suggestions as ms

BRANCHES = [('BCA', ['Good', 'good.', 'Excellent', 'Good', 'we want more labs']),
            ('MCA', ['All good', 'All good', ''])]


def test_pick_columns_defaults_and_order():
    assert [k for k, _ in ms.pick_columns(None)] == ms.STANDARD_KEYS
    assert [k for k, _ in ms.pick_columns('count,bogus,sno,count')] == ['count', 'sno']


def test_sheet_rows_collapse_and_restart_numbering():
    data = dict(ms.sheet_rows(BRANCHES))
    assert [(r['sno'], r['comment'], r['count']) for r in data['BCA']][:2] == [(1, 'Good', 3), (2, 'Excellent', 1)]
    assert data['MCA'] == [{'sno': 1, 'branch': 'MCA', 'comment': 'All good', 'count': 2}]


def test_workbook_has_one_sheet_per_branch_and_only_ticked_columns():
    wb = load_workbook(BytesIO(ms.build_xlsx(BRANCHES, ms.pick_columns('comment,sno'))))
    assert wb.sheetnames == ['BCA', 'MCA']
    ws = wb['BCA']
    assert [c.value for c in ws[5]] == ['Comment', 'S.No']
    assert ws['A6'].value == 'Good' and ws.max_row == 8


def test_empty_gives_placeholder_sheet():
    wb = load_workbook(BytesIO(ms.build_xlsx([], ms.pick_columns(None))))
    assert wb['Suggestions']['A1'].value == 'No written comments yet.'
