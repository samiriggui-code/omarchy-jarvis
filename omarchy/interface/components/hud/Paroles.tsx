"use client";

/**
 * Les sous-titres de la conversation (22/12). Ils remplacent la bulle rose et la ligne grise du haut : ce que dit la
 * personne puis ce que répond Jarvis se lisent au même endroit, sous l'orbe, et s'effacent quand la conversation se tait.
 * Rien ne se perd : tout est dans la fenêtre « Écrire à Jarvis », qu'un clic sur l'orbe ouvre. Quand elle est
 * ouverte, les sous-titres se taisent : la conversation n'est jamais affichée deux fois.
 */
import { useEffect, useState } from "react";

const CYAN = "#59ebff";
const TENUE = 9000;   // ms : le temps de finir de lire, une fois Jarvis au repos

export default function Paroles({ qui, demande, reponse, etat, place, largeur, fond, ecart = 0}: {
  qui: string;                       // le nom de la personne reconnue, sinon « vous »
  demande: string;
  reponse: string;
  etat: string;                      // idle, listening, thinking, speaking
  place: { top?: number; bottom?: number };
  largeur: number;
  fond: boolean;                     // une vue plein écran est derrière : le texte a besoin d'un fond
  ecart?: number;                    // l'orbe est en bas, petite : la demande se lit à sa gauche, la réponse à sa droite
}) {
  const [visible, setVisible] = useState(true);
  useEffect(() => {
    setVisible(true);
    if (etat !== "idle") return;
    const t = setTimeout(() => setVisible(false), TENUE + 45 * reponse.length);   // une longue réponse reste plus longtemps
    return () => clearTimeout(t);
  }, [demande, reponse, etat]);

  if (!demande && !reponse) return null;
  const attend = !reponse && etat === "thinking";
  if (ecart) {
    const cote = (g: boolean): React.CSSProperties => ({ position: "absolute", top: 0, transform: "translateY(-50%)", [g ? "right" : "left"]: ecart, width: "min(480px, 32vw)", textAlign: g ? "right" : "left", display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden", lineHeight: 1.4, textWrap: "balance", animation: "hoIn .45s ease-out" });
    return (
      <div data-paroles="" data-cotes="" style={{ position: "absolute", left: "50%", ...place, width: 0, zIndex: 21, fontFamily: "system-ui, sans-serif", opacity: visible ? 1 : 0, pointerEvents: "none", transition: "opacity .8s ease" }}>
        {demande && <div key={demande} data-demande="" style={{ ...cote(true), fontSize: 16, color: "rgba(230,243,250,.84)" }}><span style={{ color: CYAN, marginRight: 8 }}>{qui || "Vous"}</span>{demande}</div>}
        {reponse && <div key={reponse} data-reponse="" style={{ ...cote(false), fontSize: 17, color: "#f3f8fb" }}>{reponse}</div>}
      </div>);
  }
  return (
    <div data-paroles=""
      style={{ position: "absolute", left: "50%", ...place, transform: "translateX(-50%)", width: `min(${Math.round(largeur)}px, 92vw)`, zIndex: 21, textAlign: "center",
        fontFamily: "system-ui, sans-serif", opacity: visible ? 1 : 0, pointerEvents: "none", transition: "opacity .8s ease",
        ...(fond ? { padding: "12px 20px", borderRadius: 16, background: "rgba(6,10,22,.82)", boxSizing: "border-box" as const } : {}) }}>
      {demande && (
        <div key={demande} data-demande="" style={{ fontSize: reponse ? 13.5 : 19, lineHeight: 1.4, color: reponse ? "rgba(230,243,250,.55)" : "#fff", transition: "font-size .35s ease, color .35s ease",
          textShadow: "0 1px 10px #000", animation: "hoIn .35s ease-out", display: "-webkit-box", WebkitLineClamp: reponse ? 1 : 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
          <span style={{ color: CYAN, marginRight: 8 }}>{qui || "Vous"}</span>{demande}</div>)}
      {attend && (
        <div aria-label="Jarvis réfléchit" style={{ display: "flex", justifyContent: "center", gap: 7, marginTop: 12 }}>
          {[0, 1, 2].map((i) => <span key={i} style={{ width: 6, height: 6, borderRadius: "50%", background: CYAN, animation: `hoPulse 1.2s ${i * 0.2}s infinite` }} />)}</div>)}
      {reponse && (
        <div key={reponse} data-reponse="" style={{ marginTop: demande ? 8 : 0, fontSize: 18, lineHeight: 1.5, color: "#f3f8fb", textShadow: "0 1px 12px #000", animation: "hoIn .45s ease-out",
          textWrap: "balance", display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>{reponse}</div>)}
    </div>
  );
}
