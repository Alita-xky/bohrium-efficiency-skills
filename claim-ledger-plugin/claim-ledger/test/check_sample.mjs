// Compare sample/.claim-ledger/ledger.json with test/EXPECTED_sample.md (seeded problems + clean items).
import fs from 'node:fs'
// usage: node test/check_sample.mjs [path/to/ledger.json]   (default: sample/.claim-ledger/ledger.json)
const L = JSON.parse(fs.readFileSync(process.argv[2] || new URL('../sample/.claim-ledger/ledger.json', import.meta.url)))
const S = L.sections
const ref = (k) => S.refs?.items.find((r) => r.key === k)
const sup = (k, sid) => S.support?.items.find((r) => r.key === k && (!sid || r.sentence_id === sid))
const num = (pred) => S.numbers?.items.find(pred)
const pk = (re) => (S.package?.findings || []).some((f) => re.test(f.kind) || re.test(f.where))
const checks = [
  ['R1 漏作者', ref('lewis2020rag')?.issues.some((i) => i.field === 'author' && /漏了作者/.test(i.msg) && i.level !== 'info')],
  ['R2 年份', ref('karpukhin2020dpr')?.issues.some((i) => i.field === 'year')],
  ['R3 编号指向另一篇', ref('borgeaud2021retro')?.issues.some((i) => i.field === 'arxiv')],
  ['R4 编造论文', ref('zhang2025sciretrieve')?.status === 'error'],
  ['C1 DPR 张冠李戴', L.model === 'none' ? null : ['contradicted', 'not_found', 'partly'].includes(sup('karpukhin2020dpr')?.verdict)],
  ['C2 编造论文无原文', sup('zhang2025sciretrieve')?.verdict === 'no_text'],
  ['N1 56.7≠56.1', !!num((t) => t.shown === '56.7' && t.status === 'mismatch' && t.near?.prints === 56.1)],
  ['N2 2.3 无出处', !!num((t) => /^2\.3/.test(t.shown) && t.status === 'no_source')],
  ['N3 kappa 无出处', !!num((t) => t.shown === '0.81' && t.status !== 'bound')],
  ['S1 星号不成立', (S.compare?.stars || []).some((s) => s.status === 'star_not_significant' && s.p === 0.21)],
  ['S2 不显著当差异', (S.compare?.prose || []).some((p) => p.status === 'claim_not_significant')],
  ['P1 标注无记录', (S.process?.items || []).some((c) => /annotators/i.test(c.sentence) && ['needs_record', 'review'].includes(c.status))],
  ['K1 密钥', pk(/key/i) || ((S.package?.findings || []).length && !(S.package.findings.some((f) => /config\.yaml/.test(f.where))) ? null : false)],
  ['K2 致谢/姓名/链接', pk(/acknowledg/) && pk(/your name/) && pk(/non-anonymous link/)],
  ['K3 本机路径/日志', pk(/home path/) && pk(/build \/ cache/)],
]
const clean = [
  ['wei2022cot 文献无误', ref('wei2022cot')?.status === 'ok'],
  ['touvron2023llama2 文献无误', ref('touvron2023llama2')?.status === 'ok'],
  ...['41.2', '53.8', '46.8', '58.3', '49.7'].map((v) => [`表中 ${v} 已对上`, !!num((t) => t.kind === 'table-row' && t.shown === v && t.status === 'bound')]),
  ['两个正常星号', (S.compare?.stars || []).filter((s) => s.status === 'ok').length === 2],
]
let hit = 0, n = 0, fp = 0
for (const [k, v] of checks) { if (v === null) { console.log('  –', k, k.startsWith('K1') ? '（未运行 node sample/plant_secret.mjs，样例里没有假密钥，跳过）' : '（无模型时不检查）'); continue } n++; if (v) hit++; console.log(v ? '  ✓' : '  ✗', k) }
for (const [k, v] of clean) { if (!v) fp++; console.log(v ? '  ✓' : '  ✗', k) }
console.log(`\n埋入问题查出 ${hit}/${n}；不该报的 ${clean.length - fp}/${clean.length} 保持正常（模型：${L.model}）`)
