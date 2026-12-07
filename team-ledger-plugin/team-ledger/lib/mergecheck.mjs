// What two people wrote can merge cleanly in git and still not fit together: one side renames a
// function, a LaTeX label, a bib key or a figure file, the other side's new text still uses the old
// name. Git reports no conflict; the merged code fails on import and the merged paper shows "??".
// This check builds the tree git would produce (git merge-tree, nothing in the working copy changes)
// and lists the references that resolve in each side's own version but not in the merged one.
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { git, mergeBase, mergeTreeSupport } from './git.mjs'

export function mergedTree(repo, a, b) {
  if (!mergeTreeSupport(repo)) return { tree: null, conflicts: [], unsupported: true }
  const args = ['-C', repo, 'merge-tree', '--write-tree', '--name-only', '--no-messages', a, b]
  try { return { tree: execFileSync('git', args, { encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'] }).split('\n')[0].trim(), conflicts: [] } } catch (e) {
    const lines = String(e.stdout || '').split('\n').filter(Boolean)
    return { tree: lines[0]?.trim() || null, conflicts: lines.slice(1) }
  }
}

// one view of a version (commit or tree) with cached file reads
function view(repo, rev) {
  const cache = new Map()
  let files = null
  return {
    rev,
    files() { return (files ||= new Set((git(repo, ['ls-tree', '-r', '--name-only', rev], { allowFail: true }) || '').split('\n').filter(Boolean))) },
    read(f) { if (!cache.has(f)) cache.set(f, this.files().has(f) ? git(repo, ['show', `${rev}:${f}`], { allowFail: true }) || '' : null); return cache.get(f) },
    has(f) { return this.files().has(f) },
    // every \label, bib key: one git grep over the version
    grep(re, spec) { return (git(repo, ['grep', '-h', '-o', '-E', re, rev, '--', spec], { allowFail: true }) || '').split('\n').filter(Boolean) },
  }
}

// ---- LaTeX -----------------------------------------------------------------------------------
const REF = /\\(?:ref|eqref|autoref|cref|Cref|pageref|nameref|autopageref)\*?\{([^}]+)\}/g
const CITE = /\\(?:cite|citep|citet|citeauthor|citeyear|parencite|textcite|autocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}/g
const INPUT = /\\(?:input|include|includegraphics(?:\[[^\]]*\])?)\{([^}]+)\}/g
function latexNames(v) {
  if (!v._tex) {
    v._tex = {
      label: new Set(v.grep('\\\\label\\{[^}]+\\}', '*.tex').map((m) => m.slice(7, -1))),
      cite: new Set(v.grep('@[A-Za-z]+\\{[^,]+,', '*.bib').map((m) => m.replace(/^@[A-Za-z]+\{/, '').slice(0, -1).trim())),
    }
  }
  return v._tex
}
function texFileExists(v, from, p) {
  const dir = path.posix.dirname(from)
  const cands = [p, path.posix.join(dir, p)].flatMap((q) => [q, `${q}.tex`, `${q}.pdf`, `${q}.png`, `${q}.jpg`, `${q}.eps`])
  return cands.some((q) => v.has(path.posix.normalize(q)))
}
function texRefs(text) {
  const out = []
  const body = text.split('\n').map((l) => l.replace(/(^|[^\\])%.*$/, '$1')).join('\n')
  for (const [re, kind] of [[REF, 'label'], [CITE, 'cite'], [INPUT, 'file']]) {
    for (const m of body.matchAll(re)) for (const k of m[1].split(',').map((x) => x.trim()).filter(Boolean)) if (!k.includes('#') && !k.includes('\\')) out.push({ kind, key: k })
  }
  return out
}
function texResolves(v, file, r) {
  if (r.kind === 'file') return texFileExists(v, file, r.key)
  return latexNames(v)[r.kind].has(r.key)
}

// ---- Python ----------------------------------------------------------------------------------
function pyImports(text) {
  const out = []
  for (const m of text.matchAll(/^[ \t]*from\s+([\w.]+)\s+import\s+(\([^)]*\)|[^\n#]+)/gm)) {
    if (m[1].startsWith('.')) continue
    for (const n of m[2].replace(/[()\\\n]/g, ' ').split(',').map((x) => x.trim().split(/\s+as\s+/)[0].trim()).filter((x) => /^[A-Za-z_]\w*$/.test(x))) out.push({ kind: 'import', module: m[1], key: n })
  }
  return out
}
function moduleFile(v, importer, mod) {
  const rel = mod.replace(/\./g, '/')
  const dirs = ['', path.posix.dirname(importer)]
  for (const d of dirs) for (const c of [`${rel}.py`, `${rel}/__init__.py`]) { const p = path.posix.normalize(path.posix.join(d, c)); if (v.has(p)) return p }
  return null
}
function pyDefines(v, modFile, name) {
  const t = v.read(modFile)
  if (t == null) return false
  const n = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  if (new RegExp(`^(?:async\\s+)?(?:def|class)\\s+${n}\\b|^${n}\\s*(?::[^=\\n]*)?=|^(?:from\\s+\\S+\\s+)?import\\s[^\\n]*\\b${n}\\b`, 'm').test(t)) return true
  if (new RegExp(`__all__[^\\n]*['"]${n}['"]`).test(t)) return true
  // a submodule of a package
  if (modFile.endsWith('__init__.py') && (v.has(`${path.posix.dirname(modFile)}/${name}.py`) || v.has(`${path.posix.dirname(modFile)}/${name}/__init__.py`))) return true
  return false
}
// unknown module (an installed package) counts as resolving: only repository code is checked
function pyResolves(v, file, r) {
  const mf = moduleFile(v, file, r.module)
  return mf ? pyDefines(v, mf, r.key) : null
}

function refsOf(file, text) {
  if (text == null) return []
  if (/\.tex$/.test(file)) return texRefs(text)
  if (/\.py$/.test(file)) return pyImports(text)
  return []
}
const resolves = (v, file, r) => (/\.tex$/.test(file) ? texResolves(v, file, r) : pyResolves(v, file, r))
const keyOf = (file, r) => `${file}|${r.kind}|${r.module || ''}|${r.key}`

// What the side that dropped a name added in the same place: a hint that it was renamed.
function renameHint(repo, base, other, r, file) {
  if (r.kind === 'import') {
    const vb = view(repo, base), vo = view(repo, other)
    const mf = moduleFile(vo, file, r.module) || moduleFile(vb, file, r.module)
    if (!mf) return null
    const defs = (t) => new Set([...(t || '').matchAll(/^(?:async\s+)?(?:def|class)\s+(\w+)/gm)].map((m) => m[1]))
    const before = defs(vb.read(mf)), after = defs(vo.read(mf))
    const added = [...after].filter((x) => !before.has(x))
    return { where: mf, renamed_to: added.slice(0, 3) }
  }
  if (r.kind === 'label' || r.kind === 'cite') {
    const b = latexNames(view(repo, base))[r.kind], o = latexNames(view(repo, other))[r.kind]
    const added = [...o].filter((x) => !b.has(x))
    const pre = r.key.split(':')[0]
    return { renamed_to: added.filter((x) => x.split(':')[0] === pre).slice(0, 3) }
  }
  return null
}

// a and b are commits; returns [] when the merged version keeps every reference both sides rely on
export function mergeBreaks(repo, a, b) {
  const base = mergeBase(repo, a, b)
  if (!base || base === a || base === b) return [] // one already contains the other: nothing new to fit
  const { tree, conflicts } = mergedTree(repo, a, b)
  if (!tree) return []
  const changed = (x) => (git(repo, ['diff', '--name-only', base, x], { allowFail: true }) || '').split('\n').filter((f) => /\.(py|tex)$/.test(f))
  const files = [...new Set([...changed(a), ...changed(b)])].filter((f) => !conflicts.includes(f))
  const V = { a: view(repo, a), b: view(repo, b), m: view(repo, tree) }
  const out = []
  for (const f of files) {
    const seen = new Set()
    for (const r of refsOf(f, V.m.read(f))) {
      const k = keyOf(f, r)
      if (seen.has(k)) continue
      seen.add(k)
      if (resolves(V.m, f, r) !== false) continue
      // broken only after the merge: each side on its own was fine
      const okA = !refsOf(f, V.a.read(f)).some((x) => keyOf(f, x) === k) || resolves(V.a, f, r) !== false
      const okB = !refsOf(f, V.b.read(f)).some((x) => keyOf(f, x) === k) || resolves(V.b, f, r) !== false
      if (!okA || !okB) continue
      // the user of the name is the side whose version has the reference; the other side dropped the target
      const usesA = refsOf(f, V.a.read(f)).some((x) => keyOf(f, x) === k)
      const usesB = refsOf(f, V.b.read(f)).some((x) => keyOf(f, x) === k)
      const user = usesA && !usesB ? 'a' : usesB && !usesA ? 'b' : (resolves(V.a, f, r) === false ? 'b' : 'a')
      const dropper = user === 'a' ? 'b' : 'a'
      out.push({ file: f, kind: r.kind, key: r.key, module: r.module, user, dropper, hint: renameHint(repo, base, dropper === 'a' ? a : b, r, f) })
    }
  }
  return out
}
