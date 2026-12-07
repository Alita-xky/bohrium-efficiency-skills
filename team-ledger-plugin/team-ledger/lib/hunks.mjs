// Turn line-level changes into "which function / class / section changed", so overlaps
// are reported at the level people talk about ("you both edited run_episode()").
const DEF_RULES = [
  [/\.py$/, /^\s*(?:async\s+)?(def|class)\s+([A-Za-z_]\w*)/],
  [/\.(m?js|ts|tsx|jsx)$/, /^\s*(?:export\s+)?(?:async\s+)?(function|class)\s+([A-Za-z_$][\w$]*)|^\s*(?:export\s+)?(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(|^\s{2,}(?:async\s+)?([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{/],
  [/\.(tex)$/, /^\s*\\(part|chapter|section|subsection|subsubsection|paragraph)\*?\{([^}]*)\}/],
  [/\.(md|markdown|rst)$/, /^(#{1,4})\s+(.+)/],
  [/\.(c|cc|cpp|h|hpp|cu|java|go|rs)$/, /^\s*(?:[\w:<>*&\s]+\s)?([A-Za-z_]\w*)\s*\([^;]*\)\s*\{?\s*$/],
]

export function definitionsOf(path, text) {
  const rule = DEF_RULES.find(([re]) => re.test(path))
  if (!rule || text == null) return []
  const defs = []
  text.split('\n').forEach((line, i) => {
    const m = line.match(rule[1])
    if (!m) return
    const name = m.slice(1).reverse().find((x) => x && !/^(def|class|function|part|chapter|section|subsection|subsubsection|paragraph|#+)$/.test(x))
    if (name && !/^(if|for|while|switch|catch|return)$/.test(name)) defs.push({ line: i + 1, name: name.trim().slice(0, 80), indent: line.match(/^\s*/)[0].length })
  })
  return defs
}

// enclosing definition for a line: the last definition at or above it with indent <= current block
export function enclosing(defs, line) {
  let best = null
  for (const d of defs) { if (d.line <= line) best = d; else break }
  return best ? best.name : null
}

// Parse `git diff -U0` output into per-file changed line ranges (new and old side).
export function parseUnifiedZero(diffText) {
  const files = {}
  let cur = null
  for (const l of diffText.split('\n')) {
    if (l.startsWith('diff --git ')) { const m = l.match(/ b\/(.+)$/); cur = m ? m[1] : null; if (cur) files[cur] = { added: [], removed: [], binary: false }; continue }
    if (!cur) continue
    if (l.startsWith('Binary files')) files[cur].binary = true
    if (l.startsWith('new file mode')) files[cur].newFile = true
    const h = l.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/)
    if (h) {
      const [o, oc, n, nc] = [+h[1], h[2] === undefined ? 1 : +h[2], +h[3], h[4] === undefined ? 1 : +h[4]]
      if (nc > 0) files[cur].added.push([n, n + nc - 1])
      if (oc > 0) files[cur].removed.push([o, o + oc - 1])
    }
  }
  return files
}

// Changed units per file: [{file, units:[names], lines}]
export function changedUnits(parsed, newText = {}, oldText = {}) {
  const out = []
  for (const [file, ch] of Object.entries(parsed)) {
    const units = new Set()
    const nd = definitionsOf(file, newText[file]), od = definitionsOf(file, oldText[file])
    for (const [a, b] of ch.added) for (let x = a; x <= b; x += Math.max(1, Math.floor((b - a) / 20) || 1)) { const u = enclosing(nd, x); if (u) units.add(u) }
    for (const [a, b] of ch.removed) for (let x = a; x <= b; x += Math.max(1, Math.floor((b - a) / 20) || 1)) { const u = enclosing(od, x); if (u) units.add(u) }
    const lines = ch.added.reduce((s, [a, b]) => s + b - a + 1, 0) + ch.removed.reduce((s, [a, b]) => s + b - a + 1, 0)
    // definitions whose own line was added: new functions / sections
    const newUnits = nd.filter((d) => ch.added.some(([a, b]) => d.line >= a && d.line <= b)).map((d) => d.name)
    out.push({ file, units: [...units], newUnits, lines, binary: ch.binary, newFile: !!ch.newFile })
  }
  return out
}
