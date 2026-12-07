# 检索结果 example-cite-001（complete）

问题：示例：以 EMPEROR-Preserved（10.1056/NEJMoa2107038）为种子，只用 input 中的来源，向后、向前追踪两层，找出方法/对照来源、后续与平行试验；说明每篇怎样连到种子；合并同一工作的不同版本；说明遗漏。

- **种子**：Empagliflozin in Heart Failure with a Preserved Ejection Fraction（2021）doi:10.1056/nejmoa2107038 — 识别方式：10.1056/NEJMoa2107038 → DOI；来源里它的参考文献 16 条、施引文献 16 条
- **交付**：20 篇，按关系 {'种子引用的文献（出处/背景）': 7, '间接相关（第 2 层）': 1, '引用种子的文献（后续工作）': 12}；判断 {'include': 4, 'unjudged': 16}
- **扩展**：第 1 层到达 32、保留 32；第 2 层到达 40、保留 40；停止原因：到达层数上限 2
- **证据**：交付集内引用边 53 条（result.json → edges，逐条带文件与位置；全部 112 条见 edges.csv）
- **路径** 10.1056/nejmoa2107038 ⇢ 10.1056/nejmoa1409077（indirect，2 跳）：10.1056/nejmoa2107038 引用 10.1056/nejmoa1908655 [crossref_work_10_1056_NEJMoa2107038.json message.reference[3]] ；10.1056/nejmoa1908655 引用 10.1056/nejmoa1409077 [crossref_work_10_1056_nejmoa1908655.json message.reference[8]]
- **路径** 10.1056/nejmoa2107038 ⇢ 10.1056/nejmoa1911303（indirect，2 跳）：10.1056/nejmoa2107038 引用 10.1056/nejmoa2022190 [crossref_work_10_1056_NEJMoa2107038.json message.reference[10]] ；10.1056/nejmoa2022190 引用 10.1056/nejmoa1911303 [crossref_work_10_1056_nejmoa2022190.json message.reference[3]]
- **路径** 10.1056/nejmoa2107038 ⇢ 10.1371/journal.pone.0232280（indirect，2 跳）：10.1093/eurheartj/ehab798 引用 10.1056/nejmoa2107038 [crossref_work_10_1093_eurheartj_ehab798.json message.reference[19]] ；10.1093/eurheartj/ehab798 引用 10.1371/journal.pone.0232280 [crossref_work_10_1093_eurheartj_ehab798.json message.reference[1]]

## 检索轮次

## 文献清单（20 篇，按与种子的关系分组）

### 种子引用的文献（出处/背景）
- Packer et al. Cardiovascular and Renal Outcomes with Empagliflozin in Heart Failure. New England Journal of Medicine 2020. doi:10.1056/nejmoa2022190 [include] — 示例：EMPEROR-Reduced，同药、同设计，射血分数降低人群；种子引用了它；来路：10.1056/nejmoa2107038 引用 10.1056/nejmoa2022190（crossref_work_10_1056_NEJMoa2107038.json message.reference[10]）
- Solomon et al. Angiotensin–Neprilysin Inhibition in Heart Failure with Preserved Ejection Fraction. New England Journal of Medicine 2019. doi:10.1056/nejmoa1908655 [include] — 示例：PARAGON-HF，HFpEF 中此前的阴性试验，种子的对照背景；来路：10.1056/nejmoa2107038 引用 10.1056/nejmoa1908655（crossref_work_10_1056_NEJMoa2107038.json message.reference[3]）
- Yusuf. Effects of candesartan in patients with chronic heart failure and preserved left-ventricular ejection fraction: the CHARM-Preserved Trial. Lancet 2003. doi:10.1016/s0140-6736(03)14285-7 [unjudged]；来路：10.1056/nejmoa2107038 引用 10.1016/s0140-6736(03)14285-7（crossref_work_10_1056_NEJMoa2107038.json message.reference[12]）
- Anker. Evaluation of the effects of sodium–glucose co-transporter 2 inhibition with empagliflozin on morbidity and mortality in patients with chronic heart failure and a preserved ejection fraction: rationale for and design of the EMPEROR-Preserved Trial. Eur J Heart Fail 2019. doi:10.1002/ejhf.1596 [unjudged]；来路：10.1056/nejmoa2107038 引用 10.1002/ejhf.1596（crossref_work_10_1056_NEJMoa2107038.json message.reference[8]）
- Lund. Heart failure with mid-range ejection fraction in CHARM: characteristics, outcomes and effect of candesartan across the entire ejection fraction spectrum. Eur J Heart Fail 2018. doi:10.1002/ejhf.1149 [unjudged]；来路：10.1056/nejmoa2107038 引用 10.1002/ejhf.1149（crossref_work_10_1056_NEJMoa2107038.json message.reference[13]）
- Solomon. Influence of ejection fraction on outcomes and efficacy of spironolactone in patients with heart failure with preserved ejection fraction. Eur Heart J 2016. doi:10.1093/eurheartj/ehv464 [unjudged]；来路：10.1056/nejmoa2107038 引用 10.1093/eurheartj/ehv464（crossref_work_10_1056_NEJMoa2107038.json message.reference[2]）
- Butler. Redefining heart failure with a reduced ejection fraction. JAMA 2019. doi:10.1001/jama.2019.15600 [unjudged]；来路：10.1056/nejmoa2107038 引用 10.1001/jama.2019.15600（crossref_work_10_1056_NEJMoa2107038.json message.reference[14]）

### 间接相关（第 2 层）
- McMurray et al. Dapagliflozin in Patients with Heart Failure and Reduced Ejection Fraction. New England Journal of Medicine 2019. doi:10.1056/nejmoa1911303 [include] — 示例：DAPA-HF，经 EMPEROR-Reduced 等在第 2 层到达；来路：10.1056/nejmoa2022190 引用 10.1056/nejmoa1911303（crossref_work_10_1056_nejmoa2022190.json message.reference[3]）

### 引用种子的文献（后续工作）
- Butler et al. Effect of empagliflozin in patients with heart failure across the spectrum of left ventricular ejection fraction. European Heart Journal 2022. doi:10.1093/eurheartj/ehab798 [include] — 示例：EMPEROR 两项试验的合并分析，引用种子；来路：10.1093/eurheartj/ehab798 引用 10.1056/nejmoa2107038（crossref_work_10_1093_eurheartj_ehab798.json message.reference[19]）；综合（荟萃/综述）（启发式：摘要出现 “pooled analys”）
- Gars et al. Bexagliflozin: pharmacological profile and clinical applications of a sodium-glucose cotransporter 2 inhibitor. 2026. [unjudged]；来路：Bexagliflozin: pharmacological profile and clinical applicat 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[12]）；使用/应用（启发式：标题出现 “application”）
- Chotalia et al. Cardiometabolic benefits of glucagon-like peptide-1 receptor agonists and dual agonists: from obesity and diabetes to heart failure with preserved ejection fraction. 2026. [unjudged]；来路：Cardiometabolic benefits of glucagon-like peptide-1 receptor 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[1]）；一般引用/讨论（启发式：未见明确线索）
- Tricarico et al. Changes in Left Ventricular Volumes and Function After Initiation of Sodium-Glucose Cotransporter-2 Inhibitors in Patients with Heart Failure and Predominantly Reduced Ejection Fraction: A Real-World Echocardiographic Study. 2026. [unjudged]；来路：Changes in Left Ventricular Volumes and Function After Initi 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[5]）；使用/应用（启发式：标题出现 “in Patients with”）
- Yanagimoto et al. Changes in left atrial reservoir function and their association with exercise capacity after outpatient cardiac rehabilitation in early-stage heart failure with preserved ejection fraction. 2026. [unjudged]；来路：Changes in left atrial reservoir function and their associat 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[6]）；一般引用/讨论（启发式：未见明确线索）
- Chandler et al. Comparison of Euglycemic Ketoacidosis Associated With SGLT2 Inhibitors in Patients With and Without Diabetes: A Real-World Analysis. 2026. [unjudged]；来路：Comparison of Euglycemic Ketoacidosis Associated With SGLT2  引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[14]）；使用/应用（启发式：标题出现 “in Patients With”）
- Aykac et al. Comprehensive cardiac, vascular and pulmonary characterization of a cardiometabolic model of heart failure with preserved ejection fraction. 2026. [unjudged]；来路：Comprehensive cardiac, vascular and pulmonary characterizati 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[13]）；一般引用/讨论（启发式：未见明确线索）
- Osmanlli et al. Direct cardiac or systemic? Reexamining the cardiovascular mechanisms of SGLT2 inhibitors and GLP-1 receptor agonists. 2026. [unjudged]；来路：Direct cardiac or systemic? Reexamining the cardiovascular m 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[10]）；一般引用/讨论（启发式：未见明确线索）
- Albuquerque et al. EMAIL-HF: Can Digital Strategies Shorten the Path from Scientific Evidence to Clinical Practice in Heart Failure?. 2026. [unjudged]；来路：EMAIL-HF: Can Digital Strategies Shorten the Path from Scien 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[4]）；使用/应用（启发式：标题出现 “Practice”）
- Stewart Coats et al. Efficacy of empagliflozin in heart failure with preserved ejection fraction according to the presence of echocardiographic features of diastolic dysfunction in the EMPEROR-Preserved trial. 2026. [unjudged]；来路：Efficacy of empagliflozin in heart failure with preserved ej 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[9]）；一般引用/讨论（启发式：未见明确线索）
- Ayetebe Abogo et al. Impact of cardiometabolic and renal phenotypes on the prevalence of type 2 diabetes in the geriatric population of Añisok, Equatorial Guinea: A prospective cohort study (2024-2025). 2026. [unjudged]；来路：Impact of cardiometabolic and renal phenotypes on the preval 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[11]）；使用/应用（启发式：标题出现 “cohort”）
- Kain et al. Multi-omics analyses of HFpEF progression and regression reveals multi-organ-specific metabolic dysregulation and impaired inflammation resolution. 2026. [unjudged]；来路：Multi-omics analyses of HFpEF progression and regression rev 引用 10.1056/nejmoa2107038（europepmc_citations_MED_34449189.json citationList.citation[2]）；一般引用/讨论（启发式：未见明确线索）

## 状态说明
- europepmc_citations_MED_34449189.json: EuropePMC 被引共 3915 条，文件里只有 15 条
- europepmc_record_DELIVER.json: EuropePMC 共 1 条命中，文件里只有 1 条
- 扩展停止原因：到达层数上限 2

## 不确定性
- 检索范围只限于提供的来源文件：文件里没有的文献不可能被找到，见 status_notes 里各来源“共 N 条命中、文件只有 M 条”
- 相关性由词项匹配加逐条判断决定；摘要缺失的条目只能按标题判断
