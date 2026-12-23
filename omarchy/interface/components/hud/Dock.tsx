"use client";

/**
 * La barre du bas : tout ce qui est REPLIÉ, sur une seule ligne, au milieu (13/12 ; avant, les icônes se dispersaient en
 * haut, de part et d'autre du titre, sur deux lignes).
 *   - une scène repliée = une icône (le chantier d'abord, avec sa progression, puis les plus récentes) ; un clic la
 *     ramène, ✕ la ferme, aucune ne disparaît d'elle-même ;
 *   - au-delà de MAX_ICONES, le reste est dans le menu « +N » : la barre ne passe jamais à la ligne ;
 *   - les notes Obsidian : une icône avec la dernière note ; un clic ouvre la fiche au-dessus de la barre ;
 *   - « tout replier » vide l'écran d'un coup. À la voix : outil « affichage » (ranger, rouvrir, fermer).
 */
import { useEffect, useState } from "react";
import { ChevronsDown, NotebookPen } from "lucide-react";
import type { PanelSpec } from "./Stage";
import type { Theme } from "./Scenes";
import { chantierAvancement } from "./Scenes";

export type Groupe = { key: string; titre: string; couleur: string; theme: Theme | null; panels: PanelSpec[]; t: number };
export type NoteWin = { title: string; kind: string; file: string; items: string[] };

const MONO = "ui-monospace, monospace", VIOLET = "#a78bfa";
export const MAX_ICONES = 5;

/** Le gabarit commun des boutons du haut et des icônes du bas. */
export const pastille = (couleur: string): React.CSSProperties => ({
  display: "inline-flex", alignItems: "center", gap: 7, height: 32, padding: "0 12px", borderRadius: 16, cursor: "pointer", whiteSpace: "nowrap",
  boxSizing: "border-box", fontFamily: MONO, fontSize: 11, letterSpacing: ".1em", color: "#e6f3fa", background: "rgba(6,10,22,.78)",
  border: `1px solid ${couleur}66`, backdropFilter: "blur(12px) saturate(170%)", WebkitBackdropFilter: "blur(12px) saturate(170%)",
  position: "relative", overflow: "hidden", flex: "none",
});
const coupe: React.CSSProperties = { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };
const volet: React.CSSProperties = { position: "absolute", bottom: "calc(100% + 10px)", background: "rgba(6,10,22,.96)", boxShadow: "0 18px 50px rgba(0,0,0,.6)",
  color: "#e6f3fa", fontFamily: "system-ui, sans-serif", animation: "dkIn .25s ease-out both" };

function Icone({ g, work, onOpen, onFermer, large }: { g: Groupe; work: any; onOpen: (k: string) => void; onFermer: (k: string) => void; large?: boolean }) {
  const chantier = g.key === "chantier" && work, a = chantier ? chantierAvancement(work) : null;
  const couleur = chantier ? "#59ebff" : g.couleur, nom = chantier ? "Chantier" : g.titre || "Scène";
  return (
    <div data-icone={g.key} style={{ ...pastille(couleur), padding: 0, gap: 0, width: large ? "100%" : undefined, animation: "dkIn .3s ease-out both" }}>
      <button onClick={() => onOpen(g.key)} title={chantier ? `${work.title} · ${a!.etape} · ${a!.pct} %` : `${nom} — ramener à l'écran`}
        style={{ all: "unset", cursor: "pointer", display: "flex", alignItems: "center", gap: 8, height: "100%", padding: "0 4px 0 12px", flex: 1, minWidth: 0 }}>
        <span style={{ width: 7, height: 7, borderRadius: "50%", flex: "none", background: couleur, animation: chantier ? "hoPulse 1.2s infinite" : "none" }} />
        <span style={{ ...coupe, maxWidth: large ? 230 : 128 }}>{nom}</span>
        {!a && g.panels.length > 1 && <span style={{ opacity: .5 }}>{g.panels.length}</span>}
        {a && <span style={{ color: couleur }}>{a.pct}%</span>}
      </button>
      {chantier ? <span style={{ width: 10 }} /> : <button onClick={() => onFermer(g.key)} title="Fermer" aria-label={`Fermer ${nom}`}
        style={{ all: "unset", cursor: "pointer", padding: "0 11px 0 5px", height: "100%", opacity: .55, fontSize: 10 }}>✕</button>}
      {a && <span aria-hidden style={{ position: "absolute", left: 0, bottom: 0, height: 2, width: `${a.pct}%`, background: couleur, transition: "width .5s" }} />}
    </div>);
}

/** La fiche des notes : les notes ouvertes en onglets, le contenu de celle qu'on regarde. */
function Fiche({ stack, onClose }: { stack: NoteWin[]; onClose: () => void }) {
  const [file, setFile] = useState<string | null>(null);
  const w = stack.find((x) => x.file === file) || stack[stack.length - 1];
  const nom = (x: NoteWin) => (x.kind === "brief" ? "Notes du jour" : x.title);
  return (
    <div data-notes style={{ ...volet, left: 0, width: 380, border: `1px solid ${VIOLET}66`, padding: "10px 14px 14px" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, fontFamily: MONO, fontSize: 10.5, letterSpacing: ".14em", color: VIOLET }}>
        <NotebookPen size={13} /> NOTES OBSIDIAN
        <button onClick={onClose} title="Replier les notes" style={{ all: "unset", cursor: "pointer", marginLeft: "auto", color: "#e6f3fa", opacity: .6 }}>✕</button></div>
      {stack.length > 1 && <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 10 }}>
        {[...stack].reverse().map((x) => <button key={x.file} onClick={() => setFile(x.file)} style={{ all: "unset", cursor: "pointer", ...coupe, maxWidth: 160, fontSize: 11.5, padding: "3px 9px",
          borderRadius: 10, border: `1px solid ${x === w ? VIOLET : "rgba(255,255,255,.15)"}`, color: x === w ? VIOLET : "rgba(230,243,250,.7)" }}>{nom(x)}</button>)}</div>}
      <div style={{ maxHeight: 260, overflowY: "auto", marginTop: 10 }}>
        {w.items.length ? w.items.map((t) => <div key={t} style={{ display: "flex", gap: 8, fontSize: 13, lineHeight: 1.4, marginBottom: 5 }}><span style={{ color: VIOLET }}>☐</span><span>{t}</span></div>)
          : <div style={{ fontSize: 12.5, color: "rgba(230,243,250,.84)" }}>Rien de noté pour l'instant.</div>}</div>
    </div>);
}

export default function Dock({ groupes, work, onOpen, onFermer, notes, notesOuvertes, onNotes, nbFenetres, onToutReplier, style }: {
  groupes: Groupe[];
  work: any;                 // chantier en cours : son icône montre la progression
  onOpen: (key: string) => void;
  onFermer: (key: string) => void;
  notes: { active: boolean; stack: NoteWin[] } | null;
  notesOuvertes: boolean; onNotes: (o: boolean) => void;
  nbFenetres: number; onToutReplier: () => void;
  style?: React.CSSProperties;
}) {
  const [menu, setMenu] = useState(false);
  const tri = [...groupes].sort((a, b) => Number(b.key === "chantier") - Number(a.key === "chantier") || b.t - a.t);
  const reste = tri.slice(MAX_ICONES), stack = notes?.stack || [], cur = stack[stack.length - 1];
  // Le menu « +N » se referme dès qu'on fait autre chose (clic ailleurs, scène repliée ou ramenée).
  useEffect(() => { setMenu(false); }, [tri.length, nbFenetres]);
  useEffect(() => {
    if (!menu) return;
    const f = (e: PointerEvent) => { if (!(e.target as HTMLElement).closest?.("[data-menu]")) setMenu(false); };
    window.addEventListener("pointerdown", f);
    return () => window.removeEventListener("pointerdown", f);
  }, [menu]);
  if (!tri.length && !stack.length && !nbFenetres) return null;
  return (
    <div data-barre style={{ position: "absolute", left: "50%", bottom: 16, transform: "translateX(-50%)", zIndex: 72, display: "flex", alignItems: "center", gap: 8, ...style }}>
      {cur && <div style={{ position: "relative" }}>
        {notesOuvertes && <Fiche stack={stack} onClose={() => onNotes(false)} />}
        <button onClick={() => onNotes(!notesOuvertes)} title="Les notes Obsidian" style={pastille(VIOLET)}>
          <NotebookPen size={13} color={notes?.active ? "#f2246b" : VIOLET} />
          <span style={{ ...coupe, maxWidth: 170 }}>{cur.items[cur.items.length - 1] || "Notes"}</span>
          {stack.length > 1 && <span style={{ opacity: .5 }}>{stack.length}</span>}</button></div>}
      {tri.slice(0, MAX_ICONES).map((g) => <Icone key={g.key} g={g} work={work} onOpen={onOpen} onFermer={onFermer} />)}
      {reste.length > 0 && <div data-menu style={{ position: "relative" }}>
        {menu && <div style={{ ...volet, right: 0, width: 290, border: "1px solid rgba(255,255,255,.2)", padding: 8, display: "grid", gap: 6, maxHeight: 320, overflowY: "auto" }}>
          {reste.map((g) => <Icone key={g.key} g={g} work={work} onOpen={(c) => { setMenu(false); onOpen(c); }} onFermer={onFermer} large />)}</div>}
        <button onClick={() => setMenu((m) => !m)} title="Les autres scènes repliées" style={pastille("#ffffff")}>+{reste.length}</button></div>}
      {nbFenetres > 0 && <button onClick={onToutReplier} title="Replier toutes les fenêtres" style={pastille("#ffffff")}><ChevronsDown size={14} /> Tout replier</button>}
      <style>{`@keyframes dkIn{from{opacity:0;transform:translateY(8px)}}`}</style>
    </div>);
}
