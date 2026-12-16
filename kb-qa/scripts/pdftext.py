"""pdftext.py — page texts of a PDF: pdftotext when installed, else a PDF library that happens to be there, else the
small reader below (standard library only): page tree, object streams, ToUnicode tables, strings with nested brackets.
It never guesses: text whose font gives no way to decode it is counted, and reported as unreadable when it is much.

Limits of the small reader: no columns, no encrypted files, no text drawn inside form objects, no OCR."""
import re
import shutil
import statistics
import subprocess
import zlib
from pathlib import Path

LIGATURES = {'\x0b': 'ff', '\x0c': 'fi', '\x0d': 'fl', '\x0e': 'ffi', '\x0f': 'ffl', '\x1b': 'ff', '\x1c': 'fi', '\x1d': 'fl', '\x1e': 'ffi', '\x1f': 'ffl'}
ESC = {0x6e: '\n', 0x72: '\r', 0x74: ' ', 0x62: '', 0x66: ''}
GLYPHS = dict(zip('zero one two three four five six seven eight nine'.split(), '0123456789'))
GLYPHS.update({'ff': 'ff', 'fi': 'fi', 'fl': 'fl', 'ffi': 'ffi', 'ffl': 'ffl', 'space': ' ', 'period': '.', 'comma': ',', 'colon': ':', 'semicolon': ';', 'hyphen': '-',
               'endash': '\u2013', 'emdash': '\u2014', 'minus': '\u2212', 'plus': '+', 'plusminus': '\u00b1', 'multiply': '\u00d7', 'equal': '=', 'less': '<', 'greater': '>',
               'percent': '%', 'slash': '/', 'parenleft': '(', 'parenright': ')', 'bracketleft': '[', 'bracketright': ']', 'underscore': '_', 'asterisk': '*', 'ampersand': '&',
               'at': '@', 'numbersign': '#', 'question': '?', 'exclam': '!', 'quoteright': "'", 'quoteleft': "'", 'quotesingle': "'", 'quotedbl': '"', 'quotedblleft': '"',
               'quotedblright': '"', 'bullet': '\u2022', 'degree': '\u00b0', 'mu': '\u03bc', 'periodcentered': '\u00b7', 'asteriskmath': '*', 'arrowright': '\u2192',
               'lessequal': '\u2264', 'greaterequal': '\u2265', 'alpha': '\u03b1', 'beta': '\u03b2', 'gamma': '\u03b3', 'delta': '\u03b4', 'theta': '\u03b8', 'lambda': '\u03bb', 'sigma': '\u03c3'})
DELIM = b'()<>[]{}/% \t\r\n\x0c\x00'
NUMBER = re.compile(rb'[+-]?(\d+\.?\d*|\.\d+)')


def literal(data, i):
    """the string starting with '(' at i: brackets may nest and need no escape as long as they balance -> (text, end)"""
    out, depth, j, n = [], 1, i + 1, len(data)
    while j < n:
        c = data[j]
        if c == 0x5c and j + 1 < n:                       # backslash
            m = re.match(rb'[0-7]{1,3}', data[j + 1:j + 4])
            if m:
                out.append(chr(int(m.group(0), 8) & 255))
                j += 1 + len(m.group(0))
                continue
            e = data[j + 1]
            if e in (0x0a, 0x0d):                         # line continuation
                j += 3 if data[j + 1:j + 3] == b'\r\n' else 2
                continue
            out.append(ESC.get(e, chr(e)))
            j += 2
            continue
        depth += (c == 0x28) - (c == 0x29)
        j += 1
        if not depth:
            break
        out.append(chr(c))
    return ''.join(out), j                                # one character per byte


def info_string(raw, i):
    """a string of the Info dictionary (PDFDocEncoding or UTF-16 with a byte-order mark)"""
    s = literal(raw, i)[0]
    return s[2:].encode('latin-1', 'ignore').decode('utf-16-be', 'replace') if s[:2] == '\xfe\xff' else s


def times(m, k):
    """product of two PDF matrices (a b c d e f)"""
    return (m[0] * k[0] + m[1] * k[2], m[0] * k[1] + m[1] * k[3], m[2] * k[0] + m[3] * k[2], m[2] * k[1] + m[3] * k[3],
            m[4] * k[0] + m[5] * k[2] + k[4], m[4] * k[1] + m[5] * k[3] + k[5])


class Font:
    def __init__(self, size=1, table=None, widths=None, default=500.0):
        self.size, self.table, self.widths, self.default = size, table, widths or {}, default

    def read(self, codes):
        """(text, advance in 1/1000 em, characters that could not be decoded)"""
        out, adv, lost, n = [], 0.0, 0, self.size
        for k in range(0, len(codes) - n + 1, n):
            c = ord(codes[k]) if n == 1 else (ord(codes[k]) << 8) + ord(codes[k + 1])
            t = (self.table or {}).get(c)
            if t is None and n == 1 and (self.table is None or 32 <= c < 127):
                t = LIGATURES.get(chr(c), chr(c))
            lost += t is None
            out.append(t or '')
            adv += self.widths.get(c, self.default)
        return ''.join(out), adv, lost


def stream_lines(data, fonts=None):
    """[(text, gap to the line before, font size)], characters that could not be decoded. Where a glyph stands on the page
    decides about spaces and lines: many writers (browsers, Google Docs) place every letter on its own."""
    i, n, stack, lines, cur, lost = 0, len(data), [], [], [], 0
    font, size, lead, keep = Font(), 1.0, 0.0, []
    ctm = tlm = tm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    base = last = None                                    # (x, y) of the line's baseline / of the end of the text drawn last

    def flush():
        nonlocal cur
        t = re.sub(r'\s+', ' ', ''.join(cur)).strip()
        if t:
            lines.append([t, base[1], em])
        cur = []
    em = 1.0

    def show(codes):
        nonlocal tm, last, base, lost, em
        t, adv, bad = font.read(codes)
        lost += bad
        m = times(tm, ctm)
        here, e = (m[4], m[5]), max(1e-3, abs(size) * (m[2] ** 2 + m[3] ** 2) ** 0.5)
        if last is not None:
            dy, dx = abs(here[1] - base[1]), here[0] - last[0]
            if dy > 0.6 * max(e, em) or dx < -2.5 * max(e, em) or (dy > 0.05 * e and dx > 8 * e):
                flush()
                base = here
            elif dx > 0.16 * e and cur and not cur[-1].endswith(' '):
                cur.append(' ')
        if not cur:
            base, em = here, e
        cur.append(t)
        tm = times((1, 0, 0, 1, adv / 1000 * size, 0), tm)
        m = times(tm, ctm)
        last = (m[4], m[5])

    def next_line(tx, ty):
        nonlocal tlm, tm
        tlm = tm = times((1, 0, 0, 1, tx, ty), tlm)
    while i < n:
        c = data[i:i + 1]
        if c == b'(':
            t, i = literal(data, i)
            stack.append(t)
        elif data[i:i + 2] in (b'<<', b'>>'):
            i += 2
        elif c == b'<':
            j = data.find(b'>', i)
            j = n if j < 0 else j
            h = re.sub(rb'[^0-9A-Fa-f]', b'', data[i + 1:j])
            stack.append(bytes.fromhex((h + b'0' * (len(h) % 2)).decode()).decode('latin-1'))
            i = j + 1
        elif c == b'%':
            j = data.find(b'\n', i)
            i = n if j < 0 else j + 1
        elif c in (b'[', b']', b')', b'>', b'{', b'}') or c.isspace() or c == b'\x00':
            i += 1
        elif c == b'/':
            j = i = i + 1
            while i < n and data[i] not in DELIM:
                i += 1
            stack.append(('name', data[j:i]))
        else:
            j = i
            while j < n and data[j] not in DELIM:
                j += 1
            t, i = data[i:j], max(j, i + 1)
            if NUMBER.fullmatch(t):
                stack.append(float(t))
                continue
            num = [x for x in stack if isinstance(x, float)]
            if t in (b'Tj', b'TJ', b"'", b'"'):
                if t in (b"'", b'"'):
                    next_line(0, -lead)
                for x in stack:
                    if isinstance(x, str):
                        show(x)
                    elif isinstance(x, float) and t == b'TJ':
                        tm = times((1, 0, 0, 1, -x / 1000 * size, 0), tm)
            elif t == b'T*':
                next_line(0, -lead)
            elif t in (b'Td', b'TD') and len(num) >= 2:
                lead = -num[-1] if t == b'TD' else lead
                next_line(num[-2], num[-1])
            elif t == b'Tm' and len(num) >= 6:
                tlm = tm = tuple(num[-6:])
            elif t == b'Tf' and num:
                size = num[-1]
                font = (fonts or {}).get(next((x[1] for x in stack if isinstance(x, tuple)), b''), Font())
            elif t == b'TL' and num:
                lead = num[-1]
            elif t == b'BT':
                tlm = tm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
            elif t == b'cm' and len(num) >= 6:
                ctm = times(tuple(num[-6:]), ctm)
            elif t == b'q':
                keep.append((ctm, font, size, lead))
            elif t == b'Q' and keep:
                ctm, font, size, lead = keep.pop()
            elif t == b'ID':                              # inline image: skip its bytes
                m = re.compile(rb'\sEI\b').search(data, i)
                i = m.end() if m else n
            stack = []
    flush()
    return [(t, abs(y - lines[k - 1][1]) if k else None, e) for k, (t, y, e) in enumerate(lines)], lost


def inflate(hdr, data):
    if b'FlateDecode' not in hdr:
        return data
    try:
        return zlib.decompressobj().decompress(data)
    except zlib.error:
        return b''


def read_objects(raw):
    """{object number: (dictionary or value, stream bytes or None)}, with the members of object streams"""
    objs = {}
    for m in re.finditer(rb'(?<!\d)(\d+)\s+\d+\s+obj\b(.*?)(?:endobj|(?=\s\d+\s+\d+\s+obj\b)|\Z)', raw, re.S):
        hdr, sep, data = re.sub(rb'\r\n?', b'\n', m.group(2)[:20000]).partition(b'stream\n')
        if sep:
            k = re.search(rb'stream\r?\n', m.group(2)).end()
            data = m.group(2)[k:]
            e = data.rfind(b'endstream')
            objs[int(m.group(1))] = (hdr, data[:e] if e >= 0 else data)
        else:
            objs[int(m.group(1))] = (m.group(2), None)
    for hdr, data in [v for v in objs.values() if v[1] is not None and re.search(rb'/Type\s*/ObjStm', v[0])]:
        d, first = inflate(hdr, data), re.search(rb'/First\s+(\d+)', hdr)
        if not d or not first:
            continue
        f = int(first.group(1))
        nums = [int(x) for x in d[:f].split() if x.isdigit()]
        pairs = list(zip(nums[::2], nums[1::2]))
        for (no, off), nxt in zip(pairs, [o for _, o in pairs[1:]] + [len(d) - f]):
            objs.setdefault(no, (d[f + off:f + nxt], None))
    return objs


def value(d, key, objs):
    """the value of /key in a dictionary: a nested dictionary, an array or the referenced object"""
    m = re.search(rb'/' + key + rb'(?![A-Za-z])\s*', d or b'')
    if not m:
        return b''
    r = re.match(rb'(\d+)\s+\d+\s+R', d[m.end():])
    if r:
        return objs.get(int(r.group(1)), (b'', None))[0]
    for a, b in ((b'<<', b'>>'), (b'[', b']')):
        if d[m.end():m.end() + len(a)] == a:
            depth, i = 0, m.end()
            while i < len(d):
                if d[i:i + len(a)] == a:
                    depth, i = depth + 1, i + len(a)
                elif d[i:i + len(b)] == b:
                    depth, i = depth - 1, i + len(b)
                    if not depth:
                        return d[m.end():i]
                else:
                    i += 1
    return re.match(rb'/?[^\s/<>\[\]]*', d[m.end():]).group(0)


def to_unicode(cmap):
    """{code: text} of a ToUnicode table"""
    num = lambda h: int(h, 16)
    txt = lambda h: bytes.fromhex(h.decode() + '0' * (len(h) % 2)).decode('utf-16-be' if len(h) > 2 else 'latin-1', 'replace')
    cmap = re.sub(rb'(?<=[0-9A-Fa-f])\s+(?=[0-9A-Fa-f]+\s*>)', b'', cmap)
    table = {}
    for block in re.findall(rb'beginbfchar(.*?)endbfchar', cmap, re.S):
        for a, b in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>', block):
            table[num(a)] = txt(b) if b else ''
    for block in re.findall(rb'beginbfrange(.*?)endbfrange', cmap, re.S):
        for a, b, one, many in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f]+)>|\[(.*?)\])', block, re.S):
            lo, hi = num(a), min(num(b), num(a) + 65535)
            if one:
                t = txt(one)
                for k in range(lo, hi + 1):
                    table[k] = t[:-1] + chr(min(ord(t[-1]) + k - lo, 0x10ffff)) if t else ''
            else:
                for k, h in enumerate(re.findall(rb'<([0-9A-Fa-f]+)>', many)):
                    table[lo + k] = txt(h)
    return table


def glyph_widths(d, objs):
    """{code: width in 1/1000 em}, default width"""
    nums = lambda b: [float(x) for x in re.findall(rb'[+-]?(?:\d+\.?\d*|\.\d+)', b)]
    if re.search(rb'/Subtype\s*/Type0', d):
        kid = value(d, b'DescendantFonts', objs)
        if kid.lstrip()[:1] == b'[':
            r = re.search(rb'(\d+)\s+\d+\s+R', kid)
            kid = objs.get(int(r.group(1)), (b'', None))[0] if r else kid
        w, out = value(kid, b'W', objs), {}
        for a, many, b, one in re.findall(rb'(\d+)\s*(?:\[([^\]]*)\]|(\d+)\s+([\d.]+))', w.strip()[1:]):
            if b:
                out.update({c: float(one) for c in range(int(a), min(int(b), int(a) + 65535) + 1)})
            else:
                out.update({int(a) + k: x for k, x in enumerate(nums(many))})
        return out, (nums(value(kid, b'DW', objs)) or [1000.0])[0]
    first = nums(value(d, b'FirstChar', objs)) or [0]
    ws = nums(value(d, b'Widths', objs))
    scale = 1.0
    if re.search(rb'/Subtype\s*/Type3', d):                  # widths in glyph space
        fm = nums(value(d, b'FontMatrix', objs)) or [0.001]
        scale = 1000 * abs(fm[0])
    return {int(first[0]) + k: x * scale for k, x in enumerate(ws)}, 500.0


def differences(d):
    out, code = {}, 0
    for num, name in re.findall(rb'(\d+)(?=[\s/\]])|/([^\s/\[\]]+)', d):
        if num:
            code = int(num)
            continue
        g = name.decode('latin-1')
        m = re.fullmatch(r'uni([0-9A-F]{4})', g)
        t = g if len(g) == 1 else chr(int(m.group(1), 16)) if m else GLYPHS.get(g)
        if t:
            out[code] = t
        code += 1
    return out


def page_fonts(res, objs, cache):
    fonts = {}
    for name, no in re.findall(rb'/([^\s/<>\[\]()]+)\s+(\d+)\s+\d+\s+R', value(res, b'Font', objs)):
        if no not in cache:
            d = objs.get(int(no), (b'', None))[0]
            size, table = (2 if re.search(rb'/Subtype\s*/Type0', d) else 1), None
            m = re.search(rb'/ToUnicode\s+(\d+)', d)
            if m and int(m.group(1)) in objs and objs[int(m.group(1))][1] is not None:
                table = to_unicode(inflate(*objs[int(m.group(1))]))
            if size == 1:                                     # glyph names of a re-encoded font
                names = differences(value(value(d, b'Encoding', objs), b'Differences', objs))
                if names:
                    table = {**names, **(table or {})}
            cache[no] = Font(size, table, *glyph_widths(d, objs))
        fonts[name] = cache[no]
    return fonts


def page_list(objs):
    """page dictionaries in reading order: the page tree from its root, else the order of the object numbers"""
    out, seen = [], set()

    def walk(no, res):
        if no in seen or no not in objs or len(seen) > 20000:
            return
        seen.add(no)
        d = objs[no][0]
        res = value(d, b'Resources', objs) or res
        if re.search(rb'/Kids\b', d):
            for k in re.findall(rb'(\d+)\s+\d+\s+R', value(d, b'Kids', objs)):
                walk(int(k), res)
        elif re.search(rb'/Type\s*/Page(?![A-Za-z])', d):
            out.append((d, res))
    for no, (d, _) in sorted(objs.items()):
        m = re.search(rb'/Type\s*/Catalog', d) and re.search(rb'/Pages\s+(\d+)', d)
        if m:
            walk(int(m.group(1)), b'')
    return out or [(d, value(d, b'Resources', objs)) for _, (d, _) in sorted(objs.items()) if re.search(rb'/Type\s*/Page(?![A-Za-z])', d)]


def plain_pages(p):
    raw = Path(p).read_bytes()
    if re.search(rb'/Encrypt\b', raw):
        return [], 'encrypted PDF: not readable without a PDF tool'
    if b'%%EOF' not in raw:                                                        # half a file: what is left must not be quoted as the document
        return [], 'damaged PDF (no %%EOF): text not read'
    objs, cache, pages, lost = read_objects(raw), {}, [], 0
    for d, res in page_list(objs):
        m = re.search(rb'/Contents\s*(?:(\d+)\s+\d+\s+R|\[(.*?)\])', d, re.S)
        ids = [] if not m else [int(m.group(1))] if m.group(1) else [int(x) for x in re.findall(rb'(\d+)\s+\d+\s+R', m.group(2))]
        if len(ids) == 1 and objs.get(ids[0], (b'', None))[1] is None:              # /Contents points to an array
            ids = [int(x) for x in re.findall(rb'(\d+)\s+\d+\s+R', objs.get(ids[0], (b'', None))[0])]
        data = b'\n'.join(inflate(*objs[x]) for x in ids if x in objs and objs[x][1] is not None)
        lines, bad = stream_lines(data, page_fonts(res, objs, cache))
        lost += bad
        gaps = [g / e for _, g, e in lines if g]                                  # line distance in units of the font size
        usual = min(2.2, statistics.median(gaps)) if gaps else 0
        text = ''
        for k, (t, g, e) in enumerate(lines):
            text += ('' if not k else '\n\n' if usual and g and g / e > 1.4 * usual else '\n') + t
        pages.append(text)                                                         # an empty page keeps its number
    good = sum(ch.isalnum() for t in pages for ch in t)
    odd = sum(ch == '\ufffd' or '\x7f' <= ch <= '\xa0' or ch < ' ' and ch != '\n' for t in pages for ch in t)
    if lost + odd > 0.3 * max(1, good):
        return [], 'PDF text in font-specific codes: not readable without pdftotext or a PDF library'
    if not good:
        return [], 'no text layer found (scanned? needs OCR), read without pdftotext'
    return pages, 'built-in PDF reader (no pdftotext here)' + (f'; about {lost + odd} characters could not be decoded' if lost + odd else '')


def pdf_pages(p):
    """(list of page texts, how they were read)"""
    exe = shutil.which('pdftotext')
    if exe:
        try:
            t = subprocess.run([exe, str(p), '-'], capture_output=True, timeout=120).stdout.decode('utf-8', 'replace')
            if t.strip():
                pages = t.split('\f')
                return (pages[:-1] if not pages[-1].strip() else pages), 'pdftotext (page = form feed)'
            return [], 'no text layer (scanned? needs OCR)'
        except Exception:
            pass
    for lib in ('pypdf', 'PyPDF2', 'fitz'):
        try:
            mod = __import__(lib)
            pages = [pg.get_text() for pg in mod.open(str(p))] if lib == 'fitz' else [pg.extract_text() or '' for pg in mod.PdfReader(str(p)).pages]
            if any(t.strip() for t in pages):
                return pages, f'{lib} (no pdftotext here)'
        except Exception:
            continue
    try:
        return plain_pages(p)
    except Exception as e:
        return [], f'PDF not readable by the built-in reader: {type(e).__name__}'
