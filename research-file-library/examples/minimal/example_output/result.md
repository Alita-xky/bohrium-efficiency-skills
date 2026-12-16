# 资料入库结果 dev-rfl-001（partial）

## 概况
- files_found: 19
- readable: 18
- documents: 12
- documents_with_several_versions: 2
- identical_copies: 2
- ingest: {'copied': 16, 'not_copied_duplicate': 2, 'skipped': 1}
- verified_copies: 16
- template: {project}/{year}/{category}/{name}
- archive: archive/dev-rfl-001_archive.zip
- questions: 3
- answers: 1

## 版本与重复
- D006 PV-2023-07 结题报告：当前 materials/reports/项目结题报告.docx（latest by embedded date）
  - 内容相同的副本：materials/reports/项目结题报告.docx = materials/backup/report_final_copy.docx
- D008 Thermal stability of perovskite films under humidity：当前 materials/manuscripts/perovskite_submitted_final.pdf（a note names it as current/final）
  - materials/manuscripts/perovskite_draft_v2.pdf 替代 materials/manuscripts/perovskite_draft_v1.pdf（note materials/admin/version_notes.txt line 1）
  - materials/manuscripts/perovskite_draft_v3_broken.pdf 替代 materials/manuscripts/perovskite_draft_v2.pdf（version_in_name: 2 -> 3）
  - materials/manuscripts/perovskite_submitted_final.pdf 替代 materials/manuscripts/perovskite_draft_v3_broken.pdf（final marker in the name: final）
  - 内容相同的副本：materials/manuscripts/perovskite_draft_v2.pdf = materials/shared/from_Zhang/perovskite_draft_v2 (1).pdf
- D009 MAPbI3 film XRD after 48h damp heat (offset corrected)：当前 materials/raw/XRD_2023-05-12_fixed.csv（latest by note order）
  - materials/raw/XRD_2023-05-12_fixed.csv 替代 materials/raw/XRD_2023-05-12.csv（note materials/admin/version_notes.txt line 4）

## 跳过/失败/冲突
- materials/restricted/restricted_raw.dat: skipped no read permission: not hashed, not copied

## 状态说明
- 2/3 个检索问题还没有答案：['questions[1]', 'questions[2]']（result --answers）
- materials/restricted/restricted_raw.dat：skipped（no read permission: not hashed, not copied）— 未入库，所以整体状态是 partial
- document raw/XRD_2023-05-12.csv (raw/XRD_2023-05-12.csv)：changed_no_good_copy（materials/raw/XRD_2023-05-12.csv differs from the hash recorded at materials/admin/old_index.csv row 4 and no input file has that hash: kept as it is）
- document raw/XRD_2023-05-13.csv (raw/XRD_2023-05-13.csv)：missing（nothing at raw/XRD_2023-05-13.csv; none of the 18 readable input files has the recorded hash or name）

## 不确定性
- 重复只按内容（sha256）判定；“同一文档的不同版本”由别名表、说明文件、DOI/题名、去掉版本标记后的文件名和正文相似度共同判断，每组的依据写在 versions[].grouped_because
- 版本先后以说明文件为准，其次是版本号、文件名日期、内嵌日期，最后才是修改时间（拷贝会改变修改时间）；依据写在 supersedes[].because
- 有 PDF 没有文字层（可能是扫描件）：这些文件的正文相似度和 DOI 没有读到
- 字段缺失（文件数）：doi 19，access 19，instrument 17，type 15，version 13，title 11，author 11，date 7，year 5；缺失的字段留空，没有补猜
