"use client";

/**
 * Metteur en scène des fenêtres JARVIS.
 *
 * Règles (13/12, demandées par l'utilisateur : plus rien ne s'empile) :
 *   - l'orbe centrale (la « bouche » de Jarvis) reste TOUJOURS dégagée : les fenêtres vivent dans deux colonnes,
 *     à gauche et à droite ;
 *   - une colonne montre DEUX fenêtres au plus, l'une sous l'autre, jamais l'une sur l'autre ; une grande (vidéo,
 *     diagramme, page web, appli) prend la colonne à elle seule ;
 *   - chaque fenêtre a sa place dès le départ : celle qui arrive ensuite ne pousse pas la précédente ;
 *   - une scène plus longue se lit par pages : la dernière arrivée se montre, les points au bord de la colonne
 *     ramènent les précédentes (elles restent montées, hors de l'écran : une vidéo ou une appli continue).
 * Ce qui n'a plus de place se replie dans la barre du bas (JarvisHolo, « poser » ; Dock.tsx).
 */
import { useEffect, useRef, useState } from "react";

export type Zone = "L" | "R" | "T" | "B";
export type PanelSpec = {
  id: string;
  zone: Zone;
  width: number;          // px à 1080p (mis à l'échelle)
  color: string;
  title?: string;
  subtitle?: string;
  body: React.ReactNode;
  delay?: number;         // ms avant l'entrée (révélation progressive)
  flat?: boolean;         // sans inclinaison 3D (diagrammes, schémas : rendu net)
  grand?: boolean;        // agrandi par Jarvis (« agrandis la vidéo ») : centré, large, devant
  visite?: boolean;       // posée par la présentation : effacée au chapitre suivant, jamais repliée
  scene?: string;         // la scène dont elle vient (posée par JarvisHolo) : une scène repliée = UNE icône
};

/** Une fenêtre qui prend la colonne à elle seule : vidéo, diagramme, page web, appli. */
export const seule = (p: PanelSpec) => !!p.flat || /^md-|^live-/.test(p.id);

/** Les pages d'une colonne : deux fenêtres l'une sous l'autre, ou une grande seule. */
export const enPages = (list: PanelSpec[]): PanelSpec[][] => {
  const pages: PanelSpec[][] = [];
  for (const p of list) {
    const der = pages[pages.length - 1];
    if (der && der.length === 1 && !seule(p) && !seule(der[0])) der.push(p);
    else pages.push([p]);
  }
  return pages;
};

const bouton = (c: string): React.CSSProperties => ({ width: 22, height: 22, borderRadius: 11, border: `1px solid ${c}55`, cursor: "pointer",
  background: "rgba(6,10,22,.7)", color: "#e6f3fa", fontSize: 11, lineHeight: "20px", padding: 0, opacity: .75 });

function Corners({ color }: { color: string }) {
  const c = (s: React.CSSProperties) => <span style={{ position: "absolute", width: 14, height: 14, borderColor: color, borderStyle: "solid", ...s }} />;
  return <>{c({ top: -1, left: -1, borderWidth: "2px 0 0 2px" })}{c({ top: -1, right: -1, borderWidth: "2px 2px 0 0" })}
    {c({ bottom: -1, left: -1, borderWidth: "0 0 2px 2px" })}{c({ bottom: -1, right: -1, borderWidth: "0 2px 2px 0" })}</>;
}

/** Une fenêtre : elle entre inclinée depuis le centre, se pose à plat à sa place. `cachee` : montée mais hors de l'écran. */
function Panel({ p, left, top, cachee, center, k, w, maxH, onFermer, onRanger, onAgrandir }: {
  p: PanelSpec; left: number; top: number; cachee: boolean;
  center: { x: number; y: number }; k: number; w: number; maxH: number;
  onFermer?: (id: string) => void; onRanger?: (id: string) => void; onAgrandir?: (id: string) => void;
}) {
  const [phase, setPhase] = useState<0 | 1 | 2>(0);
  useEffect(() => {
    // Monté au moment de son apparition (le metteur en scène gère le délai).
    const t0 = setTimeout(() => setPhase(1), 30);
    const t1 = setTimeout(() => setPhase(2), 700);
    return () => { clearTimeout(t0); clearTimeout(t1); };
  }, []);
  const side = p.zone === "L" ? 1 : -1;
  // Posée, une fenêtre repasse en 2D : le moteur redessine son contenu à la vraie taille (sinon texte flou).
  const transform = p.flat ? (phase === 0 ? "translateY(-50%) scale(.97)" : "translateY(-50%)")
    : phase === 0 ? `translate(${(center.x - (left + w / 2)) * .35}px, -50%) scale(.6) rotateY(${side * 34}deg)`
    : phase === 1 ? `translateY(-50%) rotateY(${side * 6}deg)` : "translateY(-50%)";
  return (
    <div data-panel={p.id} data-cachee={cachee || undefined} aria-hidden={cachee || undefined} style={{
      position: "absolute", left: cachee ? -6000 : left, top, width: w, maxHeight: maxH, display: "flex", flexDirection: "column",
      zIndex: p.grand ? 90 : 50, transform, transformOrigin: side === 1 ? "0% 50%" : "100% 50%", opacity: phase === 0 ? 0 : 1,
      transition: cachee ? "none" : "transform .6s cubic-bezier(.2,.85,.25,1), opacity .45s, top .45s ease",
      background: `linear-gradient(160deg, ${p.color}16 0%, rgba(6,10,22,0.86) 38%, rgba(6,10,22,0.92) 100%)`,
      border: `1px solid ${p.color}44`, boxShadow: `0 0 44px ${p.color}26, 0 18px 50px rgba(0,0,0,.55), inset 0 0 30px ${p.color}0d`,
      backdropFilter: "blur(14px) saturate(160%)", WebkitBackdropFilter: "blur(14px) saturate(160%)",
      color: "#e6f3fa", fontFamily: "system-ui, sans-serif", pointerEvents: "auto", colorScheme: "dark", scrollbarWidth: "thin",
    }}>
      <Corners color={p.color} />
      {(onFermer || onRanger) && !p.id.startsWith("pw-") && (
        // ⤢ l'agrandit au centre (et la ramène), ▾ la replie dans la barre du bas, ✕ la ferme.
        <div style={{ position: "absolute", top: 6, right: 8, zIndex: 3, display: "flex", gap: 4 }}>
          {onAgrandir && <button title={p.grand ? "Remettre à sa place" : "Agrandir"} onClick={() => onAgrandir(p.id)} style={bouton(p.color)}>{p.grand ? "⤡" : "⤢"}</button>}
          {onRanger && <button title="Replier (barre du bas)" onClick={() => onRanger(p.id)} style={bouton(p.color)}>▾</button>}
          {onFermer && <button title="Fermer" onClick={() => onFermer(p.id)} style={bouton(p.color)}>✕</button>}
        </div>)}
      {p.title && (
        <div style={{ display: "flex", alignItems: "baseline", gap: 10, padding: "10px 96px 8px 14px", flex: "none", overflow: "hidden", whiteSpace: "nowrap", borderBottom: `1px solid ${p.color}22` }}>
          <span style={{ fontSize: 11 * Math.max(.85, k), fontWeight: 700, letterSpacing: "0.18em", color: p.color, textTransform: "uppercase" }}>{p.title}</span>
          {p.subtitle && <span style={{ fontSize: 10.5, color: "rgba(255,255,255,.5)", overflow: "hidden", textOverflow: "ellipsis" }}>{p.subtitle}</span>}
        </div>
      )}
      <div style={{ padding: p.title ? "10px 14px 12px" : 0, overflowY: "auto", overflowX: "hidden", minHeight: 0 }}>{p.body}</div>
    </div>
  );
}

export default function Stage({ panels, W, H, cx, cy, k, orbR, reserveBas, reserveBasL = 0, onFermer, onRanger, onAgrandir }: {
  onFermer?: (id: string) => void; onRanger?: (id: string) => void; onAgrandir?: (id: string) => void;
  panels: PanelSpec[]; W: number; H: number; cx: number; cy: number; k: number;
  orbR: number;         // rayon PROTÉGÉ : l'orbe et l'anneau de ses jauges (chiffres compris) ne sont jamais couverts
  reserveBas: number;   // hauteur de la barre du bas : les colonnes s'arrêtent au-dessus
  reserveBasL?: number; // en plus, à gauche (le personnage en scène se tient en bas à gauche)
}) {
  // Révélation progressive : une fenêtre n'existe qu'à partir de son heure d'entrée, mais sa place l'attend.
  const born = useRef(new Map<string, number>());
  const [, tick] = useState(0);
  const t = Date.now();
  for (const id of [...born.current.keys()]) if (!panels.some((p) => p.id === id)) born.current.delete(id);
  panels.forEach((p) => { if (!born.current.has(p.id)) born.current.set(p.id, t + (p.delay ?? 0)); });
  const nee = (p: PanelSpec) => (born.current.get(p.id) ?? 0) <= t;
  const pending = panels.some((p) => !nee(p));
  useEffect(() => {
    if (!pending) return;
    const i = setInterval(() => tick((x) => x + 1), 200);
    return () => clearInterval(i);
  }, [pending, panels]);
  // Page choisie à la main (points au bord de la colonne) ; une fenêtre qui arrive reprend la main.
  const [choix, setChoix] = useState<Record<string, { page: number; cle: string }>>({});

  const margin = 36 * k, colW = Math.max(300, cx - orbR - 2 * margin), gap = 14 * k;
  const haut = Math.max(118, 118 * k), basDe = (z: Zone) => H - reserveBas - (z === "L" ? reserveBasL : 0);
  const colonnes = (["L", "R"] as const).map((z) => {
    const pages = enPages(panels.filter((p) => !p.grand && (p.zone === "R") === (z === "R")));
    const cle = panels.filter((p) => nee(p)).map((p) => p.id).join("|");
    const derniere = pages.reduce((d, pg, i) => (pg.some(nee) ? i : d), 0);
    const c = choix[z], page = c && c.cle === cle && c.page < pages.length ? c.page : derniere;
    return { z, pages, cle, page, vues: pages.filter((pg) => pg.some(nee)).length };
  });
  const placees = colonnes.flatMap(({ z, pages, page }) => pages.flatMap((pg, i) => pg.map((p, j) => {
    const h = (basDe(z) - haut - (pg.length - 1) * gap) / pg.length, w = Math.min(p.width * k, colW);   // jamais plus large que la colonne
    const libre = Math.max(0, (colW - w) / 2);
    return { p, cachee: i !== page, w, maxH: h, top: haut + j * (h + gap) + h / 2,
      left: z === "L" ? margin + libre : W - margin - w - libre };
  })));
  const grandes = panels.filter((p) => p.grand).map((p) => {
    const w = Math.min(W - 2 * margin, 1240 * k);
    return { p, cachee: false, w, maxH: basDe("R") - haut, top: haut + (basDe("R") - haut) / 2, left: (W - w) / 2 };
  });
  const toutes = [...placees, ...grandes];
  return (
    <div style={{ position: "absolute", inset: 0, zIndex: 12, perspective: 1500, pointerEvents: "none" }}>
      {panels.filter(nee).map((p) => {
        const { p: _p, ...o } = toutes.find((x) => x.p === p)!;
        return <Panel key={p.id} p={p} {...o} center={{ x: cx, y: cy }} k={k} onFermer={onFermer} onRanger={onRanger} onAgrandir={onAgrandir} />;
      })}
      {colonnes.map(({ z, pages, page, cle, vues }) => vues > 1 && (
        <div key={z} data-pages={z} style={{ position: "absolute", top: haut + (basDe(z) - haut) / 2, transform: "translateY(-50%)", [z === "L" ? "left" : "right"]: 10 * k,
          display: "flex", flexDirection: "column", gap: 6, zIndex: 51, pointerEvents: "auto" }}>
          {pages.slice(0, vues).map((pg, i) => (
            <button key={pg[0].id} title={pg.map((p) => p.title).filter(Boolean).join(" · ")} aria-label={`Page ${i + 1} sur ${vues}`}
              onClick={() => setChoix((c) => ({ ...c, [z]: { page: i, cle } }))}
              style={{ width: 8, height: i === page ? 22 : 8, borderRadius: 4, border: 0, padding: 0, cursor: "pointer", transition: "height .25s",
                background: i === page ? pg[0].color : "rgba(230,243,250,.3)" }} />))}
        </div>))}
    </div>
  );
}
