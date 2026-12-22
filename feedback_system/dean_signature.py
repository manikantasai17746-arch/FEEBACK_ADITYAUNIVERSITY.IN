"""Per-request contact signature for Dean correspondence with staff."""
from html import escape
from io import BytesIO
from pathlib import Path

from flask import g

PORTAL = 'https://tlfeedback.adityauniversity.in'
COLLEGE = 'Aditya University'
CID = 'dean-contact'
ASSETS = Path(__file__).parent / 'static' / 'img'


def contact(user):
    from .mailer import clean_email
    def field(key):
        return ' '.join((user.get(key) or '').split())
    return field('name') or 'Dean', field('designation') or 'Dean', clean_email(field('email')) or ''


def vcard(name, title, email):
    def encode(value):
        return value.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')
    fields = ['BEGIN:VCARD', 'VERSION:3.0', 'FN:' + encode(name),
              'N:' + encode(name) + ';;;;', 'ORG:' + COLLEGE, 'TITLE:' + encode(title)]
    if email:
        fields.append('EMAIL;TYPE=INTERNET,WORK:' + encode(email))
    return '\r\n'.join(fields + ['URL:' + PORTAL, 'END:VCARD', ''])


def render(name, title, email):
    """Draw the inline PNG at high resolution, resampling the QR from an integer scale."""
    import segno
    from PIL import Image, ImageDraw, ImageFont
    from reportlab import rl_config
    from reportlab.lib.utils import findInPaths

    image = Image.new('RGB', (1440, 480), 'white')
    draw = ImageDraw.Draw(image)
    def label(value, x, y, size, width=806, bold=False, color='#24242a'):
        path = findInPaths('VeraBd.ttf' if bold else 'Vera.ttf', rl_config.TTFSearchPath)
        font = ImageFont.truetype(path, size)
        length = font.getlength(value)
        if length > width:
            font = ImageFont.truetype(path, max(1, int(size * width / length)))
        draw.text((x, y), value, font=font, fill=color, anchor='lm')

    label(name, 44, 62, 51, bold=True)
    draw.line((44, 112, 386, 112), fill='#9b9ba2', width=2)
    label(title, 44, 153, 34, bold=True)
    label(COLLEGE, 44, 205, 34)
    if email:
        label(email, 44, 270, 32, color='#3e4651')
    label(PORTAL.split('://')[1], 44, 322 if email else 270, 32, color='#15528e')

    qr = segno.make(vcard(name, title, email), micro=False, error='l', encoding='utf-8')
    side = qr.symbol_size(border=4)[0]
    target = 220
    scale = (target + side - 1) // side
    buf = BytesIO()
    qr.save(buf, kind='png', border=4, scale=scale, light='white')
    buf.seek(0)
    with Image.open(buf) as code:
        tile = code.convert('RGB').resize((target, target), Image.Resampling.LANCZOS)
        left, top = 1000 - target // 2, 202 - target // 2
        image.paste(tile, (left, top))
    draw.rectangle((left - 2, top - 2, left + target + 2, top + target + 2), outline='#aab1ba', width=2)
    draw.line((1190, 25, 1190, 455), fill='#f47221', width=3)
    with Image.open(ASSETS / 'dean-sun.png') as sun:
        mark = sun.convert('RGBA').resize((239, 466), Image.Resampling.LANCZOS)
        image.paste(mark, (1192, 5), mark)
    with Image.open(ASSETS / 'aditya-accreditation-strip.png') as strip:
        image.paste(strip.resize((1056, 86), Image.Resampling.LANCZOS), (44, 377))
    output = BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


def signature(user):
    details = contact(user)
    cache = g.setdefault('dean_signatures', {})
    if details not in cache:
        cache[details] = render(*details)
    plain = '\n'.join(filter(None, (*details[:2], COLLEGE, details[2], PORTAL)))
    alt = escape(plain.replace('\n', ' · '))
    html = (f'<a href="{PORTAL}" style="display:block;margin:8px 0 20px">'
            f'<img src="cid:{CID}" alt="{alt}" width="584" '
            'style="display:block;width:100%;max-width:584px;height:auto;border:0"></a>')
    return plain, html, [(CID, cache[details], 'image/png')]
