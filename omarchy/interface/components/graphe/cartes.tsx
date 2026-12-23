"use client";

/** Les cartes du graphe, une forme par type : une personne a ses initiales, une tâche sa case, un mail son extrait. */
import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { AppWindow, CalendarClock, CheckSquare, FileText, FolderKanban, LayoutGrid, Mail, Phone, ShieldAlert, UserRound } from "lucide-react";
import { rappeler } from "./espaces";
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
  espace: { nom: "ESPACE", couleur: "#8b9bff", Icone: LayoutGrid },     // ces deux-là viennent de la surcouche (espaces.ts)
  appli: { nom: "APPLI", couleur: "#8b9bff", Icone: AppWindow },
  veille: { nom: "VEILLE", couleur: "#ff4b5c", Icone: ShieldAlert, ouvrir: "OUVRIR LA VEILLE" },   // la carte de la vue Veille (espaces.ts)
};
export const genre = (t: string) => GENRES[t] || GENRES.doc;
/** Ce que le bouton du détail propose ; rien si la carte n'a pas de source à ouvrir. */
export const ouverture = (c: Carte) => (c.id.startsWith("evenement:mission-") ? "LIRE LE COMPTE RENDU" : genre(c.type).ouvrir);

/** La taille d'une carte dépend de son type. Le rangement la connaît d'avance : la carte est dessinée exactement ainsi. */
const LARGEURS: Record<string, number> = { email: 300, appel: 270, evenement: 280, projet: 250, contact: 240, tache: 250, doc: 240, espace: 280, appli: 210, veille: 260 };
export const largeur = (c: Carte) => LARGEURS[c.type] || 250;
export type Comptes = Record<string, number>;   // type de carte → combien y sont reliées
const aUnPied = (c: Carte, n?: Comptes) => (c.type === "contact" || c.type === "projet") && !!n && Object.values(n).reduce((a, b) => a + b, 0) > 1;   // un seul lien se voit déjà
const enLigne = (c: Carte) => c.type === "tache" || c.type === "doc" || c.type === "appli";       // un signe à gauche, pas d'en-tête
const avecExtrait = (c: Carte) => !!c.resume && c.type !== "contact" && c.type !== "projet";
const etatMission = (c: Carte) => (c.id.startsWith("evenement:mission-") ? c.sous_titre.replace(/^mission /, "") : "");
const sousTitre = (c: Carte) => (c.type === "email" || etatMission(c) ? "" : enLigne(c) ? [c.sous_titre, c.quand].filter(Boolean).join(" · ") : c.sous_titre);
export function hauteur(c: Carte, n?: Comptes): number {
  if (c.type === "contact" || c.type === "projet") return 68 + (aUnPied(c, n) ? 34 : 0);
  if (c.type === "espace") return 138;   // son nom sur une ligne, son bouton en bas
  // Largeur d'un caractère prise au large (police à chasse fixe comprise) : une ligne de trop vaut mieux qu'un texte coupé.
  const place = largeur(c) - (enLigne(c) ? 76 : 30), lignes = (t: string, px: number) => (t.length * px > place ? 2 : 1);
  return 28 + (enLigne(c) ? 0 : 34) + lignes(c.titre, 8.5) * 19 + (sousTitre(c) ? 20 : 0) + (avecExtrait(c) ? 7 + lignes(c.resume, 7.3) * 17 : 0);
}
const initiales = (nom: string) => nom.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((m) => m[0]).join("").toUpperCase();
const extension = (titre: string) => /\.([a-z0-9]{2,4})$/i.exec(titre)?.[1].toUpperCase();

export type DonneesCarte = { carte: Carte; comptes: Comptes; neuve: boolean; caches: number; repliable: boolean; plier: (id: string) => void };
export type NoeudCarte = Node<DonneesCarte, "carte">;

function Corps({ c, comptes, deplie }: { c: Carte; comptes: Comptes; deplie: boolean }) {
  const g = genre(c.type), sous = sousTitre(c), mission = etatMission(c);
  const textes = <><div className="gr-titre">{c.titre}</div>{sous && <div className="gr-sous">{sous}</div>}{avecExtrait(c) && <div className="gr-extrait">{c.resume}</div>}</>;
  if (c.type === "contact" || c.type === "projet") return (<>
    <div className="gr-personne"><span className="gr-avatar">{initiales(c.titre)}</span>
      <div style={{ minWidth: 0 }}><div className="gr-nom">{c.titre}</div><div className="gr-sous">{c.sous_titre || g.nom.toLowerCase()}</div></div></div>
    {aUnPied(c, comptes) && <div className="gr-pied">{Object.entries(comptes).map(([t, n]) => { const { Icone, nom, couleur } = genre(t); return (
      <span key={t} title={nom} aria-label={`${nom} ${n}`}><Icone size={12} color={couleur} />{n}</span>); })}</div>}
  </>);
  if (c.type === "espace") return (<>
    <div className="gr-entete"><span className="gr-pastille"><g.Icone size={14} /></span><span className="gr-genre">{g.nom}</span>
      <span className={`gr-etat gr-espace-etat${deplie ? " gr-espace-ouvert" : ""}`}>{deplie ? "déplié" : "en attente"}</span></div>
    <div className="gr-nom" style={{ marginTop: 8 }}>{c.titre}</div>
    <div className="gr-pied"><span>{sous}</span>
      <button className="gr-rappeler nodrag" data-rappeler="" onClick={(e) => { e.stopPropagation(); rappeler(c.id); }}>Rappeler</button></div>
  </>);
  if (enLigne(c)) return (
    <div className="gr-ligne">{c.type === "tache" ? <span className="gr-case" /> : <span className="gr-fichier">{extension(c.titre) || <g.Icone size={15} />}</span>}
      <div style={{ minWidth: 0 }}>{textes}</div></div>);
  return (<>
    <div className="gr-entete">
      {c.type === "email" ? <><span className="gr-avatar gr-petit">{initiales(c.sous_titre) || <g.Icone size={12} />}</span><span className="gr-de">{c.sous_titre || "mail"}</span></>
        : <><span className="gr-pastille"><g.Icone size={14} /></span><span className="gr-genre">{mission ? "MISSION" : g.nom}</span></>}
      {mission && <span className={`gr-etat${mission === "terminée" ? " gr-bien" : mission === "échouée" ? " gr-mal" : ""}`}>{mission}</span>}
      <span className="gr-quand">{c.quand}</span></div>
    {textes}
  </>);
}

function CarteNoeud({ data }: NodeProps<NoeudCarte>) {
  const { carte: c, comptes, neuve, caches, repliable, plier } = data;
  return (
    <div className={`gr-carte gr-${c.type}${neuve ? " gr-neuve" : ""}${caches ? " gr-pile" : ""}${c.type === "appli" && c.sous_titre === "fermée" ? " gr-fermee" : ""}`} data-carte={c.id}
      style={{ ["--c" as string]: genre(c.type).couleur, width: largeur(c), height: hauteur(c, comptes) }}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <Corps c={c} comptes={comptes} deplie={repliable && !caches} />
      {repliable && <button className="gr-plier nodrag" data-plier={c.id} title={caches ? "Déplier" : "Replier"}
        onClick={(e) => { e.stopPropagation(); plier(c.id); }}>{caches ? `+${caches}` : "−"}</button>}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}
export const TYPES = { carte: CarteNoeud };
