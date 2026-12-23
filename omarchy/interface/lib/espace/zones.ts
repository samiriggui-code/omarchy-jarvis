/**
 * Zones de l'écran de Jarvis (Lot 1, 19/12) : le calcul de placement de Stage.tsx, sorti en fonctions pures pour être
 * testé sur toutes les tailles d'écran (lib/espace/zones.test.ts). Mêmes formules qu'avant : en 1080p, rien ne bouge.
 *
 * Règles (13/12) : l'orbe reste dégagée ; deux colonnes (gauche, droite) ; deux fenêtres au plus par colonne, l'une
 * sous l'autre ; une grande (vidéo, diagramme, page web, appli) prend la colonne seule ; la barre du bas est réservée.
 * Pas d'import React : ce fichier se lit aussi par `node --test` (TypeScript natif de Node).
 */

export type Zone = "L" | "R" | "T" | "B";

/** Ce dont le placement a besoin d'une fenêtre (PanelSpec de Stage.tsx en est un sur-ensemble). */
export type Placable = { id: string; zone: Zone; width: number; flat?: boolean; grand?: boolean };

export type Geometrie = {
  W: number; H: number;   // taille de la page (px CSS)
  cx: number;             // centre de l'orbe
  k: number;              // échelle par rapport à 1920×1080
  orbR: number;           // rayon protégé de l'orbe (jauges comprises)
  reserveBas: number;     // barre du bas
  reserveBasL?: number;   // en plus, à gauche (personnage en scène)
};

export type Zones = {
  margin: number; colW: number; gap: number; haut: number;
  basDe: (z: Zone) => number;
};

export type Place = { id: string; cachee: boolean; w: number; maxH: number; top: number; left: number };

/** Une fenêtre qui prend la colonne à elle seule : vidéo, diagramme, page web, appli. */
export const seule = (p: Placable) => !!p.flat || /^md-|^live-/.test(p.id);

/** Les pages d'une colonne : deux fenêtres l'une sous l'autre, ou une grande seule. */
export function enPages<T extends Placable>(list: T[]): T[][] {
  const pages: T[][] = [];
  for (const p of list) {
    const der = pages[pages.length - 1];
    if (der && der.length === 1 && !seule(p) && !seule(der[0])) der.push(p);
    else pages.push([p]);
  }
  return pages;
}

export function zones(g: Geometrie): Zones {
  // Colonne : la place entre la marge et l'orbe ; au moins 300 px pour rester lisible, SANS mordre sur l'orbe (avant le
  // 19/12, le minimum de 300 la recouvrait de 2 px en 1024×768 ; en 1080p et au-dessus, rien ne change).
  const margin = 36 * g.k, gap = 14 * g.k;
  const colW = Math.max(Math.min(300, g.cx - g.orbR - margin), g.cx - g.orbR - 2 * margin);
  const haut = Math.max(118, 118 * g.k);
  const basDe = (z: Zone) => g.H - g.reserveBas - (z === "L" ? g.reserveBasL ?? 0 : 0);
  return { margin, colW, gap, haut, basDe };
}

/**
 * Place chaque fenêtre. `page(z, pages)` dit quelle page de la colonne z est montrée (choix à la main ou dernière
 * arrivée : décidé par Stage). Une top est le CENTRE vertical de la fenêtre (Stage applique translateY(-50%)).
 */
export function placer<T extends Placable>(panels: T[], g: Geometrie, page: (z: "L" | "R", pages: T[][]) => number): (Place & { p: T })[] {
  const { margin, colW, gap, haut, basDe } = zones(g);
  const placees = (["L", "R"] as const).flatMap((z) => {
    const pages = enPages(panels.filter((p) => !p.grand && (p.zone === "R") === (z === "R")));
    const montree = page(z, pages);
    return pages.flatMap((pg, i) => pg.map((p, j) => {
      const h = (basDe(z) - haut - (pg.length - 1) * gap) / pg.length, w = Math.min(p.width * g.k, colW);   // jamais plus large que la colonne
      const libre = Math.max(0, (colW - w) / 2);
      return { p, id: p.id, cachee: i !== montree, w, maxH: h, top: haut + j * (h + gap) + h / 2,
        left: z === "L" ? margin + libre : g.W - margin - w - libre };
    }));
  });
  const grandes = panels.filter((p) => p.grand).map((p) => {
    const w = Math.min(g.W - 2 * margin, 1240 * g.k);
    return { p, id: p.id, cachee: false, w, maxH: basDe("R") - haut, top: haut + (basDe("R") - haut) / 2, left: (g.W - w) / 2 };
  });
  return [...placees, ...grandes];
}
