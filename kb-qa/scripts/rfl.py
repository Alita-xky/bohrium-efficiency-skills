#!/usr/bin/env python3
"""rfl.py (kb-qa copy) — library layer under kbqa.py; kbqa sets QA_MODE. Research file library: inventory, metadata with provenance, duplicates and version chains by content,
template-driven ingest with post-copy hash checks, operation log + recovery, search, archive, contract-complete result.

记什么 (all under --work and --out):
  work/state.json        inventory, extracted fields, groups, versions, notes, plan, ingest results (re-used by every command)
  out/library/...        ingested copies (sources are never moved or modified)
  out/manifest.csv|json  one row per source file: new path, sha256 before/after, fields + where each came from, version role
  out/versions.json      version chains: members, order, who supersedes whom, evidence, differences
  out/ops.jsonl          every operation (copy, skip, conflict, verify, archive) with time, hashes and outcome
  out/recovery.sh        commands that undo the ingest / restore from the recorded copies
  out/SHA256SUMS         checksums of everything delivered
  out/result.json        the case contract first, then summary, then the rest
怎么用:  R="python3 rfl.py --case /input/case.json --work /app/work --out /app/output"
         $R start ; $R ingest ; $R ask "..." ; $R archive ; $R result --final
Python 3.8+, standard library only (pdftotext is used when present, never required).
"""
import argparse
import csv
import datetime as dt
import hashlib
import html
import io
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pdftext  # noqa: E402
import repair as rp  # noqa: E402  (same folder: what the case declares, document states, work order, index)

VERSION = '1.4.0-qa'
QA_MODE = False                      # set by kbqa.py: questions only, no ingest hint
NOW = lambda: dt.datetime.now().astimezone().isoformat(timespec='seconds')
SKIP_NAMES = {'.DS_Store', 'Thumbs.db', 'desktop.ini'}


# ============================================================================ low level
def sha256(p, chunk=1 << 20):
    h = hashlib.sha256()
    with open(p, 'rb') as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def read_text(p, limit=4_000_000):
    raw = Path(p).read_bytes()[:limit]
    for enc in ('utf-8-sig', 'utf-16', 'gb18030', 'latin-1'):
        try:
            t = raw.decode(enc)
            if enc == 'utf-16' and not raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
                continue
            return t, enc
        except Exception:
            continue
    return raw.decode('utf-8', 'replace'), 'utf-8?'


def norm_name(s):
    return unicodedata.normalize('NFC', s)


def sniff(p, head):
    """file type from content, not from the extension"""
    ext = p.suffix.lower()
    if head.startswith(b'%PDF'):
        return 'pdf'
    if head.startswith(b'PK\x03\x04') or head.startswith(b'PK\x05\x06'):
        try:
            with zipfile.ZipFile(p) as z:
                names = z.namelist()
            if 'word/document.xml' in names:
                return 'docx'
            if 'xl/workbook.xml' in names:
                return 'xlsx'
            if 'ppt/presentation.xml' in names:
                return 'pptx'
            return 'zip'
        except Exception:
            return 'zip-damaged'
    if head[:3] == b'\x1f\x8b\x08':
        return 'gzip'
    if len(head) > 262 and head[257:262] == b'ustar':
        return 'tar'
    if head.startswith(b'\x89PNG'):
        return 'png'
    if head[:3] == b'\xff\xd8\xff':
        return 'jpeg'
    if head[:4] in (b'II*\x00', b'MM\x00*'):
        return 'tiff'
    if head.startswith(b'GIF8'):
        return 'gif'
    if head.startswith(b'\xd0\xcf\x11\xe0'):
        return 'ole (old office)'
    if head.startswith(b'{\\rtf'):
        return 'rtf'
    if head.startswith(b'\x89HDF'):
        return 'hdf5'
    if head.startswith(b'CDF\x01') or head.startswith(b'CDF\x02'):
        return 'netcdf'
    if head.startswith(b'SQLite format 3'):
        return 'sqlite'
    if not head:
        return 'empty'
    if b'\x00' in head[:4096] and not head.startswith((b'\xff\xfe', b'\xfe\xff')):
        return 'binary' + (f' ({ext[1:]})' if ext else '')
    t = head[:4096].decode('utf-8', 'ignore').lstrip()
    if ext in ('.json', '.jsonl') or t[:1] in '{[':
        return 'json' if ext != '.jsonl' else 'jsonl'
    if ext in ('.csv', '.tsv'):
        return ext[1:]
    if ext in ('.bib',) or re.match(r'@\w+\{', t):
        return 'bibtex'
    if ext in ('.ris',) or re.match(r'TY  - ', t):
        return 'ris'
    if ext in ('.md', '.markdown'):
        return 'markdown'
    if ext in ('.tex',):
        return 'latex'
    if ext in ('.xml', '.html', '.htm') or t.startswith('<'):
        return 'xml/html'
    if ext in ('.py', '.r', '.m', '.ipynb', '.sh', '.c', '.cpp', '.jl'):
        return 'code'
    return 'text'


CATEGORY = [  # (category, words in name/path/title) — used only when the task gives no categories
    ('manuscript', r'manuscript|draft|稿|paper|论文|article|submission|submitted|revision|修订|preprint'),
    ('raw_data', r'raw|原始|instrument|仪器|\.raw$|acq|measure|spectr|scan_\d|\.d$|\.fid|data_?\d|数据'),
    ('analysis', r'analys|分析|(?<![a-z])scripts?(?![a-z])|notebook|\.ipynb|\.py$|\.r$|process|处理|(?<![a-z])results?(?![a-z])|结果'),
    ('supplement', r'supp|附件|补充|appendix|si_|_si\b'),
    ('figure', r'fig|图|plot|image|\.png$|\.jpe?g$|\.tiff?$'),
    ('scan', r'scan|扫描|签字|signed|证明|certificate'),
    ('admin', r'readme|notes?|说明|变更|change|log|版本|version|index|目录|清单|manifest|catalog|alias|别名'),
    ('reference', r'\.bib$|\.ris$|refer|文献|citation'),
]


def guess_category(name, ftype):
    low = name.lower()
    for cat, rx in CATEGORY:
        if re.search(rx, low):
            return cat
    return {'pdf': 'document', 'docx': 'document', 'xlsx': 'table', 'csv': 'table', 'tsv': 'table', 'png': 'figure', 'jpeg': 'figure',
            'tiff': 'figure', 'zip': 'archive', 'tar': 'archive', 'gzip': 'archive'}.get(ftype, 'other')


# ============================================================================ metadata extractors (each value keeps its source)
def F(value, source, pointer=None, how=None):
    d = {'value': value, 'source': source}
    if pointer:
        d['pointer'] = pointer
    if how:
        d['how'] = how
    return d


def pdf_string(s):
    s = s.strip()
    if s.startswith('<') and s.endswith('>'):
        try:
            b = bytes.fromhex(re.sub(r'\s', '', s[1:-1]))
            return b[2:].decode('utf-16-be', 'replace') if b[:2] == b'\xfe\xff' else b.decode('latin-1')
        except Exception:
            return s
    s = s[1:-1] if s.startswith('(') else s
    s = re.sub(r'\\([nrtbf()\\])', lambda m: {'n': '\n', 'r': '\r', 't': '\t', 'b': '', 'f': ''}.get(m.group(1), m.group(1)), s)
    s = re.sub(r'\\(\d{1,3})', lambda m: chr(int(m.group(1), 8)), s)
    b = s.encode('latin-1', 'ignore')
    if b[:2] == b'\xfe\xff':
        return b[2:].decode('utf-16-be', 'replace')
    return s


def pdfinfo_meta(p, rel):
    """pdfinfo reads the Info dictionary also when it sits in a compressed object stream (PDF 1.5+)"""
    exe = shutil.which('pdfinfo')
    if not exe:
        return {}
    try:
        r = subprocess.run([exe, '-isodates', str(p)], capture_output=True, timeout=60)
    except Exception:
        return {}
    out = {}
    for line in r.stdout.decode('utf-8', 'replace').splitlines():
        m = re.match(r'^(Title|Author|Subject|Keywords|Creator|Producer|CreationDate|ModDate|Pages|Encrypted):\s+(.*)$', line)
        if m and m.group(2).strip():
            k, v = m.group(1), m.group(2).strip()
            name = {'CreationDate': 'pdf_creationdate', 'ModDate': 'pdf_moddate', 'Pages': 'pages', 'Encrypted': 'encrypted'}.get(k, 'pdf_' + k.lower())
            out[name] = F(int(v) if k == 'Pages' and v.isdigit() else (v.startswith('yes') if k == 'Encrypted' else v), rel, f'pdfinfo {k}')
    return out


def pdf_meta(p, rel):
    out = pdf_meta_raw(p, rel)
    out.update(pdfinfo_meta(p, rel))          # pdfinfo wins where it has a value
    return out


def pdf_meta_raw(p, rel):
    out, raw = {}, Path(p).read_bytes()
    for key in ('Title', 'Author', 'Subject', 'Keywords', 'CreationDate', 'ModDate', 'Producer', 'Creator'):
        m = re.search(rb'/' + key.encode() + rb'\s*(\(|<[0-9A-Fa-f\s]+>)', raw)
        if m:
            v = (pdftext.info_string(raw, m.start(1)) if m.group(1) == b'(' else pdf_string(m.group(1).decode('latin-1'))).strip()
            if v:
                out['pdf_' + key.lower()] = F(v, rel, f'PDF Info /{key}')
    for tag, name in (('dc:title', 'xmp_title'), ('dc:creator', 'xmp_creator'), ('prism:doi', 'xmp_doi'), ('xmp:CreateDate', 'xmp_created')):
        m = re.search(rb'<' + tag.encode() + rb'[^>]*>(.*?)</' + tag.encode() + rb'>', raw, re.S)
        if m:
            v = re.sub(r'<[^>]+>', ' ', m.group(1).decode('utf-8', 'ignore'))
            v = re.sub(r'\s+', ' ', v).strip()
            if v:
                out[name] = F(v, rel, f'XMP {tag}')
    out['pages'] = F(len(re.findall(rb'/Type\s*/Page[^s]', raw)) or None, rel, 'count of /Type /Page objects')
    out['encrypted'] = F(bool(re.search(rb'/Encrypt\b', raw)), rel, 'trailer /Encrypt')
    return out


def pdf_text(p):
    """text of the first 6 pages and how it was read (pdftext.py: pdftotext, else a PDF library, else the built-in reader)"""
    pages, how = pdftext.pdf_pages(p)
    return ('\n'.join(pages[:6]) if pages else None), how + (', first 6 pages' if len(pages) > 6 else '')


def office_meta(p, rel, kind):
    out, text = {}, None
    try:
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
            if 'docProps/core.xml' in names:
                x = z.read('docProps/core.xml').decode('utf-8', 'ignore')
                for tag, name in (('dc:title', 'office_title'), ('dc:creator', 'office_creator'), ('cp:lastModifiedBy', 'office_last_modified_by'),
                                  ('dcterms:created', 'office_created'), ('dcterms:modified', 'office_modified'), ('cp:revision', 'office_revision'),
                                  ('dc:subject', 'office_subject'), ('cp:keywords', 'office_keywords'), ('dc:description', 'office_description')):
                    m = re.search(r'<' + tag + r'[^>]*>(.*?)</' + tag + '>', x, re.S)
                    if m and m.group(1).strip():
                        out[name] = F(html.unescape(m.group(1).strip()), rel, f'docProps/core.xml <{tag}>')
            if kind == 'docx' and 'word/document.xml' in names:
                x = z.read('word/document.xml').decode('utf-8', 'ignore')
                x = re.sub(r'</w:p>', '\n', x)
                text = html.unescape(re.sub(r'<[^>]+>', '', re.sub(r'<w:(tab|br)\b[^>]*/>', ' ', x)))
            elif kind == 'xlsx':
                ss = []
                if 'xl/sharedStrings.xml' in names:
                    ss = [re.sub(r'<[^>]+>', '', s) for s in re.findall(r'<si>(.*?)</si>', z.read('xl/sharedStrings.xml').decode('utf-8', 'ignore'), re.S)]
                sheets = re.findall(r'<sheet [^>]*name="([^"]+)"', z.read('xl/workbook.xml').decode('utf-8', 'ignore'))
                out['sheets'] = F(sheets, rel, 'xl/workbook.xml <sheet name>')
                text = html.unescape('\n'.join(ss))
            elif kind == 'pptx':
                slides = sorted(n for n in names if re.match(r'ppt/slides/slide\d+\.xml$', n))
                out['slides'] = F(len(slides), rel, 'ppt/slides/*.xml')
                text = html.unescape('\n'.join(re.sub(r'<[^>]+>', ' ', z.read(n).decode('utf-8', 'ignore')) for n in slides))
    except Exception as e:
        out['read_error'] = F(str(e)[:200], rel, 'zip container')
    return out, text


def xlsx_rows(p):
    """first sheet as rows of strings (inline + shared strings), standard library only"""
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        ss = []
        if 'xl/sharedStrings.xml' in names:
            ss = [re.sub(r'<[^>]+>', '', s) for s in re.findall(r'<si>(.*?)</si>', z.read('xl/sharedStrings.xml').decode('utf-8', 'ignore'), re.S)]
        sheet = sorted(n for n in names if re.match(r'xl/worksheets/sheet\d+\.xml$', n))
        if not sheet:
            return []
        x = z.read(sheet[0]).decode('utf-8', 'ignore')
    rows = []
    for r in re.findall(r'<row\b(?:[^>]*[^/>])?>(.*?)</row>', x, re.S):
        cells = {}
        for ref, attrs, body in re.findall(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
            v = re.search(r'<v>(.*?)</v>', body, re.S)
            t = re.search(r'<t[^>]*>(.*?)</t>', body, re.S)
            val = t.group(1) if t else (v.group(1) if v else '')
            if 't="s"' in attrs and v:
                try:
                    val = ss[int(v.group(1))]
                except Exception:
                    pass
            col = 0
            for ch in ref:
                col = col * 26 + ord(ch) - 64
            cells[col - 1] = html.unescape(val)
        if cells:
            rows.append([cells.get(i, '') for i in range(max(cells) + 1)])
    return rows


def image_meta(p, rel, kind):
    out = {}
    b = Path(p).read_bytes()[:65536]
    try:
        if kind == 'png' and len(b) > 24:
            out['pixels'] = F(f'{int.from_bytes(b[16:20], "big")}x{int.from_bytes(b[20:24], "big")}', rel, 'PNG IHDR')
        elif kind == 'jpeg':
            i = 2
            while i < len(b) - 9:
                if b[i] != 0xFF:
                    i += 1
                    continue
                mk, ln = b[i + 1], int.from_bytes(b[i + 2:i + 4], 'big')
                if mk in (0xC0, 0xC1, 0xC2):
                    out['pixels'] = F(f'{int.from_bytes(b[i + 7:i + 9], "big")}x{int.from_bytes(b[i + 5:i + 7], "big")}', rel, 'JPEG SOF')
                    break
                i += 2 + ln
            m = re.search(rb'(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})', b)
            if m:
                out['exif_datetime'] = F(m.group(0).decode(), rel, 'EXIF DateTime')
    except Exception:
        pass
    return out


DOI_RX = re.compile(r'\b(10\.\d{4,9}/[^\s"<>,;\]\)]+)', re.I)
YEAR_RX = re.compile(r'(?<![\d.])((?:19|20)\d{2})(?![\d])')
DATE_RX = re.compile(r'(?<!\d)((?:19|20)\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)')
VER_RX = re.compile(r'(?:^|[\s_\-.(（\[])(?:v|ver|version|rev|r|版本|第)\s*(\d+(?:\.\d+)*)(?:版|稿)?(?=$|[\s_\-.)）\]])', re.I)
FINAL_RX = re.compile(r'final|最终|定稿|终稿|clean|camera[-_ ]?ready|accepted|published', re.I)
DRAFT_RX = re.compile(r'draft|初稿|草稿|wip|preprint', re.I)
COPY_RX = re.compile(r'(?:[\s_\-]*(?:copy|副本|拷贝|备份|backup|bak|old|旧|dup)(?:\s*\d+)?|\s*\(\d+\)|\s*（\d+）|\s*-\s*copy)$', re.I)
PROJECT_RX = re.compile(r'\b([A-Z]{2,6}[-_]?\d{2,6}(?:[-_][A-Z0-9]{1,6})?)\b')


def name_fields(rel):
    """fields readable from the file name and its folders; every value says it came from the name"""
    p = Path(rel)
    stem, out = p.stem, {}
    src = f'file name {rel}'
    m = DATE_RX.search(stem)
    if m:
        out['date_in_name'] = F(f'{m.group(1)}-{m.group(2)}-{m.group(3)}', src, how='YYYY[-_]MM[-_]DD in name')
    ys = [y for y in YEAR_RX.findall(p.name if rp.BACKUP.search(str(p.parent)) else str(rel)) if      # the date of a backup folder is not the date of the document
           1950 <= int(y) <= 2100]
    if ys:
        out['year_in_name'] = F(int(ys[-1]), src, how='4-digit year in path')
    m = VER_RX.search(stem)
    if m:
        out['version_in_name'] = F(m.group(1), src, how='v/ver/rev/版本 N')
    if FINAL_RX.search(stem):
        out['final_marker'] = F(FINAL_RX.search(stem).group(0), src)
    if DRAFT_RX.search(stem):
        out['draft_marker'] = F(DRAFT_RX.search(stem).group(0), src)
    if COPY_RX.search(stem):
        out['copy_marker'] = F(COPY_RX.search(stem).group(0).strip(), src)
    for m in PROJECT_RX.finditer(str(rel)):
        code = m.group(1)
        if re.match(r'^[A-Z]+[-_]?(?:19|20)\d{2}[-_]?(?:0[1-9]|1[0-2])(?:[-_]?\d{2})?$', code) and DATE_RX.search(str(rel)):
            continue                      # XRD_2023-05(-12): an instrument + date, not a project code
        out['project_code_in_name'] = F(code, src, how='LETTERS-digits pattern (a guess)')
        break
    special = [c for c in p.name if not (c.isalnum() or c in '._-')]
    if special or any(ord(c) > 127 for c in p.name):
        out['name_has_special_chars'] = F(''.join(sorted(set(special))) or 'non-ASCII', src)
    return out


def core_stem(name):
    """the document's name with version, date, copy and final/draft markers removed — a hint for grouping versions"""
    s = unicodedata.normalize('NFKC', Path(name).stem).lower()
    for _ in range(3):
        s = COPY_RX.sub('', s)
    s = DATE_RX.sub(' ', s)
    s = VER_RX.sub(' ', s)
    s = re.sub(r'final|最终版?|定稿|终稿|clean|camera[-_ ]?ready|accepted|published|submitted|submission|投稿|draft|初稿|草稿|wip|修订版?|revised|updated?|'
               r'new|latest|old|旧版?|broken|damaged|corrupt(?:ed)?|损坏|fixed|corrected|修正|校正', ' ', s)
    s = re.sub(r'[\s_\-.()（）\[\]【】]+', ' ', s).strip()
    return s


def text_norm(t):
    t = unicodedata.normalize('NFKC', t or '').lower()
    return re.sub(r'\s+', ' ', re.sub(r'[^\w\u4e00-\u9fff]+', ' ', t)).strip()


def shingles(t, k=5):
    w = re.findall(r'[\u4e00-\u9fff]|[^\s\u4e00-\u9fff]+', t)      # Chinese has no spaces: one character is one unit
    if len(w) < k:
        return {t} if t else set()
    return {' '.join(w[i:i + k]) for i in range(len(w) - k + 1)}


def jacc(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


# ============================================================================ inventory
def materials_root(case_path, materials):
    if materials:
        return Path(materials)
    cp = Path(case_path)
    return cp.parent


def list_materials(case, root, case_path, task_path):
    """every file the case provides: the listed materials if the case lists them (missing ones recorded), else every file
    under the input folder except the case and task files; folders are walked, symlinks recorded, never followed"""
    listed = case.get('materials') or case.get('files') or case.get('inputs') or []
    if isinstance(listed, dict):
        listed = list(listed.values())
    names = []
    for x in listed:
        if isinstance(x, dict):
            x = x.get('path') or x.get('file') or x.get('name')
        if isinstance(x, str):
            names.append(x)
    skip = {Path(case_path).resolve(), Path(task_path).resolve() if task_path else None}
    found, missing, seen = [], [], set()

    def locate(n):
        """a listed material relative to the materials folder, to the case folder, or the materials folder itself
        (--materials /input/materials with the case listing "materials")"""
        for c in (root / n, Path(case_path).parent / n, Path(n)):
            if os.path.lexists(c):
                return c
        if Path(n).name == root.name or str(n).rstrip('/') in (str(root), root.name):
            return root
        return root / n
    targets = [locate(n) for n in names] if names else [root]
    for t in targets:
        if not os.path.lexists(t):
            missing.append(str(Path(t).relative_to(root)) if str(t).startswith(str(root)) else str(t))
            continue
        if os.path.islink(t) or t.is_file():
            items = [t]
        else:
            items = []
            for dp, dn, fn in os.walk(t, followlinks=False, onerror=lambda e: missing.append(f'{e.filename} (cannot list: {e.strerror})')):
                dn.sort()
                for d in dn:
                    if os.path.islink(os.path.join(dp, d)):
                        items.append(Path(dp) / d)
                for f in sorted(fn):
                    items.append(Path(dp) / f)
        for p in items:
            rp = p.resolve() if not os.path.islink(p) else p
            if rp in skip or p.name in SKIP_NAMES or p in seen:
                continue
            seen.add(p)
            found.append(p)
    return found, missing


def inventory_one(p, root):
    rel = norm_name(str(p.relative_to(root)) if str(p).startswith(str(root)) else str(p))
    rec = {'id': None, 'path': rel, 'name': norm_name(p.name), 'ext': p.suffix.lower(), 'status': 'ok', 'problems': []}
    try:
        st = os.lstat(p)
    except OSError as e:
        rec.update(status='unreadable', problems=[f'cannot stat: {e.strerror}'])
        return rec
    rec['mode'] = stat.filemode(st.st_mode)
    try:
        import pwd
        rec['owner'] = pwd.getpwuid(st.st_uid).pw_name
    except Exception:
        rec['owner'] = str(getattr(st, 'st_uid', ''))
    rec['size'] = st.st_size
    rec['mtime'] = dt.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec='seconds')
    if stat.S_ISLNK(st.st_mode):
        rec.update(status='symlink', target=os.readlink(p))
        rec['problems'].append(f'symbolic link to {os.readlink(p)}: recorded, not followed or copied')
        return rec
    if not os.access(p, os.R_OK):
        rec.update(status='no_permission')
        rec['problems'].append('no read permission: not hashed, not copied')
        return rec
    try:
        rec['sha256'] = sha256(p)
        with open(p, 'rb') as fh:
            head = fh.read(8192)
    except OSError as e:
        rec.update(status='unreadable', problems=[f'read failed: {e.strerror}'])
        return rec
    rec['type'] = sniff(p, head)
    ext_type = {'.pdf': 'pdf', '.docx': 'docx', '.xlsx': 'xlsx', '.pptx': 'pptx', '.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg', '.zip': 'zip'}.get(rec['ext'])
    if ext_type and rec['type'] != ext_type and not (ext_type == 'zip' and rec['type'] in ('docx', 'xlsx', 'pptx')):
        rec['problems'].append(f'extension says {ext_type} but content is {rec["type"]}')
    if rec['size'] == 0:
        rec['problems'].append('empty file (0 bytes)')
    if rec['type'] == 'pdf' and b'%%EOF' not in Path(p).read_bytes()[-2048:]:
        rec['problems'].append('PDF has no %%EOF trailer: truncated or damaged')
    if rec['type'] == 'zip-damaged':
        rec['problems'].append('zip container cannot be opened: damaged')
    if rec['type'] in ('png', 'jpeg', 'gif'):
        tail = Path(p).read_bytes()[-64:]
        if rec['type'] == 'png' and b'IEND' not in tail:
            rec['problems'].append('PNG has no IEND chunk: truncated or damaged')
        elif rec['type'] == 'jpeg' and b'\xff\xd9' not in tail:
            rec['problems'].append('JPEG has no end marker (FFD9): truncated or damaged')
        elif rec['type'] == 'gif' and not tail.endswith(b';'):
            rec['problems'].append('GIF has no trailer: truncated or damaged')
    return rec


def extract(p, rec, root):
    """fields from content + name, and a text body for similarity (kept in state, not in the result)"""
    rel, kind = rec['path'], rec.get('type')
    fields, text, note = dict(name_fields(rel)), None, None
    try:
        if kind == 'pdf':
            fields.update(pdf_meta(p, rel))
            text, note = pdf_text(p)
        elif kind in ('docx', 'xlsx', 'pptx'):
            f2, text = office_meta(p, rel, kind)
            fields.update(f2)
        elif kind in ('png', 'jpeg'):
            fields.update(image_meta(p, rel, kind))
        elif kind and (kind in ('text', 'markdown', 'csv', 'tsv', 'json', 'jsonl', 'bibtex', 'ris', 'latex', 'xml/html', 'code')):
            text, enc = read_text(p)
            rec['encoding'] = enc
            if kind in ('csv', 'tsv'):
                first = text.splitlines()[0] if text else ''
                fields['columns'] = F([c.strip() for c in re.split(r'\t' if kind == 'tsv' else r',', first)][:40], rel, 'line 1')
                fields['rows'] = F(max(0, len(text.splitlines()) - 1), rel, 'line count - 1')
            m = re.search(r'^\s*(?:title|标题|题目)\s*[:：]\s*(.+)$', text or '', re.I | re.M)
            if m:
                fields['text_title'] = F(m.group(1).strip()[:200], rel, 'a "title:" line')
            m = re.search(r'^#{1,2}\s+(.{3,200})$', text or '', re.M) if kind == 'markdown' else None
            if m:
                fields['heading'] = F(m.group(1).strip(' #'), rel, f'heading, line {text[:m.start()].count(chr(10)) + 1}')
            m = re.search(r'^\s*(?:author|authors|作者)\s*[:：]\s*(.+)$', text or '', re.I | re.M)
            if m:
                fields['text_author'] = F(m.group(1).strip()[:200], rel, 'an "author:" line')
        elif kind in ('zip', 'tar', 'gzip'):
            fields['archive_members'] = F(archive_members(p, kind)[:200], rel, 'archive listing')
    except Exception as e:
        rec['problems'].append(f'metadata extraction failed: {type(e).__name__}: {str(e)[:120]}')
    if text:
        m = DOI_RX.search(text)
        if m:
            fields['doi'] = F(m.group(1).rstrip('.').lower(), rel, 'first DOI in the text')
        if kind == 'pdf' and not any(k in fields for k in ('pdf_title', 'xmp_title')):
            first = next((l.strip() for l in text.splitlines() if len(l.strip()) > 15), None)
            if first:
                fields['first_text_line'] = F(first[:200], rel, 'first long line of page 1')
    if text and 'date_in_name' not in fields:
        m = re.search(r'(?<!\d)((?:19|20)\d{2})[-/.年](0?[1-9]|1[0-2])[-/.月](0?[1-9]|[12]\d|3[01])', text)
        if m:
            line = text[:m.start()].count('\n') + 1
            fields['date_in_text'] = F(f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}', rel, f'text line {line}', 'first date written in the content')
    for k in ('pdf_doi', 'xmp_doi'):
        if k in fields and 'doi' not in fields:
            fields['doi'] = F(str(fields[k]['value']).lower(), rel, fields[k]['pointer'])
    if note:
        rec['text_note'] = note
    return fields, text


def archive_members(p, kind):
    try:
        if kind == 'zip':
            with zipfile.ZipFile(p) as z:
                return [i.filename for i in z.infolist() if not i.is_dir()]
        if kind in ('tar', 'gzip'):
            with tarfile.open(p) as t:
                return [m.name for m in t.getmembers() if m.isfile()]
    except Exception as e:
        return [f'(cannot list: {e})']
    return []


def safe_member(name):
    n = name.replace('\\', '/')
    return not (n.startswith('/') or '..' in Path(n).parts or re.match(r'^[A-Za-z]:', n))


def expand_archive(p, kind, dest):
    """unpack into dest (path-traversal safe); returns (members unpacked, members refused)"""
    done, refused = [], []
    dest.mkdir(parents=True, exist_ok=True)
    if kind == 'zip':
        with zipfile.ZipFile(p) as z:
            for i in z.infolist():
                if i.is_dir():
                    continue
                name = i.filename
                if not (i.flag_bits & 0x800):          # legacy zips store GBK names as cp437
                    try:
                        name = name.encode('cp437').decode('gbk')
                    except Exception:
                        pass
                if not safe_member(name):
                    refused.append(name)
                    continue
                out = dest / name
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, open(out, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                done.append(name)
    else:
        with tarfile.open(p) as t:
            for m in t.getmembers():
                if not m.isfile():
                    continue
                if not safe_member(m.name):
                    refused.append(m.name)
                    continue
                out = dest / m.name
                out.parent.mkdir(parents=True, exist_ok=True)
                with t.extractfile(m) as src, open(out, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                done.append(m.name)
    return done, refused


# ============================================================================ companion tables, notes, questions
FILE_COL = re.compile(r'^(file|filename|file_?name|path|file_?path|name|document|doc|original|源文件|文件|文件名|文件路径|路径|名称|原文件名)$', re.I)
ALIAS_COL = re.compile(r'alias|old|former|previous|original|旧|别名|曾用名|原名|other', re.I)
CANON_COL = re.compile(r'canonical|current|new|official|standard|target|规范|标准|新|正式|统一|doc_?id|document_?id|^id$', re.I)
HASH_COL = re.compile(r'sha-?256|sha-?1|md5|hash|checksum|校验|哈希', re.I)
VERSION_COL = re.compile(r'version|版本|supersede|replace|替代|取代|change|修改|变更|note|说明|status|状态', re.I)


def table_rows(p, kind):
    """rows of a CSV/TSV/XLSX/JSON table as dicts (header row first); [] when it is not a table"""
    try:
        if kind in ('csv', 'tsv', 'text'):
            t, _ = read_text(p)
            lines = [l for l in t.splitlines() if l.strip()]
            if len(lines) < 2:
                return []
            dl = '\t' if kind == 'tsv' or lines[0].count('\t') > lines[0].count(',') else ','
            if lines[0].count(dl) == 0:
                return []
            return [dict(r) for r in csv.DictReader(io.StringIO('\n'.join(lines)), delimiter=dl)]
        if kind == 'xlsx':
            rows = xlsx_rows(p)
            if len(rows) < 2:
                return []
            hdr = [h.strip() for h in rows[0]]
            return [{hdr[i]: (r[i] if i < len(r) else '') for i in range(len(hdr)) if hdr[i]} for r in rows[1:]]
        if kind in ('json', 'jsonl'):
            t, _ = read_text(p)
            data = [json.loads(l) for l in t.splitlines() if l.strip()] if kind == 'jsonl' else json.loads(t)
            if isinstance(data, dict):
                for v in data.values():
                    if isinstance(v, list) and v and isinstance(v[0], dict):
                        data = v
                        break
                else:
                    if all(isinstance(v, dict) for v in data.values()):
                        data = [{'file': k, **v} for k, v in data.items()]
            if isinstance(data, list) and data and all(isinstance(x, dict) for x in data):
                return [{str(k): (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in x.items()} for x in data]
    except Exception:
        return []
    return []


class Lookup:
    """find which inventoried files a piece of text refers to: full name, path, stem, alias or declared id"""
    def __init__(self, items):
        self.keys = {}
        for it in items:
            for k in {it['name'], it['path'], Path(it['name']).stem}:
                if k and len(k) >= 3:
                    self.keys.setdefault(norm_name(k).lower(), set()).add(it['id'])

    def add(self, key, ids):
        if key and len(key) >= 2:
            self.keys.setdefault(norm_name(key).lower(), set()).update(ids)

    def exact(self, s):
        s = norm_name(str(s or '')).strip().lower()
        if not s:
            return set()
        if s in self.keys:
            return set(self.keys[s])
        if '/' in s:
            below = {i for k, ids in self.keys.items() if k.endswith('/' + s.strip('./')) for i in ids}
            if below:
                return below
        b = Path(s).name
        return set(self.keys.get(b, ())) or set(self.keys.get(Path(b).stem, ()))

    def mentions(self, text):
        """(start, end, ids) for every known name in a line, longest first, no overlaps"""
        low, taken, out = norm_name(text).lower(), [], []
        for k in sorted(self.keys, key=len, reverse=True):
            i = low.find(k)
            while i >= 0:
                j = i + len(k)
                ok_edge = (i == 0 or not low[i - 1].isalnum()) and (j == len(low) or not low[j].isalnum())
                if ok_edge and not any(a < j and i < b for a, b in taken):
                    taken.append((i, j))
                    out.append((i, j, self.keys[k], k))
                i = low.find(k, j)
        return sorted(out)


REL_NEWER_SECOND = re.compile(r'->|→|=>|更新为|改为|升级为|替换为|is superseded by|superseded by|replaced by|被.{0,6}(?:替代|取代|替换|覆盖)|updated to|revised (?:as|to|into)|becomes|成为', re.I)
REL_NEWER_FIRST = re.compile(r'supersedes|replaces|替代了?|取代了?|替换了?|覆盖了?|is (?:an? )?(?:update|revision|new version) of|是.{0,8}(?:修订|更新|新)版|updates|revises', re.I)
REL_SAME = re.compile(r'duplicate|same (?:as|file|content)|identical|copy of|副本|重复|相同|一样|拷贝', re.I)
REL_RENAME = re.compile(r'renamed?|重命名|改名|又名|aka|also called|alias', re.I)
MARK_CURRENT = re.compile(r'\b(?:final|current|latest|authoritative|use this)\b|最终|当前|最新|定稿|以此为准|正式版|现行', re.I)
MARK_DEPRECATED = re.compile(r'deprecated|obsolete|superseded|do not use|don\'t use|wrong|withdrawn|retracted|作废|废弃|弃用|撤回|错误|不要用|勿用|过时', re.I)
MARK_DAMAGED = re.compile(r'corrupt|damaged|broken|truncated|损坏|残缺|打不开|无法打开', re.I)


def parse_notes(items, lookup, by_id, root):
    """administrative notes: every line that names known files becomes a claim (newer/older, same, rename, current,
    deprecated, damaged) with file + line pointer. Claims are checked against content later, never trusted blindly."""
    claims = []
    for it in items:
        if it.get('type') not in ('text', 'markdown', 'csv', 'tsv', 'jsonl', 'xml/html') or it['status'] != 'ok':
            continue
        if not re.search(r'note|readme|change|log|version|版本|变更|说明|修订|history|记录|index|目录|清单|alias|别名|manifest|catalog', it['name'], re.I) \
                and it.get('size', 0) > 200000:
            continue
        t, _ = read_text(it['_abs'])
        for n, line in enumerate(t.splitlines(), 1):
            claims += line_claims(line, f'{it["path"]} line {n}', lookup, it['id'])
    return unique_claims(claims)


def line_claims(line, ptr, lookup, own=None):
    """claims made by one line of text that names known files"""
    claims = []
    ms = [m for m in lookup.mentions(line) if own not in m[2] or len(m[2]) > 1]
    ms = [(a, b, ids - {own}, k) for a, b, ids, k in ms if ids - {own}]
    if not ms:
        return claims
    text = line.strip()[:300]
    if len(ms) >= 2:
        (a1, b1, f1, k1), (a2, b2, f2, k2) = ms[0], ms[1]
        between = line[b1:a2] if b1 <= a2 else line
        after = line[b2:]
        ctx = between + ' ' + after
        if REL_NEWER_SECOND.search(ctx) or REL_NEWER_SECOND.search(line[:a1]):
            claims.append({'kind': 'newer', 'newer': sorted(f2), 'older': sorted(f1), 'at': ptr, 'text': text})
        elif REL_NEWER_FIRST.search(between):
            claims.append({'kind': 'newer', 'newer': sorted(f1), 'older': sorted(f2), 'at': ptr, 'text': text})
        elif REL_SAME.search(line):
            claims.append({'kind': 'same', 'files': sorted(f1 | f2), 'at': ptr, 'text': text})
        elif REL_RENAME.search(line):
            claims.append({'kind': 'rename', 'files': sorted(f1 | f2), 'at': ptr, 'text': text})
        else:
            claims.append({'kind': 'mentioned_together', 'files': sorted(f1 | f2), 'at': ptr, 'text': text})
    for a, b, ids, k in ms:
        window = line[max(0, a - 40): b + 60]
        for kind, rx in (('current', MARK_CURRENT), ('deprecated', MARK_DEPRECATED), ('damaged', MARK_DAMAGED)):
            if rx.search(window) and not (kind == 'deprecated' and len(ms) >= 2 and REL_NEWER_SECOND.search(line)):
                claims.append({'kind': kind, 'files': sorted(ids), 'at': ptr, 'text': text})
        v = re.search(r'(?:v|ver|version|版本)\s*[:：]?\s*(\d+(?:\.\d+)*)', line[b:b + 40], re.I)
        if v and len(ms) == 1:
            claims.append({'kind': 'version_number', 'files': sorted(ids), 'value': v.group(1), 'at': ptr, 'text': text})
        d = DATE_RX.search(line)
        if d and len(ms) == 1:
            claims.append({'kind': 'date', 'files': sorted(ids), 'value': f'{d.group(1)}-{d.group(2)}-{d.group(3)}', 'at': ptr, 'text': text})
    return claims


def unique_claims(claims):
    seen, out = set(), []
    for c in claims:
        key = (c['kind'], json.dumps(c.get('newer') or c.get('files')), json.dumps(c.get('older')), c['at'])
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def find_questions(case, task_text, items, root):
    qs = []
    for k, at, v in rp.named(case, rp.SEARCH_KEY):
        if isinstance(v, (list, dict, str)):
            vals = v if isinstance(v, list) else [{'id': k2, **(x2 if isinstance(x2, dict) else {'question': x2})} for k2, x2 in v.items()] if isinstance(v, dict) and all(isinstance(x2, (str, dict)) for x2 in v.values()) else [v]
            for i, x in enumerate(vals):
                if isinstance(x, dict):
                    q = x.get('question') or x.get('query') or x.get('q') or x.get('text') or x.get('search') or x.get('prompt') or json.dumps(x, ensure_ascii=False)
                    qid = next((x[c] for c in x if re.match(r'^(id|[a-z]*_?id|no|编号)$', str(c), re.I) and isinstance(x[c], (str, int)) and not re.match(r'doc', str(c), re.I)), None)
                    qs.append({'id': str(qid if qid is not None else f'{k}[{i}]'), 'question': str(q), 'from': f'case.json {at}[{i}]'})
                elif isinstance(x, str) and x.strip():
                    qs.append({'id': f'{k}[{i}]', 'question': x.strip(), 'from': f'case.json {at}[{i}]'})
    if not qs:
        # questions written inside the case's task text, or numbered question lines in task.md (Q1: … ? / 1. … ？)
        srcs = [('case.json task', case.get('task') if isinstance(case.get('task'), str) else '')]
        srcs.append(('task.md', task_text or ''))
        for src, txt in srcs:
            for m in re.finditer(r'(?<![A-Za-z])(Q\s*\d+|问题\s*\d+)\s*[:：.、]\s*([^\n]{4,300}?[?？])', txt or ''):
                qid = re.sub(r'\s+', '', m.group(1))
                if qid not in {q['id'] for q in qs}:
                    line = (txt or '')[:m.start()].count('\n') + 1
                    qs.append({'id': qid, 'question': m.group(2).strip(), 'from': f'{src} line {line}'})
            if qs:
                continue
            for n, l in enumerate((txt or '').splitlines(), 1):
                m = re.match(r'^\s*(?:[-*]\s*)?(Q\s*\d+|问题\s*\d+|\(?\d{1,2}[.)、）])\s*[:：.]?\s*(.{6,300}?[?？])\s*$', l)
                if m:
                    qs.append({'id': re.sub(r'\s+', '', m.group(1)).strip('.)、）(') if m.group(1).upper().startswith('Q') else f'{src.split()[0]}:{n}',
                               'question': m.group(2).strip(), 'from': f'{src} line {n}'})
            if src.startswith('case') and not qs and txt:
                for k, part in enumerate(re.findall(r'[^。！？?!\n]{6,200}[?？]', txt), 1):
                    qs.append({'id': f'task_q{k}', 'question': part.strip(), 'from': f'{src} (sentence ending with a question mark)'})
    for it in items:
        if re.search(r'question|quer|search|检索|问题', it['name'], re.I) and it.get('type') in ('text', 'markdown', 'json', 'jsonl', 'csv'):
            t, _ = read_text(it['_abs'])
            for n, l in enumerate(t.splitlines(), 1):
                l = l.strip().lstrip('-*0123456789.)、 ')
                if len(l) > 6 and (l.endswith(('?', '？')) or re.match(r'^(find|which|where|what|who|when|list|查|找|哪|列出|检索)', l, re.I)):
                    qs.append({'id': f'{it["path"]}:{n}', 'question': l, 'from': f'{it["path"]} line {n}'})
    return qs


def find_rules(case, task_text):
    """the organisation rules the case states: directory template, naming rule, retention, access; with where they were read"""
    rules = {}
    for k, v in case.items():
        lk = k.lower()
        if re.search(r'template|layout|director|folder|structure|目录|结构|归档规则|organi', lk):
            rules['layout'] = {'value': v, 'from': f'case.json {k}'}
        elif re.search(r'nam(e|ing)|命名', lk) and not re.search(r'file', lk):
            rules['naming'] = {'value': v, 'from': f'case.json {k}'}
        elif re.search(r'retention|保存期限|保留期|期限', lk):
            rules['retention'] = {'value': v, 'from': f'case.json {k}'}
        elif re.search(r'access|permission|权限|scope|密级', lk):
            rules['access'] = {'value': v, 'from': f'case.json {k}'}
        elif re.search(r'rule|convention|规范|约定|policy|要求|constraint', lk):
            rules.setdefault('other', []).append({'value': v, 'from': f'case.json {k}'})
    for src, txt in (('case.json task', case.get('task') if isinstance(case.get('task'), str) else ''), ('task.md', task_text or '')):
        m = re.search(r'([\w{}一-鿿]+(?:/\{?[\w一-鿿]+\}?){1,6}/?)', txt or '')
        if m and '{' in m.group(1) and 'layout' not in rules:
            rules['layout'] = {'value': m.group(1), 'from': src + ' (pattern with {fields})'}
    return rules


# ============================================================================ identity groups and version chains
class UF:
    def __init__(self, ids):
        self.p = {i: i for i in ids}
        self.why = defaultdict(list)

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b, why):
        if a not in self.p or b not in self.p:
            return
        ra, rb = self.find(a), self.find(b)
        self.why[(min(a, b), max(a, b))].append(why)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def fval(it, *keys):
    for k in keys:
        if k in it['fields'] and it['fields'][k].get('value') not in (None, '', []):
            return it['fields'][k]['value']
    return None


def title_of(it):
    return fval(it, 'meta_title', 'pdf_title', 'xmp_title', 'office_title', 'text_title', 'first_text_line')


def vnum(s):
    try:
        return tuple(int(x) for x in str(s).split('.'))
    except Exception:
        return None


def analyse(st):
    """duplicates by sha256; same content in different bytes by normalised text; documents (identities) from aliases,
    notes, DOI, title, name core and text similarity — each link with its evidence; version order inside each document"""
    items = [it for it in st['items'] if it['status'] == 'ok' and it.get('sha256')]
    ids = [it['id'] for it in items]
    by = {it['id']: it for it in items}
    uf = UF(ids)
    # files that the case registers under different ids are different documents: similar text, the same template or even identical content
    # does not make them versions of each other; a note, an alias, a DOI, a declared title or version marks in the names can
    own = {}
    for r in (st.get('registry') or {}).values():
        for f in [r.get('file'), r.get('wrong_file'), *(r.get('rejected') or []), *(r.get('candidates') or [])]:
            if f:
                own.setdefault(f, r['id'])

    def weak(a, b, why):
        ra, rb = uf.find(a), uf.find(b)
        if ra == rb or len({own[x] for x in own if x in by and uf.find(x) in (ra, rb)}) < 2:
            uf.union(a, b, why)
    later = []
    # exact duplicates
    byhash = defaultdict(list)
    for it in items:
        byhash[it['sha256']].append(it['id'])
    for h, g in byhash.items():
        for x in g[1:]:
            later.append((3, g[0], x, f'same sha256 {h[:12]}…'))
    # same text after normalisation (re-saved, converted, metadata-only change)
    bytext = defaultdict(list)
    for it in items:
        if it.get('text_hash'):
            bytext[it['text_hash']].append(it['id'])
    for h, g in bytext.items():
        for x in g[1:]:
            if by[x]['sha256'] != by[g[0]]['sha256']:
                later.append((2, g[0], x, 'same normalised text, different bytes'))
    # aliases and note claims
    for a in st.get('aliases', []):
        g = [i for i in a['files'] if i in by]
        for x in g[1:]:
            uf.union(g[0], x, f'alias table {a["at"]}')
    for c in st.get('claims', []):
        fs = (c.get('newer') or []) + (c.get('older') or []) if c['kind'] == 'newer' else (c.get('files') or []) if c['kind'] in ('same', 'rename') else []
        fs = [i for i in fs if i in by]
        for x in fs[1:]:
            why = c['at'] if c.get('by') == 'hash' else f'note {c["at"]}: {c["kind"]}'
            uf.union(fs[0], x, why) if c['kind'] == 'newer' else later.append((4, fs[0], x, why))
    # DOI, title
    for key, label in (('doi', 'same DOI'), ('title', 'same title')):
        groups = defaultdict(list)
        for it in items:
            v = fval(it, 'doi', 'meta_doi') if key == 'doi' else title_of(it)
            if v and (key == 'doi' or len(text_norm(v)) > 12 or len(re.findall(r'[\u4e00-\u9fff]', v)) >= 6):
                groups[text_norm(v)].append(it['id'])
        for v, g in groups.items():
            for x in g[1:]:
                stated = key == 'doi' or all(fval(by[i], 'meta_title') for i in (g[0], x))
                uf.union(g[0], x, f'{label}: {v[:60]}') if stated else later.append((1.5, g[0], x, f'{label}: {v[:60]}'))
    # name core + text similarity (only between files of the same kind of content)
    fam = lambda it: {'pdf': 'doc', 'docx': 'doc', 'markdown': 'doc', 'text': 'doc', 'latex': 'doc', 'rtf': 'doc'}.get(it.get('type'), it.get('type'))
    sh = {it['id']: shingles(text_norm(it.get('_text'))[:200000]) for it in items if it.get('_text')}
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if fam(a) != fam(b):
                continue
            sim = jacc(sh.get(a['id'], set()), sh.get(b['id'], set())) if a['id'] in sh and b['id'] in sh else None
            ca, cb = core_stem(a['name']), core_stem(b['name'])
            if ca and ca == cb and len(ca) >= 4 and (sim is None or sim >= 0.2):
                marks = [fval(x, 'version_in_name') or fval(x, 'date_in_name') for x in (a, b)]
                why = f'same name once version/date/copy marks are removed ("{ca}")' + (f'; text overlap {sim:.2f}' if sim is not None else '')
                uf.union(a['id'], b['id'], why) if any(marks) and marks[0] != marks[1] else later.append((1.2, a['id'], b['id'], why))
            elif sim is not None and sim >= 0.5:
                later.append((sim, a['id'], b['id'], f'text overlap {sim:.2f} (5-word shingles)'))
    for _, a, b, why in sorted(later, key=lambda x: -x[0]):      # the strongest first
        weak(a, b, why)
    groups = defaultdict(list)
    for i in ids:
        groups[uf.find(i)].append(i)
    docs = []
    for gi, (root_id, members) in enumerate(sorted(groups.items(), key=lambda kv: min(kv[1])), 1):
        members.sort()
        links = [{'files': list(k), 'evidence': v} for k, v in uf.why.items() if k[0] in members and k[1] in members]
        docs.append(order_versions(st, gi, members, by, links, sh))
    return docs


def order_versions(st, gi, members, by, links, sh):
    contents = defaultdict(list)                 # one version per distinct content
    for m in members:
        contents[by[m]['sha256']].append(m)
    claims = [c for c in st.get('claims', []) if set((c.get('newer') or []) + (c.get('older') or []) + (c.get('files') or [])) & set(members)]
    versions = []
    for h, fs in contents.items():
        rep = sorted(fs, key=lambda f: (bool(by[f]['fields'].get('copy_marker')), len(by[f]['name']), f))[0]
        it = by[rep]
        ev = {}
        if fval(it, 'version_in_name'):
            ev['version_in_name'] = fval(it, 'version_in_name')
        for c in claims:
            if c['kind'] == 'version_number' and rep in c['files']:
                ev['version_in_note'] = c['value']
            if c['kind'] == 'date' and rep in c['files'] and len(c['files']) == 1:
                ev['date_in_note'] = c['value']
        d = fval(it, 'date_in_name')
        if d:
            ev['date_in_name'] = d
        for k in ('meta_date', 'office_modified', 'pdf_moddate', 'pdf_creationdate', 'office_created', 'exif_datetime'):
            v = fval(it, k)
            if v:
                ev['embedded_date'] = f'{k}={v}'
                break
        ev['mtime'] = it.get('mtime')
        if fval(it, 'final_marker'):
            ev['final_marker'] = fval(it, 'final_marker')
        versions.append({'sha256': h, 'representative': rep, 'files': sorted(fs), 'evidence': ev})
    # order, pair by pair: version numbers when both have one, "final" after drafts, dates in names / notes,
    # embedded dates, modification time last; notes that say which is newer are applied afterwards and win
    import functools
    emb = lambda e: re.sub(r'\D', '', str(e.get('embedded_date', '')).split('=')[-1])[:14]

    def cmp(x, y):
        a, b = x['evidence'], y['evidence']
        va, vb = vnum(a.get('version_in_note') or a.get('version_in_name') or ''), vnum(b.get('version_in_note') or b.get('version_in_name') or '')
        if va and vb and va != vb:
            return -1 if va < vb else 1
        fa, fb = bool(a.get('final_marker')), bool(b.get('final_marker'))
        if fa != fb:
            return 1 if fa else -1
        for k in ('date_in_note', 'date_in_name'):
            if a.get(k) and b.get(k) and a[k] != b[k]:
                return -1 if a[k] < b[k] else 1
        if emb(a) and emb(b) and emb(a) != emb(b):
            return -1 if emb(a) < emb(b) else 1
        if a.get('mtime') and b.get('mtime') and a['mtime'] != b['mtime']:
            return -1 if a['mtime'] < b['mtime'] else 1
        return -1 if x['representative'] < y['representative'] else 1
    versions.sort(key=functools.cmp_to_key(cmp))
    newer_pairs = []
    for c in claims:
        if c['kind'] == 'newer':
            for o in c['older']:
                for n in c['newer']:
                    newer_pairs.append((o, n, c['at'] if c.get('by') == 'hash' else 'note ' + c['at']))
    pos = {f: i for i, v in enumerate(versions) for f in v['files']}
    order_conflicts = []
    for _ in range(len(versions)):                # apply note order (bubble until stable), notes win over name/date guesses
        moved = False
        for o, n, at in newer_pairs:
            if o in pos and n in pos and pos[o] > pos[n]:
                i, j = pos[n], pos[o]
                versions[i], versions[j] = versions[j], versions[i]
                pos = {f: k for k, v in enumerate(versions) for f in v['files']}
                if at.startswith('note '):
                    order_conflicts.append(f'{at[5:]}: note says {by[n]["name"]} is newer than {by[o]["name"]}; names/dates suggested the opposite — the note wins')
                moved = True
        if not moved:
            break
    for i, v in enumerate(versions, 1):
        v['order'] = i
    deprecated = {f for c in claims if c['kind'] == 'deprecated' for f in c['files']}
    current_claim = [f for c in claims if c['kind'] == 'current' for f in c['files'] if f in pos]
    damaged = {f for f in members if any('damaged' in p or 'truncated' in p for p in by[f]['problems'])} | {f for c in claims if c['kind'] == 'damaged' for f in c['files']}
    displaced = {f for c in claims if c['kind'] == 'displaced' for f in c['files']}
    cands = [v for v in versions if not (set(v['files']) & (deprecated | damaged | displaced))]
    if current_claim:
        cur = next(v for v in versions if current_claim[-1] in v['files'])
        how = 'a note names it as current/final'
    elif cands:
        cur = cands[-1]
        how = 'its sha256 equals the recorded one' if any(n in cur['files'] and not at.startswith('note ') for o, n, at in newer_pairs) else 'latest by ' + ('note order' if newer_pairs else 'version number' if cur['evidence'].get('version_in_name') or cur['evidence'].get('version_in_note')
                              else 'date in name' if cur['evidence'].get('date_in_name') else 'embedded date' if cur['evidence'].get('embedded_date') else 'file modification time')
    else:
        cur, how = versions[-1], 'all versions are deprecated or damaged: the latest is kept as current with a warning'
    supersedes = []
    for a, b in zip(versions, versions[1:]):
        supersedes.append({'newer': b['representative'], 'older': a['representative'], 'evidence': explain_order(a, b, newer_pairs, by),
                           'difference': difference(by[a['representative']], by[b['representative']], sh)})
    if current_claim and cur is not versions[-1]:
        order_conflicts.append(f'a note marks {by[cur["representative"]]["name"]} as current, but a later version exists ({by[versions[-1]["representative"]]["name"]})')
    for v in versions:
        v['role'] = 'current' if v is cur else ('deprecated' if set(v['files']) & deprecated else 'damaged' if set(v['files']) & damaged else 'displaced' if set(v['files']) & displaced else 'older version')
    rep = by[cur['representative']]
    return {'doc_id': f'D{gi:03d}', 'label': (title_of(rep) or core_stem(rep['name']) or rep['name'])[:120], 'members': members, 'versions': versions,
            'current': cur['representative'], 'current_how': how, 'supersedes': supersedes, 'links': links,
            'duplicates': [{'kept': v['representative'], 'copies': [f for f in v['files'] if f != v['representative']], 'sha256': v['sha256']} for v in versions if len(v['files']) > 1],
            'conflicts': order_conflicts, 'claims': [c['at'] + ': ' + c['kind'] for c in claims]}


def explain_order(a, b, newer_pairs, by):
    for o, n, at in newer_pairs:
        if o in a['files'] and n in b['files']:
            return at
    ea, eb = a['evidence'], b['evidence']
    if bool(ea.get('final_marker')) != bool(eb.get('final_marker')):
        return f'final marker in the name: {eb.get("final_marker") or ea.get("final_marker")}'
    for k in ('version_in_note', 'version_in_name', 'date_in_note', 'date_in_name', 'embedded_date', 'mtime'):
        if ea.get(k) and eb.get(k) and ea[k] != eb[k]:
            return f'{k}: {ea[k]} -> {eb[k]}'
    return 'no ordering evidence: kept in input order (uncertain)'


def difference(a, b, sh):
    d = {'size_bytes': f'{a.get("size")} -> {b.get("size")}'}
    if a['id'] in sh and b['id'] in sh:
        d['text_overlap'] = round(jacc(sh[a['id']], sh[b['id']]), 3)
        import difflib
        la = [l.strip() for l in (a.get('_text') or '').splitlines() if l.strip()]
        lb = [l.strip() for l in (b.get('_text') or '').splitlines() if l.strip()]
        sm = difflib.SequenceMatcher(None, la, lb, autojunk=False)
        added = sum(j2 - j1 for t, i1, i2, j1, j2 in sm.get_opcodes() if t in ('insert', 'replace'))
        removed = sum(i2 - i1 for t, i1, i2, j1, j2 in sm.get_opcodes() if t in ('delete', 'replace'))
        d['lines_added'], d['lines_removed'] = added, removed
        first = next(((la[i1:i2][:1], lb[j1:j2][:1]) for t, i1, i2, j1, j2 in sm.get_opcodes() if t != 'equal'), None)
        if first:
            d['first_change'] = {'before': (first[0][0] if first[0] else '')[:160], 'after': (first[1][0] if first[1] else '')[:160]}
    for k in set(a['fields']) | set(b['fields']):
        if k in ('date_in_name', 'version_in_name', 'year_in_name', 'name_has_special_chars', 'copy_marker', 'pages', 'meta_title', 'pdf_title', 'office_title', 'office_revision'):
            va, vb = (a['fields'].get(k) or {}).get('value'), (b['fields'].get(k) or {}).get('value')
            if va != vb and (va or vb):
                d.setdefault('fields_changed', {})[k] = [va, vb]
    return d


# ============================================================================ start: inventory + fields + analysis
COLMAP = [('title', r'^(title|标题|题名|名称|document title|doc_title)$'), ('author', r'author|creator|作者|负责人|owner|提交人|contributor'),
          ('year', r'^(year|年份|年度|yr)$'), ('date', r'date|日期|时间|created|modified|updated'), ('project', r'project|项目|课题|grant|基金'),
          ('doi', r'^doi$'), ('instrument', r'instrument|仪器|设备|device|model|型号|machine'), ('type', r'^(type|类型|category|类别|data_?type|数据类型|kind|doc_?type)$'),
          ('version', r'^(version|版本|ver|rev)$'), ('access', r'access|权限|密级|permission|confidential|visibility'), ('retention', r'retention|保存期限|保留|期限'),
          ('description', r'description|摘要|说明|note|备注|comment|remark'), ('keywords', r'keyword|关键词|tag|标签'), ('source', r'^(source|来源|origin|provenance)$'),
          ('sample', r'sample|样品|specimen'), ('language', r'language|语言'), ('license', r'license|许可|版权')]


NEWER_COL = re.compile(r'^(supersedes|replaces|previous(_?version)?|prev|older?(_?version)?|predecessor|替代|取代|上一版|旧版本?)$', re.I)
OLDER_COL = re.compile(r'^(superseded_?by|replaced_?by|newer?(_?version)?|next(_?version)?|successor|被替代|新版本?)$', re.I)


def row_claims(r, ptr, ids, lookup):
    """version statements of one table row: supersedes / superseded_by / duplicate_of / status columns and free-text notes"""
    out, vals = [], lambda v: [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, (str, int))]
    txt = '; '.join(f'{k}={v}' for k, v in r.items() if isinstance(v, (str, int)))[:300]
    for c, v in r.items():
        other = set().union(*[lookup.exact(x) for x in vals(v)]) if vals(v) else set()
        if ids and other and other != ids:
            if NEWER_COL.match(c):
                out.append({'kind': 'newer', 'newer': sorted(ids), 'older': sorted(other - ids), 'at': ptr, 'text': txt})
            elif OLDER_COL.match(c):
                out.append({'kind': 'newer', 'newer': sorted(other - ids), 'older': sorted(ids), 'at': ptr, 'text': txt})
            elif re.match(r'^(duplicate_?of|copy_?of|same_?as|重复于)$', c, re.I):
                out.append({'kind': 'same', 'files': sorted(ids | other), 'at': ptr, 'text': txt})
        if ids and isinstance(v, str) and re.search(r'^(status|state|状态)$', c, re.I):
            kind = 'deprecated' if MARK_DEPRECATED.search(v) else 'damaged' if MARK_DAMAGED.search(v) else 'current' if MARK_CURRENT.search(v) else None
            if kind:
                out.append({'kind': kind, 'files': sorted(ids), 'at': ptr, 'text': txt})
        elif isinstance(v, str) and re.search(r'note|comment|remark|change|description|statement|text|说明|备注|变更', c, re.I):
            out += [x for x in line_claims(v, ptr, lookup) if x['kind'] in ('newer', 'same', 'rename', 'current', 'deprecated', 'damaged')]
    return out


def colname(c):
    for k, rx in COLMAP:
        if re.search(rx, c.strip(), re.I):
            return k
    return re.sub(r'\W+', '_', c.strip().lower())[:30] or 'col'


def load_case(a):
    cp = Path(a.case)
    case = json.loads(cp.read_text(encoding='utf-8')) if cp.exists() else {}
    tp = Path(a.task) if a.task else cp.parent / 'task.md'
    task = tp.read_text(encoding='utf-8', errors='replace') if tp.exists() else ''
    return case, task, cp, tp


def start(a):
    case, task, cp, tp = load_case(a)
    if not cp.exists():
        raise SystemExit(f'找不到案例文件 {cp}：用 --case 指定绝对路径')
    root = materials_root(cp, a.materials)
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    paths, missing = list_materials(case, root, cp, tp)
    items = []
    for p in paths:
        it = inventory_one(p, root)
        it['_abs'] = str(p)
        items.append(it)
    have = {str(p) for p in paths}
    unlisted = [p for p in list_materials({}, cp.parent if not a.materials else root, cp, tp)[0] if str(p) not in have and not os.path.islink(p)]
    need = {h for _, _, rows in [x for x in rp.records(case) if x[0] == 'rows'] for _, r in rows for h in [rp.hash_of(r)] if h} - {i.get('sha256') for i in items}
    extra = []                                       # files in the input folder the case does not list: reported; used only when they hold content the case asks for
    for p in unlisted[:2000]:
        it = inventory_one(p, root)
        if it.get('sha256') in need or len(unlisted) <= 40:
            it['_abs'], it['not_listed_in_case'] = str(p), True
            items.append(it)
        else:
            extra.append(it['path'])
    for kind, key, rows in rp.records(case):         # text given inside case.json becomes a file of its own in the work folder
        for ptr, *r in rows if kind == 'rows' and not rp.SEARCH_KEY.search(key) and not rp.OPS_KEY.search(key) else []:
            r = r[0]
            body = next((v for k, v in r.items() if rp.TEXT_COL.match(str(k)) and isinstance(v, str) and len(v) > 20), None)
            name = rp.path_of(r) or (f'{rp.id_of(r)}.md' if rp.id_of(r) else None)
            if body and name and safe_member(name) and not rp.at_path(items, name):
                f = work / 'from_case_json' / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(body, encoding='utf-8')
                it = inventory_one(f, work / 'from_case_json')
                it['_abs'], it['written_from'] = str(f), f'case.json {ptr}'
                items.append(it)
                r.setdefault('path', name)
    # archives are listed and unpacked into the work folder; members become items of their own (pointer archive!/member)
    for it in list(items):
        if it.get('type') in ('zip', 'tar', 'gzip') and it['status'] == 'ok':
            dest = work / 'expanded' / re.sub(r'[^\w.-]+', '_', it['path'])
            try:
                done, refused = expand_archive(Path(it['_abs']), it['type'], dest)
            except Exception as e:
                it['problems'].append(f'archive cannot be unpacked: {type(e).__name__}: {str(e)[:120]}')
                continue
            it['expanded_to'] = str(dest)
            if refused:
                it['problems'].append(f'{len(refused)} member(s) refused (unsafe path): {refused[:5]}')
            for mname in done:
                mp = dest / mname
                sub = inventory_one(mp, dest)
                sub['path'] = f'{it["path"]}!/{norm_name(mname)}'
                sub['expanded_from'] = it['path']
                sub['_abs'] = str(mp)
                items.append(sub)
    for i, it in enumerate(items, 1):
        it['id'] = f'F{i:03d}'
    for it in items:
        if it['status'] != 'ok':
            it['fields'] = name_fields(it['path'])
            continue
        fields, text = extract(Path(it['_abs']), it, root)
        it['fields'] = fields
        if text:
            it['_text'] = text[:200000]
            it['text_hash'] = hashlib.sha256(text_norm(text).encode()).hexdigest() if len(text_norm(text)) > 40 else None
        it['category'] = guess_category(it['path'], it.get('type'))
    by_id = {it['id']: it for it in items}
    lookup = Lookup(items)
    claims0 = []
    # companion tables: metadata rows, aliases, existing index/catalog
    tables, aliases, index_rows, meta_conflicts, registry, index_raw = [], [], [], [], {}, []
    ops, ops_files = rp.find_ops(case, items, lambda p: read_text(p)[0], work / 'work_order.json')
    sources, maps, sentences = [], [], []           # (where, rows with pointers, file id or None)
    for it in items:
        if it['status'] != 'ok' or it['id'] in ops_files or it.get('type') not in ('csv', 'tsv', 'xlsx', 'json', 'jsonl', 'text'):
            continue
        if it['type'] == 'json':
            try:
                data = json.loads(read_text(Path(it['_abs']))[0].lstrip('\ufeff'))
            except Exception:
                continue
            for kind, key, rows in rp.records({Path(it['name']).stem: data} if isinstance(data, list) else data, key=Path(it['name']).stem, depth=0 if isinstance(data, list) else 1):
                (sources if kind == 'rows' else maps if kind == 'map' else sentences).append((it['path'], [(f'{it["path"]} {p}', *x) for p, *x in rows], it['id'], key))
            continue
        rows = table_rows(Path(it['_abs']), it['type'])
        if rows:
            sources.append((it['path'], [(f'{it["path"]} row {n}', r) for n, r in enumerate(rows, 2)], it['id'], Path(it['name']).stem))
    for kind, key, rows in rp.records(case):
        if kind == 'rows' and (rp.SEARCH_KEY.search(key) or rp.OPS_KEY.search(key)):
            continue                                # questions and the work order are read separately
        (sources if kind == 'rows' else maps if kind == 'map' else sentences).append(('case.json', [(f'case.json {p}', *x) for p, *x in rows], None, key))
    text_val = lambda v: v if isinstance(v, str) else '; '.join(map(str, v)) if isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v) else json.dumps(v, ensure_ascii=False)
    sources.sort(key=lambda x: (not any(rp.path_of(r) for _, r in x[1]), x[2] is not None))     # rows with a path first: they define the document ids
    declared = {x for w, rows, src, _ in sources if src is None for _, r in rows for x in (rp.id_of(r), rp.norm_path(rp.path_of(r))) if x}
    about, old_index = {}, set()                    # one file, one verdict per table; a data file that only looks like a register is data
    for n, (w, rows, src, key) in enumerate(sources):
        about[n] = src is None or rp.about_library(rows, f'{key} {Path(w).name}', items, declared, lookup.exact)
    live = any(about[n] and src and rp.INDEX_NAME.search(f'{key} {Path(w).name}') and not rp.BACKUP.search(w) for n, (w, rows, src, key) in enumerate(sources))
    for n, (where, rows, src_id, key) in enumerate(sources):
        if about[n] and src_id and live and rp.BACKUP.search(where) and rp.INDEX_NAME.search(f'{key} {Path(where).name}'):
            old_index.add(src_id)                   # an old copy of the index in a backup folder records old hashes
            continue
        if not about[n]:
            continue
        cols = list(dict.fromkeys(c for _, r in rows for c in r))
        idcol = [c for c in cols if rp.ID_COL.match(str(c).strip())]
        fcols = [c for c in cols if FILE_COL.match(c.strip())] or [c for c in cols if re.search(r'file|path|文件', c, re.I) or (src_id and re.search(r'name|名', c, re.I))]
        fcols.sort(key=lambda c: not rp.PATH_COL.match(c.strip()))
        acol = [c for c in cols if ALIAS_COL.search(c) and c not in fcols[:1]]
        ccol = [c for c in cols if CANON_COL.search(c) and c not in fcols[:1]]
        hcol = [c for c in cols if HASH_COL.search(c)]
        if not fcols and not (acol and ccol) and not idcol:
            continue
        roles, matched = set(), 0
        is_index = bool(fcols and src_id and (hcol or rp.INDEX_NAME.search(key) or rp.INDEX_NAME.search(where)))
        for ptr, r in rows:
            ids, rid = set(), None
            if fcols and (idcol or is_index):
                rid = rp.register(registry, r, ptr, where, is_index)
            for c in fcols + acol + ccol + idcol:
                for v in (r.get(c) if isinstance(r.get(c), list) else [r.get(c)]):
                    if isinstance(v, (str, int)):
                        ids |= lookup.exact(v)
                        if c in fcols[:1] and ids:
                            break
                if c in fcols[:1] and ids:
                    break                           # the path decides; other names only when it finds nothing
            h = rp.hash_of(r)
            if h:                                   # the recorded hash is the strongest identity
                same = {i['id'] for i in items if i.get('sha256') == h}
                ids = (ids & same) or same or ids
            names = []
            for c in fcols + acol + ccol + idcol:
                names += [str(v).strip() for v in (r.get(c) if isinstance(r.get(c), list) else [r.get(c)]) if isinstance(v, (str, int)) and str(v).strip()]
            if is_index:
                roles.add('index')
                index_rows.append({'listed_path': str(r.get(fcols[0]) or '').strip(), 'hash': h or '', 'hash_col': hcol[0] if hcol else 'sha256',
                                   'at': ptr, 'row': {k: v for k, v in r.items() if v not in (None, '')}})
                index_raw.append(r)
            if ids:
                for nm in names:
                    lookup.add(nm, ids)
                    lookup.add(Path(nm).stem, ids)
            real = [str(v).strip() for c in acol if c not in idcol for v in (r.get(c) if isinstance(r.get(c), list) else [r.get(c)]) if v not in (None, '') and str(v).strip()]
            if real and len(set(names)) >= 2:
                roles.add('aliases')
                aliases.append({'names': real, 'files': sorted(ids), 'at': ptr, 'doc_id': rid or (rp.id_of(r) if rp.id_of(r) in registry else None)})
            claims0.extend(row_claims(r, ptr, ids, lookup))
            if not ids:
                continue
            matched += 1
            noted = any(NEWER_COL.match(str(c)) or OLDER_COL.match(str(c)) for c in r) and not (fcols and rp.path_of(r))
            for c, v in r.items():
                if c in fcols + idcol or v in (None, '', []) or HASH_COL.search(c) or rp.TEXT_COL.match(c):
                    continue
                if noted and colname(c) in ('date', 'description', 'source', 'version'):
                    continue                        # the date and text of a version note describe the note, not the document
                k, v = 'meta_' + colname(c), text_val(v)
                for fid in ids:
                    prev = by_id[fid]['fields'].get(k)
                    if prev and str(prev['value']) != str(v):
                        meta_conflicts.append({'file': fid, 'field': k, 'values': [prev['value'], v], 'at': [prev['source'] + ' ' + str(prev.get('pointer', '')), ptr]})
                        if src_id is None or rp.INDEX_NAME.search(where):
                            continue                # the first statement stays; both are reported
                    by_id[fid]['fields'][k] = F(v.strip(), where, f'{ptr.split(" ", 1)[1] if " " in ptr else ptr} column "{c}"')
        if matched:
            roles.add('metadata')
        if roles:
            tables.append({'file': where if src_id else f'case.json {key}', 'id': src_id, 'rows': len(rows), 'columns': cols, 'rows_matched_to_files': matched, 'roles': sorted(roles)})
    for where, rows, src_id, key in maps:            # {"alias": "document"} or {"document": ["alias", ...]}
        if src_id and not any(x in registry or lookup.exact(x) for _, k, v in rows for x in [k] + [str(y) for y in (v if isinstance(v, list) else [v])]):
            continue
        for ptr, k, v in rows:
            vs = [str(x) for x in (v if isinstance(v, list) else [v])]
            doc = next((x for x in [k] + vs if x in registry), None)
            ids = lookup.exact(doc) if doc else set().union(*[lookup.exact(x) for x in [k] + vs])
            names = [x for x in [k] + vs if x != doc]
            for nm in names:
                lookup.add(nm, ids)
            aliases.append({'names': names, 'files': sorted(ids), 'at': ptr, 'doc_id': doc})
        tables.append({'file': where if src_id else f'case.json {key}', 'id': src_id, 'rows': len(rows), 'columns': ['alias', 'document'], 'rows_matched_to_files': sum(1 for x in aliases if x['files']), 'roles': ['aliases']})
    for where, rows, src_id, key in sentences:       # notes written as plain sentences
        if not rp.SEARCH_KEY.search(key) and not rp.OPS_KEY.search(key):
            for ptr, t in rows:
                claims0.extend(line_claims(t, ptr, lookup, src_id))
    claims = unique_claims(claims0 + parse_notes(items, lookup, by_id, root))
    st = {'tool': f'rfl {VERSION}', 'started': NOW(), 'case_path': str(cp), 'task_path': str(tp), 'root': str(root),
          'case_id': case.get('case_id') or case.get('id'), 'contract': rp.contract_fields(case.get('output_contract') or {}),
          'items': items, 'missing_materials': missing, 'unlisted_files': extra, 'tables': tables, 'aliases': aliases, 'claims': claims,
          'index_rows': index_rows, 'meta_conflicts': meta_conflicts, 'questions': find_questions(case, task, items, root),
          'rules': find_rules(case, task), 'changes': [{'at': NOW(), 'what': 'start: inventory, fields, analysis'}]}
    by_path = lambda a: next((k for k, r in registry.items() if r.get('file') in a['files']), None)
    st['registry'], st['index_raw'] = registry, index_raw
    st['ops'], st['ops_files'], st['old_index_files'] = ops, ops_files, sorted(old_index)
    words = task + json.dumps({k: v for k, v in case.items() if k != 'output_contract'}, ensure_ascii=False)[:20000]
    st['lang'] = 'zh' if len(re.findall(r'[\u4e00-\u9fff]', words)) > 0.08 * len(words) else 'en'      # notes in the result follow the language of the case
    rp.resolve(st)
    by_id.update({i['id']: i for i in items})
    for r in registry.values():
        w, f = by_id.get(r.get('wrong_file')), by_id.get(r.get('file'))
        if w and f and w is not f:
            for k in [k for k, v in w['fields'].items() if k.startswith('meta_') and any(str(v.get('pointer', '')).startswith(at.split(' ', 1)[-1]) for at in r['rows'])]:
                f['fields'].setdefault(k, w['fields'].pop(k))
    rp.own_rows_first(st, by_id, colname, F)
    for r in registry.values():                     # a displaced file is not the current version, whatever its date says
        if r.get('wrong_file'):
            at = f'hash check of {r["id"]}, recorded hash at {r["hashes"][0]["at"]}' if r.get('hashes') else f'check of {r["id"]}'
            st['claims'].append({'kind': 'displaced', 'files': [r['wrong_file']], 'at': at, 'by': 'hash', 'text': r['evidence'][:300]})
            if r['wrong_file'] != r['file']:
                st['claims'].append({'kind': 'newer', 'newer': [r['file']], 'older': [r['wrong_file']], 'at': at, 'by': 'hash', 'text': 'displaced content, replaced by the copy with the recorded hash'})
        for f in r.get('rejected') or []:
            at = f'hash check of {r["id"]}, recorded hash at {r["hashes"][0]["at"]}'
            st['claims'] += [{'kind': 'displaced', 'files': [f], 'at': at, 'by': 'hash', 'text': f'{by_id[f]["path"]} has the name of {r["id"]} but not its recorded hash'},
                             {'kind': 'newer', 'newer': [r['file']], 'older': [f], 'at': at, 'by': 'hash', 'text': 'same name, not the recorded content'}]
    st['alias_map'] = [{'alias': n, 'doc_id': x.get('doc_id') or by_path(x), 'file': by_id[x['files'][0]]['path'] if x['files'] else None, 'at': x['at']} for x in aliases for n in x['names']]
    st['reconcile'] = reconcile(st)
    rp.plan_ops(st, lookup.exact, colname, F)
    st['docs'] = analyse(st)
    choose_fields(st)
    st.setdefault('plan', default_plan(st))
    if rp.repair_mode(st, case, task):
        t, role = rp.targets(st)
        st['plan'].update(template='(every document keeps its own path in the library)', template_from='repair of an existing library: paths from the case / its index', targets=t, target_roles=role)
    save(a, st)
    build_result(a, st)
    digest(st)


def reconcile(st):
    """an existing index/catalog (rows with path + hash) against the files actually present: ok, changed, moved/renamed,
    missing, recoverable from another copy, and files the index does not know"""
    rows = st.get('index_rows') or []
    if not rows:
        return None
    items = [it for it in st['items'] if it.get('sha256')]
    byhash = defaultdict(list)
    md5 = {}
    for it in items:
        byhash[it['sha256']].append(it)
    out, listed = [], set()
    for r in rows:
        h = r['hash']
        algo = 'md5' if re.search(r'md5', r['hash_col'], re.I) or len(h) == 32 else 'sha1' if len(h) == 40 else 'sha256'
        if algo != 'sha256':
            for it in items:
                if it['id'] not in md5:
                    md5[it['id']] = {'md5': hashlib.md5(Path(it['_abs']).read_bytes()).hexdigest(), 'sha1': hashlib.sha1(Path(it['_abs']).read_bytes()).hexdigest()}
            hits = [it for it in items if md5[it['id']][algo] == h]
        else:
            hits = byhash.get(h, [])
        lp = r['listed_path']
        at_path = rp.at_path(items, lp) if '/' in lp.strip('./') else [it for it in items if it['name'] == lp]
        for it in at_path + hits:
            listed.add(it['id'])
        if at_path and any(it in hits for it in at_path):
            state, detail = 'ok', 'present, hash matches'
        elif at_path and not h:
            state, detail = 'ok_no_recorded_hash', 'present; the index records no hash'
        elif at_path and hits:
            state, detail = 'changed_recoverable', f'file at the listed path differs; the listed content exists as {", ".join(i["path"] for i in hits)}'
        elif at_path:
            state, detail = 'changed', f'file at the listed path has a different hash ({at_path[0].get("sha256", "?")[:12]}…); no copy with the listed hash'
        elif hits:
            state, detail = 'moved_or_renamed', f'listed path missing; same content found at {", ".join(i["path"] for i in hits)}'
        elif not h:
            state, detail = 'no_hash_in_index', 'listed path missing and the index gives no hash'
        else:
            state, detail = 'missing', 'listed path missing and no file has the listed hash'
        out.append({'listed': lp, 'algo': algo, 'state': state, 'detail': detail, 'at': r['at'], 'found_as': [i['id'] for i in hits]})
    unindexed = [it['id'] for it in items if it['id'] not in listed and not any(t['id'] == it['id'] for t in st.get('tables', []))]
    return {'rows': out, 'states': dict(Counter(x['state'] for x in out)), 'files_not_in_index': unindexed}


PRIORITY = {  # where a field's value is taken from, best first (a curated table beats embedded metadata beats the name)
    'title': ['meta_title', 'office_title', 'xmp_title', 'pdf_title', 'text_title', 'heading', 'first_text_line'],
    'author': ['meta_author', 'office_creator', 'xmp_creator', 'pdf_author', 'text_author'],
    'year': ['meta_year', 'meta_date', 'date_in_name', 'year_in_name', 'office_created', 'pdf_creationdate', 'exif_datetime', 'date_in_text'],
    'date': ['meta_date', 'date_in_name', 'office_modified', 'pdf_moddate', 'office_created', 'pdf_creationdate', 'exif_datetime', 'date_in_text'],
    'project': ['meta_project', 'batch_project', 'project_code_in_name'],
    'doi': ['meta_doi', 'doi', 'xmp_doi'],
    'version': ['meta_version', 'version_in_name', 'office_revision'],
    'type': ['meta_type'],
    'instrument': ['meta_instrument'],
    'access': ['meta_access'],
}


def year_of(v):
    if v is None:
        return None
    m = re.search(r'(19|20)\d{2}', str(v).replace('D:', ''))
    return int(m.group(0)) if m else None


def batch_project(st):
    case = json.loads(Path(st['case_path']).read_text(encoding='utf-8')) if Path(st['case_path']).exists() else {}
    task = (Path(st['task_path']).read_text(encoding='utf-8', errors='ignore') if st.get('task_path') and Path(st['task_path']).exists() else '')
    txt = json.dumps({k: v for k, v in case.items() if k not in ('materials', 'output_contract')}, ensure_ascii=False) + task
    named = set(PROJECT_RX.findall(txt))
    in_tables = {str(it['fields']['meta_project']['value']) for it in st['items'] if it.get('fields', {}).get('meta_project')}
    cands = (named & in_tables) or (named if len(named) == 1 else set()) or (in_tables if len(in_tables) == 1 else set())
    return sorted(cands)[0] if len(cands) == 1 else None


def choose_fields(st):
    bp = batch_project(st)
    for it in st['items']:
        if bp and it.get('fields') is not None and not it['fields'].get('meta_project'):
            it['fields']['batch_project'] = F(bp, 'case.json / task.md', how='the whole batch belongs to the one project the case names')
        chosen, missing = {}, []
        for f, keys in PRIORITY.items():
            cands = [(k, it.get('fields', {}).get(k)) for k in keys if it.get('fields', {}).get(k) and it['fields'][k].get('value') not in (None, '', [])]
            if not cands:
                missing.append(f)
                continue
            k, v = cands[0]
            val = year_of(v['value']) if f == 'year' else v['value']
            if val in (None, ''):
                missing.append(f)
                continue
            alts = {str(year_of(c[1]['value']) if f == 'year' else c[1]['value']) for c in cands}
            chosen[f] = {'value': val, 'from': f'{v["source"]} · {v.get("pointer") or v.get("how") or k}', 'field_key': k}
            if len(alts) > 1 and f in ('year', 'title', 'author', 'doi', 'project', 'version'):
                chosen[f]['other_values'] = [{'value': year_of(c[1]['value']) if f == 'year' else c[1]['value'], 'from': f'{c[1]["source"]} · {c[1].get("pointer") or c[1].get("how") or c[0]}'} for c in cands[1:]
                                             if str(year_of(c[1]['value']) if f == 'year' else c[1]['value']) != str(val)][:3]
        chosen['category'] = {'value': it.get('fields', {}).get('meta_type', {}).get('value') or it.get('category') or 'other',
                              'from': 'metadata table' if it.get('fields', {}).get('meta_type') else 'rule on name/path/type (guess)'}
        it['chosen'], it['missing_fields'] = chosen, missing


def default_plan(st):
    r = st.get('rules') or {}
    layout = r.get('layout', {}).get('value')
    return {'template': layout if isinstance(layout, str) and '{' in layout else '{category}/{doc}/{name}',
            'template_from': r.get('layout', {}).get('from') or 'default (no layout rule found in the case)',
            'old_versions': 'subfolder', 'old_versions_dir': '_versions', 'duplicates': 'record_only', 'expand_archives': True,
            'name_rule': 'keep', 'retention': (r.get('retention') or {}).get('value'), 'access': (r.get('access') or {}).get('value'),
            'overrides': {}, 'doc_names': {}}


def save(a, st):
    Path(a.work).mkdir(parents=True, exist_ok=True)
    (Path(a.work) / 'state.json').write_text(json.dumps(st, ensure_ascii=False, indent=1, default=str), encoding='utf-8')


def load(a):
    p = Path(a.work) / 'state.json'
    if not p.exists():
        raise SystemExit('先运行 start')
    return json.loads(p.read_text(encoding='utf-8'))


def digest(st):
    items = st['items']
    ok = [i for i in items if i['status'] == 'ok']
    print(f'案例 {st["case_id"]}：输入根目录 {st["root"]}；文件 {len(items)}（可读 {len(ok)}，' + '，'.join(f'{k} {v}' for k, v in Counter(i['status'] for i in items).items() if k != 'ok') + '）')
    if st['missing_materials']:
        print(f'  案例列出但找不到：{st["missing_materials"]}')
    print('  类型：' + '，'.join(f'{k} {v}' for k, v in Counter(i.get('type') for i in ok).most_common()))
    probs = [(i['path'], p) for i in items for p in i['problems']]
    if probs:
        print(f'  问题 {len(probs)}：' + '；'.join(f'{p} — {q}' for p, q in probs[:12]))
    print(f'  伴随表格 {len(st["tables"])}：' + '；'.join(f'{t["file"]}（{"/".join(t["roles"])}，{t["rows_matched_to_files"]}/{t["rows"]} 行对上文件）' for t in st['tables']))
    print(f'  说明/日志里的版本陈述 {len(st["claims"])} 条：' + '，'.join(f'{k} {v}' for k, v in Counter(c['kind'] for c in st['claims']).items()))
    dups = sum(len(d['duplicates']) for d in st['docs'])
    multi = [d for d in st['docs'] if len(d['versions']) > 1]
    print(f'  文档（按内容归并）{len(st["docs"])} 个；完全相同的副本组 {dups}；多版本文档 {len(multi)}')
    for d in multi[:12]:
        by = {i['id']: i for i in items}
        print(f'   {d["doc_id"]} {d["label"][:50]}：' + ' → '.join(by[v['representative']]['name'] + ('★' if v['representative'] == d['current'] else '') + (f'({v["role"]})' if v['role'] in ('deprecated', 'damaged', 'displaced') else '') for v in d['versions'])
              + f'；当前版依据：{d["current_how"]}' + (f'；冲突：{d["conflicts"]}' if d['conflicts'] else ''))
    if st.get('reconcile'):
        print(f'  旧索引核对：{st["reconcile"]["states"]}；不在索引里的文件 {len(st["reconcile"]["files_not_in_index"])}')
    reg = st.get('registry') or {}
    if reg:
        print(f'  案例登记的文档 {len(reg)} 份：' + '，'.join(f'{k} {v}' for k, v in Counter(r['state'] for r in reg.values()).items()))
        for r in reg.values():
            if r['state'] not in ('ok', 'ok_no_recorded_hash'):
                print(f'   {r["id"]} {r["path"]}：{r["state"]}（{r["evidence"]}）')
    if st.get('ops'):
        print(f'  工单 {len(st["ops"])} 条：' + '；'.join(f'{o["op_id"]} {o["kind"]} {o.get("target") or ""}' for o in st['ops']))
    if st['meta_conflicts']:
        print(f'  元数据冲突 {len(st["meta_conflicts"])} 条（同一字段两个值）')
    miss = Counter(f for i in ok for f in i.get('missing_fields', []))
    print('  字段缺失（文件数）：' + '，'.join(f'{k} {v}' for k, v in miss.most_common()))
    print(f'  规则：{json.dumps(st["rules"], ensure_ascii=False)[:400] or "无"}')
    print(f'  目录模板：{st["plan"]["template"]}（{st["plan"]["template_from"]}）')
    if st['questions']:
        print(f'  检索/问题 {len(st["questions"])} 条：' + '；'.join(q['question'][:80] for q in st['questions'][:8]))
    print(f'  合同字段：{list(st["contract"])}')
    if not QA_MODE:
        print(f'下一步：核对规则与模板（必要时写 /app/work/plan.json 再 ingest --plan），然后 ingest（或一步到位：auto）')


# ============================================================================ ingest: copy by template, verify, log, recovery
def slug(s, keep_case=True):
    s = unicodedata.normalize('NFC', str(s)).strip()
    s = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', '_', s)
    s = re.sub(r'\s+', '_', s)
    s = re.sub(r'_+', '_', s).strip('._') or 'unnamed'
    return s if keep_case else s.lower()


def target_for(st, it, doc, ver, plan):
    cur_it = next(i for i in st['items'] if i['id'] == doc['current'])
    if it['id'] != cur_it['id'] and plan.get('versions_follow_current', True):
        # every version of one document lives in the current version's folder: directory from the current, file name its own
        cur_ver = next(v for v in doc['versions'] if cur_it['id'] in v['files'])
        cur_path, miss = target_for(st, cur_it, doc, cur_ver, plan)
        name = it['name'] if plan.get('name_rule', 'keep') == 'keep' else slug(Path(it['name']).stem, False) + it['ext']
        p = Path(cur_path).parent / slug(name)
        tag = f'__v{ver["order"]}' + ('_' + ver['role'].split()[0] if ver['role'] in ('deprecated', 'damaged', 'displaced') else '')
        if ver['role'] != 'current' and doc['current'] not in ver['files']:
            if plan.get('old_versions') == 'subfolder':
                p = p.parent / plan.get('old_versions_dir', '_versions') / (p.stem + tag + p.suffix)
            elif plan.get('old_versions') == 'suffix':
                p = p.parent / (p.stem + tag + p.suffix)
        return str(p), miss
    ch = it.get('chosen', {})
    docname = plan.get('doc_names', {}).get(doc['doc_id']) or core_stem(cur_it['name']) or doc['label']
    name = it['name'] if plan.get('name_rule', 'keep') == 'keep' else slug(Path(it['name']).stem, False) + it['ext']
    vals = {'category': ch.get('category', {}).get('value'), 'doc': docname, 'doc_id': doc['doc_id'], 'name': name, 'stem': Path(name).stem,
            'ext': it['ext'].lstrip('.') or 'noext', 'year': ch.get('year', {}).get('value'), 'project': ch.get('project', {}).get('value'),
            'author': (str(ch.get('author', {}).get('value') or '').split(',')[0].split(';')[0].split()[-1:] or [None])[0],
            'version': f'v{ver["order"]}', 'type': it.get('type'), 'date': ch.get('date', {}).get('value'), 'instrument': ch.get('instrument', {}).get('value')}
    for k, v in (plan.get('overrides', {}).get(it['id']) or {}).items():
        vals[k] = v
    used_missing = []

    def sub(m):
        k = m.group(1)
        v = vals.get(k)
        if v in (None, ''):
            used_missing.append(k)
            return f'unknown-{k}'
        return slug(v)
    rel = re.sub(r'\{(\w+)\}', sub, plan['template'])
    if '{name}' not in plan['template'] and '{stem}' not in plan['template'] and not Path(rel).suffix:
        rel = rel.rstrip('/') + '/' + slug(name)
    p = Path(rel)
    if ver['role'] != 'current' and doc['current'] not in ver['files']:
        tag = f'__v{ver["order"]}' + ('_' + ver['role'].split()[0] if ver['role'] in ('deprecated', 'damaged', 'displaced') else '')
        if plan.get('old_versions') == 'subfolder':
            p = p.parent / plan.get('old_versions_dir', '_versions') / (p.stem + tag + p.suffix)
        elif plan.get('old_versions') == 'suffix':
            p = p.parent / (p.stem + tag + p.suffix)
    return str(p), used_missing


def log_op(out, op):
    op = {'at': NOW(), **op}
    with open(Path(out) / 'ops.jsonl', 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(op, ensure_ascii=False) + '\n')
    return op


def fixed_mode(plan):
    return bool(plan.get('targets'))


def ingest(a):
    st = load(a)
    plan = dict(st['plan'])
    if a.plan:
        own = json.loads(Path(a.plan).read_text(encoding='utf-8'))
        if 'template' in own and 'targets' not in own:
            plan.pop('targets', None)
        plan.update(own)
        plan['template_from'] = plan.get('template_from') if 'template_from' in json.loads(Path(a.plan).read_text(encoding='utf-8')) else f'{a.plan}'
    if a.template:
        plan.pop('targets', None)
        plan['template'], plan['template_from'] = a.template, 'ingest --template'
    for k in ('old_versions', 'duplicates'):
        if getattr(a, k, None):
            plan[k] = getattr(a, k)
    out = Path(a.out)
    lib = out / 'library'
    prev = (st.get('ingest') or {})
    if prev.get('rows') and json.dumps(prev.get('plan'), sort_keys=True) != json.dumps(plan, sort_keys=True):
        # a new plan: take back what the previous ingest copied (only files this tool wrote, hash-checked), then copy again
        removed = 0
        for r in prev['rows']:
            if r.get('action') == 'copied' and r.get('target'):
                f = lib / r['target']
                if f.exists() and sha256(f) == r.get('sha256_source'):
                    f.unlink()
                    removed += 1
        for dp, dn, fn in sorted(os.walk(lib), reverse=True):
            if not dn and not fn and Path(dp) != lib:
                os.rmdir(dp)
        log_op(out, {'op': 'undo_previous_ingest', 'removed': removed, 'reason': 'plan changed', 'old_template': prev['plan'].get('template'), 'new_template': plan.get('template')})
        st['changes'].append({'at': NOW(), 'what': f'plan changed: removed {removed} files of the previous ingest before re-ingesting'})
        print(f'计划变了：先撤回上次入库的 {removed} 个文件（只删本工具写的、哈希一致的），再按新计划入库')
    st['plan'] = plan
    lib.mkdir(parents=True, exist_ok=True)
    by = {i['id']: i for i in st['items']}
    total = sum(i.get('size', 0) for i in st['items'] if i['status'] == 'ok')
    free = shutil.disk_usage(out).free
    rows, done_targets = [], {}
    ops = []
    if free < total * 1.1:
        ops.append(log_op(out, {'op': 'abort', 'reason': f'not enough space: need ~{total} bytes, free {free}'}))
        st['ingest'] = {'aborted': f'not enough space: need ~{total} bytes, free {free}', 'rows': []}
        save(a, st)
        build_result(a, st)
        print(st['ingest']['aborted'])
        return
    vinfo = {}
    for d in st['docs']:
        for v in d['versions']:
            for f in v['files']:
                vinfo[f] = (d, v)
    for it in st['items']:
        row = {'id': it['id'], 'source': it['path'], 'size': it.get('size'), 'type': it.get('type'), 'sha256_source': it.get('sha256'), 'mtime': it.get('mtime'), 'mode': it.get('mode')}
        if it['status'] != 'ok':
            row.update(action='skipped', reason='; '.join(it['problems']) or it['status'], status=it['status'])
            ops.append(log_op(out, {'op': 'skip', 'file': it['path'], 'reason': row['reason']}))
            rows.append(row)
            continue
        if it.get('type') in ('zip', 'tar', 'gzip') and it.get('expanded_to') and plan.get('expand_archives', True):
            row['note'] = 'archive: members ingested one by one (see rows with source "' + it['path'] + '!/…"); the archive itself is kept too'
        d, v = vinfo[it['id']]
        fixed = plan.get('targets') or {}
        keep = next((f for f in v['files'] if f in fixed), None) if fixed else None
        row['role_in_case'] = (plan.get('target_roles') or {}).get(it['id'])
        row.update(doc_id=d['doc_id'], version_order=v['order'], version_role=v['role'], current=(d['current'] in v['files']))
        if it['id'] != (keep or v['representative']) and it['id'] not in fixed:      # a registered document is delivered at its own path even when another one has the same content
            rep = by[keep or v['representative']]
            row.update(action='not_copied_duplicate' if plan.get('duplicates') == 'record_only' else 'copied_duplicate', duplicate_of=rep['id'],
                       reason=f'same sha256 as {rep["path"]}')
            if plan.get('duplicates') != 'record_only':
                tgt, _ = target_for(st, it, d, v, plan)
                tgt = str(Path(tgt).parent / '_duplicates' / Path(tgt).name)
                row.update(_tgt=tgt)
            else:
                ops.append(log_op(out, {'op': 'dedupe', 'file': it['path'], 'kept': rep['path'], 'sha256': it['sha256']}))
                rows.append(row)
                continue
        tgt, miss = row.pop('_tgt', None) or fixed.get(it['id']) or target_for(st, it, d, v, plan), []
        if isinstance(tgt, tuple):
            tgt, miss = tgt
        if miss:
            row['template_fields_missing'] = miss
        base, n = tgt, 2
        while tgt in done_targets and done_targets[tgt] != it['sha256']:
            p = Path(base)
            tgt = str(p.parent / f'{p.stem}__{n}{p.suffix}')
            n += 1
        if tgt != base:
            row['conflict'] = f'target name {base} already taken by different content in this run: stored as {tgt}'
            ops.append(log_op(out, {'op': 'conflict', 'file': it['path'], 'wanted': base, 'stored_as': tgt}))
        dst = lib / tgt
        if dst.exists():
            h = sha256(dst)
            if h == it['sha256']:
                row.update(action='already_present', target=tgt, sha256_target=h, verified=True)
                done_targets[tgt] = h
                ops.append(log_op(out, {'op': 'skip_existing', 'file': it['path'], 'target': tgt, 'sha256': h}))
                rows.append(row)
                continue
            p = Path(tgt)
            tgt = str(p.parent / f'{p.stem}__new{p.suffix}')
            row['conflict'] = f'{p} already existed with different content (sha256 {h[:12]}…): kept it, stored this file as {tgt}'
            dst = lib / tgt
        dst.parent.mkdir(parents=True, exist_ok=True)
        ok, err = False, None
        for attempt in (1, 2):
            try:
                shutil.copy2(it['_abs'], dst)
                h2 = sha256(dst)
                if h2 == it['sha256']:
                    ok = True
                    break
                err = f'hash after copy {h2[:12]}… differs from source'
            except OSError as e:
                err = f'{type(e).__name__}: {e.strerror}'
        row.update(target=tgt, action='copied' if ok else 'failed', verified=ok, sha256_target=sha256(dst) if dst.exists() else None)
        if not ok:
            row['reason'] = err
        done_targets[tgt] = it['sha256']
        ops.append(log_op(out, {'op': 'copy', 'file': it['path'], 'target': f'library/{tgt}', 'sha256': it['sha256'], 'verified': ok, 'error': err}))
        rows.append(row)
    st['ingest'] = {'rows': rows, 'plan': plan, 'at': NOW(), 'counts': dict(Counter(r['action'] for r in rows))}
    st['changes'].append({'at': NOW(), 'what': f'ingest with template {plan["template"]}: ' + json.dumps(st['ingest']['counts'], ensure_ascii=False)})
    if fixed_mode(plan) or any(o['kind'] == 'index' for o in st.get('ops') or []):
        try:
            rp.rebuild_index(st, out, colname)
            log_op(out, {'op': 'rebuild_index', 'file': st['index_rebuilt']['file'], 'check': st['index_rebuilt']['check'], 'changes': len(st['index_rebuilt']['changes'])} if st.get('index_rebuilt') else {'op': 'rebuild_index', 'outcome': 'no index table found'})
        except Exception as e:
            log_op(out, {'op': 'rebuild_index', 'outcome': 'failed', 'error': f'{type(e).__name__}: {e}'[:200]})
            print(f'  索引重建失败：{type(e).__name__}: {e}')
    write_files(a, st)
    save(a, st)
    build_result(a, st)
    print(f'入库：{st["ingest"]["counts"]}；模板 {plan["template"]}（{plan["template_from"]}）')
    for r in rows:
        if r['action'] in ('failed', 'skipped') or r.get('conflict'):
            print(f'  {r["source"]}: {r["action"]} {r.get("reason") or r.get("conflict")}')
    print(f'文件：{out}/manifest.csv, versions.json, ops.jsonl, recovery.sh, SHA256SUMS, directory_tree.txt；下一步 verify / ask / archive / result')


def tree(root):
    lines = []
    for dp, dn, fn in sorted(os.walk(root)):
        dn.sort()
        depth = len(Path(dp).relative_to(root).parts)
        if depth:
            lines.append('    ' * (depth - 1) + Path(dp).name + '/')
        for f in sorted(fn):
            lines.append('    ' * depth + f)
    return '\n'.join(lines)


def write_files(a, st):
    out = Path(a.out)
    rows = st['ingest']['rows']
    by = {i['id']: i for i in st['items']}
    flat, fix = [], {r['file']: r['id'] for r in st['registry'].values() if r.get('file')} if (st['ingest'].get('plan') or {}).get('targets') and st.get('registry') else {}
    for r in rows:
        it = by[r['id']]
        ch = it.get('chosen', {})
        rec = {**r, **{f: ch.get(f, {}).get('value') for f in ('title', 'author', 'year', 'date', 'project', 'doi', 'version', 'category')}}
        rec['field_sources'] = '; '.join(f'{f}<-{ch[f]["from"]}' for f in ch if ch[f].get('from'))
        rec['missing_fields'] = ','.join(it.get('missing_fields', []))
        rec['problems'] = '; '.join(it.get('problems', []))
        if fix:                              # repair: the case's own ids; only a real version has a version number
            real = r['id'] in fix
            rec.update(doc_id=fix.get(r['id'], ''), version_role=r.get('version_role') if real else r.get('role_in_case') or ('identical copy' if r.get('duplicate_of') else ''), **({} if real else {'version_order': '', 'current': ''}))
        flat.append(rec)
    cols = ['id', 'source', 'action', 'target', 'sha256_source', 'sha256_target', 'verified', 'size', 'type', 'category', 'doc_id', 'version_order', 'version_role',
            'current', 'duplicate_of', 'title', 'author', 'year', 'date', 'project', 'doi', 'version', 'field_sources', 'missing_fields', 'mtime', 'mode', 'reason', 'conflict', 'problems']
    with open(out / 'manifest.csv', 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction='ignore')
        w.writeheader()
        for r in flat:
            w.writerow({k: ('' if r.get(k) is None else r.get(k)) for k in cols})
    (Path(a.work) / 'manifest_full.json').write_text(json.dumps([{**r, 'fields': {k: v for k, v in by[r['id']].get('fields', {}).items()}} for r in rows], ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    (out / 'versions.json').write_text(json.dumps(compact_docs(st), ensure_ascii=False, indent=1), encoding='utf-8')
    lib = out / 'library'
    sums = []
    for r in rows:
        if r.get('target') and r.get('verified'):
            sums.append(f'{r["sha256_target"]}  library/{r["target"]}')
    for g in st.get('generated_files') or []:
        sums.append(f'{sha256(lib / g)}  library/{g}')
    (out / 'SHA256SUMS').write_text('\n'.join(sums) + '\n', encoding='utf-8')
    (out / 'directory_tree.txt').write_text('library/\n' + '\n'.join('    ' + l for l in tree(lib).splitlines()) + '\n', encoding='utf-8')
    undo = ['#!/bin/sh', '# recovery for this ingest. Sources were only read, never moved or changed.', f'# written {NOW()} by rfl {VERSION}',
            '# 1) check the delivered copies:   (cd "$(dirname "$0")" && sha256sum -c SHA256SUMS)   # or: shasum -a 256 -c SHA256SUMS',
            '# 2) restore one damaged/missing copy from its source (lines below, one per file)',
            '# 3) undo the whole ingest: run this script with "undo"', 'set -e', 'OUT="$(cd "$(dirname "$0")" && pwd)"', 'if [ "$1" = "undo" ]; then']
    for r in rows:
        if r.get('action') == 'copied':
            undo.append(f'  rm -f "$OUT/library/{r["target"]}"')
    undo += ['  find "$OUT/library" -type d -empty -delete', '  exit 0', 'fi']
    for r in rows:
        if r.get('action') in ('copied', 'already_present'):
            src = by[r['id']]['_abs']
            undo.append(f'# {r["id"]}: restore library/{r["target"]} (sha256 {r["sha256_source"]})')
            undo.append(f'[ "$1" = "restore" ] && [ "$2" = "{r["id"]}" ] && cp -p "{src}" "$OUT/library/{r["target"]}" || true')
    (out / 'recovery.sh').write_text('\n'.join(undo) + '\n', encoding='utf-8')
    with open(out / 'library_index.csv', 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        if st.get('index_rebuilt'):              # repair: the case's documents in the case's ids, nothing else
            cols = ['doc_id', 'path', 'sha256', 'status', 'title', 'type', 'author', 'year', 'access', 'version', 'aliases', 'taken_from', 'registered_path', 'recorded_sha256', 'evidence']
            w.writerow(cols)
            w.writerows(['; '.join(x[c]) if isinstance(x.get(c), list) else x.get(c) if x.get(c) is not None else '' for c in cols] for x in rp.index_records(st))
            return
        w.writerow(['path', 'sha256', 'size', 'doc_id', 'version_order', 'version_role', 'current', 'source', 'title', 'year'])
        for r in flat:
            if r.get('target'):
                w.writerow([f'library/{r["target"]}', r['sha256_target'], r['size'], r.get('doc_id'), r.get('version_order'), r.get('version_role'), r.get('current'), r['source'], r.get('title') or '', r.get('year') or ''])


NEGATIVE = re.compile(r"\b(no (document|file|evidence|data|record|source|passage|material)s?\b|not (in|found|stated|reported|given|available|contained|present)|none of|does not (contain|report|state|give|exist)|cannot be answered|missing)|没有|未找到|未见|查无|缺失|不包含|无法回答|找不到", re.I)

LOST = re.compile(NEGATIVE.pattern + r'|\b(is|are|was) lost\b|丢失|答不了|回答不了', re.I)


def values(s, source=False):
    """the numbers a reader would compare, in one form: 07 = 7, 12.60 = 12.6, 1,234 = 1234; not the digits inside ids and units (CH4-P02, v2, m-2);
    source: in a text that is searched, 100,200 may be two cells as well as one number"""
    s = unicodedata.normalize('NFKC', s or '')
    out = {v for v in re.findall(r'(?<![\w.])\d+(?:\.\d+){2,}(?![\w]|\.\d)', s) if not re.match(r'(19|20)\d\d\.', v)}                # 1.3.1 is a version, not the number 1.3
    for x in re.findall(r'(?<![A-Za-z0-9_.])(?<![A-Za-z]-)(?:\d{1,3}(?:,\d{3})+(?![\d,])|\d+)(?:\.\d+)?(?!\.?\d)', s):
        for y in {x.replace(',', ''), *(x.split(',') if source and ',' in x else [])}:
            out.add(y.lstrip('0').rstrip('0').rstrip('.') or '0' if '.' in y else y.lstrip('0') or '0')
    return {('0' + v) if v.startswith('.') else v for v in out}


def says_no(text):
    """the answer opens with "not in the materials"; an opening remark that only a word is not found ("the word X occurs in no file; the value is …") does not count"""
    parts = [p for p in re.split(r'[。；;，,！!：:\n]|\.\s', text.strip('" ')) if p.strip()]
    first = next((p for p in parts if not re.search(r'词|\b(words?|terms?|keywords?)\b', p)), '')
    return bool(NEGATIVE.search(first))


def own_values(x):
    """numbers the answer states itself: not those of the question, not line or page numbers, not single digits (mostly counts made by the writer)"""
    text = re.sub(r'第\s*\d+(?:\s*[-–~到至]\s*\d+)?\s*[行页段]|\b(?:lines?|rows?|pages?|p\.)\s*\d+(?:\s*[-–]\s*\d+)?', ' ', str(x.get('answer')), flags=re.I)
    return {v for v in values(text) - values(f'{x.get("question")} {x.get("computed") or ""}') if '.' in v or len(v) > 1}


def lines_with(st, x, want, lib, ids):
    """for numbers of the answer that no quoted line shows: the best line of a current document that has them"""
    reg = st.get('registry') or {}
    shut = {f for r in reg.values() for f in (r.get('rejected') or []) + [r.get('wrong_file')]} | {t['id'] for t in st.get('tables') or [] if t.get('id') and 'index' in t['roles']}
    old = {f for d in st['docs'] for f in d['members'] if f != d['current']}
    said, text = set(x.get('files') or []) if all(isinstance(f, str) for f in x.get('files') or []) else set(), norm_name(f'{x.get("question")} {x.get("answer")}')
    words, out, pool = set(re.findall(r'[a-z]{4,}|[\u4e00-\u9fff]{2}', text)), [], []
    want = {v for v in want if v.count('.') < 2}                # a version number names a document, it needs no line
    told = {n for a, b in re.findall(r'第\s*(\d+)(?:\s*[-–~到至]\s*(\d+))?\s*行', str(x.get('answer'))) + re.findall(r'\blines?\s*(\d+)(?:\s*[-–]\s*(\d+))?', str(x.get('answer')), re.I) for n in range(int(a), min(int(b or a), int(a) + 20) + 1)}
    for i in st['items']:
        if i['status'] != 'ok' or i['id'] in shut or not i.get('_text'):
            continue
        near = (2 if ids.get(i['path']) and re.search(r'(?<![\w-])' + re.escape(ids[i['path']].lower()) + r'(?![\w-])', str(x.get('answer')).lower()) else 0) + (i['path'] in said)
        for n, l in enumerate(i['_text'].splitlines(), 1):
            got = want & values(l, True)
            if got:
                w = len(words & set(re.findall(r'[a-z]{4,}|[\u4e00-\u9fff]{2}', norm_name(l))))
                if near or w >= 2:
                    pool.append((near + (near > 0 and n in told), i['id'] not in old, got, w, -n, i, l))          # the answer names the lines itself
    while want and pool and len(out) < 3:
        b = max(pool, key=lambda p: (len(p[2] & want) > 0, p[0], p[1], 2 * len(p[2] & want) + p[3], p[4]))
        if not b[2] & want:
            break
        want = want - b[2]
        out.append(f'{ids.get(b[5]["path"]) or b[5]["id"]} {lib.get(b[5]["path"], b[5]["path"])}: line {-b[4]}: "{b[6].strip()[:220]}"')
    return out


def tidy_answers(st, answers):
    """answers as delivered: paths in the delivered library (the input path kept when it differs), the automatic evidence
    lines cut to those the answer uses, and a level; a "not in the library" answer gets no evidence lines but what was searched"""
    if not isinstance(answers, list):
        return answers
    rows = (st.get('ingest') or {}).get('rows') or []
    lib = {r['source']: 'library/' + r['target'] for r in rows if r.get('target')}
    rid = {r['file']: r['id'] for r in (st.get('registry') or {}).values() if r.get('file')}
    ids = {r['source']: rid[r['id']] for r in rows if r['id'] in rid}
    auto = {t['id']: t for t in auto_answers(st)}
    cp = Path(st.get('case_path') or '')
    known = values(' '.join([cp.read_text(encoding='utf-8', errors='replace') if cp.is_file() else ''] + [f'{i["path"]} {i.get("_text") or ""} {json.dumps(i.get("fields") or {}, ensure_ascii=False)}' for i in st['items']]), True)
    out = []
    for x in answers:
        if not isinstance(x, dict):
            continue
        x, text = dict(x), norm_name(json.dumps(x.get('answer'), ensure_ascii=False))
        if x.get('answer') in (None, ''):
            out.append(x)
            continue
        words, nums = set(re.findall(r'[a-z]{4,}|[\u4e00-\u9fff]{2}', text)), set(re.findall(r'\d+\.\d+|\d{2,}', text))
        given = auto.get(x.get('id')) or {}
        for k in ('evidence', 'files', 'words_in_no_file', 'conflicts', 'named_document_is_lost'):      # an answer sent with only id and text keeps what the search found
            if k not in x and given.get(k):
                x[k] = given[k]
        mine = set(given.get('evidence') or [])
        keep, heads = [], []
        for e in x.get('evidence') or [] if isinstance(x.get('evidence'), list) else []:
            if e not in mine:                      # written by the agent: kept as it is
                keep.append(e)
                continue
            q = norm_name(e.split(': ', 2)[-1] if ': line ' in e else e.split('=', 1)[-1].rsplit(' (', 1)[0]).strip('" ')
            qw = set(re.findall(r'[a-z]{4,}|[\u4e00-\u9fff]{2}', q))
            hit = bool(nums & set(re.findall(r'\d+\.\d+|\d{2,}', q))) or bool(qw) and len(qw & words) > 0.5 * len(qw)
            if hit:
                (heads if q.startswith('#') or ': line ' not in e else keep).append(e)
        stated = own_values(x)
        stated = {v for v in stated if not re.fullmatch(r'(19|20)\d\d', v)} or stated          # a year is worth a line only when it is all the answer says
        gone = bool(x.get('named_document_is_lost')) and bool(LOST.search(text[:160]))
        neg = gone or bool(x.get('words_in_no_file')) and says_no(text)
        if neg:                                    # lines that share a word with the question do not support "not in the library"
            keep, heads = [e for e in keep if e not in mine], []
        if stated and not gone and isinstance(x.get('evidence'), list):          # every number of the answer gets the line it stands in
            extra = lines_with(st, x, stated - values(' '.join(str(e).split(': line ', 1)[-1].split(': ', 1)[-1] for e in keep), True), lib, ids)
            if neg and extra and any(stated & values(c) and not NEGATIVE.search(c) for c in re.findall(r'(?:但|不过|而是|可以算|\bhowever\b|\bbut\b|can be (?:computed|derived))(.*?)(?:[。；;\n]|\.\s|$)', text)):
                neg = False                        # "not stated, but it follows from ... that it is 12.6": an answer after all
            if not neg:
                shows = [e for e in keep if e not in mine or stated & values(e.split(': line ', 1)[-1].split(': ', 1)[-1], True)]
                keep = (shows or ([] if extra else keep)) + [e for e in extra if e not in keep]
        both = [set(re.findall(r'\d+\.\d+|\d{2,}', norm_name(c['a']))) ^ set(re.findall(r'\d+\.\d+|\d{2,}', norm_name(c['b']))) for c in x.get('conflicts') or []]
        if isinstance(x.get('evidence'), list):
            x['evidence'] = keep or ([] if neg else heads)
        files = [f for f in x.get('files') or [] if isinstance(f, str)]
        if neg and files == ((auto.get(x.get('id')) or {}).get('files') or []):
            files = []
        x['files'] = [{**({'doc_id': ids[f]} if f in ids else {}), 'path': lib.get(f, f), **({'read_from': f} if lib.get(f, f) != 'library/' + f and not lib.get(f, f).endswith(f) else {})} for f in files]
        odd = sorted(stated - known)
        if odd:
            x['numbers_in_no_file'] = odd
        x.setdefault('level', 'not_in_library' if neg else 'conflicting_sources' if any(b and b <= nums for b in both) else 'supported' if x.get('evidence') else 'no_evidence_line')
        if neg:
            n, w, g = sum(1 for i in st['items'] if i['status'] == 'ok'), ', '.join(x.get('words_in_no_file') or []), ', '.join(y['doc_id'] for y in x.get('named_document_is_lost') or [])
            x['searched'] = rp.lang(st)(f'查过 {n} 个可读文件' + (f'；问题里这些词在任何文件里都没有：{w}' if w else '') + (f'；问题点名的 {g} 文件已丢失' if g else ''),
                                        f'{n} readable files' + (f'; words of the question found in no file: {w}' if w else '') + (f'; the document the question names, {g}, is lost' if g else ''))
        first = ('id', 'question', 'answer', 'level', 'files', 'evidence')
        out.append({**{k: x[k] for k in first if k in x}, **{k: v for k, v in x.items() if k not in first and k != 'words_in_no_file'}})
    return out


def compact_docs(st):
    by = {i['id']: i for i in st['items']}
    nm = lambda f: by[f]['path']
    out = []
    for d in st['docs']:
        out.append({'doc_id': d['doc_id'], 'label': d['label'], 'current': nm(d['current']), 'current_because': d['current_how'] if len(d['versions']) > 1 else 'only version',
                    'versions': [{'order': v['order'], 'file': nm(v['representative']), 'role': v['role'], 'sha256': v['sha256'],
                                  'same_content_copies': [nm(f) for f in v['files'] if f != v['representative']], 'evidence': v['evidence']} for v in d['versions']],
                    'supersedes': [{'newer': nm(s['newer']), 'older': nm(s['older']), 'because': s['evidence'], 'difference': s['difference']} for s in d['supersedes']],
                    'grouped_because': sorted({e for l in d['links'] for e in l['evidence']})[:8], 'conflicts': d['conflicts'], 'notes_used': d['claims'][:10]})
    return out


def clip(x, n):
    """short text for result.json (full values stay in the side files)"""
    if x is None or isinstance(x, (int, float, bool)):
        return x
    t = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
    t = re.sub(r'\b([0-9a-f]{16})[0-9a-f]{24,}\b', r'\1…', t)     # hashes quoted in text: first digits only
    return t if len(t) <= n else t[:n - 1] + '…'


def short(h, n=16):
    """first hex digits of a hash for result.json; the full value is in SHA256SUMS / manifest.csv"""
    return h[:n] + '…' if isinstance(h, str) and len(h) > n + 8 else h


def src_label(frm, path):
    """where a field value came from, without the file's own path and the per-field detail (so fields from one place group)"""
    t = frm.replace(f'file name {path} · ', 'file name: ').replace(f'{path} · ', '').replace(path, 'this file')
    t = re.sub(r' <[^>]*>$', '', t)
    t = re.sub(r' column "[^"]*"$', '', t)
    t = re.sub(r'^(pdfinfo|XMP|xmp|EXIF|exif) \S+$', r'\1', t)
    return clip(t, 70)


def brief_docs(docs):
    """versions for result.json: chain, current and the one reason per step; differences, hashes and all notes: versions.json"""
    out, single = [], []
    for d in docs:
        if len(d['versions']) == 1 and not d['versions'][0]['same_content_copies'] and not d['conflicts']:
            single.append(f'{d["doc_id"]}: {d["current"]}')
            continue
        out.append({'doc_id': d['doc_id'], 'label': clip(d['label'], 70), 'current': d['current'], 'current_because': clip(d['current_because'], 160),
                    'chain': [f'v{v["order"]} {v["file"]} ({v["role"]})' + (f' = {", ".join(v["same_content_copies"])}' if v['same_content_copies'] else '') for v in d['versions']],
                    'supersedes': [{'newer': s['newer'], 'older': s['older'], 'because': clip(s['because'], 160)} for s in d['supersedes']],
                    'grouped_because': [clip(e, 80) for e in d['grouped_because'][:3]], **({'conflicts': [clip(c, 160) for c in d['conflicts']]} if d['conflicts'] else {})})
    if single:
        out.append({'single_version_documents': single})
    out.append({'full_record': 'versions.json (hashes, text differences, every note used)'})
    return out


def pretty(o, ind=0):
    """JSON with the sections laid out and each record on one line (valid JSON, about a third smaller than indent=1)"""
    one = json.dumps(o, ensure_ascii=False, default=str)
    if len(one) <= 110 or ind >= 3 or not isinstance(o, (dict, list)) or not o:
        return one
    pad = ' ' * (ind + 1)
    if isinstance(o, dict):
        body = ',\n'.join(f'{pad}{json.dumps(k, ensure_ascii=False)}: {pretty(v, ind + 1)}' for k, v in o.items())
        return '{\n' + body + '\n' + ' ' * ind + '}'
    if ind >= 1 and all(isinstance(v, dict) for v in o):
        return '[\n' + ',\n'.join(pad + json.dumps(v, ensure_ascii=False, default=str) for v in o) + '\n' + ' ' * ind + ']'
    return '[\n' + ',\n'.join(pad + pretty(v, ind + 1) for v in o) + '\n' + ' ' * ind + ']'


RESULT_LIMIT = 60000


def fit(lay, limit=RESULT_LIMIT, keep=()):
    """keep result.json small enough to be read whole: long lists are cut with a pointer to the side file that has all rows;
    the records a repair is judged by are cut last, and the lists of the caller are not touched"""
    size = lambda: len(pretty(lay))
    for k, f in (('manifest', 'manifest.csv'), ('rules_applied', 'manifest.csv'), ('directory', 'directory_tree.txt'), ('checksums', 'SHA256SUMS')):
        if k in lay and k not in keep and size() > limit:        # bookkeeping that the case did not ask for and that has a file of its own
            lay[k] = {'see': f, **({'records': len(lay[k])} if isinstance(lay[k], list) else {})}
    for n in (100, 50, 25):
        if size() <= limit:
            break
        for k, v in list(lay.items()):
            if k in ('case_id', 'status', 'contract_map') or n < 100 and k in ('library_index', 'operations', 'unresolved', 'alias_map', 'search_results', 'answers'):
                continue
            if isinstance(v, list) and len(v) > n:
                lay[k] = v[:n] + [{'more': len(v) - n, 'see': 'manifest.csv / versions.json / library_index.csv'}]
            elif isinstance(v, dict):
                lay[k] = v = dict(v)
                for k2, v2 in list(v.items()):
                    if isinstance(v2, list) and len(v2) > n:
                        v[k2] = v2[:n] + [{'more': len(v2) - n, 'see': 'manifest.csv / versions.json / library_index.csv'}]
    return lay


def verify(a):
    st = load(a)
    out = Path(a.out)
    rows = (st.get('ingest') or {}).get('rows') or []
    res = {'checked': 0, 'ok': 0, 'missing': [], 'changed': [], 'extra': []}
    known = set()
    for r in rows:
        if r.get('target') and r.get('verified'):
            p = out / 'library' / r['target']
            known.add(str(p.resolve()))
            res['checked'] += 1
            if not p.exists():
                res['missing'].append(r['target'])
            elif sha256(p) != r['sha256_source']:
                res['changed'].append(r['target'])
            else:
                res['ok'] += 1
    for dp, dn, fn in os.walk(out / 'library'):
        for f in fn:
            if str((Path(dp) / f).resolve()) not in known and str((Path(dp) / f).relative_to(out / 'library')) not in (st.get('generated_files') or []):
                res['extra'].append(str((Path(dp) / f).relative_to(out / 'library')))
    res['recovery_drill'] = rp.drill(st, out)
    res['at'] = NOW()
    st['verify'] = res
    log_op(out, {'op': 'verify', **{k: (v if isinstance(v, int) or k == 'recovery_drill' else len(v)) for k, v in res.items() if k != 'at'}})
    save(a, st)
    build_result(a, st)
    print(f'校验：{res["ok"]}/{res["checked"]} 一致；缺失 {len(res["missing"])}，内容变了 {len(res["changed"])}，清单外 {len(res["extra"])}')
    for d in res['recovery_drill']:
        print(f'  恢复演练：{d["file"]} {d["test"]} → {"哈希一致" if d["hash_after_restore_matches"] else "失败 " + str(d.get("error"))}')
    for k in ('missing', 'changed', 'extra'):
        if res[k]:
            print(f'  {k}: {res[k][:10]}' + ('（用 recovery.sh restore <id> 从源文件恢复）' if k != 'extra' else ''))


# ============================================================================ search
ZH_ASK = r'哪个|哪些|哪份|哪一|什么|找出|列出|检索|文件|多少|现行|原因|为什么|如何|怎么|怎样|是否|分别|数值|请问|的|是|了|和|与|版本|最新|当前|请|中|里|被|把|在|为'


def zh_missing(q, has):
    """words of a Chinese question that stand nowhere: stretches of two or more characters no known bigram covers
    (a bigram across two known words, such as 样箱 in 采样|箱, is no missing word)"""
    out = []
    for run in re.findall(r'[一-鿿]+', q):
        for part in re.sub(ZH_ASK, ' ', run).split():
            cov = [False] * len(part)
            for i in range(len(part) - 1):
                if has(part[i:i + 2]):
                    cov[i] = cov[i + 1] = True
            for m in re.finditer('0{2,}', ''.join('1' if c else '0' for c in cov)):
                w = part[m.start():m.end()].lstrip('年月日号个')
                if len(w) > 1:
                    out.append(w)
    return list(dict.fromkeys(out))


def terms_of(q):
    q = unicodedata.normalize('NFKC', q).lower()
    words = [w for w in re.findall(r'[a-z0-9][a-z0-9._-]*', q) if w not in {'the', 'a', 'an', 'of', 'in', 'on', 'for', 'and', 'or', 'is', 'are', 'which', 'what', 'where', 'who', 'when', 'file', 'files', 'find', 'list', 'with', 'that', 'this', 'to', 'from', 'by', 'does', 'do', 'document', 'documents', 'explains', 'explain', 'has', 'have', 'was', 'were', 'how', 'version', 'versions', 'latest', 'current'}]
    for run in re.findall(r'[一-鿿]+', q):
        run = re.sub(ZH_ASK, ' ', run)
        for part in run.split():
            words += [part[i:i + 2] for i in range(len(part) - 1)] or [part]
    return list(dict.fromkeys(words))


def has_term(t, low):
    """position of a term: short latin words and numbers as whole words ("3" is not in "2023"), the rest as substrings with simple plurals"""
    if re.fullmatch(r'[a-z0-9._-]+', t):
        m = re.search(r'(?<![a-z0-9])' + re.escape(t) + (r'(?![a-z0-9])' if len(t) <= 3 or t.isdigit() else ''), low)
        if not m and len(t) > 4 and t.endswith('s'):
            m = re.search(r'(?<![a-z0-9])' + re.escape(t[:-1]), low)
        return m.start() if m else -1
    return low.find(t)


def named_docs(st, q):
    """registered documents the question names: by id, alias, file name or title. The longest name counts ("old coating SOP" is not "coating SOP");
    a title shared by several versions names them all. A named document whose file is lost is the first thing to say in the answer"""
    norm = lambda s: unicodedata.normalize('NFKC', str(s or '')).lower()
    flat = lambda s: re.sub(r'[\s_-]+', '', re.sub(r'[(\[].*?[)\]]', '', norm(s)))
    reg = st.get('registry') or {}
    names = defaultdict(set)
    for r in reg.values():
        rows = [x['row'] for x in st.get('index_rows') or [] if r['id'] in map(str, x['row'].values())]
        titles = [(r.get('declared') or {}).get('title')] + [w[c] for w in rows for c in w if re.search(r'title|标题|题名|名称', c, re.I)]
        for t in filter(None, titles):
            if len(re.findall(r'[一-鿿]', str(t))) >= 4 or len(re.findall(r'[A-Za-z0-9]+', str(t))) >= 2 and len(flat(t)) >= 8:
                names[flat(t)].add((r['id'], 'title'))
        stem = Path(str(r.get('path') or '')).stem
        if len(stem) >= 6:
            names[flat(stem)].add((r['id'], 'file name'))
    by_file = {r.get('file'): r['id'] for r in reg.values() if r.get('file')}
    path_id = {i['path']: by_file.get(i['id']) for i in st['items']}
    for x in st.get('alias_map') or []:
        i = x.get('doc_id') if x.get('doc_id') in reg else path_id.get(x.get('file'))
        if x.get('alias') and len(str(x['alias'])) > 2 and i:
            names[flat(x['alias'])].add((i, 'alias'))
    out, rest, words = {}, flat(q), norm(q)
    for r in reg.values():
        if re.search(r'(?<![\w-])' + re.escape(norm(r['id'])) + r'(?![\w-])', words):
            out[r['id']] = ('id', r['id'])
    for n in sorted(filter(None, names), key=len, reverse=True):
        if n in rest:
            rest = rest.replace(n, '\0')
            for i, by in names[n]:
                out.setdefault(i, (by, n))
    return [{'doc_id': i, 'named_by': by, 'path': reg[i].get('path'), 'file': reg[i].get('file'), 'lost': not reg[i].get('file')} for i, (by, n) in out.items()]


def ask_one(st, q):
    """rank delivered documents for a question: rare words count more; the best lines are quoted with their numbers;
    words found in no file are reported, because they are the first sign that the library has no answer"""
    terms = terms_of(q)
    rows = {r['id']: r for r in (st.get('ingest') or {}).get('rows', [])}
    docs = {f: d for d in st['docs'] for f in d['members']}
    reg = {r.get('file'): r['id'] for r in (st.get('registry') or {}).values() if r.get('file')}
    named = {x['doc_id']: x for x in named_docs(st, q)}
    alias = [x for x in st.get('alias_map') or [] if x.get('alias') and len(x['alias']) > 2 and x['alias'].lower() in q.lower() and (not x.get('doc_id') or not named or x['doc_id'] in named)]
    tables = {t['id'] for t in st.get('tables', []) if t.get('id')}
    pool = []
    for it in st['items']:
        if it['status'] != 'ok' or rows.get(it['id'], {}).get('duplicate_of'):
            continue
        meta = ' | '.join(f'{f}={v.get("value")}' for f, v in (it.get('fields') or {}).items() if f not in ('columns', 'mtime')).lower()
        pool.append((it, meta, it['path'].lower(), it.get('_text') or ''))
    N = len(pool)
    df = {t: sum(1 for it, m, p, x in pool if it['id'] not in tables and (has_term(t, unicodedata.normalize('NFKC', x).lower()) >= 0 or has_term(t, m) >= 0 or has_term(t, p) >= 0)) for t in terms}
    w = {t: math.log(1 + N / (df[t] + 0.5)) for t in terms}
    hits = []
    for it, meta, path, txt in pool:
        low = unicodedata.normalize('NFKC', txt).lower()
        in_text = {t for t in terms if has_term(t, low) >= 0}
        in_meta = {t for t in terms if has_term(t, meta) >= 0 or has_term(t, path) >= 0}
        score = sum(w[t] for t in in_text) + 0.7 * sum(w[t] for t in in_meta)
        al = [x for x in alias if x.get('file') == it['path'] or (x.get('doc_id') and x['doc_id'] == reg.get(it['id']))]
        if al or reg.get(it['id']) in named:         # the question names this document
            score = 1.5 * score + 3
        if not score:
            continue
        d, row = docs.get(it['id']), rows.get(it['id'], {})
        role = row.get('role_in_case') or ''
        if it['id'] in tables or role.startswith(('administrative', 'displaced')):
            score *= 0.4
        if d and d['current'] != it['id']:
            score *= 0.85
        lines = []
        for n, l in enumerate(txt.splitlines(), 1):
            g = sum(w[t] for t in terms if has_term(t, unicodedata.normalize('NFKC', l).lower()) >= 0)       # matched on the normalised line, quoted as it stands in the file
            if g:
                lines.append((g, -n, l.strip()[:220]))
        lines.sort(key=lambda x: (not re.match(r'#{1,6} ', x[2]), *x[:2]), reverse=True)      # a heading names the subject, it answers nothing: after the lines of text
        show = 2
        while it['type'] in ('csv', 'tsv') and show < min(4, len(lines)) and lines[show][0] == lines[1][0]:      # table rows that match equally well: show them all, the reader decides
            show += 1
        where = [f'line {-n}: "{l}"' for g, n, l in lines[:show]]
        for f, v in (it.get('fields') or {}).items():
            if f.startswith('meta_') and any(has_term(t, str(v.get('value', '')).lower()) >= 0 for t in terms):
                where.append(f'{f[5:]}={str(v.get("value"))[:80]} ({v.get("source")} {v.get("pointer", "")})')
        where += [f'alias "{x["alias"]}" ({x["at"]})' for x in al]
        hits.append({'file': it['path'], 'id': it['id'], 'score': round(score, 2), 'library_path': row.get('target'), 'doc_id': reg.get(it['id']) or (d['doc_id'] if d else None),
                     'is_current': bool(d and d['current'] == it['id']), 'current_version': next((i['path'] for i in st['items'] if d and i['id'] == d['current']), None),
                     'words_matched': f'{len(in_text | in_meta)}/{len(terms)}', 'matched': where[:5], '_lines': [(-n, l) for g, n, l in lines[:2]], **({'role': role} if it['id'] in tables or role.startswith(('admin', 'displaced', 'cand')) else {})})
    hits.sort(key=lambda h: (-h['score'], not h['is_current'], h['file']))
    texts = [unicodedata.normalize('NFKC', m + ' ' + p + ' ' + x.lower()) for it, m, p, x in pool if it['id'] not in tables]
    none = [t for t in terms if not df[t] and not re.search(r'[一-鿿]', t)] + zh_missing(unicodedata.normalize('NFKC', q), lambda b: any(b in x for x in texts))
    # two current documents whose best lines say the same with other numbers
    num, word = lambda s: set(re.findall(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])', s)), lambda s: set(re.findall(r'[a-z]{3,}|[一-鿿]', s.lower()))
    best = [(h, l) for h in hits[:6] if h['is_current'] and not h.get('role') for l in h.get('_lines', [])]
    clash = []
    for i, (h, l) in enumerate(best if not none else []):        # a question about something absent has no two answers
        if h is not hits[0]:
            break
        for g, k in best[i + 1:]:
            if h['id'] != g['id'] and h['doc_id'] != g['doc_id'] and min(len(word(l[1])), len(word(k[1]))) >= 4 and jacc(word(l[1]), word(k[1])) >= 0.6 and num(l[1]) and num(k[1]) and not (num(l[1]) <= num(k[1]) or num(k[1]) <= num(l[1])):
                clash.append({'a': f'{h["doc_id"]} line {l[0]}: {l[1]}', 'b': f'{g["doc_id"]} line {k[0]}: {k[1]}'})
    for h in hits:
        h.pop('_lines', None)
    gone = [{'doc_id': x['doc_id'], 'path': x['path'], 'named_by': x['named_by']} for x in named.values() if x['lost']]
    return {'question': q, 'terms': terms, 'words_in_no_file': none, **({'named_document_is_lost': gone} if gone else {}), 'candidates': hits[:6], **({'conflicts': clash[:3]} if clash else {})}


def ask(a):
    st = load(a)
    qs = [{'id': f'Q{i}', 'question': q, 'from': 'ask command'} for i, q in enumerate(a.questions or [], 1)]
    if a.all or not qs:
        qs = st.get('questions') or qs
    res = []
    for q in qs:
        r = ask_one(st, q['question'])
        r.update(id=q['id'], asked_from=q['from'])
        res.append(r)
        print(f'[{q["id"]}] {q["question"]}')
        for h in r['candidates'][:4]:
            dest = f'library/{h["library_path"]}' if h['library_path'] else '未单独入库（内容相同的副本，见 manifest duplicate_of）'
            print(f'   {h["score"]:>5} {h["doc_id"]} {h["file"]}{" ★当前版" if h["is_current"] else " （不是当前版）"}{"（" + h["role"] + "）" if h.get("role") else ""} 命中词 {h["words_matched"]} -> {dest}')
            for m in h['matched'][:3]:
                print(f'         {m}')
        if r['words_in_no_file']:
            print(f'   整个资料库里都没出现的词：{r["words_in_no_file"]}（关键词在这里时，先怀疑“资料里没有”）')
        for g in r.get('named_document_is_lost') or []:
            print(f'   ⚠ 问题点名的 {g["doc_id"]}（{g["path"]}）文件已丢失：别的文档的内容不是它的答案；答案里写明“文件已丢失，现有资料答不了”')
        for c in r.get('conflicts') or []:
            print(f'   ⚠ 两份现行文档说法不同，答案里都要写出来：{c["a"]}  |  {c["b"]}')
        if not r['candidates']:
            print('   没有命中：换个说法或换关键词再问；仍无结果就在答案里写“材料中没有”')
    st['search'] = res
    save(a, st)
    build_result(a, st)
    if not res:
        print('没有问题：用 ask "问题1" "问题2" 提问')


# ============================================================================ archive
def archive(a):
    st = load(a)
    out = Path(a.out)
    rows = (st.get('ingest') or {}).get('rows') or []
    if not rows:
        raise SystemExit('先 ingest')
    plan = st['plan']
    (out / 'archive').mkdir(exist_ok=True)
    name = f'{slug(st.get("case_id") or "library")}_archive.zip'
    zp = out / 'archive' / name
    readme = [f'Archive of case {st.get("case_id")}', f'created: {NOW()} by rfl {VERSION}', f'source folder: {st["root"]}',
              f'files: {sum(1 for r in rows if r.get("verified"))} verified copies; {sum(1 for r in rows if r["action"] == "not_copied_duplicate")} duplicates recorded only; '
              f'{sum(1 for r in rows if r["action"] in ("skipped", "failed"))} skipped/failed (see manifest.csv)',
              f'retention: {plan.get("retention") or "not stated in the case (set before hand-over)"}',
              f'access: {plan.get("access") or "not stated in the case (set before hand-over)"}',
              'check: unzip, then sha256sum -c SHA256SUMS (or shasum -a 256 -c SHA256SUMS)']
    members = {}
    with zipfile.ZipFile(zp, 'w', zipfile.ZIP_DEFLATED) as z:
        for r in rows:
            if r.get('target') and r.get('verified'):
                arc = f'library/{r["target"]}'
                z.write(out / 'library' / r['target'], arc)
                members[arc] = r['sha256_source']
        for g in st.get('generated_files') or []:
            z.write(out / 'library' / g, f'library/{g}')
            members[f'library/{g}'] = sha256(out / 'library' / g)
        for f in ('index_changes.csv', 'manifest.csv', 'versions.json', 'SHA256SUMS', 'directory_tree.txt', 'library_index.csv', 'ops.jsonl', 'recovery.sh'):
            if (out / f).exists():
                z.write(out / f, f)
        if (Path(a.work) / 'manifest_full.json').exists():
            z.write(Path(a.work) / 'manifest_full.json', 'manifest_full.json')
        z.writestr('ARCHIVE_README.txt', '\n'.join(readme) + '\n')
    bad = []
    with zipfile.ZipFile(zp) as z:
        for arc, h in members.items():
            if hashlib.sha256(z.read(arc)).hexdigest() != h:
                bad.append(arc)
        test = z.testzip()
    zh = sha256(zp)
    (out / 'archive' / (name + '.sha256')).write_text(f'{zh}  {name}\n', encoding='utf-8')
    st['archive'] = {'file': f'archive/{name}', 'sha256': zh, 'members': len(members), 'members_rechecked_ok': len(members) - len(bad), 'bad': bad,
                     'zip_test': 'ok' if test is None else f'first bad member {test}', 'retention': plan.get('retention'), 'access': plan.get('access'), 'at': NOW()}
    log_op(out, {'op': 'archive', 'file': f'archive/{name}', 'sha256': zh, 'members': len(members), 'bad': len(bad)})
    st['changes'].append({'at': NOW(), 'what': f'archive {name}: {len(members)} files, {len(bad)} bad'})
    save(a, st)
    build_result(a, st)
    print(f'归档包 archive/{name}：{len(members)} 个文件，重读校验不一致 {len(bad)}；sha256 {zh[:16]}…；保存期限 {plan.get("retention") or "案例未给"}，权限 {plan.get("access") or "案例未给"}')


# ============================================================================ result.json
ALIAS = [  # contract field name (any language) -> section; longest match wins; the field's description is tried when the name says nothing
    ('inventory', 'inventory'), ('盘点', 'inventory'), ('清点', 'inventory'), ('input_files', 'inventory'), ('source_files', 'inventory'),
    ('manifest', 'manifest'), ('清单', 'manifest'), ('file_list', 'manifest'), ('files', 'manifest'), ('catalog', 'manifest'), ('文件', 'manifest'), ('ingest', 'manifest'), ('入库', 'manifest'), ('落库', 'manifest'),
    ('director', 'directory'), ('folder', 'directory'), ('tree', 'directory'), ('layout', 'directory'), ('structure', 'directory'), ('目录', 'directory'), ('结构', 'directory'), ('organi', 'directory'), ('归位', 'directory'),
    ('metadata', 'metadata'), ('元数据', 'metadata'), ('field', 'metadata'), ('字段', 'metadata'), ('属性', 'metadata'),
    ('version', 'versions'), ('版本', 'versions'), ('lineage', 'versions'), ('chain', 'versions'), ('supersed', 'versions'), ('history', 'versions'),
    ('duplicat', 'duplicates'), ('dedup', 'duplicates'), ('重复', 'duplicates'), ('去重', 'duplicates'), ('副本', 'duplicates'),
    ('hash', 'checksums'), ('checksum', 'checksums'), ('哈希', 'checksums'), ('校验', 'checksums'), ('integrity', 'checksums'), ('完整性', 'checksums'), ('verif', 'checksums'),
    ('operation', 'operations'), ('log', 'operations'), ('日志', 'operations'), ('操作', 'operations'), ('change', 'change_records'), ('变更', 'change_records'), ('修改记录', 'change_records'),
    ('provenance', 'provenance'), ('source', 'provenance'), ('来源', 'provenance'), ('出处', 'provenance'), ('origin', 'provenance'),
    ('permission', 'permissions'), ('access', 'permissions'), ('权限', 'permissions'), ('scope', 'permissions'),
    ('fail', 'failures'), ('skip', 'failures'), ('error', 'failures'), ('失败', 'failures'), ('跳过', 'failures'), ('异常', 'failures'), ('conflict', 'failures'), ('冲突', 'failures'), ('problem', 'failures'), ('issue', 'failures'),
    ('recover', 'recovery'), ('恢复', 'recovery'), ('restore', 'recovery'), ('repair', 'recovery'), ('修复', 'recovery'), ('rollback', 'recovery'), ('undo', 'recovery'), ('reconcil', 'recovery'),
    ('index', 'index'), ('索引', 'index'),
    ('unresolved', 'unresolved'), ('missing', 'unresolved'), ('open_item', 'unresolved'), ('not_repaired', 'unresolved'), ('未解决', 'unresolved'), ('遗留', 'unresolved'), ('缺失', 'unresolved'),
    ('work_order', 'operations'), ('workorder', 'operations'), ('工单', 'operations'), ('action', 'operations'), ('graph', 'versions'),
    ('search', 'answers'), ('query', 'answers'), ('quer', 'answers'), ('question', 'answers'), ('answer', 'answers'), ('检索', 'answers'), ('问题', 'answers'), ('查询', 'answers'), ('回答', 'answers'), ('retriev', 'answers'), ('lookup', 'answers'),
    ('archive', 'archive'), ('归档', 'archive'), ('package', 'archive'), ('打包', 'archive'), ('retention', 'archive'), ('保存期限', 'archive'),
    ('knowledge', 'knowledge'), ('知识', 'knowledge'),
    ('uncertain', 'uncertainty'), ('limit', 'uncertainty'), ('不确定', 'uncertainty'), ('局限', 'uncertainty'), ('gap', 'uncertainty'),
    ('status', 'status'), ('状态', 'status'), ('note', 'status_notes'), ('说明', 'status_notes'), ('summary', 'summary'), ('摘要', 'summary'), ('总结', 'summary'),
    ('result', 'manifest'), ('结果', 'manifest'), ('alias', 'aliases'), ('别名', 'aliases'), ('rule', 'rules_applied'), ('规则', 'rules_applied'), ('naming', 'rules_applied'), ('命名', 'rules_applied'),
]


def merge_fill(mine, yours):
    """a contract field written by the tool and by the agent: records of the tool stay (they are complete and checked), the agent adds what is
    missing. Returns the field and, when the agent's text could not be merged, that text as a note"""
    empty = lambda v: v in (None, '', [], {}) or isinstance(v, dict) and v.get('status') == 'not_produced'
    if empty(mine) or isinstance(mine, str):
        return yours, None
    key = lambda x: next((str(x[k]) for k in ('op_id', 'id', 'doc_id', 'what', 'alias') if x.get(k)), None) if isinstance(x, dict) else str(x)
    if isinstance(mine, list) and isinstance(yours, list):
        out, at = [dict(x) if isinstance(x, dict) else x for x in mine], {}
        for n, x in enumerate(out):
            at.setdefault(key(x), n)
        ids = {w for x in out for w in re.findall(r'[A-Za-z][A-Za-z0-9]*-?\d+', key(x) or '')}
        rest = []
        for y in yours:
            k = key(y)
            if k in at and isinstance(y, dict) and isinstance(out[at[k]], dict):
                x = out[at[k]]
                x.update({f: v for f, v in y.items() if empty(x.get(f)) and not empty(v)})
                if any(f in x and x[f] != v for f, v in y.items()):
                    rest.append(y)
            elif k not in at:
                (rest if ids & set(re.findall(r'[A-Za-z][A-Za-z0-9]*-?\d+', k or '')) else out).append(y)      # the same document under other words: a note, not a second record
        return out, rest or None
    return mine, yours


def add_fill(lay, filled, fill, contract):
    """the agent's own text goes into the contract fields; what cannot be merged with the tool's records stands in agent_notes"""
    notes = {}
    for k, y in (fill or {}).items():
        if k in ('case_id', 'status'):
            continue
        if k not in contract:
            notes[k] = y
            continue
        had = lay.get(k)
        lay[k], rest = merge_fill(had, y)
        if lay[k] is y:
            filled[k] = 'written by the agent'
        elif lay[k] != had:
            filled[k] = f'{filled.get(k) or "same name"}, completed by the agent'
        if rest is not None:
            notes[k] = rest
    if notes:
        lay['agent_notes'] = notes


def map_contract(contract, res):
    filled, out = {}, {}
    for key in contract:
        if key in res:
            filled[key] = 'same name'
            continue
        lk = key.lower()
        named = [(a2, v) for a2, v in sorted(ALIAS, key=lambda t: -len(t[0])) if a2 in lk and v in res]
        if any(a2 not in ('result', '结果', 'list') for a2, _ in named):      # "search_results" is about the searches, not about every file
            named = [x for x in named if x[0] not in ('result', '结果')]
        secs = list(dict.fromkeys(v for _, v in named))
        if not secs:
            ld = json.dumps(contract.get(key), ensure_ascii=False).lower()
            secs = list(dict.fromkeys(v for a2, v in sorted(ALIAS, key=lambda t: -len(t[0])) if a2 in ld and len(a2) >= 4 and v in res))[:1]
        if len(secs) == 1:
            filled[key] = f'= {secs[0]}'
        elif len(secs) > 1:              # a compound name (failures_and_recovery, metadata_manifest): all the sections it names
            filled[key] = '= ' + ' + '.join(secs[:3])
        else:
            out[key], filled[key] = {'status': 'not_produced', 'reason': '没有对应的产出；见 status_notes'}, 'not produced'
    return out, filled


def access_of(st, reg):
    """access as the case gives it per document; what it meant for this run"""
    by, acc = {i['id']: i for i in st['items']}, defaultdict(list)
    for r in reg.values():
        v = ((by.get(r.get('file')) or {}).get('fields', {}).get('meta_access') or {}).get('value') or (r.get('declared') or {}).get('access')
        if v:
            acc[str(v)].append(r['id'])
    if not acc:
        return None
    lim = [d for k, v in acc.items() if re.search(r'restrict|private|confiden|secret|internal|embargo|受限|保密|内部|私有|机密', k, re.I) for d in v]
    return {'per_document': {k: sorted(v) for k, v in acc.items()}, 'limited_documents': lim,
            'handling': rp.lang(st)('索引里保留了权限标记，文件权限位不变，没有对外发布' + (f'；移交资料库之前，需要负责人确认 {", ".join(lim)} 能否给出' if lim else ''), 'the access label stays on the index record and the file mode is unchanged; nothing was published' + (f'; before the library is passed on, the owner has to clear {", ".join(lim)}' if lim else ''))}


def repair_limits(st, work, L):
    """what a reader of a repaired library has to know before trusting it"""
    reg, out = st['registry'], []
    ok = [r['id'] for r in reg.values() if r['state'].startswith(('restored_content', 'restored_missing', 'moved'))]
    if ok:
        out.append(L(f'{", ".join(ok)}：按登记的 sha256 找回，内容可以确认；登记的哈希本身是否正确，资料里无法核对', f'{", ".join(ok)}: recovered by the recorded sha256, so the content is certain; whether the recorded hash itself was right cannot be checked here'))
    nh = [r['id'] for r in reg.values() if r['state'] in ('ok_no_recorded_hash', 'restored_by_name')]
    if nh:
        out.append(L(f'{", ".join(nh)}：案例没有登记哈希，只能按路径或文件名认定', f'{", ".join(nh)}: the case records no hash, identified by path or file name only'))
    if any(c['kind'] == 'newer' and c.get('by') != 'hash' for c in st.get('claims', [])):
        out.append(L('版本先后依据行政说明，不是出版方的修订记录：见 version_graph 各条的 basis', 'version order rests on administrative notes, not on publisher revisions: see basis of each edge'))
    told = set()
    for s in st.get('search') or []:
        for c in s.get('conflicts') or []:
            if (c['a'], c['b']) not in told:
                told.add((c['a'], c['b']))
                out.append(L(f'{s["id"]}：两份现行文档说法不同，资料里没有说明以哪份为准：{c["a"]} | {c["b"]}', f'{s["id"]}: two current documents disagree and the library does not say which one holds: {c["a"]} | {c["b"]}'))
    for w in work:
        if w.get('limits') and w.get('action') and 'basis' not in w['limits']:
            out.append(f'{w["op_id"]} ({w["action"]} {w.get("target") or ""}): {w["limits"]}')
    return out


def build_result(a, st, answers=None, fill=None, final=False):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    items = st['items']
    by = {i['id']: i for i in items}
    ing = st.get('ingest') or {}
    rows = ing.get('rows') or []
    rmap = {r['id']: r for r in rows}
    answers = answers if answers is not None else st.get('answers')
    fill = fill if fill is not None else st.get('fill')
    probs = [{'file': i['path'], 'problem': p} for i in items for p in i['problems']]
    inv = [{'id': i['id'], 'path': i['path'], 'type': i.get('type'), 'size': i.get('size'), 'sha256': short(i.get('sha256')), 'status': i['status'],
            **({'mode': i.get('mode')} if i['status'] != 'ok' else {}), **({'from_archive': i['expanded_from']} if i.get('expanded_from') else {}),
            **({'problems': i['problems']} if i['problems'] else {})} for i in items]
    meta = []
    for i in items:                       # one compact row per file; every candidate value with its source: work/manifest_full.json
        ch = i.get('chosen') or {}
        m = {'file': i['path']}
        for f, v in ch.items():
            m[f] = clip(v['value'], 90)
        groups = {}
        for f, v in ch.items():
            if v.get('from'):
                groups.setdefault(src_label(v['from'], i['path']), []).append(f)
        if groups:
            m['from'] = '; '.join(f'{",".join(fs)} <- {g}' for g, fs in groups.items())
        oth = {f: [clip(x, 60) for x in (v['other_values'] if isinstance(v['other_values'], list) else [v['other_values']])][:2] for f, v in ch.items() if v.get('other_values')}
        if oth:
            m['other_values'] = oth
        if i.get('missing_fields'):
            m['missing'] = i['missing_fields']
        meta.append(m)
    reg = st.get('registry') or {}
    lib_of = {r['source']: 'library/' + r['target'] for r in reversed(rows) if r.get('target')}
    r_id = {r['file']: r['id'] for r in reg.values() if r.get('file')}
    manifest = [{'id': r['id'], 'source': r['source'], 'action': r['action'], 'library_path': ('library/' + r['target']) if r.get('target') else None,
                 'verified_after_copy': r.get('verified'), 'doc_id': r.get('doc_id'), 'version': r.get('version_order'),
                 'role': r.get('version_role'), 'current': r.get('current'), **({'case_id': r_id[r['id']]} if r['id'] in r_id else {}), **({'role_in_case': r['role_in_case']} if r.get('role_in_case') and r['id'] not in r_id else {}), **({'duplicate_of': by[r['duplicate_of']]['path']} if r.get('duplicate_of') else {}),
                 **({'reason': r['reason']} if r.get('reason') else {}), **({'conflict': r['conflict']} if r.get('conflict') else {})} for r in rows] or \
               [{'id': i['id'], 'source': i['path'], 'action': 'not ingested yet', 'sha256': short(i.get('sha256'))} for i in items]
    docs = compact_docs(st)
    vers = brief_docs(docs)
    L = lambda zh, en: zh if st.get('lang', 'zh') == 'zh' else en
    repair = bool((ing.get('plan') or {}).get('targets') and len(reg) > 1)
    if repair:                            # the case's own ids; wrong content set aside is no version
        for m in manifest:
            m['doc_id'] = m.pop('case_id', None)
            if m['role'] == 'displaced' or m['doc_id'] is None:
                m.update(version=None, role=m.pop('role_in_case', None) or ('identical copy' if m.get('duplicate_of') else None), current=None)
        meta = [{'doc_id': r_id[i['id']], **m} for i, m in zip(items, meta) if i['id'] in r_id]
        for m in meta:
            m['missing'] = [f for f in m.get('missing', []) if f in {str(k).lower().replace('doc_type', 'type') for t in st.get('tables', []) for k in t['columns']} and f in PRIORITY] or None
        meta = sorted([{k: v for k, v in {**m, 'file': lib_of.get(m['file'], m['file'])}.items() if v is not None} for m in meta], key=lambda m: str(m['doc_id']))
    p_id = {by[f]['path']: i for f, i in r_id.items()}
    for v in vers if isinstance(vers, list) else []:      # the case's own document ids next to the file names
        ids = {p: i for p, i in p_id.items() if p in json.dumps(v, ensure_ascii=False)} if 'chain' in v or 'current' in v else {}
        if ids:
            v['case_ids'] = {Path(p).name: i for p, i in ids.items()}
    if (ing.get('plan') or {}).get('targets') and len(reg) > 1:
        vers = rp.doc_graph(st, by)
    notes_adm = [f'{c["at"]}: {clip(c["text"], 220)}' for c in st.get('claims', []) if c['kind'] == 'newer' and c['at'].startswith('case.json') and c.get('by') != 'hash']
    if notes_adm and isinstance(vers, list):
        vers.append({'version_notes_in_case': notes_adm, 'meaning': 'administrative statements of the case, quoted; they order the files, they are not publisher revisions'})
    work = rp.close_ops(st, out) if st.get('ops') else []
    st['work_closed'] = work
    unresolved = [{'what': f'work order {w["op_id"]}: {w.get("action")} {w.get("target") or ""}'.strip(), 'status': w['status'], 'why': clip('; '.join(str(x.get('evidence')) for x in w.get('items', []) if x.get('evidence') and str(x.get('status', x.get('state'))) in ('not_possible', 'missing', 'candidate_not_confirmed', 'unreadable', 'changed_no_good_copy')) or w.get('evidence') or w.get('what'), 300)}
                  for w in work if w['status'] in ('not_possible', 'failed', 'needs_agent', 'done_with_open_items', 'planned')]
    for u in unresolved:                              # a document that exists nowhere also leaves the rebuilt index: say it here, not only in index_changes.csv
        gone = [r['id'] for r in reg.values() if r['state'] == 'missing' and re.search(r'(?<![\w-])' + re.escape(r['id']) + r'(?![\w-])', u['what'])]
        if gone and (st.get('index_rebuilt') or {}).get('file'):
            u['index'] = L(f'{", ".join(gone)}：没有文件可指，新索引里不列这一行；原来的行保留在 ' + (st['index_rebuilt']['file'] + ' 的 missing_entries' if st['index_rebuilt']['file'].endswith('.json') else 'index_changes.csv') + '，library_index.csv 里标为 missing', f'{", ".join(gone)}: no row in the rebuilt index (there is no file to point to); ' + ('old row kept under missing_entries in ' + st['index_rebuilt']['file'] if st['index_rebuilt']['file'].endswith('.json') else 'old row kept in index_changes.csv') + ' and listed as missing in library_index.csv')
    named_docs = ' '.join(u['what'] for u in unresolved)
    unresolved += [{'what': f'document {r["id"]} ({r["path"]})', 'status': r['state'], 'why': clip(r['evidence'], 300)} for r in reg.values()
                   if r['state'] in ('missing', 'candidate_not_confirmed', 'unreadable', 'changed_no_good_copy', 'restored_by_name') and r['id'] not in named_docs]
    dups = [{'kept': by[d['kept']]['path'], 'copies': [by[c]['path'] for c in d['copies']], 'sha256': short(d['sha256']), 'judged_by': 'identical sha256 (content), not by name'}
            for doc in st['docs'] for d in doc['duplicates']]
    if (ing.get('plan') or {}).get('targets'):
        dups = [{**d, 'kept': lib_of.get(d['kept'], d['kept']), 'kept_from': d['kept']} for d in dups]
    failures = {'skipped_or_failed': [{'file': r['source'], 'action': r['action'], 'reason': r.get('reason')} for r in rows if r['action'] in ('skipped', 'failed')],
                'name_conflicts': [{'file': r['source'], 'conflict': r['conflict']} for r in rows if r.get('conflict')],
                'problems_found': probs, 'missing_materials': st.get('missing_materials') or [],
                'version_conflicts': [{'doc_id': d['doc_id'], 'conflict': c} for d in st['docs'] for c in d['conflicts']],
                'metadata_conflicts': st.get('meta_conflicts') or []}
    if repair:
        failures = {'documents': rp.problems_of(st), **failures}
    if not rows:
        failures['not_done'] = 'ingest has not run yet: nothing has been copied'
    ops_counts = ing.get('counts') or {}
    recovery = {'how': 'recovery.sh: "sh recovery.sh restore F003" copies one file back from its source; "sh recovery.sh undo" removes everything this ingest copied; "sha256sum -c SHA256SUMS" checks the copies',
                'verify': st.get('verify') or 'not run', 'index_reconciliation': 'see index.old_index_check',
                'damaged_or_unreadable': [p for p in probs if re.search(r'damaged|truncated|empty|cannot|unreadable|permission', p['problem'])]}
    if reg:
        recovery['documents'] = [{'id': r['id'], 'path': r.get('new_path') or r['path'], 'state': r['state'], 'evidence': clip(r['evidence'], 260)} for r in reg.values() if r['state'] not in ('ok', 'ok_no_recorded_hash')]
        recovery['document_states'] = dict(Counter(r['state'] for r in reg.values()))
    if isinstance(st.get('verify'), dict):
        recovery['drill'] = st['verify'].get('recovery_drill')
        recovery['verify'] = {k: v for k, v in st['verify'].items() if k != 'recovery_drill'}
    search = st.get('search') or []
    answers = tidy_answers(st, answers)
    ans = {'answers': answers or None, 'search_runs': [{'id': s['id'], 'question': clip(s['question'], 160), 'top': [{'file': h['file'], 'library_path': h.get('library_path'), 'is_current': h.get('is_current'),
                                                                                                 'matched': clip(h.get('matched'), 160)} for h in s['candidates'][:2]], **({'words_in_no_file': s['words_in_no_file']} if s.get('words_in_no_file') else {})} for s in search],
           'questions_found_in_case': st.get('questions') or []}
    verify_ok = isinstance(st.get('verify'), dict) and not st['verify']['missing'] and not st['verify']['changed']
    answered = {str(x.get('id')) for x in (answers or []) if isinstance(x, dict) and x.get('answer') not in (None, '')}
    unanswered = [q['id'] for q in (st.get('questions') or []) if q['id'] not in answered]
    not_done = [r for r in rows if r['action'] in ('failed', 'skipped')]
    complete = bool(final and rows and verify_ok and not not_done and not unanswered
                    and not (unresolved and (work or (ing.get('plan') or {}).get('targets'))))      # stale rows of an old index are reported, they do not make an ingest incomplete
    if complete and isinstance(fill, dict) and str(fill.get('status', '')).lower() in ('partial', 'failed'):
        complete = False                      # the agent may lower the status (never raise it)
    notes = []
    if not rows:
        notes.append(L('还没有入库（ingest 未运行）：以下只是盘点和分析', 'nothing has been delivered yet (ingest not run): inventory and analysis only'))
    if rows and not verify_ok:
        notes.append(L('入库后的校验未运行或有不一致：见 recovery.verify', 'the check after delivery has not run or found differences: see recovery.verify'))
    if unanswered:
        notes.append(L(f'{len(unanswered)}/{len(st.get("questions") or [])} 个检索问题还没有答案：{unanswered}（result --answers）', f'{len(unanswered)} of {len(st.get("questions") or [])} questions have no answer yet: {unanswered}'))
    for r in rows:
        if r['action'] in ('skipped', 'failed'):
            notes.append(f'{r["source"]}: {r["action"]} ({r.get("reason")})' + L(' — 未入库，所以整体状态是 partial', ' — not delivered, so the status is partial'))
    for u in unresolved:
        notes.append(f'{u["what"]}: {u["status"]} ({u["why"]})')
    unc = repair_limits(st, work, L) if repair else [L('重复只按内容（sha256）判定；“同一文档的不同版本”由别名表、说明文件、DOI/题名、去掉版本标记后的文件名和正文相似度共同判断，每组的依据写在 versions[].grouped_because', 'duplicates are judged by content (sha256) only; versions of one document are grouped by alias tables, notes, DOI/title, name without version marks and text overlap (versions[].grouped_because)'),
           L('版本先后以说明文件为准，其次是版本号、文件名日期、内嵌日期，最后才是修改时间（拷贝会改变修改时间）；依据写在 supersedes[].because', 'version order follows notes, then version numbers, dates in names, embedded dates, and modification time last (copying changes it): supersedes[].because')]
    if any(i.get('text_note', '').startswith('no text') for i in items):
        unc.append(L('有 PDF 没有文字层（可能是扫描件）：这些文件的正文相似度和 DOI 没有读到', 'some PDFs have no text layer (scans?): their text and DOI were not read'))
    by_hand = [i['path'] for i in items if str(i.get('text_note', '')).startswith('built-in PDF reader')]
    if by_hand:
        unc.append(L(f'环境里没有 pdftotext，{len(by_hand)} 个 PDF 的正文由内置读取器读出：分栏、公式和特殊字体可能读错，关键数字请对照原文', f'no pdftotext here: {len(by_hand)} PDFs were read by the built-in reader; columns, formulas and special fonts may be wrong, check key numbers against the original'))
    unread = [i['path'] for i in items if re.search(r'font-specific|not readable|encrypted PDF', str(i.get('text_note', '')))]
    if unread:
        unc.append(L('以下 PDF 的正文没有读到（需要 pdftotext 或其他 PDF 工具）：', 'text of these PDFs was not read (a PDF tool is needed): ') + '; '.join(unread[:10]))
    miss = Counter(f for i in items for f in i.get('missing_fields', []))
    if miss and not repair:
        unc.append(L('字段缺失（文件数）：', 'fields missing (number of files): ') + ', '.join(f'{k} {v}' for k, v in miss.most_common()) + L('；缺失的字段留空，没有补猜', '; left empty, not guessed'))
    summary = {'files_found': len(items), 'readable': sum(1 for i in items if i['status'] == 'ok'), 'documents': len(st['docs']),
               'documents_with_several_versions': sum(1 for d in st['docs'] if len(d['versions']) > 1), 'identical_copies': sum(len(d['copies']) for d in [x for doc in st['docs'] for x in doc['duplicates']]),
               'ingest': ops_counts or 'not run', 'verified_copies': sum(1 for r in rows if r.get('verified')), 'template': (ing.get('plan') or st['plan'])['template'],
               'archive': (st.get('archive') or {}).get('file'), 'questions': len(st.get('questions') or []), 'answers': len(answers or [])}
    res = {
        'case_id': st.get('case_id'), 'status': 'complete' if complete else 'partial', 'summary': summary,
        'inventory': inv, 'manifest': manifest, 'directory': {'root': 'library/', 'template': summary['template'], 'template_from': (ing.get('plan') or st['plan']).get('template_from'),
                                                             'tree_file': 'directory_tree.txt', 'tree': (out / 'directory_tree.txt').read_text(encoding='utf-8').splitlines()[:60] if (out / 'directory_tree.txt').exists() else None},
        'metadata': meta, 'versions': vers, 'duplicates': dups,
        'checksums': {'algorithm': 'sha256', 'file': 'SHA256SUMS', 'per_file': 'full source and copy hashes: manifest.csv (sha256_source, sha256_target); manifest and inventory in result.json show the first 16 hex digits, operations and the index the full hash', 'verified_after_copy': 'manifest[].verified_after_copy', 'verify': st.get('verify') or 'not run'},
        'operations': {**({'work_order': work} if work else {}), 'counts': ops_counts, 'log': 'ops.jsonl (one JSON line per operation: time, op, file, target, sha256, outcome)', 'files': ['manifest.csv', 'versions.json', 'library_index.csv', 'SHA256SUMS', 'recovery.sh', 'directory_tree.txt']},
        'provenance': {'source_root': st['root'], **({'documents': rp.sources_of(st)} if repair else {}), 'tables_used': [{k: v for k, v in t.items() if k in ('file', 'rows', 'rows_matched_to_files', 'roles')} for t in st.get('tables', [])][:20], 'notes_used': [f'{c["kind"]} @ {c["at"]}: {clip(c["text"], 100)}' for c in st.get('claims', [])][:15],
                       'notes_total': len(st.get('claims', [])),
                       'field_sources': 'metadata[].from: table row/column, embedded document property, text line or file name; every candidate value: manifest_full.json in the work folder and in the archive'},
        'permissions': {'source_modes': dict(Counter(i.get('mode') for i in items if i.get('mode'))), 'no_permission': [i['path'] for i in items if i['status'] == 'no_permission'],
                        'access_scope': access_of(st, reg) or (ing.get('plan') or st['plan']).get('access') or 'not stated in the case', 'sources_modified': False},
        'failures': failures, 'recovery': recovery, 'index': {**(st.get('index_rebuilt') or {}), 'table': 'library_index.csv (full hashes)', 'old_index_check': st.get('reconcile')},
        'unresolved': unresolved or 'nothing left open',
        'aliases': [{k: v for k, v in {**x, 'file': lib_of.get(x.get('file'), x.get('file'))}.items() if v} for x in st.get('alias_map') or []], 'answers': ans,
        'archive': {**st['archive'], 'sha256': short(st['archive'].get('sha256')), 'sha256_file': st['archive']['file'] + '.sha256'} if st.get('archive') else 'not run',
        'rules_applied': {'rules_found': clip(st.get('rules'), 600), 'plan': ing.get('plan') or st['plan']},
        'status_notes': notes, 'uncertainty': unc, 'change_records': [f'{c["at"]} {clip(c["what"], 140)}' for c in st.get('changes', [])][-12:], 'tool': f'rfl {VERSION}', 'generated': NOW(),
    }
    if repair:                            # one record per document / per work-order item, as a contract asks for them; the bookkeeping around them has its own keys
        ix = st.get('index_rebuilt') or {}
        res['index'] = rp.index_records(st)
        res['index_file'] = {**{k: v for k, v in ix.items()}, 'table': 'library_index.csv'}
        if work:
            res['operation_log'] = {k: v for k, v in res['operations'].items() if k != 'work_order'}
            res['operations'] = work
        al = st.get('alias_map') or []
        if al and all(x.get('doc_id') for x in al):
            res['alias_details'] = [{'alias': x['alias'], 'doc_id': x['doc_id'], 'path': lib_of.get(x.get('file'), x.get('file')) or (reg.get(x['doc_id']) or {}).get('path'), 'stated_at': x['at']} for x in al]
            res['aliases'] = {x['alias']: x['doc_id'] for x in al}
        if answers:
            res['search_runs'] = ans['search_runs']
            res['answers'] = answers
    res['knowledge'] = {'documents': len(docs), 'see': 'versions'}
    extra, filled = map_contract(st.get('contract') or {}, res)
    # layout: case_id, status, the case's own fields (case order, content written once), contract_map, then the rest
    lay = {'case_id': res['case_id'], 'status': res['status']}
    moved = {}
    for key in st.get('contract') or {}:
        if key in lay:
            continue
        how = filled.get(key, '')
        srcs = how[2:].split(' + ') if how.startswith('= ') else []
        if srcs and all(x in moved for x in srcs):
            lay[key] = f'同 {", ".join(moved[x] for x in srcs)}' + L('（同一份内容只写一次）', ' (same content, written once)')
            continue
        if len(srcs) == 1:
            moved[srcs[0]] = key
            lay[key] = res[srcs[0]]
        elif srcs:
            lay[key] = {}
            for x in srcs:
                lay[key][x] = res[x] if x not in moved else f'见 {moved[x]}' if st.get('lang') == 'zh' else f'see {moved[x]}'
                moved.setdefault(x, key)
        else:
            lay[key] = extra.get(key, res.get(key))
    add_fill(lay, filled, fill if isinstance(fill, dict) else {}, st.get('contract') or {})
    lay['contract_map'] = filled
    for k, v in res.items():                       # pointers only when no contract names the field; the two lists that repeat manifest.csv go there
        if k in lay or k in moved and moved[k] in lay and st.get('contract') and not QA_MODE:      # kbqa follows the pointers
            continue
        if st.get('contract') and k in ('inventory', 'knowledge') and rows and not QA_MODE:
            continue
        lay[k] = f'见 {moved[k]}（同一份内容只写一次）' if k in moved else v
    lay = fit(lay, keep=set(st.get('contract') or {}))
    (out / 'result.json').write_text(pretty(lay) + '\n', encoding='utf-8')
    md = [f'# 资料入库结果 {res["case_id"]}（{res["status"]}）', '', '## 概况'] + [f'- {k}: {v}' for k, v in summary.items()]
    md += ['', '## 版本与重复']
    if repair:
        md += [f'- {e["newer"]} 替代 {e["older"]}（{e["basis"]}；{e["evidence"]}）' for e in vers['edges'] if isinstance(e, dict)] + [f'- 内容相同的副本：{c["kept"]} = {", ".join(c["identical_copies"])}' for c in vers.get('identical_copies', [])]
        md += ['', '## 修复前的问题与处理'] + [f'- {x["doc_id"]}：{x["problem"]} -> {x["handling"]}（{x["evidence"]}）' for x in failures['documents']]
        md += ['', '## 工单'] + [f'- {w["op_id"]} {w.get("action")} {w.get("target") or ""}：{w["status"]}' + (f'；{w["limits"]}' if w.get('limits') else '') for w in work]
    for d in docs if not repair else []:
        if len(d['versions']) > 1 or any(v['same_content_copies'] for v in d['versions']):
            md.append(f'- {d["doc_id"]} {d["label"][:60]}：当前 {d["current"]}（{d["current_because"]}）')
            for s in d['supersedes']:
                md.append(f'  - {s["newer"]} 替代 {s["older"]}（{s["because"]}）')
            for v in d['versions']:
                if v['same_content_copies']:
                    md.append(f'  - 内容相同的副本：{v["file"]} = {", ".join(v["same_content_copies"])}')
    md += ['', '## 跳过/失败/冲突'] + [f'- {x["file"]}: {x["action"]} {x["reason"]}' for x in failures['skipped_or_failed']] + [f'- {x["file"]}: {x["conflict"]}' for x in failures['name_conflicts']]
    md += ['', '## 状态说明'] + [f'- {n}' for n in notes] + ['', '## 不确定性'] + [f'- {u}' for u in unc]
    (out / 'result.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    return lay


def result(a):
    st = load(a)
    answers = json.loads(Path(a.answers).read_text(encoding='utf-8')) if a.answers else st.get('answers')
    fill = json.loads(Path(a.fill).read_text(encoding='utf-8')) if a.fill else st.get('fill')
    if answers is not None:
        known = {i['id'] for i in st['items']} | {i['path'] for i in st['items']}
        for x in answers if isinstance(answers, list) else []:
            bad = [f for f in (x.get('files') or []) if f not in known]
            if bad:
                x['files_not_in_inventory'] = bad
        st['answers'] = answers
    if fill is not None:
        st['fill'] = fill
    if getattr(a, 'todo', None):                          # one file with both: {"answers": [...], "ops": [...]}
        t = json.loads(Path(a.todo).read_text(encoding='utf-8'))
        answers = st['answers'] = t.get('answers') or answers
        st['op_notes'] = [x for x in t.get('ops') or [] if x.get('status')]
    if getattr(a, 'ops', None):
        st['op_notes'] = json.loads(Path(a.ops).read_text(encoding='utf-8'))
    st['changes'].append({'at': NOW(), 'what': 'result' + (' --final' if a.final else '')})
    save(a, st)
    lay = build_result(a, st, answers, fill, a.final)
    problems = check(a, st, lay)
    print(f'result.json：status={lay["status"]}；合同字段 {lay["contract_map"]}')
    print('自查：' + ('通过' if not problems else '；'.join(problems)))


def check(a, st, lay):
    p = []
    for k in st.get('contract') or {}:
        if k not in lay:
            p.append(f'合同字段缺失 {k}')
    if lay.get('case_id') != st.get('case_id'):
        p.append('case_id 不一致')
    rows = (st.get('ingest') or {}).get('rows') or []
    acc = {r['id'] for r in rows}
    lost = [i['path'] for i in st['items'] if i['id'] not in acc]
    if rows and lost:
        p.append(f'{len(lost)} 个文件在清单里没有去向：{lost[:5]}')
    if not rows:
        p.append('还没 ingest')
    answered = {str(x.get('id')) for x in (st.get('answers') or []) if isinstance(x, dict) and x.get('answer')}
    left = [q['id'] for q in (st.get('questions') or []) if q['id'] not in answered]
    todo = [w['op_id'] for w in st.get('work_closed') or [] if w['status'] == 'needs_agent']
    if todo:
        p.append(f'工单还有要你处理的条目：{todo}（做完写 ops.json，再 result --ops）')
    for x in tidy_answers(st, st.get('answers') or []) if rows else []:
        if x.get('numbers_in_no_file'):
            p.append(f'{x.get("id")} 的答案里有资料中找不到的数字 {x["numbers_in_no_file"]}：改正，或在该答案里加 "computed": "怎么算出来的"')
    if left:
        p.append(f'检索问题未作答：{left}（answers.json 的 id 要和 ask 打印的 [id] 一致）')
    return p


def auto_answers(st):
    """per question: the two best files and the lines that matched, the answer left empty"""
    by = {i['id']: i['path'] for i in st['items']}
    shut = {by[f] for r in (st.get('registry') or {}).values() for f in (r.get('rejected') or []) + [r.get('wrong_file')] if f in by}
    back = {by[r['file']] for r in (st.get('registry') or {}).values() if r.get('file') and str(r['state']).startswith('restored')}      # the input library still holds the wrong file
    tag = lambda h: ' (restored from ' + h['file'] + ')' if h['file'] in back else '' if h['is_current'] else ' (not current)'
    return [{'id': s['id'], 'question': s['question'], 'answer': '', 'files': [h['file'] for h in s['candidates'] if h['file'] not in shut][:2],
            'evidence': [f'{h["doc_id"]} {"library/" + h["library_path"] if h["library_path"] else h["file"]}{tag(h)}: {m}' for h in [h for h in s['candidates'] if h['file'] not in shut][:3] for m in [m for m in h['matched'] if m.startswith('line ')][:4] or h['matched'][:2]],
            **({'words_in_no_file': s['words_in_no_file']} if s['words_in_no_file'] else {}), **({'conflicts': s['conflicts']} if s.get('conflicts') else {}),
            **({'named_document_is_lost': s['named_document_is_lost']} if s.get('named_document_is_lost') else {})} for s in st.get('search') or []]


def write_todo(a, st):
    """todo.json: what only the agent can do, ids and evidence filled in, answers left empty (an empty answer counts as unanswered)"""
    ans = auto_answers(st)
    ops = [{'op_id': w['op_id'], 'action': w.get('action'), 'target': w.get('target'), 'detail': w.get('what'), 'status': '', 'result': '', 'evidence': ''} for w in (rp.close_ops(st, Path(a.out)) if st.get('ops') else []) if w['status'] == 'needs_agent']
    if not ans and not ops:
        return None
    p = Path(a.work) / 'todo.json'
    p.write_text(json.dumps({'answers': ans, 'ops': ops}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return str(p)


# ============================================================================ CLI
def auto(a):
    """one call: start -> ingest (case template or default) -> verify -> ask (case questions) -> archive -> result (not final)"""
    start(a)
    print('\n===== ingest')
    a.plan = getattr(a, 'plan', None)
    a.old_versions = getattr(a, 'old_versions', None)
    a.duplicates = getattr(a, 'duplicates', None)
    ingest(a)
    print('\n===== verify')
    verify(a)
    st = load(a)
    if st.get('questions'):
        print('\n===== ask (questions of the case)')
        a.questions, a.all = [], True
        ask(a)
    if not a.no_archive:
        print('\n===== archive')
        archive(a)
    st = load(a)
    if st.get('ops'):
        print('\n===== work order')
        for w in rp.close_ops(st, Path(a.out)):
            print(f'  {w["op_id"]} {w.get("action")} {w.get("target") or ""}：{w["status"]}' + (f'；{w.get("result") or w.get("what") or ""}' if w.get('result') or w.get('what') else ''))
    todo = write_todo(a, st)
    if todo:
        print(f'\n下一步：{todo} 里是留给你的部分（{len(st.get("questions") or [])} 个问题，编号和证据已填好；needs_agent 的工单条目）。填 answer / status / result，再 result --todo {todo} --final。'
              '规则或目录不对就写 plan.json 重跑 ingest --plan（不会重复复制）')
    else:
        print('\n下一步：没有问题和待办，直接 result --final；规则或目录不对就写 plan.json 重跑 ingest --plan（不会重复复制）')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='rfl.py', description='research file library: inventory, versions, ingest, archive')
    ap.add_argument('--case', default=os.environ.get('RFL_CASE', '/input/case.json'))
    ap.add_argument('--task', default=os.environ.get('RFL_TASK'))
    ap.add_argument('--materials', default=os.environ.get('RFL_MATERIALS'), help='folder with the files (default: the folder of case.json)')
    ap.add_argument('--work', default=os.environ.get('RFL_WORK', '/app/work'))
    ap.add_argument('--out', default=os.environ.get('RFL_OUT', '/app/output'))
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('start', help='inventory, hashes, fields with sources, duplicates, version chains, notes, old index check; partial result.json')
    p = sub.add_parser('auto', help='one call: start + ingest + verify + ask (case questions) + archive + result')
    p.add_argument('--template', help='directory template (default: the case rule, else {category}/{doc}/{name})')
    p.add_argument('--no-archive', dest='no_archive', action='store_true')
    p = sub.add_parser('ingest', help='copy every file into out/library by the template (never move/overwrite), verify hashes, write manifest/log/recovery')
    p.add_argument('--plan', help='plan.json: template, old_versions (subfolder|suffix|same), duplicates (record_only|copy), doc_names {D001: name}, overrides {F001: {field: value}}, retention, access')
    p.add_argument('--template', help='e.g. "{project}/{year}/{category}/{name}"; fields: category doc doc_id name stem ext year project author version type date instrument')
    p.add_argument('--old-versions', dest='old_versions', choices=['subfolder', 'suffix', 'same'])
    p.add_argument('--duplicates', choices=['record_only', 'copy'])
    sub.add_parser('verify', help='re-hash every delivered copy against the manifest')
    p = sub.add_parser('ask', help='search the library (fields with sources + text) for each question')
    p.add_argument('questions', nargs='*')
    p.add_argument('--all', action='store_true', help='the questions found in the case')
    sub.add_parser('archive', help='zip library + manifest + checksums, re-read and verify every member')
    p = sub.add_parser('result', help='write result.json (case contract first) and self-check')
    p.add_argument('--answers', help='answers.json: [{"id": "Q1", "question": "...", "answer": "...", "files": ["F003"], "evidence": "manifest/version/text line"}]')
    p.add_argument('--fill', help='fill.json {contract_field: value} for fields that need your own text')
    p.add_argument('--todo', help='todo.json written by auto, filled in: {"answers": [...], "ops": [...]} — instead of --answers and --ops')
    p.add_argument('--ops', help='ops.json: [{"op_id": "W8", "status": "done", "result": "...", "evidence": "file and line"}] for work-order items the tool leaves to you (needs_agent)')
    p.add_argument('--final', action='store_true')
    a = ap.parse_args(argv)
    {'start': start, 'auto': auto, 'ingest': ingest, 'verify': verify, 'ask': ask, 'archive': archive, 'result': result}[a.cmd](a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
