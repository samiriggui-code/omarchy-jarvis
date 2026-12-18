"use client";

/** Les cartes du graphe, une forme par type : une personne a ses initiales, une tâche sa case, un mail son extrait. */
import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { CalendarClock, CheckSquare, FileText, FolderKanban, Mail, Phone, UserRound } from "lucide-react";
import type { Carte } from "./types";

type Genre = { nom: string; couleur: string; Icone: typeof Mail; ouvrir?: string };
export const GENRES: Record<string, Genre> = {
  email: { nom: "MAIL", couleur: "#59a8ff", Icone: Mail, ouvrir: "OUVRIR LE MAIL" },
  tache: { nom: "TÂCHE", couleur: "#ff941f", Icone: CheckSquare },
  appel: { nom: "APPEL", couleur: "#34d399", Icone: Phone },
  doc: { nom: "DOCUMENT", couleur: "#b388ff", Icone: FileText },
  contact: { nom: "CONTACT", couleur: "#59ebff", Icone: UserRound, ouvrir: "SES MAILS" },
  projet: { nom: "PROJET", couleur: "#f25fb0", Icone: FolderKanban, ouvrir: "OUVRIR DANS VS CODE" },
  evenement: { nom: "ÉVÈNEMENT", couleur: "#f7d154", Icone: CalendarClock },
};
export const genre = (t: string) => GENRES[t] || GENRES.doc;
/** Ce que le bouton du détail propose ; rien si la carte n'a pas de source à ouvrir. */
export const ouverture = (c: Carte) => (c.id.startsWith("evenement:mission-") ? "LIRE LE COMPTE RENDU" : genre(c.type).ouvrir);

const avecExtrait = (c: Carte) => !!c.resume && c.type !== "contact" && c.type !== "projet";
export const hauteur = (c: Carte) => (c.type === "contact" ? 74 : 92) + (c.titre.length > 28 && c.type !== "contact" ? 20 : 0) + (avecExtrait(c) ? 42 : 0);
const initiales = (nom: string) => nom.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((m) => m[0]).join("").toUpperCase();

export type DonneesCarte = { carte: Carte; neuve: boolean; caches: number; repliable: boolean; plier: (id: string) => void };
export type NoeudCarte = Node<DonneesCarte, "carte">;

function CarteNoeud({ data }: NodeProps<NoeudCarte>) {
  const { carte: c, neuve, caches, repliable, plier } = data, g = genre(c.type), personne = c.type === "contact";
  return (
    <div className={`gr-carte gr-${c.type}${neuve ? " gr-neuve" : ""}${caches ? " gr-pile" : ""}`} data-carte={c.id} style={{ ["--c" as string]: g.couleur }}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      {personne ? (
        <div className="gr-personne"><span className="gr-avatar">{initiales(c.titre)}</span>
          <div style={{ minWidth: 0 }}><div className="gr-nom">{c.titre}</div><div className="gr-sous">{c.sous_titre || g.nom}</div></div></div>
      ) : (<>
        <div className="gr-entete"><span className="gr-pastille"><g.Icone size={14} /></span>{g.nom}<span className="gr-quand">{c.quand}</span></div>
        <div className="gr-titre">{c.type === "tache" && <span className="gr-case" />}{c.titre}</div>
        {c.sous_titre && <div className="gr-sous">{c.sous_titre}</div>}
        {avecExtrait(c) && <div className="gr-extrait">{c.resume}</div>}
      </>)}
      {repliable && <button className="gr-plier nodrag" data-plier={c.id} title={caches ? "Déplier" : "Replier"}
        onClick={(e) => { e.stopPropagation(); plier(c.id); }}>{caches ? `+${caches}` : "−"}</button>}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}
export const TYPES = { carte: CarteNoeud };
