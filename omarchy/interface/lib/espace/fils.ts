/** Les fils coudés qui relient les cartes (22/12) : du bord d'une boîte au bord de l'autre, angles ronds. Fonctions pures, partagées par
 * le détail du check système et l'interface en constellation. */
export type Pt = { x: number; y: number };
export type Boite = Pt & { l: number; h: number };           // le centre et la taille
export type Trace = { d: string; m: Pt; p: Pt; q: Pt };      // le tracé, où poser un mot, les deux bouts

export function coude(a: Boite, b: Boite): Trace {
  const dx = b.x - a.x, dy = b.y - a.y, cote = Math.abs(dx) - (a.l + b.l) / 2 > 18, s = Math.sign(cote ? dx : dy) || 1;
  const p = cote ? { x: a.x + (s * a.l) / 2, y: a.y } : { x: a.x, y: a.y + (s * a.h) / 2 }, q = cote ? { x: b.x - (s * b.l) / 2, y: b.y } : { x: b.x, y: b.y - (s * b.h) / 2 }, m = { x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 };
  const t = Math.sign(cote ? q.y - p.y : q.x - p.x), r = Math.min(16, Math.abs(cote ? q.y - p.y : q.x - p.x) / 2, Math.abs(cote ? m.x - p.x : m.y - p.y));
  if (r < 2) return { d: `M${p.x} ${p.y}L${q.x} ${q.y}`, m, p, q };
  return cote
    ? { d: `M${p.x} ${p.y}H${m.x - s * r}Q${m.x} ${p.y} ${m.x} ${p.y + t * r}V${q.y - t * r}Q${m.x} ${q.y} ${m.x + s * r} ${q.y}H${q.x}`, m, p, q }
    : { d: `M${p.x} ${p.y}V${m.y - s * r}Q${p.x} ${m.y} ${p.x + t * r} ${m.y}H${q.x - t * r}Q${q.x} ${m.y} ${q.x} ${m.y + s * r}V${q.y}`, m, p, q };
}

/** De l'orbe à une carte : le fil quitte le cercle dans la direction de la carte, puis la rejoint à l'horizontale par son bord. */
export function depuisOrbe(o: Pt, r: number, b: Boite): Trace {
  const s = Math.sign(b.x - o.x) || 1, a = Math.atan2(b.y - o.y, Math.abs(b.x - o.x)) * 0.75, p = { x: o.x + s * Math.cos(a) * r, y: o.y + Math.sin(a) * r }, q = { x: b.x - (s * b.l) / 2, y: b.y }, d = (q.x - p.x) * 0.55;
  return { d: `M${p.x.toFixed(1)} ${p.y.toFixed(1)}C${(p.x + d).toFixed(1)} ${p.y.toFixed(1)} ${(q.x - d).toFixed(1)} ${q.y.toFixed(1)} ${q.x.toFixed(1)} ${q.y.toFixed(1)}`, m: { x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 }, p, q };
}

/** L'orbe est en bas : le fil longe le dessous des cartes, puis monte dans la sienne par son bord bas (tout droit si elle est au-dessus). */
export function parLeBas(o: Pt, r: number, b: Boite): Trace {
  const bas = b.y + b.h / 2, dx = b.x - o.x, s = Math.sign(dx) || 1;
  if (Math.abs(dx) < b.l / 2 - 20) { const p = { x: o.x, y: o.y - r }, q = { x: o.x, y: bas }; return { d: `M${p.x.toFixed(1)} ${p.y.toFixed(1)}V${q.y.toFixed(1)}`, m: { x: p.x, y: (p.y + q.y) / 2 }, p, q }; }
  const y = o.y - r * 0.88, p = { x: o.x + s * r * 0.48, y }, q = { x: b.x, y: bas }, c = Math.min(16, Math.max(0, y - bas));
  return { d: `M${p.x.toFixed(1)} ${y.toFixed(1)}H${(q.x - s * c).toFixed(1)}Q${q.x.toFixed(1)} ${y.toFixed(1)} ${q.x.toFixed(1)} ${(y - c).toFixed(1)}V${q.y.toFixed(1)}`, m: { x: (p.x + q.x) / 2, y }, p, q };
}
