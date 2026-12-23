"use client";

/**
 * Les Paramètres en orbite (22/12) : le régulateur au centre, les rubriques d'un groupe autour de lui ; en toucher une, ses réglages en sortent.
 * Le contenu de chaque rubrique est celui de Parametres.tsx, tel quel : mêmes champs, mêmes garde-fous, même bouton « Enregistrer ».
 */
import { useEffect, useState, type ReactNode } from "react";
import Orbitale, { type Astre } from "@/components/hud/Orbitale";
import { EnOrbite } from "./commun";
import "./parametres-scene.css";

export type Groupe = { id: string; titre: string; entrees: { id: string; titre: string; note?: string }[] };
const COEUR = "parametres";
const FORME: Record<string, string> = {
  general: "gyroscope", personas: "visage", experts: "arbre", equipes: "grappe", connexions: "constellation", automatisations: "halo", "connaissances-pilotage": "calques", modules: "modules", greffons: "petales", foyer: "villa", cles: "ap_serrure",
  voix: "vagues", ecoute: "onde", coupure: "lames", reveil: "ap_capteur", cerveau: "essaim", memoire: "constellation", connaissances: "strates", veilleur: "obturateur", interface: "ecrans",
  maison: "villa", appareils: "ap_tablette", messages: "ruban", famille: "eprouvette", projets: "noyau_cube", serveurs: "ap_ordi", bureau: "ap_tv", securite: "lames_coeur", veille: "parabole", modifies: "nautile", diagnostic: "cite", infos: "planete",
};
export default function ParametresScene({ groupes, choisie, enRoue, titre, versRoue, choisir, recherche, orbe, fermer, children }: {
  groupes: Groupe[]; choisie: string; enRoue: boolean; titre: string; versRoue: () => void; choisir: (id: string) => void;
  recherche: ReactNode; orbe: ReactNode; fermer: () => void; children: ReactNode;
}) {
  const ici = groupes.find((g) => g.entrees.some((e) => e.id === choisie)), [groupe, setGroupe] = useState("pilotage"), g = groupes.find((x) => x.id === groupe) || groupes[0];
  useEffect(() => { if (ici && !enRoue) setGroupe(ici.id); }, [ici, enRoue]);   // Jarvis ou la recherche y est allé : au retour, on est dans le bon groupe
  useEffect(() => { const f = (e: KeyboardEvent) => { if (e.key !== "Escape" || enRoue || (e.target as HTMLInputElement | null)?.value) return; e.preventDefault(); e.stopImmediatePropagation(); versRoue(); }; window.addEventListener("keydown", f, true); return () => window.removeEventListener("keydown", f, true); }, [enRoue, versRoue]);
  const coeur: Astre = { cle: COEUR, nom: "Paramètres", forme: "toupie", vif: true, sous: "Tableau de bord" }, astre = (e: Groupe["entrees"][number]): Astre => ({ cle: `s:${e.id}`, nom: e.titre, sous: e.note, forme: FORME[e.id] || "hypercube", parent: COEUR, vif: true });
  const entree = ici?.entrees.find((e) => e.id === choisie), pivot = enRoue ? coeur : entree ? { ...astre(entree), sous: undefined } : { ...coeur, cle: "tableau", nom: titre, forme: "cite", parent: COEUR, sous: undefined };
  return (
    <Orbitale pivot={pivot} chemin={enRoue ? [] : [coeur]} ronde={enRoue ? (g?.entrees || []).map(astre) : []} sujet={!enRoue} orbe={orbe} titreOrbe="Revenir à Jarvis" onOrbe={fermer}
      onAstre={(cle) => { if (cle === COEUR) { if (enRoue) choisir("accueil"); else versRoue(); } else if (cle.startsWith("s:")) choisir(cle.slice(2)); }}
      haut={<>{enRoue && <div className="or-choix" role="group" aria-label="Groupes de réglages">{groupes.map((x) => <button key={x.id} data-groupe={x.id} aria-pressed={x.id === g?.id} onClick={() => setGroupe(x.id)}>{x.titre}</button>)}</div>}<div className="or-cherche">{recherche}</div></>}>
      {!enRoue && <EnOrbite.Provider value={true}><div className="or-repris ps">{children}</div></EnOrbite.Provider>}
    </Orbitale>);
}
