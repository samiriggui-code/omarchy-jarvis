"use client";

/**
 * Le bouton « ⚙ PARAMÈTRES » de la ligne du haut (à côté de « ✕ BUREAU ») et la page Paramètres ouverte DANS
 * l'interface, au premier plan, comme chez Cindy (3/11). Avant, elle ne s'ouvrait que dans une fenêtre à part.
 *
 * - Ouverture : clic sur le bouton, ou « ouvre les paramètres » à la voix (outil `parametres`, commande d'interface
 *   « parametres » → overlay.py → évènement « jarvis-parametres »).
 * - Tant que le panneau est ouvert, le clavier appartient à l'interface (« kbd:chat », renouvelé quand on tape) et
 *   l'interface reste affichée (« hold ») ; à la fermeture (✕, Échap, clic hors du panneau) les deux sont rendus.
 * - Le panneau passe par un portail : il est au-dessus de tout, orbe comprise, le temps du réglage.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import Parametres from "./Parametres";
import { pastille } from "@/components/hud/Dock";

const CYAN = "#59ebff";
const coin = (st: React.CSSProperties) =>
  <span style={{ position: "absolute", width: 14, height: 14, borderColor: CYAN, borderStyle: "solid", zIndex: 2, ...st }} />;
const post = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);

/** `orbe` : l'interface en constellation ; les Paramètres prennent alors tout l'écran, en orbite (ParametresScene), et l'orbe ramène à Jarvis. */
export default function BoutonParametres({ orbe }: { orbe?: React.ReactNode } = {}) {
  const [ouvert, setOuvert] = useState(false);
  const tape = useRef(0);

  const [grand, setGrand] = useState(false);
  const fermer = useCallback(() => setOuvert(false), []);

  // Jarvis pilote le panneau (outil « parametres ») : la section et le défilement se jouent dans la page.
  useEffect(() => {
    const f = (e: Event) => {
      const m = (e as CustomEvent).detail;
      if (m.op === "fermer") setOuvert(false);
      else if (m.op === "taille") setGrand(!!m.grand);
      else if (m.op === "section") setOuvert(true);
    };
    window.addEventListener("jarvis-parametres-cmd", f);
    return () => window.removeEventListener("jarvis-parametres-cmd", f);
  }, []);

  useEffect(() => {
    if (!ouvert) { setGrand(false); window.dispatchEvent(new CustomEvent("jarvis-parametres-etat", { detail: { ouvert: false } })); }
  }, [ouvert]);
  useEffect(() => { window.dispatchEvent(new CustomEvent("jarvis-parametres-etat", { detail: { grand } })); }, [grand]);

  useEffect(() => {
    const f = () => setOuvert(true);
    window.addEventListener("jarvis-parametres", f);
    return () => window.removeEventListener("jarvis-parametres", f);
  }, []);

  useEffect(() => {
    if (!ouvert) return;
    post("hold");
    post("kbd:chat");
    tape.current = Date.now();
    const touche = (e: KeyboardEvent) => {
      if (e.key === "Escape") { fermer(); return; }
      if (Date.now() - tape.current > 60000) { tape.current = Date.now(); post("kbd:chat"); }   // on tape : le clavier reste ici
    };
    window.addEventListener("keydown", touche);
    return () => { window.removeEventListener("keydown", touche); post("kbd:off"); post("release"); };
  }, [ouvert, fermer]);

  const panneau = ouvert && createPortal(orbe ? (
    <div role="dialog" aria-label="Paramètres de Jarvis" data-parametres-scene="" data-vivante="" style={{ position: "fixed", inset: 0, zIndex: 500, background: "var(--jv-lumiere)", colorScheme: "dark" }}><Parametres integre scene={{ orbe, fermer }} /></div>) : (
    <div onMouseDown={(e) => { if (e.target === e.currentTarget) fermer(); }}
      style={{ position: "fixed", inset: 0, zIndex: 500, display: "flex", alignItems: "center", justifyContent: "center",
        background: "rgba(2,4,10,.45)" }}>
      {/* Même habillage que les fenêtres de l'interface (Stage.tsx) : dégradé teinté, bordure fine, coins en équerre,
          halo, bandeau de titre en capitales espacées, petit ✕ rond. */}
      <div role="dialog" aria-label="Paramètres de Jarvis"
        style={{ position: "relative", width: grand ? "98vw" : "min(1240px, 92vw)", height: grand ? "96vh" : "min(860px, 88vh)", display: "flex", flexDirection: "column",
          background: `linear-gradient(160deg, ${CYAN}16 0%, rgba(6,10,22,0.86) 38%, rgba(6,10,22,0.92) 100%)`,
          border: `1px solid ${CYAN}44`, boxShadow: `0 0 44px ${CYAN}26, 0 18px 50px rgba(0,0,0,.55), inset 0 0 30px ${CYAN}0d`,
          backdropFilter: "blur(14px) saturate(160%)", WebkitBackdropFilter: "blur(14px) saturate(160%)", color: "#e6f3fa",
          animation: "jarvisParamIn .35s cubic-bezier(.2,.85,.25,1)" }}>
        <style>{"@keyframes jarvisParamIn{from{opacity:0;transform:scale(.97)}to{opacity:1;transform:none}}"}</style>
        {coin({ top: -1, left: -1, borderWidth: "2px 0 0 2px" })}{coin({ top: -1, right: -1, borderWidth: "2px 2px 0 0" })}
        {coin({ bottom: -1, left: -1, borderWidth: "0 0 2px 2px" })}{coin({ bottom: -1, right: -1, borderWidth: "0 2px 2px 0" })}
        <div style={{ display: "flex", alignItems: "baseline", gap: 10, padding: "10px 14px 8px", borderBottom: `1px solid ${CYAN}22`, flexShrink: 0 }}>
          <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: "0.18em", color: CYAN }}>PARAMÈTRES</span>
          <span style={{ fontSize: 10.5, color: "rgba(255,255,255,.5)" }}>jarvis.toml · trousseau · modules</span>
          <button onClick={fermer} title="Fermer (Échap)" aria-label="Fermer les paramètres"
            style={{ marginLeft: "auto", alignSelf: "center", width: 22, height: 22, borderRadius: 11, border: `1px solid ${CYAN}55`,
              cursor: "pointer", background: "rgba(6,10,22,.7)", color: "#e6f3fa", fontSize: 11, lineHeight: "20px", padding: 0, opacity: .8 }}>✕</button>
        </div>
        <div style={{ flex: 1, minHeight: 0 }}><Parametres integre /></div>
      </div>
    </div>),
    document.body,
  );

  return <>
    <button onClick={() => setOuvert((o) => !o)} title="Paramètres de Jarvis" aria-label="Ouvrir les paramètres"
      style={{ ...pastille(ouvert ? CYAN : "#ffffff"), color: ouvert ? CYAN : "#e6f3fa" }}>⚙ PARAMÈTRES</button>
    {panneau}
  </>;
}
