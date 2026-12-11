"""The authenticator QR code: round dots, rounded eyes, the emblem in the middle, still readable."""
import os
import re

import pytest
from flask import Flask

from feedback_system import auth, authenticator, qr_art

STATIC = os.path.join(os.path.dirname(__file__), '..', 'feedback_system', 'static')


def _svg(account='22A91A0501'):
    app = Flask(__name__, static_folder=os.path.abspath(STATIC))
    uri = authenticator.provisioning_uri('JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP', account=account)
    with app.app_context():
        return uri, auth._qr_svg(uri)


def _png(svg, width=390):
    cairosvg = pytest.importorskip('cairosvg')
    cv2 = pytest.importorskip('cv2')
    import numpy as np
    data = cairosvg.svg2png(bytestring=svg.replace(
        '<svg ', '<svg xmlns="http://www.w3.org/2000/svg" ', 1).encode(),
        output_width=width, background_color='white')
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def test_qr_is_round_dots_with_rounded_eyes_and_the_logo_in_the_middle():
    _, svg = _svg()
    assert svg.startswith('<svg') and 'viewBox="0 0 ' in svg and 'stroke-linecap="round"' in svg
    assert svg.count('<rect') == 1 + 3 * 2              # paper + (ring, core) for each of 3 eyes
    assert svg.count('<image') == 1 and 'data:image/png;base64,' in svg
    total = float(re.search(r'viewBox="0 0 ([\d.]+)', svg).group(1))
    side = int(re.search(r'<svg width="(\d+)"', svg).group(1))
    assert side == int(total) * 6                       # a whole number of pixels per square
    x, y, w, h = (float(v) for v in re.search(
        r'<image href="[^"]+" x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"',
        svg).groups())
    assert abs(x + w / 2 - total / 2) < .01 and abs(y + h / 2 - total / 2) < .01     # centred
    assert w <= total * 0.25                                                          # small


def test_qr_still_decodes_at_full_and_phone_size():
    zxingcpp = pytest.importorskip('zxingcpp')
    for account in ('22A91A0501', 'STUDENT-A', '23B21A05K9'):
        uri, svg = _svg(account)
        for width in (390, 260):
            found = zxingcpp.read_barcodes(_png(svg, width))
            assert found and found[0].text == uri, (account, width)


def test_square_eyes_option_decodes_even_in_the_strictest_decoder(monkeypatch):
    cv2 = pytest.importorskip('cv2')
    monkeypatch.setattr(qr_art, 'EYE_ROUNDNESS', 0)
    uri, svg = _svg()
    assert cv2.QRCodeDetector().detectAndDecode(_png(svg))[0] == uri


def test_qr_falls_back_to_a_plain_dot_code_when_the_logo_file_is_missing(monkeypatch):
    monkeypatch.setattr(auth, 'QR_LOGO_FILE', 'img/does-not-exist.png')
    _, svg = _svg()
    assert svg.startswith('<svg') and '<image' not in svg
