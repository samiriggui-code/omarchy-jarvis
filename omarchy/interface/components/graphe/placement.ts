/* Le rangement automatique du graphe (ELK, « en couches » de gauche à droite). Une carte déplacée à la main garde sa
 * place ; les autres sont rangées, puis poussées vers le bas si elles tombent sur elle. */
import { hauteur, largeur, type Comptes } from "./cartes";
import type { Carte, EtatGraphe } from "./types";

type Place = { x: number; y: number };
type Boite = Place & { l: number; h: number };

/** Les cartes reliées à celle-ci, avec le nom du lien. */
export function voisines(e: EtatGraphe, id: string): { carte: Carte; relation: string }[] {
  const par = new Map(e.noeuds.map((n) => [n.id, n]));
  return e.liens.filter((l) => l.de === id || l.vers === id)
    .flatMap((l) => { const carte = par.get(l.de === id ? l.vers : l.de); return carte ? [{ carte, relation: l.relation }] : []; });
}

/** Le groupe d'une carte : celles qui ne tiennent au graphe que par elle (repliées, elles rentrent dedans). */
export function groupe(e: EtatGraphe, id: string): string[] {
  const proches = [...new Set(e.liens.flatMap((l) => (l.de === id ? [l.vers] : l.vers === id ? [l.de] : [])))];
  return proches.filter((v) => e.liens.every((l) => (l.de !== v && l.vers !== v) || l.de === id || l.vers === id));
}

/** Pour chaque carte, combien de cartes de chaque type lui sont reliées. */
export function compter(e: EtatGraphe): Record<string, Comptes> {
  const types = new Map(e.noeuds.map((n) => [n.id, n.type])), tout: Record<string, Comptes> = {};
  for (const l of e.liens) for (const [a, b] of [[l.de, l.vers], [l.vers, l.de]]) {
    const t = types.get(b);
    if (t) { const c = (tout[a] ??= {}); c[t] = (c[t] || 0) + 1; }
  }
  return tout;
}

export async function ranger(e: EtatGraphe, comptes: Record<string, Comptes>): Promise<Record<string, Place>> {
  const { default: ELK } = await import("elkjs/lib/elk.bundled.js");
  const g = await new ELK().layout({
    id: "graphe",
    layoutOptions: { "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.spacing.nodeNode": "24",
      "elk.layered.spacing.nodeNodeBetweenLayers": "170", "elk.spacing.componentComponent": "60", "elk.aspectRatio": "1.7" },
    children: e.noeuds.map((n) => ({ id: n.id, width: largeur(n), height: hauteur(n, comptes[n.id]) })),
    edges: e.liens.map((l) => ({ id: `${l.de}>${l.vers}`, sources: [l.de], targets: [l.vers] })),
  });
  // ELK ne garde pas l'ordre reçu : les applis d'un espace, toutes de la même hauteur, se lisent par bureau.
  const applis = (g.children || []).filter((c) => c.id.startsWith("appli:")), hauts = applis.map((c) => c.y || 0).sort((a, b) => a - b);
  applis.forEach((c, i) => { c.y = hauts[i]; });
  const places: Record<string, Place> = {}, prises: Boite[] = [];
  const taille = new Map(e.noeuds.map((n) => [n.id, { l: largeur(n), h: hauteur(n, comptes[n.id]) }]));
  for (const n of e.noeuds) if (n.x != null && n.y != null) { places[n.id] = { x: n.x, y: n.y }; prises.push({ ...places[n.id], ...taille.get(n.id)! }); }
  if (!prises.length) { for (const c of g.children || []) places[c.id] = { x: c.x || 0, y: c.y || 0 }; return places; }
  const touche = (a: Boite, b: Boite) => a.x < b.x + b.l + 20 && b.x < a.x + a.l + 20 && a.y < b.y + b.h + 16 && b.y < a.y + a.h + 16;
  for (const c of [...(g.children || [])].sort((a, b) => (a.y || 0) - (b.y || 0))) {
    if (places[c.id]) continue;
    const p = { x: c.x || 0, y: c.y || 0, ...taille.get(c.id)! };
    for (let q; (q = prises.find((o) => touche(p, o)));) p.y = q.y + q.h + 24;
    places[c.id] = { x: p.x, y: p.y }; prises.push(p);
  }
  return places;
}
