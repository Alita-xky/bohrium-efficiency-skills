#!/usr/bin/env python3
"""Build a development case for rfl.py (synthetic files written by this script; nothing real or private).
usage: python3 make_dev_case.py OUT_DIR   ->  OUT_DIR/case.json, OUT_DIR/task.md, OUT_DIR/materials/..."""
import json, os, sys, zipfile, hashlib, io
from pathlib import Path

out = Path(sys.argv[1]); m = out / 'materials'; m.mkdir(parents=True, exist_ok=True)

def pdf(title, author, created, lines, truncated=False):
    text = ' '.join(f'({l}) Tj T*' for l in lines)
    stream = f'BT /F1 11 Tf 14 TL 72 720 Td {text} ET'.encode()
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
            b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream',
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
            f'<< /Title ({title}) /Author ({author}) /CreationDate (D:{created}) /Producer (devcase) >>'.encode()]
    buf, offs = io.BytesIO(), []
    buf.write(b'%PDF-1.4\n')
    for i, o in enumerate(objs, 1):
        offs.append(buf.tell()); buf.write(f'{i} 0 obj\n'.encode() + o + b'\nendobj\n')
    x = buf.tell()
    buf.write(f'xref\n0 {len(objs)+1}\n0000000000 65535 f \n'.encode() + b''.join(f'{o:010d} 00000 n \n'.encode() for o in offs))
    buf.write(f'trailer\n<< /Size {len(objs)+1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n{x}\n%%EOF\n'.encode())
    b = buf.getvalue()
    return b[: len(b) // 2] if truncated else b

def docx(title, creator, modified, paras):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('docProps/core.xml', f'<?xml version="1.0"?><cp:coreProperties xmlns:cp="x" xmlns:dc="y" xmlns:dcterms="z"><dc:title>{title}</dc:title><dc:creator>{creator}</dc:creator><dcterms:modified>{modified}</dcterms:modified><cp:revision>3</cp:revision></cp:coreProperties>')
        z.writestr('word/document.xml', '<w:document><w:body>' + ''.join(f'<w:p><w:r><w:t>{p}</w:t></w:r></w:p>' for p in paras) + '</w:body></w:document>')
    return b.getvalue()

body1 = ['Thermal stability of perovskite films under humidity', 'We report XRD measurements of MAPbI3 films aged at 85 percent humidity.',
         'Samples were annealed at 100 C for 10 min.', 'Peak at 12.7 degrees indicates PbI2 formation after 48 h.', 'Conclusion: encapsulation delays degradation.']
body2 = body1[:3] + ['Peak at 12.7 degrees indicates PbI2 formation after 36 h (corrected time axis).', 'Additional Raman data confirm the trend.', 'Conclusion: encapsulation delays degradation by about 2x.']
files = {
 'manuscripts/perovskite_draft_v1.pdf': pdf('Thermal stability of perovskite films', 'Li Wei', '20230301090000', body1),
 'manuscripts/perovskite_draft_v2.pdf': pdf('Thermal stability of perovskite films', 'Li Wei; Zhang Min', '20230410090000', body2),
 'shared/from_Zhang/perovskite_draft_v2 (1).pdf': None,      # exact copy of v2, filled below
 'manuscripts/perovskite_submitted_final.pdf': pdf('Thermal stability of perovskite films under humidity', 'Li Wei; Zhang Min', '20230502090000', body2 + ['Acknowledgements: NSF grant PV-2023-07.']),
 'reports/项目结题报告.docx': docx('PV-2023-07 结题报告', 'Zhang Min', '2023-12-20T10:00:00Z', ['项目编号 PV-2023-07', '本项目完成钙钛矿薄膜湿热老化测试', '共采集 XRD 谱 48 条']),
 'backup/report_final_copy.docx': None,                        # same bytes as the Chinese-named report
 'raw/XRD_2023-05-12.csv': 'two_theta,intensity\n10.0,120\n12.7,980\n14.1,4300\n',
 'raw/XRD_2023-05-12_fixed.csv': 'two_theta,intensity\n10.0,118\n12.7,975\n14.1,4310\n28.4,2200\n',
 'raw/测试 数据#1.txt': '湿度箱温度记录 2023-05-11\n85%RH 85C\n',
 'figures/fig2_xrd.png': bytes.fromhex('89504e470d0a1a0a' '0000000d49484452' '00000280000001e0' '0806000000') + b'\x00' * 64,
 'manuscripts/perovskite_draft_v3_broken.pdf': pdf('Thermal stability of perovskite films', 'Li Wei', '20230420090000', body2, truncated=True),
 'admin/version_notes.txt': ('2023-04-10 perovskite_draft_v2.pdf 替代 perovskite_draft_v1.pdf（修正了时间轴）\n'
                             '2023-04-21 perovskite_draft_v3_broken.pdf 文件损坏，打不开，作废\n'
                             '2023-05-02 perovskite_submitted_final.pdf 为最终投稿版，以此为准\n'
                             'XRD_2023-05-12_fixed.csv supersedes XRD_2023-05-12.csv (detector offset corrected, one peak added)\n'
                             'report_final_copy.docx 是 项目结题报告.docx 的备份副本\n'),
 'admin/aliases.csv': 'alias,canonical\nPV report,项目结题报告.docx\nfinal paper,perovskite_submitted_final.pdf\n',
 'admin/metadata.csv': ('file,title,author,year,project,instrument,type\n'
                        'XRD_2023-05-12.csv,MAPbI3 film XRD after 48h damp heat,Zhang Min,2023,PV-2023-07,Rigaku SmartLab,raw_data\n'
                        'XRD_2023-05-12_fixed.csv,MAPbI3 film XRD after 48h damp heat (offset corrected),Zhang Min,2023,PV-2023-07,Rigaku SmartLab,raw_data\n'
                        'perovskite_submitted_final.pdf,Thermal stability of perovskite films under humidity,Li Wei; Zhang Min,2023,PV-2023-07,,manuscript\n'
                        '项目结题报告.docx,PV-2023-07 结题报告,Zhang Min,2023,PV-2023-07,,report\n'),
 'admin/old_index.csv': None,
 'restricted/restricted_raw.dat': b'\x00\x01instrument dump',
}
data = {}
for k, v in files.items():
    if v is not None:
        data[k] = v.encode() if isinstance(v, str) else v
data['shared/from_Zhang/perovskite_draft_v2 (1).pdf'] = data['manuscripts/perovskite_draft_v2.pdf']
data['backup/report_final_copy.docx'] = data['reports/项目结题报告.docx']
z = io.BytesIO()
with zipfile.ZipFile(z, 'w') as zz:
    zz.writestr('supplement/table_S1.csv', 'sample,thickness_nm\nA,420\nB,415\n')
    zz.writestr('supplement/readme.txt', 'Supplementary table for the perovskite paper\n')
data['supplement_2023.zip'] = z.getvalue()
sha = lambda b: hashlib.sha256(b).hexdigest()
data['admin/old_index.csv'] = ('path,sha256\n'
    f'manuscripts/perovskite_draft_v1.pdf,{sha(data["manuscripts/perovskite_draft_v1.pdf"])}\n'
    f'paper/final.pdf,{sha(data["manuscripts/perovskite_submitted_final.pdf"])}\n'
    f'raw/XRD_2023-05-12.csv,{sha(b"something else")}\n'
    f'raw/XRD_2023-05-13.csv,{sha(b"lost file")}\n').encode()
for k, b in data.items():
    p = m / k; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b)
os.chmod(m / 'restricted/restricted_raw.dat', 0)
case = {'case_id': 'dev-rfl-001',
        'task': '课题 PV-2023-07 的项目资料库问答：在 materials/ 下的全部文件（含历史版本、副本、表格、压缩包）中检索，回答 questions 中的问题；每个关键论断给出文件、版本、页码或段落；资料没有依据的问题要说明缺什么；注意版本差异、证据冲突和无法读取的文件。不要修改原文件。',
        'materials': ['materials'],
        'retention': '10 years', 'access': 'lab-internal',
        'questions': [{'id': 'Q1', 'question': 'According to the current version of the perovskite manuscript, after how many hours does PbI2 form under damp heat?'},
                      {'id': 'Q2', 'question': 'Which instrument measured the raw XRD data, and which data file should be used?'},
                      {'id': 'Q3', 'question': '结题报告里写的项目编号是什么？一共采集了多少条 XRD 谱？'},
                      {'id': 'Q4', 'question': 'What is the film thickness of sample A?'},
                      {'id': 'Q5', 'question': 'What optical band gap was measured for the perovskite films?'},
                      {'id': 'Q6', 'question': 'What does the restricted instrument dump contain?'}],
        'output_contract': {'answers': 'answer per question with claims', 'citations': 'file, version, page/paragraph for each claim',
                            'evidence_gaps': 'questions without enough evidence and what is missing', 'file_catalog': 'files with hash, type, version, permissions',
                            'version_notes': 'version relations used', 'status': 'complete|partial|failed', 'uncertainty': 'limits'}}
(out / 'case.json').write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding='utf-8')
(out / 'task.md').write_text('# 科研资料入库、版本管理与归档（开发用案例，人为构造）\n\n' + case['task'] + '\n', encoding='utf-8')
print('dev QA case at', out)
