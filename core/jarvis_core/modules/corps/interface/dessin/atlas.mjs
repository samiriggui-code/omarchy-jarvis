// L'atlas d'Archify pour des données qui ne sont pas du code (21/12, essai du lot 2 : docs/claude/handoff/2026-12-21-dessin-archify).
//
// Archify dessine l'atlas à partir de ce qu'écrirait son analyse de code (faits bruts, graphe des modules, constats).
// On fabrique ces fichiers à partir de données neutres, sans rien analyser, puis la vue d'Archify les dessine :
//
//   domaine       → module Archify
//   entité        → fichier       (son texte : ce que la fiche affiche, une ligne par fait)
//   lien          → import
//   fait          → fonction      (la longueur du trait = son nombre de preuves)
//   contradiction → constat       (« externe » : le seul moyen d'y mettre une règle à nous)
//
// Ce format est INTERNE à Archify (modules/code-analysis : overlay/page.mjs, lib/snapshot.mjs, schemas/index.mjs) :
// Jarvis est figé sur la version de `dessin.VERSION_ARCHIFY`, et le smoke `dessin` reconstruit un petit atlas pour
// qu'une mise à jour qui le casse se voie.
//
//   node atlas.mjs <racine de la compétence archify> <donnees.json> <dossier de sortie>
//   donnees.json : { titre, domaines: [{id, label}], entites: [{id, domaine, label, texte, faits: [{nom, preuves}]}],
//                    liens: [{de, vers, label}], contradictions: [{entite, message, gravite, regle}] }
//   → <dossier>/atlas.html, et sur la sortie : { domaines, entites, liens, faits, constats, erreurs }
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';

const [, , racine, source, out] = process.argv;
const CA = path.join(racine, 'modules/code-analysis');
const { schemaErrors } = await import(path.join(CA, 'schemas/index.mjs'));
const { factsSnapshotId, stableJson } = await import(path.join(CA, 'lib/snapshot.mjs'));
const { renderAnalysisSnapshot } = await import(path.join(CA, 'overlay/page.mjs'));

const d = JSON.parse(fs.readFileSync(source, 'utf8'));
fs.mkdirSync(out, { recursive: true });
const sha = (s) => createHash('sha256').update(s).digest('hex');

// ── entités (fichiers) et faits (fonctions) ──────────────────────────────────────────────────────────────────────
const files = [], functions = [], symbols = [], fileModules = {}, lignes = new Map();
for (const e of d.entites) {
  const faits = e.faits || [];
  const texte = [`# ${e.label}`, e.texte || '', ...faits.map((f) => `fait ${f.nom}`)].join('\n');
  files.push({ path: e.id, sourceText: texte, loc: texte.split('\n').length, role: 'source' });
  fileModules[e.id] = e.domaine;
  faits.forEach((f, i) => {
    const ligne = i + 3;
    lignes.set(`${e.id}\0${f.nom}`, ligne);
    functions.push({ file: e.id, name: f.nom, qualname: f.nom, line: ligne, endLine: ligne, complexity: Math.max(1, f.preuves | 0),
      nesting: 0, deepestLine: ligne });
    symbols.push({ file: e.id, name: f.nom, kind: 'function', line: ligne });
  });
}
const connues = new Set(files.map((f) => f.path));
const imports = d.liens.filter((l) => connues.has(l.de)).map((l) => (connues.has(l.vers)
  ? { from: l.de, to: l.vers, specifier: l.label || l.vers, kind: 'static', line: 1, resolved: true, names: [l.label || l.vers] }
  : { from: l.de, specifier: l.label || l.vers, kind: 'static', line: 1, resolved: false, names: [l.label || l.vers] }));

// ── domaines (modules Archify) et liens agrégés ──────────────────────────────────────────────────────────────────
const agreges = new Map();
for (const i of imports) {
  if (!i.resolved) continue;
  const de = fileModules[i.from], vers = fileModules[i.to];
  if (de === vers) continue;
  const e = agreges.get(`${de}\0${vers}`) || { from: de, to: vers, weight: 0, kinds: { eager: 0, static: 0 }, evidence: [] };
  e.weight += 1; e.kinds.eager += 1; e.kinds.static += 1;
  if (e.evidence.length < 5) e.evidence.push({ file: i.from, line: i.line, to: i.to });
  agreges.set(`${de}\0${vers}`, e);
}
const edges = [...agreges.values()];
const modules = d.domaines.filter((m) => files.some((f) => fileModules[f.path] === m.id)).map((m) => {
  const siens = files.filter((f) => fileModules[f.path] === m.id);
  const fanIn = new Set(edges.filter((e) => e.to === m.id).map((e) => e.from)).size;
  const fanOut = new Set(edges.filter((e) => e.from === m.id).map((e) => e.to)).size;
  // l'entrée (1 à 3, exigée par Archify) : les entités que les autres domaines citent le plus ; sinon la première
  const citees = siens.map((f) => [f.path, imports.filter((i) => i.resolved && i.to === f.path && fileModules[i.from] !== m.id).length])
    .filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([p]) => p);
  return { id: m.id, label: m.label || m.id, path: m.id, files: siens.length, loc: siens.reduce((n, f) => n + f.loc, 0), fanIn, fanOut,
    instability: fanIn + fanOut ? fanOut / (fanIn + fanOut) : null, entry: citees.length ? citees : [siens[0].path] };
});

// ── contradictions (constats externes) ───────────────────────────────────────────────────────────────────────────
const findings = (d.contradictions || []).filter((c) => connues.has(c.entite)).map((c) => {
  const regle = c.regle || 'contradiction', gravite = c.gravite || 'warning';
  const id = `JRV-${sha(`${regle}\0${c.entite}\0${c.message}`).slice(0, 12)}`;
  return { id, code: `jarvis/${regle}`, dimension: 'coupling', severity: gravite, confidence: null, message: c.message,
    subject: { file: c.entite }, evidence: { file: c.entite, line: 1 }, supportedFixes: ['vérifier les sources de ce fait'],
    external: { sourceId: 'jarvis', tool: 'jarvis', ruleId: regle, originalSeverity: gravite, reportPointer: `/${c.entite}`,
      identityRevision: 1, binding: 'verified', reviewDigest: sha(id), locations: [{ role: 'primary', file: c.entite, line: 1 }] } };
});

const repository = { revision: null, baseRevision: null, sourceKind: 'working-tree', root: '.', url: null,
  language: 'py',                                   // exigé parmi les langages de code ; rien n'est analysé
  adapter: 'jarvis-dessin', adapterRevision: 1, snapshotId: '0'.repeat(64) };
const unresolved = { external: imports.filter((i) => !i.resolved).length, outside: 0, unknown: 0, opaque: 0 };
const facts = { schema_version: 1, repository, files, imports, functions, symbols, calls: [], unresolved };
facts.repository.snapshotId = factsSnapshotId(facts);
const graph = { schema_version: 1, repository: facts.repository, grouping: { depth: 1, packageBoundaries: false, groups: [] },
  excluded: { roles: [], files: 0 }, modules, fileModules, edges, unresolved };
const compte = (s) => findings.filter((f) => f.severity === s).length;
const findingsDoc = { schema_version: 1, repository: facts.repository, rules: [...new Set(findings.map((f) => f.code))],
  summary: { errors: compte('error'), warnings: compte('warning'), info: compte('info'), suppressed: 0 }, diagnostics: findings };
const context = { schema_version: 1, mode: 'standalone', ir: null, map: null,
  run: { locale: 'en', openAnalysis: true, suppressed: [], exclude: [], otherLanguages: [], boundaries: null } };

const erreurs = [...schemaErrors('raw-facts', facts), ...schemaErrors('module-graph', graph), ...schemaErrors('findings', findingsDoc)];
for (const [n, v] of [['raw-facts.json', facts], ['module-graph.json', graph], ['findings.json', findingsDoc], ['view-context.json', context]]) {
  fs.writeFileSync(path.join(out, n), stableJson(v));
}
const overlay = renderAnalysisSnapshot({ dir: out, html: null, root: out, review: null });
fs.writeFileSync(path.join(out, 'atlas.html'), overlay.html);
console.log(JSON.stringify({ domaines: modules.length, entites: files.length, liens: imports.filter((i) => i.resolved).length,
  faits: functions.length, constats: findings.length, erreurs: erreurs.slice(0, 8) }));
