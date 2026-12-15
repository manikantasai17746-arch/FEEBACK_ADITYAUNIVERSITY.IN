"""Aggregate feedback completion by semester, department and timetable."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


def workbook(detail):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Progress'
    sheet.sheet_view.showGridLines = False
    sheet.column_dimensions['A'].width = 21
    pending = book.create_sheet('Pending')
    pending.append(['Semester', 'Department', 'Timetable', 'Pending'])
    pending.freeze_panes = 'A2'
    for col in 'ABCD':
        pending.column_dimensions[col].width = 23
    edge = Side(style='thin', color='222222')

    def write(row, col, value, color='FFFFFF', bold=False, span=1):
        if span > 1:
            sheet.merge_cells(start_row=row, end_row=row, start_column=col, end_column=col+span-1)
        cell = sheet.cell(row, col, value)
        if isinstance(value, str):
            cell.data_type = 's'
        cell.fill = PatternFill('solid', fgColor=color)
        cell.font = Font(bold=bold)
        cell.alignment = Alignment(horizontal='center', shrink_to_fit=True)
        for i in range(span):
            sheet.cell(row, col+i).border = Border(left=edge, right=edge, top=edge, bottom=edge)
        sheet.row_dimensions[row].height = 22

    row = 1
    roman = 'I II III IV V VI VII VIII IX X XI XII'.split()
    for sem in sorted({d[0] for d in detail}, key=lambda n: n or 0):
        data = {(dept, tt): (sub, total) for number, dept, tt, sub, total in detail if number == sem}
        label = roman[sem-1] if sem and 1 <= sem <= len(roman) else str(sem or 'Unknown')
        write(row, 1, label + ' SEMESTER', 'FFC000', True)
        row += 1
        write(row, 1, 'Dept.', 'FCE4D6', True)
        codes = sorted({tt for _, tt in data})
        for i, code in enumerate(codes):
            col = 2 + 3*i
            for j in range(3):
                sheet.column_dimensions[get_column_letter(col+j)].width = 12
            write(row, col, code, 'E7E6E6', True, 2)
            write(row, col+2, '%', 'E7E6E6', True)
        for dept in sorted({d for d, _ in data}):
            row += 1
            write(row, 1, dept, 'FCE4D6', True)
            for i, code in enumerate(codes):
                if (dept, code) not in data:
                    continue
                sub, total = data[dept, code]
                col = 2 + 3*i
                write(row, col, sub)
                write(row, col+1, total)
                pct = 100 * sub / total
                write(row, col+2, round(pct, 3),
                      'C6EFCE' if pct >= 80 else 'FFEB9C' if pct >= 75 else 'FFC7CE')
                pending.append([label, dept, code, total-sub])
                for letter in 'BC':
                    pending[f'{letter}{pending.max_row}'].data_type = 's'
        row += 2
    pending.auto_filter.ref = pending.dimensions
    stream = BytesIO()
    book.save(stream)
    stream.seek(0)
    return stream


def pending_workbook(rows):
    """Dean-only follow-up list. Keep roll numbers as literal text."""
    book = Workbook()
    sheet = book.active
    sheet.title = 'Pending students'
    sheet.freeze_panes = 'A2'
    sheet.sheet_view.showGridLines = False
    sheet.append(['Department', 'Semester', 'Timetable', 'Phase', 'Roll number'])
    for col, width in zip('ABCDE', (20, 15, 32, 16, 25)):
        sheet.column_dimensions[col].width = width
    sheet.row_dimensions[1].height = 26
    for cell in sheet[1]:
        cell.fill = PatternFill('solid', fgColor='102B49')
        cell.font = Font(color='FFFFFF', bold=True)
        cell.alignment = Alignment(vertical='center')
    for index, row in enumerate(rows, 2):
        for col, value in enumerate(row, 1):
            cell = sheet.cell(index, col, value)
            if isinstance(value, str):
                cell.data_type = 's'
            if index % 2 == 0:
                cell.fill = PatternFill('solid', fgColor='EBF4FA')
    sheet.auto_filter.ref = sheet.dimensions
    stream = BytesIO()
    book.save(stream)
    stream.seek(0)
    return stream
