"""Authenticator QR code drawn as round dots with rounded corner eyes and a logo in the middle.

The matrix comes from segno (error correction level Q); only the drawing is custom. The logo hides
a few percent of the squares, which the error correction restores, and the dots and eyes keep a strong
dark-on-white contrast so every phone scanner can still read the code.
"""
import math

DOT = '#12478F'          # blue of the Aditya emblem (dark enough to scan)
EYE_RING = '#C2410C'     # deep orange of the emblem
EYE_CORE = '#12478F'
EYE_ROUNDNESS = 1.9      # corner radius of the outer eye ring (0 = square eyes, the most compatible)
PAPER = '#ffffff'
BORDER = 4               # quiet zone, in squares
LOGO_SHARE = 0.22        # logo plate diameter as a share of the QR width


def styled_svg(uri, logo=None, scale=6):
    """Inline SVG of the QR code for `uri`. `logo` is an optional (PNG data URI, width/height) pair."""
    import segno
    qr = segno.make(uri, error='q')
    n = qr.symbol_size(border=0)[0]
    total = n + 2 * BORDER
    side = total * scale
    eyes = ((0, 0), (n - 7, 0), (0, n - 7))

    def in_eye(r, c):
        return any(ex <= c < ex + 7 and ey <= r < ey + 7 for ex, ey in eyes)

    centre = n / 2
    plate = n * LOGO_SHARE / 2 + 0.6 if logo else 0          # radius of the white plate, in squares

    dots = []
    for r, row in enumerate(qr.matrix):
        for c, dark in enumerate(row):
            if not dark or in_eye(r, c):
                continue
            if logo and math.hypot(c + .5 - centre, r + .5 - centre) <= plate + .5:
                continue                                       # under the logo
            dots.append(f'M{c + BORDER + .5:g} {r + BORDER + .5:g}h.01')

    parts = [f'<svg width="{side}" height="{side}" viewBox="0 0 {total} {total}" class="segno" '
             f'role="img" aria-label="Authenticator setup QR code">',
             f'<rect width="{total}" height="{total}" fill="{PAPER}"/>',
             f'<path d="{"".join(dots)}" stroke="{DOT}" stroke-width=".84" stroke-linecap="round" '
             f'fill="none"/>']
    for ex, ey in eyes:
        x, y = ex + BORDER, ey + BORDER
        parts.append(f'<rect x="{x + .5:g}" y="{y + .5:g}" width="6" height="6" rx="{EYE_ROUNDNESS:g}" fill="none" '
                     f'stroke="{EYE_RING}" stroke-width="1"/>'
                     f'<rect x="{x + 2:g}" y="{y + 2:g}" width="3" height="3" rx="1" fill="{EYE_CORE}"/>')
    if logo:
        data_uri, ratio = logo
        mid = total / 2
        size = plate * 1.9                                     # the emblem is a circle: fill the plate
        parts.append(f'<circle cx="{mid:g}" cy="{mid:g}" r="{plate:g}" fill="{PAPER}"/>'
                     f'<image href="{data_uri}" x="{mid - size / 2:g}" y="{mid - size * ratio / 2:g}" '
                     f'width="{size:g}" height="{size * ratio:g}"/>')
    parts.append('</svg>')
    return ''.join(parts)
