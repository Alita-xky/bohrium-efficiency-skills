import { pool } from './llm.mjs'
// Statements about how the work was done ("we read every message", "two annotators",
// "confirmed by a reader", "manually checked") are claims too: each needs a record that
// shows who did it. Rules find candidates; a model (optional) says who the sentence says
// did the work; the ledger then asks for a record file.

const PATTERNS = [
  /\bwe (manually |carefully |then |also )?(read|checked|inspected|verified|annotated|labell?ed|coded|reviewed|confirmed|examined|went through)\b/i,
  /\b(manual(ly)?|by hand|hand-(checked|labell?ed|annotated|coded))\b/i,
  /\b(annotators?|raters?|coders?|readers?|human (judges?|evaluat\w+|annotat\w+|raters?|check\w*)|crowd ?workers?|expert(s)? (checked|reviewed|annotated))\b/i,
  /\b(inter-?(annotator|rater) (agreement|reliability)|cohen'?s kappa|krippendorff)\b/i,
  /\b(checked|confirmed|verified|validated|reviewed) by (an?|one|two|three|the) (author|reader|annotator|expert|human|person|people)s?\b/i,
  /\bby (an?|one|two|the) (author|authors|reader|readers)\b/i,
  // Chinese
  /我们(人工|手工|逐条|逐一|仔细|随后|还)?(阅读|检查|核对|标注|审阅|确认|编码|复核|筛选|评估)/,
  /(人工|手工|手动)(标注|核对|检查|审核|筛选|评估|复核|校对)/,
  /(一|两|二|三|多)(位|名)(标注者|标注员|作者|专家|评审|研究者|读者)/,
  /(标注者|标注员|评分者)(间)?(一致性|一致率)|一致性系数|[Kk]appa/,
  /由(一位|两位|作者|专家|研究者|读者)[^，。]{0,6}(核对|确认|标注|审阅|复核)/,
]

export function findProcessClaims(paper) {
  const out = []
  for (const s of paper.sentences) {
    if (s.kind !== 'prose') continue
    const hits = PATTERNS.map((re) => s.text.match(re)?.[0]).filter(Boolean)
    if (hits.length) out.push({ sentence_id: s.id, file: s.file, line: s.line, sentence: s.text, cues: [...new Set(hits)] })
  }
  return out
}

const SYSTEM = `You read one sentence from the methods of a research paper. It describes some checking, reading,
labelling or judging work. Say who the sentence says did that work, as a reader of the paper would understand it.
Answer with JSON only:
{"actor": "human" | "model" | "both" | "unclear",
 "task": "<what was done, short>",
 "scale": "<how much, e.g. 'all 475 messages', '72 pairs', or ''>",
 "record_needed": "<what record would prove it, e.g. 'annotation file with annotator ids and labels'>"}`

export async function classifyProcessClaims(claims, model) {
  await pool(claims, 4, async (c) => {
    if (!model || model.backend === 'none') { c.actor = 'unchecked'; return }
    try {
      const r = await model.ask({ system: SYSTEM, tag: `process:${c.sentence_id}`, prompt: c.sentence })
      Object.assign(c, { actor: r?.json?.actor || 'unclear', task: r?.json?.task || '', scale: r?.json?.scale || '', record_needed: r?.json?.record_needed || '' })
    } catch (e) { c.actor = 'error'; c.error = e.message }
  })
  return claims
}

// Attach the user's records: {"S078": "natural/CHECK_49_REVISIONS.md", ...}. A claim that
// a human did the work and has no record stays open; that is the point of the check.
export function processStatus(claims, records = {}) {
  for (const c of claims) {
    const rec = records[c.sentence_id]
    if (rec) { c.status = 'recorded'; c.record = rec }
    else if (c.actor === 'human' || c.actor === 'both') c.status = 'needs_record'
    else if (c.actor === 'model') c.status = 'model_disclosed'
    else c.status = 'review'
  }
  return claims
}
