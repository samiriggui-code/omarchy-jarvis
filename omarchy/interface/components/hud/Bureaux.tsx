"use client";

/**
 * Raccourcis vers les bureaux 1 à 5 d'Omarchy, groupés en un bloc sur la ligne du bouton « ✕ BUREAU ».
 * Un point signale un bureau occupé ; au survol, la liste de ses applis.
 * Un clic : l'interface s'efface et on arrive directement sur ce bureau (overlay.py, « ws:N »), sans passer par Jarvis.
 * Les données viennent de la surcouche (événement « jarvis-bureaux », toutes les 3 s tant qu'elle est affichée) :
 * des NOMS d'applis seulement, jamais de titre de fenêtre (mode tournage).
 */
import { useEffect, useState } from "react";
import { pastille } from "./Dock";

type B = { n: number; applis: string[] };
const CYAN = "#59ebff";
const post = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);

export default function Bureaux() {
  const [d, setD] = useState<{ actif: number; bureaux: B[] }>({ actif: 0, bureaux: [1, 2, 3, 4, 5].map((n) => ({ n, applis: [] })) });
  const [survol, setSurvol] = useState<number | null>(null);
  useEffect(() => {
    const f = (e: Event) => { const x = (e as CustomEvent).detail; if (x && Array.isArray(x.bureaux)) setD(x); };
    window.addEventListener("jarvis-bureaux", f);
    return () => window.removeEventListener("jarvis-bureaux", f);
  }, []);
  // Un seul bloc à largeur fixe (13/12) : le numéro, un point si le bureau est occupé, le bureau actuel allumé. Les noms
  // d'applis sont au survol : affichés dans la ligne, ils l'élargissaient jusque sur le titre.
  return (
    <div style={{ ...pastille("#ffffff"), border: "1px solid rgba(255,255,255,.2)", padding: 3, gap: 2, overflow: "visible", cursor: "default" }}>
      {d.bureaux.map((b) => {
        const vide = !b.applis.length, actif = b.n === d.actif;
        const compte = b.applis.reduce<Record<string, number>>((m, a) => ({ ...m, [a]: (m[a] || 0) + 1 }), {});
        return (
          <div key={b.n} style={{ position: "relative" }} onMouseEnter={() => setSurvol(b.n)} onMouseLeave={() => setSurvol(null)}>
            <button onClick={() => post(`ws:${b.n}`)} aria-label={`Aller au bureau ${b.n}`}
              style={{ width: 28, height: 24, borderRadius: 12, border: 0, padding: 0, cursor: "pointer", position: "relative", fontFamily: "inherit", fontSize: 11.5,
                fontWeight: actif ? 700 : 400, background: actif ? `${CYAN}2e` : "transparent", color: actif ? CYAN : vide ? "rgba(230,243,250,.4)" : "#e6f3fa" }}>
              {b.n}{!vide && <span aria-hidden style={{ position: "absolute", left: "50%", bottom: 2, width: 4, height: 4, marginLeft: -2, borderRadius: 2, background: actif ? CYAN : "#a9c4d6" }} />}
            </button>
            {survol === b.n && (
              <div style={{ position: "absolute", top: "calc(100% + 8px)", right: 0, minWidth: 150, zIndex: 70, padding: "8px 10px",
                background: "rgba(6,10,22,.96)", border: `1px solid ${CYAN}55`, letterSpacing: 0, fontSize: 11.5, color: "#e6f3fa", whiteSpace: "nowrap" }}>
                <div style={{ color: CYAN, letterSpacing: ".12em", marginBottom: 4 }}>BUREAU {b.n}{actif ? " · ACTUEL" : ""}</div>
                {vide ? <div style={{ color: "rgba(230,243,250,.74)" }}>vide</div>
                  : Object.entries(compte).map(([a, k]) => <div key={a}>{a}{k > 1 ? ` ×${k}` : ""}</div>)}
              </div>)}
          </div>);
      })}
    </div>);
}
