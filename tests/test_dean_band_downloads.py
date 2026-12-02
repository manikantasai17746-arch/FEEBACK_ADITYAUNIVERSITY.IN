"""Dean 'Teachers by Score Band' Excel / PDF downloads (same files as the HOD's).

Synthetic data only (the world built by test_dean_performance_interactions): Dean One
oversees two CSE HODs, Dean Two a MECH HOD, so scope isolation can be checked both ways.
"""
import re
from io import BytesIO

from openpyxl import load_workbook

from feedback_system import db as db_module
from helpers import login
# fixtures + helpers of the Dean performance tests (pytest collects imported fixtures)
from test_dean_performance_interactions import BAND, _login, app, world  # noqa: F401

BASE = '/dean/performance/bands/download'


def _names(resp):
    """Every cell text of every sheet of an Excel response."""
    wb = load_workbook(BytesIO(resp.get_data()))
    return ' | '.join(str(c) for ws in wb for row in ws.iter_rows(values_only=True)
                      for c in row if c is not None), wb


def test_page_has_download_buttons_like_the_hod_page(app, world):
    c = _login(app, 'PDEAN1')
    html = c.get('/dean/performance').get_data(as_text=True)
    assert 'Download all bands (current filters):' in html
    assert f'href="{BASE}.xlsx?band=all"' in html
    assert re.search(rf'class="[^"]*js-band-pdf[^"]*"[^>]*href="{BASE}\.pdf\?band=all"', html)
    assert 'js/band_pdf_notice.js' in html
    assert 'Download this list:' not in html                       # no band opened yet
    # an opened band also offers its own list; filters travel with every link
    html = c.get(f"/dean/performance?band={BAND}&category=main&hod_id={world['hodA']}").get_data(as_text=True)
    assert 'Download this list:' in html
    links = re.findall(rf'href="({BASE}\.(?:xlsx|pdf)\?[^"]+)"', html)
    assert len(links) == 4                                          # all-bands + this band, Excel + PDF each
    for link in links:
        assert 'category=main' in link and f"hod_id={world['hodA']}" in link
    assert sum(f'band={BAND}&' in link for link in links) == 2 and sum('band=all&' in link for link in links) == 2


def test_excel_lists_only_this_deans_teachers(app, world):
    c = _login(app, 'PDEAN1')
    r = c.get(f'{BASE}.xlsx?band=all')
    assert r.status_code == 200
    assert r.mimetype == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    assert 'attachment' in r.headers['Content-Disposition'] and r.headers['Cache-Control'] == 'no-store'
    text, wb = _names(r)
    assert 'All bands' in wb.sheetnames
    for code in ('TA1', 'TA3', 'TB1'):
        assert f'Teacher {code}' in text
    assert 'Teacher TM1' not in text                               # the other Dean's department
    assert 'Dean scope: CSE' in text and 'MECH' not in text.split('Score band')[0]
    # the other Dean gets exactly the mirror image
    t2, _ = _names(_login(app, 'PDEAN2').get(f'{BASE}.xlsx?band=all'))
    assert 'Teacher TM1' in t2 and 'Teacher TA1' not in t2


def test_pdf_download_and_optional_notice(app, world):
    c = _login(app, 'PDEAN1')
    r = c.get(f'{BASE}.pdf?band={BAND}')
    assert r.status_code == 200 and r.mimetype == 'application/pdf'
    assert r.get_data()[:5] == b'%PDF-'
    assert f'filename=score_band_{BAND}_teachers.pdf' in r.headers['Content-Disposition']
    plain = len(r.get_data())
    with_notice = c.get(f'{BASE}.pdf?band={BAND}&notice=Meet+the+Dean+on+Monday')
    assert with_notice.status_code == 200 and with_notice.get_data()[:5] == b'%PDF-'
    assert len(with_notice.get_data()) != plain                      # the notice changes the file


def test_filters_narrow_the_file_and_foreign_ids_are_ignored(app, world):
    c = _login(app, 'PDEAN1')
    # HOD filter: HOD A owns CSE-A (TA1, TA3), HOD B owns CSE-B (TB1)
    text, _ = _names(c.get(f"{BASE}.xlsx?band=all&hod_id={world['hodA']}"))
    assert 'Teacher TA1' in text and 'Teacher TA3' in text and 'Teacher TB1' not in text
    assert 'HOD: Dr. Alpha' in text                                  # the filter is named in the file
    # category filter: only TA1 has a Lab form
    text, _ = _names(c.get(f'{BASE}.xlsx?band=all&category=lab'))
    assert 'Teacher TA1' in text and 'Teacher TA3' not in text and 'Category: Lab Faculty' in text
    # another Dean's department / HOD can never widen the scope
    text, _ = _names(c.get(f"{BASE}.xlsx?band=all&branch_id={world['MECH']}"))
    assert 'Teacher TM1' not in text and 'Teacher TA1' in text
    text, _ = _names(c.get(f"{BASE}.xlsx?band=all&hod_id={world['hodM']}"))
    assert 'Teacher TM1' not in text


def test_bad_requests_and_other_roles(app, world):
    c = _login(app, 'PDEAN1')
    assert c.get(f'{BASE}.csv?band=all').status_code == 404
    assert c.get(f'{BASE}.xlsx?band=nope').status_code == 404
    assert app.test_client().get(f'{BASE}.xlsx?band=all').status_code in (302, 401, 403)
    hod = app.test_client()
    assert login(hod, '/hod/login', {'emp_code': 'PHODA', 'password': 'pass12345'}).status_code == 302
    assert hod.get(f'{BASE}.xlsx?band=all').status_code in (302, 401, 403)


def test_download_is_audited_and_changes_nothing(app, world):
    def counts():
        with app.app_context():
            return (db_module.query('SELECT COUNT(*) c FROM improvement_actions', one=True)['c'],
                    db_module.query('SELECT COUNT(*) c FROM submissions', one=True)['c'])
    before = counts()
    _login(app, 'PDEAN1').get(f'{BASE}.xlsx?band={BAND}')
    assert counts() == before
    with app.app_context():
        assert db_module.query(
            "SELECT COUNT(*) c FROM audit_log WHERE action='dean.band.download'", one=True)['c'] >= 1


def test_scope_dialog_and_several_bands(app, world):
    c = _login(app, 'PDEAN1')
    got = c.get('/dean/performance/bands/scope').get_json()
    assert [b['key'] for b in got['bands']] == ['low', 'mid', 'high']
    assert [d['code'] for d in got['departments']] == ['CSE']               # this Dean's department only
    c2 = _login(app, 'PDEAN2').get('/dean/performance/bands/scope').get_json()
    assert [d['code'] for d in c2['departments']] == ['MECH']
    r = c.get(f'{BASE}.xlsx?band=low,high')
    assert r.status_code == 200 and 'score_band_low_high_teachers' in r.headers['Content-Disposition']
    assert c.get(f'{BASE}.pdf?band=zzz').status_code == 404
