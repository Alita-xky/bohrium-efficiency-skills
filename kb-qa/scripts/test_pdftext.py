"""pdftext.py without pdftotext and without PDF libraries: the machine the agent works on may have neither.
Run: python3 -m unittest scripts/test_pdftext.py"""
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pdftext  # noqa: E402

FONT = b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'


def pdf(pages, font=FONT, extra=(), flate=False, tight=False):
    """a small PDF: object 1 catalog, 2 page tree, 3 font, then page + content per page; pages are listed in reverse in the file"""
    objs = {1: b'<< /Type /Catalog /Pages 2 0 R >>', 3: font}
    kids = []
    for k, c in enumerate(pages):
        kids.append(b'%d 0 R' % (10 + 2 * k))
        objs[10 + 2 * k] = b'<< /Type /Page /Parent 2 0 R /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> >> >>' % (11 + 2 * k)
        body = zlib.compress(c) if flate else c
        objs[11 + 2 * k] = b'<< /Length %d %s>>\nstream\n' % (len(body), b'/DecodeParms << /Predictor 1 >> /Filter /FlateDecode ' if flate else b'') + body + (b'' if tight else b'\n') + b'endstream'
    objs[2] = b'<< /Type /Pages /Kids [' + b' '.join(kids) + b'] /Count %d >>' % len(pages)
    objs.update(dict(extra))
    raw = b'%PDF-1.4\n' + b''.join(b'%d 0 obj\n' % n + o + b'\nendobj\n' for n, o in sorted(objs.items(), reverse=True)) + b'trailer\n<< /Root 1 0 R >>\n%%EOF\n'
    p = Path(tempfile.mkdtemp(prefix='pdftext-')) / 'a.pdf'
    p.write_bytes(raw)
    return p


def line(*texts):
    return b'BT /F1 11 Tf 14 TL 72 720 Td ' + b' '.join(b'(' + t + b') Tj T*' for t in texts) + b' ET'


class Reader(unittest.TestCase):
    def read(self, *a, **k):
        return pdftext.plain_pages(pdf(*a, **k))

    def test_brackets_inside_a_string(self):
        """1.0-1.5.0 dropped such a line without a word: the current value was lost and an old one was found instead"""
        pages, _ = self.read([line(b'PbI2 forms after 36 h (corrected (new) time axis).', b'Escaped \\( bracket \\051 and \\\\ too.')])
        self.assertEqual(pages, ['PbI2 forms after 36 h (corrected (new) time axis).\nEscaped ( bracket ) and \\ too.'])

    def test_pages_follow_the_page_tree(self):
        for kw in ({}, {'flate': True}, {'flate': True, 'tight': True}):
            self.assertEqual(self.read([line(b'first page'), b'', line(b'third page')], **kw)[0], ['first page', '', 'third page'])

    def test_letters_placed_one_by_one(self):
        c = b'BT /F1 10 Tf 1 0 0 1 72 700 Tm ' + b' '.join(b'(%c) Tj 5 0 Td' % x for x in b'drift') + b' 3 0 Td (1.5) Tj ET'
        self.assertEqual(self.read([c])[0], ['drift 1.5'])

    def test_kerning_and_paragraphs(self):
        c = b'BT /F1 10 Tf 72 700 Td [(The)-333(v)20(alue)-333(is)] TJ 0 -12 Td (48 h.) Tj 0 -30 Td (Next paragraph.) Tj ET'
        self.assertEqual(self.read([c])[0], ['The value is\n48 h.\n\nNext paragraph.'])

    def test_unicode_table_of_an_embedded_font(self):
        cmap = b'1 begincodespacerange <0000> <FFFF> endcodespacerange 1 beginbfrange <0001> <0003> <0041> endbfrange 1 beginbfchar <0010> <6E7F5EA6> endbfchar'
        font = b'<< /Type /Font /Subtype /Type0 /Encoding /Identity-H /ToUnicode 5 0 R >>'
        c = b'BT /F1 10 Tf 72 700 Td <0001000200030010> Tj ET'
        table = [(5, b'<< /Length %d >>\nstream\n' % len(cmap) + cmap + b'\nendstream')]
        self.assertEqual(self.read([c], font=font, extra=table)[0], ['ABC湿度'])

    def test_unreadable_text_is_reported_not_guessed(self):
        font = b'<< /Type /Font /Subtype /Type0 /Encoding /Identity-H >>'
        pages, how = self.read([b'BT /F1 10 Tf 72 700 Td <00010002000300100011> Tj ET'], font=font)
        self.assertEqual(pages, [])
        self.assertIn('not readable', how)

    def test_empty_and_encrypted(self):
        self.assertIn('OCR', self.read([b'q 1 0 0 1 0 0 cm Q'])[1])
        self.assertIn('encrypted', self.read([line(b'x')], extra=[(7, b'<< /Encrypt 8 0 R >>')])[1])

    def test_half_a_file_is_not_read(self):
        p = pdf([line(b'Annealed at 100 C.'), line(b'Cut off')])
        p.write_bytes(p.read_bytes()[:-40])
        self.assertIn('damaged', pdftext.plain_pages(p)[1])

    def test_ligatures_by_glyph_name(self):
        font = b'<< /Type /Font /Subtype /Type1 /Encoding << /Differences [2 /fi 60 /less] >> >>'
        self.assertEqual(self.read([line(b'\\002nal value < 5')], font=font)[0], ['final value < 5'])


if __name__ == '__main__':
    unittest.main()
