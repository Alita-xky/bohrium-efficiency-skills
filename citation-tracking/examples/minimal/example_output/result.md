# 检索结果 example-cite-001（complete）

问题：示例：以 EMPEROR-Preserved（10.1056/NEJMoa2107038）为种子，只用 input 中的来源，向后、向前追踪两层，找出方法/对照来源、后续与平行试验；说明每篇怎样连到种子；合并同一工作的不同版本；说明遗漏。

## 检索轮次

## 文献清单（4 篇，按与种子的关系分组）

### 种子引用的文献（出处/背景）
- Packer et al. Cardiovascular and Renal Outcomes with Empagliflozin in Heart Failure. New England Journal of Medicine 2020. doi:10.1056/nejmoa2022190 [include] — 示例：EMPEROR-Reduced，同药、同设计，射血分数降低人群；种子引用了它；来路：10.1056/nejmoa2107038 引用 10.1056/nejmoa2022190（crossref_work_10_1056_NEJMoa2107038.json message.reference[10]）
- Solomon et al. Angiotensin–Neprilysin Inhibition in Heart Failure with Preserved Ejection Fraction. New England Journal of Medicine 2019. doi:10.1056/nejmoa1908655 [include] — 示例：PARAGON-HF，HFpEF 中此前的阴性试验，种子的对照背景；来路：10.1056/nejmoa2107038 引用 10.1056/nejmoa1908655（crossref_work_10_1056_NEJMoa2107038.json message.reference[3]）

### 间接相关（第 2 层）
- McMurray et al. Dapagliflozin in Patients with Heart Failure and Reduced Ejection Fraction. New England Journal of Medicine 2019. doi:10.1056/nejmoa1911303 [include] — 示例：DAPA-HF，经 EMPEROR-Reduced 等在第 2 层到达；来路：10.1056/nejmoa2022190 引用 10.1056/nejmoa1911303（crossref_work_10_1056_nejmoa2022190.json message.reference[3]）

### 引用种子的文献（后续工作）
- Butler et al. Effect of empagliflozin in patients with heart failure across the spectrum of left ventricular ejection fraction. European Heart Journal 2022. doi:10.1093/eurheartj/ehab798 [include] — 示例：EMPEROR 两项试验的合并分析，引用种子；来路：10.1093/eurheartj/ehab798 引用 10.1056/nejmoa2107038（crossref_work_10_1093_eurheartj_ehab798.json message.reference[19]）；综合（荟萃/综述）（启发式：摘要出现 “pooled analys”）

## 状态说明
- europepmc_citations_MED_34449189.json: EuropePMC 被引共 3915 条，文件里只有 15 条
- europepmc_record_DELIVER.json: EuropePMC 共 1 条命中，文件里只有 1 条
- 扩展停止原因：到达层数上限 2

## 不确定性
- 检索范围只限于提供的来源文件：文件里没有的文献不可能被找到，见 status_notes 里各来源“共 N 条命中、文件只有 M 条”
- 相关性由词项匹配加逐条判断决定；摘要缺失的条目只能按标题判断
