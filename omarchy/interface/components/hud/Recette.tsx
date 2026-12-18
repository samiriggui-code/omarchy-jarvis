"use client";
/**
 * La recette de Gaston, en deux fenêtres FIXES mises à jour sur place (rien ne se superpose) :
 *   - rc-principal (à droite) : le plat (accroche), puis l'étape en cours (photo, texte, durée, astuce), puis la vidéo ;
 *   - rc-ingredients (à gauche, dès la mise en place) : les ingrédients en photos avec leurs quantités ; ceux de
 *     l'étape en cours s'allument, ceux déjà utilisés sont cochés ; le matériel en bas.
 * Une photo manquante ou qui ne se charge pas laisse un pictogramme, jamais un cadre blanc.
 */
import { useState } from "react";

export const COULEUR_RECETTE = "#ffb35c";
const C = COULEUR_RECETTE;
const MONO = "ui-monospace, monospace";

type Ing = { nom: string; quantite?: string; image?: string };
type Etape = { texte: string; duree?: string; astuce?: string; image?: string; ingredients?: string[] };
export type RecetteData = { titre: string; portions?: number; temps?: string; difficulte?: string; image_plat?: string;
  ingredients: Ing[]; materiel?: string[]; etapes: Etape[] };

const plie = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
/** L'ingrédient est-il cité par l'étape (« les pois chiches » ↔ « pois chiches ») ? */
const cite = (ing: string, noms: string[] = []) => noms.some((n) => plie(n).includes(plie(ing)) || plie(ing).includes(plie(n)));

function Photo({ src, alt, ratio, emoji = "🍽️", entiere = false }: { src?: string; alt: string; ratio: string; emoji?: string; entiere?: boolean }) {
  const [ko, setKo] = useState(false);
  return (
    <div style={{ aspectRatio: ratio, borderRadius: 6, overflow: "hidden", background: `radial-gradient(circle, ${C}22, #0a0d14)`,
      display: "grid", placeItems: "center", border: `1px solid ${C}33`, position: "relative" }}>
      {src && !ko
        ? <img src={src} alt={alt} onError={() => setKo(true)} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", display: "block",
            objectFit: entiere ? "contain" : "cover", padding: entiere ? 6 : 0, boxSizing: "border-box" }} />
        : <span style={{ fontSize: 34, opacity: .8 }}>{emoji}</span>}
    </div>
  );
}

const Chip = ({ children }: { children: React.ReactNode }) => (
  <span style={{ padding: "3px 10px", borderRadius: 12, border: `1px solid ${C}66`, background: `${C}14`, color: "#ffe2bd",
    fontFamily: MONO, fontSize: 11, letterSpacing: ".08em" }}>{children}</span>
);

/** Fenêtre de gauche : la mise en place. */
export function RecetteIngredients({ r, etape }: { r: RecetteData; etape: number }) {
  const actuels = etape >= 0 ? r.etapes[etape]?.ingredients || [] : [];
  const faits = r.etapes.slice(0, Math.max(0, etape)).flatMap((e) => e.ingredients || []);
  return (
    <div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
        {r.ingredients.map((i) => {
          const actif = cite(i.nom, actuels), fait = !actif && cite(i.nom, faits);
          return (
            <div key={i.nom} style={{ borderRadius: 8, padding: 5, transition: "all .4s",
              border: `1px solid ${actif ? C : "transparent"}`, boxShadow: actif ? `0 0 14px ${C}66` : "none",
              opacity: fait ? .45 : 1, background: actif ? `${C}14` : "transparent" }}>
              <Photo src={i.image} alt={i.nom} ratio="1 / 1" emoji="🥕" entiere={/themealdb/.test(i.image || "")} />
              <div style={{ fontSize: 12.5, marginTop: 4, color: "#f4fbff", lineHeight: 1.2 }}>{fait ? "✓ " : ""}{i.nom}</div>
              {i.quantite && <div style={{ fontFamily: MONO, fontSize: 10.5, color: "#ffd29a" }}>{i.quantite}</div>}
            </div>);
        })}
      </div>
      {!!r.materiel?.length && (
        <div style={{ marginTop: 10, fontSize: 12, color: "#c9d6e2" }}>
          <span style={{ fontFamily: MONO, fontSize: 10, letterSpacing: ".18em", color: C }}>MATÉRIEL · </span>{r.materiel.join(" · ")}
        </div>)}
    </div>
  );
}

/** Fenêtre de droite : le plat, l'étape en cours, ou la vidéo. */
export function RecettePrincipal({ r, phase, etape, video }: { r: RecetteData; phase: string; etape: number; video?: React.ReactNode }) {
  const n = r.etapes.length;
  const points = (
    <div style={{ display: "flex", gap: 5, margin: "2px 0 10px" }}>
      {r.etapes.map((_, k) => <span key={k} style={{ flex: 1, height: 4, borderRadius: 2, transition: "background .4s",
        background: phase === "video_fin" || (phase === "etape" && k < etape) ? `${C}aa` : phase === "etape" && k === etape ? C : "#ffffff1f" }} />)}
    </div>);
  if (phase === "etape") {
    const e = r.etapes[etape] || { texte: "" };
    const ing = r.ingredients.find((i) => cite(i.nom, e.ingredients) && i.image)?.image;
    const img = e.image || ing || r.image_plat;
    return (
      <div>
        <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between" }}>
          <span style={{ fontFamily: MONO, fontSize: 12, letterSpacing: ".2em", color: C }}>ÉTAPE {etape + 1} / {n}</span>
          {e.duree && <Chip>⏱ {e.duree}</Chip>}
        </div>
        {points}
        <Photo src={img} alt={`étape ${etape + 1}`} ratio="16 / 9" entiere={/themealdb\.com\/images\/ingredients/.test(img || "")} />
        <div style={{ fontSize: 18, lineHeight: 1.45, color: "#f4fbff", marginTop: 12 }}>{e.texte}</div>
        {e.astuce && (
          <div style={{ marginTop: 10, padding: "8px 12px", borderRadius: 8, borderLeft: `3px solid ${C}`, background: `${C}12`,
            fontSize: 14, color: "#ffe2bd" }}>💡 {e.astuce}</div>)}
      </div>);
  }
  if (phase === "video_fin") {
    return (
      <div>
        {points}
        {video || <Photo src={r.image_plat} alt={r.titre} ratio="16 / 9" />}
        <div style={{ fontSize: 20, color: "#f4fbff", marginTop: 12, textAlign: "center" }}>Bon appétit !</div>
      </div>);
  }
  return (   // accroche et mise en place : le plat
    <div>
      <Photo src={r.image_plat} alt={r.titre} ratio="16 / 10" />
      <div style={{ fontSize: 24, color: "#fff", margin: "12px 0 8px" }}>{r.titre}</div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {r.portions ? <Chip>👥 {r.portions} personnes</Chip> : null}
        {r.temps ? <Chip>⏱ {r.temps}</Chip> : null}
        {r.difficulte ? <Chip>★ {r.difficulte}</Chip> : null}
        <Chip>{n} étapes</Chip>
      </div>
      {phase === "mise_en_place" && (
        <div style={{ marginTop: 12, fontSize: 14, color: "#ffe2bd" }}>Avant d'allumer le feu : on sort, on lave, on épluche,
          on découpe et on pèse tout ce qui est à gauche.</div>)}
    </div>
  );
}
