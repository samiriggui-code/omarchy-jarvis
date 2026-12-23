"use client";

/**
 * Fenêtre « Écrire à Jarvis » : un clic sur l'orbe centrale l'ouvre en bas de l'écran. Ce qu'on tape part au Core
 * comme une phrase dite (même chemin que la voix : commandes rapides, cerveau, accords) et Jarvis répond à voix
 * haute. Pour la nuit, quand on ne peut pas parler fort.
 *
 *   Entrée = envoyer · Maj+Entrée = nouvelle ligne · Échap = fermer
 *   Copier / coller / tout sélectionner au clavier (Ctrl+C, Ctrl+V, Ctrl+A) ; chaque réponse a son bouton « copier ».
 *
 * Au PC, une colonne haute sur le côté libre de l'écran (22/12 : sous l'orbe, on ne voyait qu'une ligne du fil) ; l'orbe
 * reste dégagée. Au téléphone, en bas, `height` au plus. Le fil défile à l'intérieur.
 *
 * Le clavier n'appartient à l'interface que pendant que la fenêtre est ouverte (« kbd:chat », rendu au bureau à la
 * fermeture, et au plus tard après 15 min sans frappe — overlay.py).
 */
import { useEffect, useRef, useState } from "react";
import { useTelephone } from "@/lib/api";

const CYAN = "#59ebff";
const post = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);

type Line = { role: "user" | "jarvis"; text: string; n: number };

async function copy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement("textarea");           // repli : ancienne méthode, toujours acceptée par WebKit
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }
}

export default function PromptBox({ open, onClose, said, state, height, width, bas = 28, cote = "droite" }: {
  open: boolean;
  height: number;
  bas?: number;             // au-dessus de la barre du bas
  cote?: "gauche" | "droite";   // PC : le côté où se range la colonne
  width?: number;
  onClose: () => void;
  said: { role: string; text: string; quiet?: boolean } | null;
  state: string;
}) {
  const tel = useTelephone();      // téléphone : pas de clavier physique, donc pas de raccourcis affichés
  const [lines, setLines] = useState<Line[]>([]);
  const [draft, setDraft] = useState("");
  const [copied, setCopied] = useState<number | null>(null);
  const ref = useRef<HTMLTextAreaElement>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const n = useRef(0);
  const kept = useRef(0);

  // Les réponses de Jarvis et ce qu'il entend à la voix s'ajoutent au fil, fenêtre fermée comprise : en l'ouvrant, on relit
  // ce qui vient de se dire. Rien n'est enregistré (30 lignes au plus, perdues au rechargement).
  useEffect(() => {
    if (!said || said.quiet || !said.text || said.text.startsWith("▸")) return;
    const role = said.role === "jarvis" ? "jarvis" : "user";
    setLines((l) => (l.length && l[l.length - 1].role === role && l[l.length - 1].text === said.text) ? l
      : [...l.slice(-30), { role, text: said.text, n: ++n.current }]);
  }, [said]);

  useEffect(() => { logRef.current?.scrollTo({ top: 1e9, behavior: "smooth" }); }, [lines.length, open, state]);

  // Ouverte : le clavier va à l'interface et le curseur dans la zone de saisie. Fermée : le clavier revient au bureau.
  useEffect(() => {
    if (!open) return;
    post("kbd:chat");
    const t = setTimeout(() => { if (!tel) ref.current?.focus(); }, 120);   // téléphone : on touche la zone pour écrire
    return () => { clearTimeout(t); post("kbd:off"); };
  }, [open]);

  if (!open) return null;

  const send = () => {
    const text = draft.trim();
    if (!text) return;
    post("ask:" + text);
    setLines((l) => [...l.slice(-30), { role: "user", text, n: ++n.current }]);
    setDraft("");
    ref.current?.focus();
  };

  const busy = state === "thinking" || state === "speaking";

  return (
    <div data-chat="" onMouseDown={(e) => e.stopPropagation()}
      style={{ position: "absolute", bottom: tel ? 14 : bas, ...(tel ? { left: "50%", transform: "translateX(-50%)" } : cote === "gauche" ? { left: 40 } : { right: 40 }), width: width ? `min(${Math.round(width)}px, 92vw)` : "min(860px, 92vw)", zIndex: 70,
        // téléphone : la fenêtre prend la hauteur de son contenu (une ligne à écrire, puis les messages), `height` au plus
        ...(tel ? { maxHeight: height } : { height }), display: "flex", flexDirection: "column", overflow: "hidden",
        background: "rgba(6,10,22,.86)", border: `1px solid ${CYAN}55`, borderRadius: 14, backdropFilter: "blur(14px) saturate(160%)", WebkitBackdropFilter: "blur(14px) saturate(160%)",
        boxShadow: `0 0 40px ${CYAN}22`, fontFamily: "system-ui, sans-serif", color: "#e6f3fa", userSelect: "text",
        animation: "hoIn .3s ease-out" }}>
      <div style={{ flex: "none", display: "flex", alignItems: "center", gap: 10, padding: tel ? "6px 12px" : "9px 14px", borderBottom: "1px solid rgba(255,255,255,.08)",
        fontFamily: "ui-monospace, monospace", fontSize: 11, letterSpacing: ".2em", color: CYAN }}>
        CONVERSATION
        {busy && <span style={{ marginLeft: 6, width: 7, height: 7, borderRadius: "50%", background: CYAN, animation: "hoPulse 1.2s infinite" }} />}
        <button onClick={onClose} title="Fermer (Échap)"
          style={{ marginLeft: "auto", background: "none", border: "none", color: "#e6f3fa", cursor: "pointer", fontSize: 14 }}>✕</button>
      </div>

      <div ref={logRef} style={{ flex: tel ? "0 1 auto" : 1, minHeight: 0, overflowY: "auto", padding: tel ? "8px 10px" : "10px 14px", display: tel && !lines.length ? "none" : "flex",
        flexDirection: "column", gap: 8, colorScheme: "dark" }}>
          {!tel && !lines.length && <div style={{ margin: "auto", textAlign: "center", fontSize: 13.5, lineHeight: 1.6, color: "rgba(230,243,250,.84)" }}>
            Écrivez, ou parlez : tout ce qui se dit s'affiche ici.</div>}
          {lines.map((l) => (
            <div key={l.n} style={{ alignSelf: l.role === "user" ? "flex-end" : "flex-start", maxWidth: "86%", position: "relative",
              padding: "7px 11px", borderRadius: 10, fontSize: 13.5, lineHeight: 1.45, whiteSpace: "pre-wrap", cursor: "text",
              background: l.role === "user" ? "rgba(89,235,255,.12)" : "rgba(255,255,255,.05)",
              border: `1px solid ${l.role === "user" ? CYAN + "40" : "rgba(255,255,255,.1)"}` }}>
              {l.text}
              <button onClick={async () => { if (await copy(l.text)) { setCopied(l.n); setTimeout(() => setCopied(null), 1200); } }}
                title="Copier" style={{ marginLeft: 8, background: "none", border: "none", cursor: "pointer", fontSize: 11,
                  color: copied === l.n ? CYAN : "rgba(230,243,250,.4)", fontFamily: "ui-monospace, monospace" }}>
                {copied === l.n ? "copié" : "copier"}</button>
            </div>))}
          {state === "thinking" && (
            <div aria-label="Jarvis réfléchit" style={{ alignSelf: "flex-start", display: "flex", gap: 6, padding: "10px 12px" }}>
              {[0, 1, 2].map((i) => <span key={i} style={{ width: 6, height: 6, borderRadius: "50%", background: CYAN, animation: `hoPulse 1.2s ${i * 0.2}s infinite` }} />)}</div>)}
      </div>

      <div style={{ flex: "none", display: "flex", gap: tel ? 8 : 10, padding: tel ? 8 : 12, alignItems: "flex-end", borderTop: "1px solid rgba(255,255,255,.06)" }}>
        <textarea ref={ref} value={draft} rows={tel ? 1 : 2} placeholder={tel ? "Votre demande…" : "Écrivez à Jarvis"} title={tel ? undefined : "Entrée : envoyer · Maj+Entrée : nouvelle ligne · Échap : fermer"}
          onChange={(e) => {
            setDraft(e.target.value);
            if (tel) { const t = e.target; t.style.height = "auto"; t.style.height = `${Math.min(t.scrollHeight, 104)}px`; }   // grandit avec le texte
          }}
          onFocus={() => post("kbd:chat")} onMouseDown={() => post("kbd:chat")}
          onKeyDown={(e) => {
            if (Date.now() - kept.current > 60000) { kept.current = Date.now(); post("kbd:chat"); }   // on tape : le clavier reste ici
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
            else if (e.key === "Escape") { e.preventDefault(); onClose(); }
          }}
          style={{ flex: 1, resize: "none", height: tel ? 40 : 64, overflowY: "auto", padding: tel ? "9px 12px" : "10px 12px", borderRadius: 10, outline: "none",
            background: "rgba(0,0,0,.35)", color: "#f0ede8", border: "1px solid rgba(255,255,255,.18)", fontSize: 14.5,
            fontFamily: "system-ui, sans-serif", userSelect: "text" }} />
        <button onClick={send} disabled={!draft.trim()}
          style={{ padding: tel ? "10px 14px" : "11px 18px", borderRadius: 10, cursor: draft.trim() ? "pointer" : "default", fontFamily: "ui-monospace, monospace",
            fontSize: tel ? 15 : 12, letterSpacing: tel ? 0 : ".15em", color: "#04070d", background: draft.trim() ? CYAN : "rgba(89,235,255,.3)", border: "none" }}>
          {tel ? "➤" : "ENVOYER"}</button>
      </div>
    </div>
  );
}
