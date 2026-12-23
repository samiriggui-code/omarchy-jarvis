"use client";
/* Le cockpit « Maison » de la tablette (4/11), aussi sur le bureau depuis le 6/11, DANS l'écran de Jarvis (trou noir, heure, témoins et boutons du haut
 * restent ceux de l'interface) : il prend la place de l'orbe et de ses jauges.
 *
 *   ┌ barre de synthèse : internet · réseau · appareils en marche · sécurité · puissance mesurée ┐
 *   │ rail des catégories │ appareils de la catégorie (photo ou dessin, état, voyant)              │
 *   │ (compteurs)         │ équipements de la catégorie : détectés, ou NON DÉTECTÉ                  │
 *   └ écran d'un appareil : visuel à gauche ; état, commandes, réseau, mesures à droite          ┘
 *
 * Données et commandes : core/jarvis_core/tablette_maison.py (Home Assistant + réseau local de la Freebox).
 * Allumer ou éteindre demande une confirmation ; volets, serrures, alarme, scripts : lecture seule (au PC). */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DISTANT, MAISON, lireMaison, posterJson, poster as posterCore, useTelephone } from "@/lib/api";
import {
  Activity, AlarmSmoke, Bell, Blinds, BookOpen, Camera, Check, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Clock, Cpu,
  DoorOpen, Droplets, Fan, Gauge, Globe, Hand, Home, House, Info, LayoutGrid, Lightbulb, Link2, Lock, Mic, Minus, Moon, Network,
  Pause, Play, Plug, Plus, Power, Printer, Radar, RefreshCw, Search, Shield, SkipBack, SkipForward, Smartphone, Sparkles, Square,
  Sun, Thermometer, Tv, Undo2, Unlock, VolumeX, Warehouse, WashingMachine, Wifi, X, Zap, type LucideIcon,
} from "lucide-react";

/* Ce que Jarvis demande au cockpit (outil « maison », kind « maison_cmd »). */
export type CommandeMaison = { n: number; op: string; id?: string; cle?: string; onglet?: string; sens?: string; fois?: number };

/* Une commande : sur la tablette, à la même origine ; sur le PC, par les Paramètres, avec leur jeton de session. */
async function envoyer(corps: unknown): Promise<{ erreur?: string }> {
  if (!DISTANT) return (await posterCore("/maison/commande", corps)).data as { erreur?: string };
  const r = await posterJson(`${MAISON}/commande`, corps);
  return r.json();
}

const CYAN = "#59ebff", ORANGE = "#ff941f", VERT = "#34d399", BLANC = "#e6f3fa", AIDE = "rgba(230,243,250,.55)";
const MONO = "ui-monospace, monospace";

export type Composant = {
  id: string; nom: string; domaine: string; etat: string; classe: string; pilotable: boolean; critique: boolean;
  unite?: string; luminosite?: number; consigne?: number | null; actuelle?: number | null;
  titre?: string; appli?: string; volume?: number | null;
  integration?: string; categorie_ha?: string; reglable?: boolean; options?: string[]; mini?: number; maxi?: number; pas?: number;
};
type Reseau = {
  nom: string; type: string; fabricant: string; en_ligne: boolean; ip: string; mac: string; connexion: string; bande: string; ips?: string[]; macs?: string[];
  signal?: number | null; debit_rx?: number | null; debit_tx?: number | null; vu: number;
};
/* La fiche de la bibliothèque (core/data/appareils), telle qu'elle s'applique à CET appareil : chaque bouton relié à
 * son entité Home Assistant, ou la raison pour laquelle il ne l'est pas. */
export type ActionFiche = {
  cle: string; libelle: string; groupe: string; icone?: string; voie: "ha" | "jarvis" | "appareil"; disponible: boolean;
  raison?: string; entite?: string; service?: string; donnees?: Record<string, unknown>; demande?: string; confirmer?: boolean; critique?: boolean;
};
export type Fiche = {
  id: string; nom: string; fabricant: string; famille: string; generique: boolean; annee?: number; resume: string; modele_3d?: string;
  niveau: string; voies: string[]; note: string; raccorder: string; actions: ActionFiche[];
  parametres: { libelle: string; voie?: string; description?: string; domaine?: string }[];
  caracteristiques: Record<string, string | number>; certitude?: string; preuves?: string[]; photo?: string; categorie?: string;
};
export type FicheBreve = { id: string; nom: string; fabricant: string; famille: string; categorie: string; generique: boolean; niveau: string; photo: string; resume: string; detecte: number };
export type Appareil = {
  id: string; nom: string; piece: string; etage?: string; type: string; categorie: string; modele: string; fabricant: string; etat: string;
  photo?: string; mesure?: string; en_marche: boolean; critique: boolean; composants: Composant[]; reseau?: Reseau; fiche?: Fiche | null;
  technologies?: { integration: string; libelle: string }[]; integration_en_echec?: boolean; logiciel?: string;
};
export type Equipement = { cle: string; nom: string; categorie: string; nombre: number };
export type Donnees = {
  appareils: Appareil[]; equipements: Equipement[]; categories: { cle: string; nom: string }[];
  synthese: { en_ligne: number; reseau: number; en_marche: number; appareils: number; internet: boolean | null };
  bibliotheque?: FicheBreve[];
  decouverts?: { integration: string; technologie: string; nom: string; source: string }[];
};
export type Agir = (c: Composant, action: string, valeur?: number | string) => void;
export type AgirFiche = (a: ActionFiche) => void;

const ICONE_CATEGORIE: Record<string, LucideIcon> = {
  multimedia: Tv, securite: Shield, eclairage: Lightbulb, climat: Thermometer, ouvrants: DoorOpen, electromenager: WashingMachine,
  energie: Zap, reseau: Network, informatique: Cpu, mobiles: Smartphone, capteurs: Radar,
};
const ICONE_EQUIPEMENT: Record<string, LucideIcon> = {
  alarme: AlarmSmoke, intrusion: Radar, cameras: Camera, interphone: Bell, serrure: Lock, portes: DoorOpen, garage: Warehouse,
  portail: DoorOpen, volets: Blinds, stores: Blinds, rideaux: Blinds, toit: House, lampes: Lightbulb, prises: Plug,
  chauffage: Thermometer, thermometres: Thermometer, solaire: Sun, consommation: Zap,
};
const NOMS_TYPES: Record<string, string> = {
  tv: "Télévision", box: "Box TV", apple_tv: "Apple TV", routeur: "Réseau", lave_linge: "Lave-linge", imprimante: "Imprimante",
  serveur: "Ordinateur", tablette: "Tablette", telephone: "Téléphone", camera: "Caméra", thermostat: "Chauffage",
  lumiere: "Lumière", prise: "Écran / prise", volet: "Volet", serrure: "Serrure", ventilateur: "Ventilateur", capteur: "Capteur", inconnu: "Non identifié",
  repeteur: "Répéteur", ordinateur: "Ordinateur", portable: "Ordinateur portable", nas: "Stockage réseau", montre: "Montre",
  sonnette: "Sonnette", interphone: "Interphone", alarme: "Alarme", radiateur: "Radiateur", climatiseur: "Climatiseur",
  interrupteur: "Interrupteur", store: "Store", portail: "Portail", garage: "Porte de garage", detecteur: "Détecteur",
  enceinte: "Enceinte", assistant: "Assistant vocal", console: "Console", aspirateur: "Robot aspirateur", solaire: "Solaire",
  compteur: "Compteur", borne: "Borne de recharge", voiture: "Voiture", passerelle: "Passerelle", seche_linge: "Sèche-linge",
  lave_vaisselle: "Lave-vaisselle", refrigerateur: "Réfrigérateur", four: "Four",
};
const DESSIN: Record<string, string> = { repeteur: "routeur", passerelle: "routeur", ordinateur: "serveur", portable: "serveur", nas: "serveur" };
/* Le niveau de pilotage par Jarvis, comme il s'affiche */
const NIVEAU: Record<string, { texte: string; couleur: string; I: LucideIcon }> = {
  pilotable: { texte: "PILOTABLE PAR JARVIS", couleur: VERT, I: Check },
  partiel: { texte: "PILOTAGE PARTIEL", couleur: CYAN, I: Hand },
  lecture: { texte: "LECTURE SEULE", couleur: CYAN, I: Info },
  non_pilotable: { texte: "NON PILOTABLE", couleur: "rgba(230,243,250,.5)", I: Info },
  a_raccorder: { texte: "À RACCORDER", couleur: ORANGE, I: Link2 },
};
const ICONE_ACTION: Record<string, LucideIcon> = {
  power: Power, play: Play, pause: Pause, stop: Square, next: SkipForward, prev: SkipBack, plus: Plus, moins: Minus, mute: VolumeX,
  home: Home, menu: Undo2, up: ChevronUp, down: ChevronDown, left: ChevronLeft, right: ChevronRight, ok: Check, refresh: RefreshCw,
  moon: Moon, sun: Sun, wifi: Wifi, lock: Lock, unlock: Unlock, print: Printer, camera: Camera, mic: Mic, fan: Fan, thermo: Thermometer,
  apps: LayoutGrid, search: Search, info: Info,
};
export const TRADUIT: Record<string, string> = {
  on: "allumé", off: "éteint", playing: "en lecture", paused: "en pause", idle: "au repos", standby: "en veille",
  open: "ouvert", closed: "fermé", locked: "verrouillé", unlocked: "ouvert", unknown: "inconnu", unavailable: "indisponible",
  stop: "arrêté", run: "en marche", running: "en marche", pause: "en pause", none: "—", wash: "lavage", rinse: "rinçage",
  spin: "essorage", finish: "terminé", ON: "allumé", OFF: "éteint", OK: "normal",
};
export const lire = (c: Composant) => {
  if (c.classe === "timestamp" && !isNaN(Date.parse(c.etat))) {
    return new Date(c.etat).toLocaleString("fr-FR", { weekday: "short", hour: "2-digit", minute: "2-digit" });
  }
  if (c.classe === "connectivity") return c.etat === "on" ? "en ligne" : "hors ligne";
  const v = TRADUIT[c.etat] ?? (/^-?\d+\.\d{3,}$/.test(c.etat) ? String(Math.round(Number(c.etat) * 10) / 10) : c.etat);
  return c.unite ? `${v} ${c.unite}` : v;
};
export const depuis = (t: number) => {
  if (!t) return "";
  const s = Math.max(0, Date.now() / 1000 - t);
  return s < 120 ? "à l'instant" : s < 3600 ? `il y a ${Math.round(s / 60)} min` : s < 86400 ? `il y a ${Math.round(s / 3600)} h` : `il y a ${Math.round(s / 86400)} j`;
};
export const debit = (o?: number | null) => (o == null ? "—" : o > 1e6 ? `${(o / 1e6).toFixed(1)} Mo/s` : o > 1e3 ? `${Math.round(o / 1e3)} ko/s` : `${o} o/s`);
export const signalTexte = (d?: number | null) => (d == null ? "" : d > -55 ? "excellent" : d > -67 ? "bon" : d > -75 ? "moyen" : "faible");
export const sansPrefixe = (nom: string, appareil: string) => nom.replace(appareil, "").replace(/^[\s·—-]+/, "").trim() || nom;

function icone(c: Composant): LucideIcon {
  const d: Record<string, LucideIcon> = { light: Lightbulb, switch: Power, fan: Fan, climate: Thermometer, media_player: Tv,
    cover: Blinds, lock: Lock, alarm_control_panel: Shield, scene: Sparkles, camera: Camera };
  if (d[c.domaine]) return d[c.domaine];
  if (c.classe === "temperature") return Thermometer;
  if (c.classe === "power" || c.classe === "energy") return Zap;
  if (c.classe === "connectivity") return Wifi;
  if (c.classe === "timestamp" || c.classe === "duration") return Clock;
  if (c.classe === "data_rate") return Gauge;
  return Activity;
}

/* ── Visuel : la vraie photo (modèle vérifié), sinon le dessin filaire de son type ── */
function Forme({ type }: { type: string }) {
  const s = { fill: "none", stroke: CYAN, strokeWidth: 1.6, strokeLinejoin: "round" as const };
  switch (type) {
    case "tv": return <g {...s}><rect x="-110" y="-70" width="220" height="130" rx="4" /><path d="M-30 60 L-45 88 M30 60 L45 88 M-60 88 H60" /></g>;
    case "box": case "apple_tv": return <g {...s}><rect x="-80" y="-24" width="160" height="48" rx={type === "apple_tv" ? 14 : 4} /><circle cx="56" cy="0" r="4" fill={CYAN} /></g>;
    case "routeur": return <g {...s}><rect x="-90" y="-20" width="180" height="56" rx="6" /><path d="M-60 -20 L-75 -85 M60 -20 L75 -85" /></g>;
    case "lave_linge": return <g {...s}><rect x="-80" y="-95" width="160" height="190" rx="8" /><path d="M-80 -60 H80" /><circle cx="0" cy="18" r="52" /><circle cx="0" cy="18" r="36" opacity=".55" /></g>;
    case "imprimante": return <g {...s}><rect x="-95" y="-30" width="190" height="80" rx="6" /><path d="M-60 -30 V-80 H60 V-30 M-60 50 V80 H60 V50" /></g>;
    case "serveur": return <g {...s}><rect x="-60" y="-100" width="120" height="200" rx="6" />{[-70, -40, -10].map((y) => <path key={y} d={`M-45 ${y} H45`} />)}<circle cx="0" cy="60" r="8" /></g>;
    case "tablette": case "telephone": { const w = type === "tablette" ? 150 : 80, h = type === "tablette" ? 110 : 160;
      return <g {...s}><rect x={-w / 2} y={-h / 2} width={w} height={h} rx="12" /></g>; }
    case "camera": return <g {...s}><rect x="-70" y="-40" width="120" height="80" rx="10" /><circle cx="-10" cy="0" r="26" /><path d="M50 -15 L85 -35 V35 L50 15" /></g>;
    case "prise": return <g {...s}><rect x="-120" y="-70" width="240" height="140" rx="4" /></g>;
    default: return <g {...s}><rect x="-50" y="-50" width="100" height="100" rx="8" />{[-30, 0, 30].map((v) => <path key={v} d={`M${v} -50 V-68 M${v} 50 V68 M-50 ${v} H-68 M50 ${v} H68`} />)}</g>;
  }
}
function Visuel({ a, taille }: { a: Appareil; taille: number }) {
  const on = a.reseau ? a.reseau.en_ligne || a.en_marche : a.en_marche;
  if (a.photo) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={`${MAISON}/photo/${encodeURIComponent(a.photo)}.png`} alt="" draggable={false}
        style={{ width: taille, height: taille, objectFit: "contain", opacity: on ? 1 : 0.7,
          filter: on ? `drop-shadow(0 0 14px ${CYAN}44)` : "grayscale(.35) drop-shadow(0 6px 14px rgba(0,0,0,.6))" }} />
    );
  }
  return (
    <svg viewBox="-160 -160 320 320" width={taille} height={taille} style={{ overflow: "visible", opacity: on ? 1 : 0.55,
      filter: `drop-shadow(0 0 ${on ? 8 : 3}px ${CYAN})` }}><Forme type={a.type} /></svg>
  );
}
/* Les modèles 3D (Sketchfab, lecteur intégré public) par type d'appareil : une vraie 3D qu'on tourne au doigt.
 * Apple TV 4K : le modèle 2024 (le boîtier de la maison, AppleTV6,2, est de 2017, quasi identique). */
const MODELES_3D: Record<string, string> = { apple_tv: "dcea0dc1ca2f430da6e7fa13def943a9" };
function Modele3D({ uid, taille }: { uid: string; taille: number }) {
  const opts = "autostart=1&transparent=1&autospin=0.25&preload=1&dnt=1&ui_hint=0&ui_infos=0&ui_controls=0&ui_stop=0&ui_inspector=0" +
    "&ui_settings=0&ui_help=0&ui_vr=0&ui_fullscreen=0&ui_annotations=0&ui_watermark_link=0&ui_theme=dark";
  return <iframe title="Modèle 3D" src={`https://sketchfab.com/models/${uid}/embed?${opts}`} allow="autoplay; fullscreen; xr-spatial-tracking"
    style={{ width: taille * 1.35, height: taille, border: 0, background: "transparent" }} />;
}
const Voyant = ({ on }: { on: boolean }) => (
  <span style={{ width: 8, height: 8, borderRadius: 4, flex: "none", background: on ? VERT : "rgba(230,243,250,.22)", boxShadow: on ? `0 0 8px ${VERT}` : "none" }} />
);
const Titre = ({ children }: { children: React.ReactNode }) => (
  <div style={{ margin: "26px 0 12px", fontFamily: MONO, fontSize: 11, letterSpacing: ".24em", color: CYAN }}>{children}</div>
);
function Bouton({ onClick, children, titre, large = false, actif = false }: { onClick: () => void; children: React.ReactNode; titre: string; large?: boolean; actif?: boolean }) {
  return (
    <button onClick={onClick} title={titre} aria-label={titre}
      style={{ height: 48, minWidth: large ? 140 : 48, padding: large ? "0 18px" : 0, borderRadius: 24, border: `1px solid ${CYAN}${actif ? "" : "77"}`,
        background: actif ? `${CYAN}2a` : `${CYAN}10`, color: CYAN, display: "inline-flex", alignItems: "center", justifyContent: "center", gap: 10,
        cursor: "pointer", fontFamily: MONO, fontSize: 11.5, letterSpacing: ".16em", textTransform: "uppercase" }}>{children}</button>
  );
}
function Mesure({ libelle, valeur, I }: { libelle: string; valeur: string; I?: LucideIcon }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "11px 13px", border: `1px solid ${CYAN}18`, background: "rgba(6,14,28,.5)" }}>
      {I && <I size={18} color={AIDE} style={{ flex: "none" }} />}
      <div style={{ minWidth: 0 }}><div style={{ fontSize: 12, color: AIDE, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{libelle}</div>
        <div style={{ fontFamily: MONO, fontSize: 15, color: BLANC }}>{valeur}</div></div>
    </div>
  );
}

/* ── Le lave-linge : son cycle d'abord ── */
export function PanneauLaveLinge({ a, demander }: { a: Appareil; demander: (c: Composant, action: string, texte: string) => void }) {
  const trouve = (...m: string[]) => a.composants.find((c) => m.some((x) => c.nom.toLowerCase().includes(x)));
  const machine = trouve("état de la machine"), tache = trouve("état de la tâche"), fin = trouve("heure de fin");
  const temp = trouve("température"), essorage = trouve("essorage"), rincage = trouve("rinçage"), puissance = trouve("puissance");
  const energie = a.composants.find((c) => c.classe === "energy" && /énergie$/i.test(c.nom));
  const marche = !!machine && !["stop", "none", "off"].includes(machine.etat);
  const finMs = fin && !isNaN(Date.parse(fin.etat)) ? Date.parse(fin.etat) : 0;
  const reste = finMs > Date.now() ? Math.round((finMs - Date.now()) / 60000) : 0;
  const options = a.composants.filter((c) => c.domaine === "switch" && c.pilotable && !/\b(alimentation|power)\b/i.test(c.nom));
  return (<>
    <div style={{ display: "flex", gap: 14, marginTop: 18 }}>
      <div style={{ flex: 1, padding: "16px 18px", border: `1px solid ${CYAN}33`, background: `linear-gradient(160deg, ${CYAN}12, transparent)` }}>
        <div style={{ fontFamily: MONO, fontSize: 11, letterSpacing: ".2em", color: AIDE }}>CYCLE</div>
        <div style={{ fontSize: 26, marginTop: 6, color: marche ? CYAN : BLANC }}>{machine ? lire(machine) : "—"}</div>
        {tache && tache.etat !== "none" && <div style={{ fontFamily: MONO, fontSize: 13, color: AIDE, marginTop: 4 }}>phase : {lire(tache)}</div>}
      </div>
      <div style={{ flex: 1, padding: "16px 18px", border: `1px solid ${CYAN}33` }}>
        <div style={{ fontFamily: MONO, fontSize: 11, letterSpacing: ".2em", color: AIDE }}>FIN DU CYCLE</div>
        <div style={{ fontSize: 26, marginTop: 6 }}>{marche && reste ? `dans ${reste} min` : marche ? "imminente" : "aucun cycle"}</div>
        {fin && marche && <div style={{ fontFamily: MONO, fontSize: 13, color: AIDE, marginTop: 4 }}>{lire(fin)}</div>}
      </div>
    </div>
    <Titre>PROGRAMME</Titre>
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10 }}>
      <Mesure I={Thermometer} libelle="Température de l'eau" valeur={temp ? `${temp.etat} °C` : "—"} />
      <Mesure I={Gauge} libelle="Essorage" valeur={essorage ? `${essorage.etat} tr/min` : "—"} />
      <Mesure I={Droplets} libelle="Rinçages" valeur={rincage ? lire(rincage) : "—"} />
    </div>
    <Titre>CONSOMMATION</Titre>
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
      <Mesure I={Zap} libelle="Puissance instantanée" valeur={puissance ? lire(puissance) : "—"} />
      <Mesure I={Zap} libelle="Énergie cumulée" valeur={energie ? lire(energie) : "—"} />
    </div>
    {options.length > 0 && <><Titre>OPTIONS DU PROGRAMME</Titre>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
        {options.map((c) => { const on = c.etat === "on"; const n = sansPrefixe(c.nom, a.nom); return (
          <Bouton key={c.id} large actif={on} titre={n} onClick={() => demander(c, "basculer", `${on ? "Désactiver" : "Activer"} « ${n} » ?`)}>
            {n} · {on ? "activé" : "désactivé"}</Bouton>); })}
      </div></>}
  </>);
}

/* ── La fiche : niveau de pilotage, possibilités (boutons), réglages, fiche technique ── */
function Badge({ niveau }: { niveau: string }) {
  const n = NIVEAU[niveau] || NIVEAU.lecture;
  return <span style={{ display: "inline-flex", alignItems: "center", gap: 7, padding: "5px 11px", fontFamily: MONO, fontSize: 10.5, letterSpacing: ".16em",
    color: n.couleur, border: `1px solid ${n.couleur}77`, background: `${n.couleur}12` }}><n.I size={13} />{n.texte}</span>;
}
function Possibilites({ f, faire }: { f: Fiche; faire: (x: ActionFiche) => void }) {
  const groupes: Record<string, ActionFiche[]> = {};
  for (const x of f.actions) (groupes[x.groupe || "Commandes"] ||= []).push(x);
  if (!f.actions.length) return null;
  return (<>
    <Titre>POSSIBILITÉS</Titre>
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {Object.entries(groupes).map(([g, xs]) => (
        <div key={g}>
          <div style={{ fontFamily: MONO, fontSize: 10.5, letterSpacing: ".2em", color: AIDE, marginBottom: 8, textTransform: "uppercase" }}>{g}</div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {xs.map((x) => { const I = ICONE_ACTION[x.icone || ""] || (x.voie === "jarvis" ? Sparkles : Activity); const ok = x.disponible; return (
              <button key={x.cle} onClick={() => ok && faire(x)} title={ok ? (x.voie === "jarvis" ? `Demandé à Jarvis : « ${x.demande} »` : x.libelle) : x.raison}
                style={{ display: "inline-flex", alignItems: "center", gap: 9, minHeight: 44, padding: "0 15px", cursor: ok ? "pointer" : "default",
                  color: ok ? (x.voie === "jarvis" ? BLANC : CYAN) : "rgba(230,243,250,.38)", fontSize: 13.5,
                  background: ok ? (x.voie === "jarvis" ? "rgba(160,120,255,.12)" : `${CYAN}10`) : "rgba(6,14,28,.4)",
                  border: `1px ${ok ? "solid" : "dashed"} ${ok ? (x.voie === "jarvis" ? "rgba(170,140,255,.55)" : `${CYAN}66`) : "rgba(230,243,250,.16)"}` }}>
                <I size={17} />{x.libelle}
                {x.voie === "jarvis" && ok && <span style={{ fontFamily: MONO, fontSize: 9.5, letterSpacing: ".14em", color: "rgba(190,170,255,.9)" }}>JARVIS</span>}
                {!ok && <span style={{ fontFamily: MONO, fontSize: 9.5, letterSpacing: ".1em", color: x.critique ? ORANGE : "rgba(230,243,250,.38)" }}>
                  {x.critique ? "AU PC" : x.voie === "appareil" ? "SUR L'APPAREIL" : "À RACCORDER"}</span>}
              </button>); })}
          </div>
        </div>))}
    </div>
  </>);
}
/* Un réglage que Home Assistant DÉCLARE (entity_category = config) : on le règle ici, Home Assistant l'applique. */
function Reglage({ c, a, agir }: { c: Composant; a: Appareil; agir: Agir }) {
  const n = sansPrefixe(c.nom, a.nom);
  const pas = Number(c.pas) || 1, v = Number(c.etat);
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 14px", border: `1px solid ${CYAN}22`, background: "rgba(6,14,28,.55)" }}>
      <div style={{ flex: 1, minWidth: 0 }}><div style={{ fontSize: 14.5 }}>{n}</div>
        <div style={{ fontFamily: MONO, fontSize: 11.5, color: AIDE }}>{lire(c)}</div></div>
      {c.domaine === "select" || c.domaine === "input_select"
        ? <select value={c.etat} onChange={(e) => agir(c, "reglage", e.target.value)} style={{ height: 40, minWidth: 180, padding: "0 10px", color: BLANC,
            background: "#06101f", border: `1px solid ${CYAN}55`, fontFamily: MONO, fontSize: 13, colorScheme: "dark" }}>
            {(c.options || []).map((o) => <option key={o} value={o}>{TRADUIT[o] ?? o}</option>)}</select>
        : c.domaine === "number" || c.domaine === "input_number" ? <>
            <Bouton titre="Moins" onClick={() => agir(c, "reglage", Math.max(c.mini ?? -Infinity, v - pas))}><Minus size={16} /></Bouton>
            <span style={{ fontFamily: MONO, color: CYAN, fontSize: 17, minWidth: 56, textAlign: "center" }}>{isNaN(v) ? "—" : v}{c.unite ? ` ${c.unite}` : ""}</span>
            <Bouton titre="Plus" onClick={() => agir(c, "reglage", Math.min(c.maxi ?? Infinity, v + pas))}><Plus size={16} /></Bouton></>
        : <Bouton large actif={c.etat === "on"} titre={n} onClick={() => agir(c, "reglage")}>{c.etat === "on" ? "Activé" : "Désactivé"}</Bouton>}
    </div>
  );
}
export function OngletFiche({ a, f, agir }: { a: Appareil; f: Fiche; agir: Agir }) {
  const carac = Object.entries(f.caracteristiques || {});
  const reglages = a.composants.filter((c) => c.reglable);
  return (<>
    <Titre>PILOTAGE PAR JARVIS</Titre>
    <div style={{ padding: "14px 16px", border: `1px solid ${CYAN}22`, background: "rgba(6,14,28,.55)", display: "flex", flexDirection: "column", gap: 10 }}>
      <div><Badge niveau={f.niveau} /></div>
      {f.note && <div style={{ fontSize: 14.5, lineHeight: 1.5 }}>{f.note}</div>}
      {f.voies.length > 0 && <div style={{ fontFamily: MONO, fontSize: 12, color: AIDE }}>Par : {f.voies.join(" · ")}</div>}
      {(f.niveau === "a_raccorder" || f.niveau === "partiel") && f.raccorder &&
        <div style={{ fontSize: 13.5, color: ORANGE, lineHeight: 1.5 }}><Link2 size={14} style={{ verticalAlign: -2, marginRight: 6 }} />{f.raccorder}</div>}
    </div>
    {a.technologies && a.technologies.length > 0 && <><Titre>TECHNOLOGIE DE CONTRÔLE · HOME ASSISTANT</Titre>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        {a.technologies.map((t) => <span key={t.integration} style={{ padding: "7px 12px", fontSize: 13, border: `1px solid ${CYAN}33`, background: "rgba(6,14,28,.55)" }}>
          {t.libelle} <span style={{ fontFamily: MONO, fontSize: 10.5, color: AIDE }}>· {t.integration}</span></span>)}
        {a.integration_en_echec && <span style={{ padding: "7px 12px", fontSize: 13, color: ORANGE, border: `1px solid ${ORANGE}66` }}>Home Assistant n'arrive pas à le joindre</span>}
      </div></>}
    {reglages.length > 0 && <><Titre>RÉGLAGES · DÉCLARÉS PAR HOME ASSISTANT</Titre>
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>{reglages.map((c) => <Reglage key={c.id} c={c} a={a} agir={agir} />)}</div></>}
    {f.parametres.length > 0 && <><Titre>RÉGLAGES DE L&apos;APPAREIL</Titre>
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {f.parametres.map((p, i) => (
          <div key={i} style={{ display: "flex", gap: 14, alignItems: "center", padding: "10px 14px", border: `1px solid ${CYAN}18`, background: "rgba(6,14,28,.5)" }}>
            <div style={{ flex: 1, minWidth: 0 }}><div style={{ fontSize: 14.5 }}>{p.libelle}</div>
              {p.description && <div style={{ fontSize: 12.5, color: AIDE, marginTop: 3, lineHeight: 1.45 }}>{p.description}</div>}</div>
            <span style={{ fontFamily: MONO, fontSize: 9.5, letterSpacing: ".14em", color: p.voie === "ha" || p.voie === "jarvis" ? CYAN : AIDE, flex: "none" }}>
              {p.voie === "ha" ? "PAR JARVIS" : p.voie === "jarvis" ? "À LA VOIX" : "SUR L'APPAREIL"}</span>
          </div>))}
      </div></>}
    {carac.length > 0 && <><Titre>FICHE TECHNIQUE</Titre>
      <div style={{ border: `1px solid ${CYAN}18` }}>
        {carac.map(([k, v], i) => (
          <div key={k} style={{ display: "grid", gridTemplateColumns: "190px 1fr", gap: 14, padding: "9px 14px", background: i % 2 ? "transparent" : "rgba(6,14,28,.5)" }}>
            <span style={{ fontFamily: MONO, fontSize: 12, color: AIDE }}>{k}</span><span style={{ fontSize: 14 }}>{String(v)}</span>
          </div>))}
      </div></>}
    <Titre>IDENTIFICATION</Titre>
    <div style={{ fontSize: 13.5, color: AIDE, lineHeight: 1.6 }}>
      {f.generique ? `Fiche de famille « ${f.nom} » : le modèle exact n'est pas encore identifié.` : `Fiche « ${f.nom} »${f.annee ? ` (${f.annee})` : ""}.`}
      {f.certitude && f.certitude !== "famille" && ` Certitude ${f.certitude}`}{f.preuves?.length ? ` — ${f.preuves.join(", ")}.` : ""}
      {a.id.startsWith("fiche:") && " Aucun appareil de ce modèle n'est connecté : fiche en réserve."}
    </div>
  </>);
}

/* ── L'écran d'un appareil ── */
function EcranAppareil({ a, agir, agirFiche, fermer, ongletVoulu }: { a: Appareil; agir: Agir; agirFiche: AgirFiche; fermer: () => void; ongletVoulu?: { v: string; n: number } | null }) {
  const [confirmer, setConfirmer] = useState<{ texte: string; faire: () => void } | null>(null);
  const [onglet, setOnglet] = useState<"controle" | "fiche" | "reseau">("controle");
  useEffect(() => { if (ongletVoulu) setOnglet(ongletVoulu.v as "controle" | "fiche" | "reseau"); }, [ongletVoulu]);
  const demander = (c: Composant, action: string, texte: string) => setConfirmer({ texte, faire: () => agir(c, action) });
  const f = a.fiche;
  const faire = (x: ActionFiche) => (x.confirmer ? setConfirmer({ texte: `${x.libelle} — « ${a.nom} » ?`, faire: () => agirFiche(x) }) : agirFiche(x));
  const lecteurs = a.composants.filter((c) => c.domaine === "media_player");
  const alimentation = a.composants.find((c) => c.domaine === "switch" && c.pilotable && /\b(alimentation|power)\b/i.test(c.nom));
  const autres = a.composants.filter((c) => c !== alimentation && c.domaine !== "media_player");
  const commandes = a.type === "lave_linge" ? [] : autres.filter((c) => (c.pilotable || c.critique) && !c.reglable);
  const mesures = autres.filter((c) => !c.pilotable && !c.critique && !c.reglable && c.categorie_ha !== "diagnostic");
  const diagnostics = autres.filter((c) => c.categorie_ha === "diagnostic" && !c.reglable);
  const on = a.reseau ? a.reseau.en_ligne || a.en_marche : a.en_marche;
  const uid3d = f?.modele_3d?.startsWith("sketchfab:") ? f.modele_3d.slice(10) : MODELES_3D[a.type];
  const reserve = a.id.startsWith("fiche:");
  const coin = (st: React.CSSProperties) => <span style={{ position: "absolute", width: 18, height: 18, borderColor: CYAN, borderStyle: "solid", ...st }} />;
  const onglets = ([["controle", "Contrôle"], ["fiche", "Fiche"], ["reseau", "Réseau et mesures"]] as const).filter(([k]) => !(reserve && k !== "fiche"));
  const ong = reserve ? "fiche" : onglet;
  const tel = useTelephone();      // téléphone : la photo en haut, puis tout le reste, dans une seule colonne qui défile
  return (
    <div style={{ position: "absolute", inset: 0, display: "flex", flexDirection: tel ? "column" : "row", overflowY: tel ? "auto" : undefined,
      background: "linear-gradient(160deg, #0a1a2e, #04080f 45%)", zIndex: 5,
      border: `1px solid ${CYAN}55`, boxShadow: `0 0 60px ${CYAN}22`, animation: "mtIn .3s ease-out" }}>
      {coin({ top: -1, left: -1, borderWidth: "2px 0 0 2px" })}{coin({ top: -1, right: -1, borderWidth: "2px 2px 0 0" })}
      {coin({ bottom: -1, left: -1, borderWidth: "0 0 2px 2px" })}{coin({ bottom: -1, right: -1, borderWidth: "0 2px 2px 0" })}
      {/* téléphone : le retour reste en haut même quand on fait défiler la fiche */}
      {tel && <div style={{ position: "sticky", top: 0, zIndex: 3, flex: "none", padding: "8px 10px", background: "rgba(6,14,28,.94)",
        borderBottom: `1px solid ${CYAN}33` }}>
        <button onClick={fermer} style={{ padding: "8px 14px", cursor: "pointer", fontFamily: MONO, fontSize: 11, letterSpacing: ".16em", color: CYAN,
          background: "rgba(4,10,22,.7)", border: `1px solid ${CYAN}66` }}>‹ RETOUR</button></div>}
      <div style={{ flex: tel ? "none" : "0 0 36%", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: tel ? 10 : 16,
        padding: tel ? "16px 14px 12px" : "0 18px", borderRight: tel ? "none" : `1px solid ${CYAN}22`, borderBottom: tel ? `1px solid ${CYAN}22` : "none",
        background: `radial-gradient(circle at 50% 45%, ${CYAN}14, transparent 62%)` }}>
        {uid3d ? <Modele3D uid={uid3d} taille={tel ? 170 : 330} /> : <Visuel a={a} taille={tel ? 150 : 330} />}
        <div style={{ display: "flex", alignItems: "center", gap: 10, fontFamily: MONO, fontSize: 11, letterSpacing: ".3em", color: `${CYAN}cc` }}>
          {!reserve && <Voyant on={on} />}{(NOMS_TYPES[f?.famille || a.type] || NOMS_TYPES[a.type] || a.type).toUpperCase()}</div>
        {f && <Badge niveau={f.niveau} />}
        {f?.resume && !tel && <div style={{ fontSize: 13, color: AIDE, textAlign: "center", lineHeight: 1.5, maxWidth: 380 }}>{f.resume}</div>}
      </div>
      <div data-maison-defile="" style={{ flex: tel ? "none" : 1, padding: tel ? "14px 12px 24px" : "24px 30px", overflowY: tel ? "visible" : "auto" }}>
        <div style={{ display: "flex", alignItems: "flex-start", gap: 14 }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: tel ? 22 : 30 }}>{a.nom}</div>
            <div style={{ fontFamily: MONO, fontSize: 12, color: AIDE, marginTop: 6 }}>
              {(reserve ? [f?.fabricant, f?.annee] : [a.piece, f && !f.generique ? f.nom : a.modele, a.fabricant]).filter(Boolean).join(" · ")}</div>
          </div>
          {alimentation && <Bouton large titre="Alimentation" actif={alimentation.etat === "on"}
            onClick={() => demander(alimentation, "basculer", `${alimentation.etat === "on" ? "Éteindre" : "Allumer"} « ${a.nom} » ?`)}>
            <Power size={18} />{alimentation.etat === "on" ? "Éteindre" : "Allumer"}</Bouton>}
          <button onClick={fermer} aria-label="Fermer" style={{ width: 44, height: 44, borderRadius: 22, border: `1px solid ${CYAN}66`, background: "rgba(6,10,22,.7)",
            color: BLANC, cursor: "pointer", flex: "none" }}><X size={18} /></button>
        </div>
        {!reserve && (a.type === "lave_linge" && ong === "controle" ? <PanneauLaveLinge a={a} demander={demander} /> : (
          <div style={{ marginTop: 14, display: "flex", alignItems: "center", gap: 10, fontSize: 22, color: on ? CYAN : BLANC }}>
            <Voyant on={on} />{TRADUIT[a.etat] ?? a.etat}</div>))}
        <div style={{ display: "flex", gap: 6, marginTop: 18, borderBottom: `1px solid ${CYAN}22` }}>
          {onglets.map(([k, n]) => (
            <button key={k} onClick={() => setOnglet(k)} style={{ padding: "9px 16px", cursor: "pointer", fontFamily: MONO, fontSize: 11, letterSpacing: ".18em",
              textTransform: "uppercase", color: ong === k ? CYAN : AIDE, background: ong === k ? `${CYAN}14` : "transparent", border: "none",
              borderBottom: `2px solid ${ong === k ? CYAN : "transparent"}`, marginBottom: -1 }}>{n}</button>))}
        </div>
        {ong === "controle" && <>
          {lecteurs.map((c) => { const lit = c.etat === "playing"; return (
            <div key={c.id}><Titre>LECTURE</Titre>
              <div style={{ padding: "16px 18px", border: `1px solid ${CYAN}33`, display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <Tv size={26} color={lit ? CYAN : AIDE} />
                <div style={{ flex: 1, minWidth: 200 }}><div style={{ fontSize: 18 }}>{c.titre || c.appli || lire(c)}</div>
                  <div style={{ fontFamily: MONO, fontSize: 12, color: AIDE }}>{lire(c)}{c.appli && c.titre ? ` · ${c.appli}` : ""}{c.volume != null ? ` · volume ${c.volume} %` : ""}</div></div>
                {c.pilotable && <>
                  <Bouton titre="Lecture ou pause" onClick={() => agir(c, "lecture")}>{lit ? <Pause size={18} /> : <Play size={18} />}</Bouton>
                  <Bouton titre="Volume moins" onClick={() => agir(c, "moins")}><Minus size={18} /></Bouton>
                  <Bouton titre="Volume plus" onClick={() => agir(c, "plus")}><Plus size={18} /></Bouton></>}
              </div></div>); })}
          {f && <Possibilites f={f} faire={faire} />}
          {commandes.length > 0 && <><Titre>{f ? "AUTRES COMMANDES DE HOME ASSISTANT" : "COMMANDES"}</Titre>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {commandes.map((c) => { const I = icone(c); const actif = c.etat === "on"; const n = sansPrefixe(c.nom, a.nom); return (
                <div key={c.id} style={{ display: "flex", alignItems: "center", gap: 14, padding: "11px 14px", border: `1px solid ${CYAN}22`, background: "rgba(6,14,28,.55)" }}>
                  <I size={20} color={c.critique ? ORANGE : actif ? CYAN : AIDE} />
                  <div style={{ flex: 1, minWidth: 0 }}><div style={{ fontSize: 15 }}>{n}</div>
                    <div style={{ fontFamily: MONO, fontSize: 12, color: AIDE }}>{lire(c)}</div></div>
                  {c.critique ? <span style={{ fontFamily: MONO, fontSize: 10, letterSpacing: ".16em", color: ORANGE, border: `1px solid ${ORANGE}66`, padding: "4px 8px" }}>AU PC · VOIX ET VISAGE</span>
                    : c.domaine === "climate" ? <>
                      <Bouton titre="Consigne moins" onClick={() => agir(c, "consigne", (Number(c.consigne) || 19) - 0.5)}><Minus size={16} /></Bouton>
                      <span style={{ fontFamily: MONO, color: CYAN, fontSize: 18 }}>{c.consigne ?? "—"}°</span>
                      <Bouton titre="Consigne plus" onClick={() => agir(c, "consigne", (Number(c.consigne) || 19) + 0.5)}><Plus size={16} /></Bouton></>
                    : c.domaine === "scene" ? <Bouton large titre="Activer" onClick={() => demander(c, "activer", `Activer la scène « ${n} » ?`)}>Activer</Bouton>
                    : <Bouton large actif={actif} titre={actif ? "Éteindre" : "Allumer"} onClick={() => demander(c, "basculer", `${actif ? "Éteindre" : "Allumer"} « ${n} » ?`)}>
                      <Power size={16} />{actif ? "Éteindre" : "Allumer"}</Bouton>}
                </div>); })}
            </div></>}
          {!f && !commandes.length && !lecteurs.length && <div style={{ marginTop: 20, color: AIDE, fontSize: 14 }}>Aucune commande : cet appareil n'a pas encore de fiche dans la bibliothèque.</div>}
        </>}
        {ong === "fiche" && (f ? <OngletFiche a={a} f={f} agir={agir} /> : <div style={{ marginTop: 20, color: AIDE, fontSize: 14 }}>Pas encore de fiche pour cet appareil.</div>)}
        {ong === "reseau" && <>
          {a.reseau ? <><Titre>RÉSEAU</Titre>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <Mesure I={Globe} libelle="Liaison" valeur={a.reseau.en_ligne ? "connecté maintenant" : "déconnecté"} />
              <Mesure I={Wifi} libelle="Connexion" valeur={a.reseau.connexion === "wifi" ? `Wi-Fi ${a.reseau.bande.replace("g", " GHz")}` : a.reseau.connexion === "ethernet" ? "câble (Ethernet)" : "—"} />
              {a.reseau.signal != null && <Mesure I={Gauge} libelle="Signal" valeur={`${a.reseau.signal} dBm · ${signalTexte(a.reseau.signal)}`} />}
              <Mesure I={Activity} libelle="Débit" valeur={`↓ ${debit(a.reseau.debit_rx)} · ↑ ${debit(a.reseau.debit_tx)}`} />
              <Mesure I={Network} libelle={a.reseau.ips && a.reseau.ips.length > 1 ? "Adresses" : "Adresse"} valeur={(a.reseau.ips || [a.reseau.ip]).join(" · ") || "—"} />
              <Mesure I={Cpu} libelle="Identifiant matériel" valeur={(a.reseau.macs || [a.reseau.mac]).join(" · ") || "—"} />
              {a.reseau.nom && a.reseau.nom !== a.nom && <Mesure I={Info} libelle="Nom sur le réseau" valeur={a.reseau.nom} />}
            </div></> : <div style={{ marginTop: 20, color: AIDE, fontSize: 14 }}>{a.etat === "déconnecté" ? "Déconnecté : absent du réseau en ce moment." : "Pas sur le réseau local (relié par le nuage de son fabricant)."}</div>}
          {mesures.length > 0 && <><Titre>MESURES</Titre>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              {mesures.map((c) => <Mesure key={c.id} I={icone(c)} libelle={sansPrefixe(c.nom, a.nom)} valeur={lire(c)} />)}
            </div></>}
          {diagnostics.length > 0 && <><Titre>DIAGNOSTIC</Titre>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              {diagnostics.map((c) => <Mesure key={c.id} I={icone(c)} libelle={sansPrefixe(c.nom, a.nom)} valeur={lire(c)} />)}
            </div></>}
        </>}
        <div style={{ marginTop: 24, fontFamily: MONO, fontSize: 11, color: AIDE }}>À la voix aussi : « Hey Jarvis » puis ta demande.</div>
      </div>
      {confirmer && (
        <div onClick={() => setConfirmer(null)} style={{ position: "absolute", inset: 0, background: "rgba(2,4,9,.8)", display: "flex", alignItems: "center", justifyContent: "center" }}>
          <div onClick={(e) => e.stopPropagation()} style={{ minWidth: 460, padding: "28px 32px", border: `1px solid ${CYAN}77`,
            background: "linear-gradient(160deg, #0c2236, #04080f 55%)", boxShadow: `0 0 50px ${CYAN}33`, textAlign: "center" }}>
            <div style={{ fontFamily: MONO, fontSize: 11, letterSpacing: ".3em", color: CYAN, marginBottom: 14 }}>CONFIRMATION</div>
            <div style={{ fontSize: 22, marginBottom: 26 }}>{confirmer.texte}</div>
            <div style={{ display: "flex", gap: 16, justifyContent: "center" }}>
              <Bouton large titre="Annuler" onClick={() => setConfirmer(null)}>Annuler</Bouton>
              <Bouton large actif titre="Confirmer" onClick={() => { confirmer.faire(); setConfirmer(null); }}>Confirmer</Bouton>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/* ── La bibliothèque : toutes les fiches, détectées ou en réserve ── */
export function Bibliotheque({ fiches, categories, ouvrir }: { fiches: FicheBreve[]; categories: { cle: string; nom: string }[]; ouvrir: (id: string) => void }) {
  const [cat, setCat] = useState("");
  const [vue, setVue] = useState<"toutes" | "detectees" | "reserve">("toutes");
  const liste = fiches.filter((f) => (!cat || f.categorie === cat) && (vue === "toutes" || (vue === "detectees" ? f.detecte > 0 : f.detecte === 0)));
  const puce = (actif: boolean) => ({ padding: "7px 12px", cursor: "pointer", fontFamily: MONO, fontSize: 10.5, letterSpacing: ".14em", textTransform: "uppercase" as const,
    color: actif ? CYAN : AIDE, background: actif ? `${CYAN}1c` : "rgba(4,10,22,.55)", border: `1px solid ${actif ? `${CYAN}77` : `${CYAN}18`}` });
  return (<>
    <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 10 }}>
      <span style={{ flex: 1, fontFamily: MONO, fontSize: 12, letterSpacing: ".24em", color: CYAN }}>BIBLIOTHÈQUE <span style={{ color: AIDE, letterSpacing: ".1em" }}>
        · {fiches.length} fiches · {fiches.filter((f) => f.detecte).length} détectées</span></span>
      {([["toutes", "Toutes"], ["detectees", "Détectées"], ["reserve", "En réserve"]] as const).map(([k, n]) => <button key={k} onClick={() => setVue(k)} style={puce(vue === k)}>{n}</button>)}
    </div>
    <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 14 }}>
      <button onClick={() => setCat("")} style={puce(!cat)}>Tout</button>
      {categories.map((c) => <button key={c.cle} onClick={() => setCat(c.cle)} style={puce(cat === c.cle)}>{c.nom}</button>)}
    </div>
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))", gap: 12 }}>
      {liste.map((f) => { const n = NIVEAU[f.niveau] || NIVEAU.lecture; const type = DESSIN[f.famille] || f.famille; return (
        <button key={f.id} onClick={() => ouvrir(f.id)} style={{ display: "flex", alignItems: "center", gap: 14, padding: "12px 14px", textAlign: "left", color: BLANC, cursor: "pointer",
          background: f.detecte ? `linear-gradient(160deg, ${CYAN}14, rgba(6,14,28,.82))` : "rgba(6,14,28,.6)",
          border: `1px ${f.detecte ? "solid" : "dashed"} ${f.detecte ? `${CYAN}55` : "rgba(89,235,255,.16)"}` }}>
          <div style={{ flex: "none", width: 64, height: 64, display: "flex", alignItems: "center", justifyContent: "center" }}>
            <Visuel a={{ id: f.id, nom: f.nom, piece: "", type, categorie: f.categorie, modele: "", fabricant: f.fabricant, etat: "", photo: f.photo,
              en_marche: f.detecte > 0, critique: false, composants: [] }} taille={64} /></div>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 14.5, lineHeight: 1.25 }}>{f.nom}</div>
            <div style={{ fontFamily: MONO, fontSize: 10, letterSpacing: ".14em", color: `${CYAN}99`, marginTop: 3 }}>
              {(NOMS_TYPES[f.famille] || f.famille).toUpperCase()}{f.generique ? " · FAMILLE" : f.fabricant ? ` · ${f.fabricant.toUpperCase()}` : ""}</div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontFamily: MONO, fontSize: 10.5, letterSpacing: ".1em", marginTop: 5 }}>
              <span style={{ color: f.detecte ? VERT : AIDE }}>{f.detecte ? `DÉTECTÉ ×${f.detecte}` : "EN RÉSERVE"}</span>
              <span style={{ color: n.couleur }}>· {n.texte}</span></div>
          </div>
        </button>); })}
    </div>
  </>);
}

/* ── Une tuile d'appareil, une tuile d'équipement ── */
function Tuile({ a, ouvrir }: { a: Appareil; ouvrir: () => void }) {
  const on = a.reseau ? a.reseau.en_ligne || a.en_marche : a.en_marche;
  return (
    <button onClick={ouvrir} style={{ display: "flex", alignItems: "center", gap: 14, padding: "12px 14px", textAlign: "left", color: BLANC, cursor: "pointer",
      background: on ? `linear-gradient(160deg, ${CYAN}16, rgba(6,14,28,.82))` : "rgba(6,14,28,.72)",
      border: `1px solid ${on ? `${CYAN}55` : "rgba(89,235,255,.14)"}` }}>
      <div style={{ flex: "none", width: 72, height: 72, display: "flex", alignItems: "center", justifyContent: "center" }}><Visuel a={a} taille={72} /></div>
      <div style={{ minWidth: 0 }}>
        <div style={{ fontSize: 15, lineHeight: 1.25, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{a.nom}</div>
        <div style={{ fontFamily: MONO, fontSize: 10, letterSpacing: ".18em", color: `${CYAN}99`, marginTop: 3 }}>{(NOMS_TYPES[a.type] || a.type).toUpperCase()} · {a.piece.toUpperCase()}</div>
        <div style={{ display: "flex", alignItems: "center", gap: 7, fontFamily: MONO, fontSize: 12.5, color: on ? CYAN : AIDE, marginTop: 5 }}>
          <Voyant on={on} />{a.reseau && !a.reseau.en_ligne && !a.en_marche ? `hors ligne${a.reseau.vu ? ` · ${depuis(a.reseau.vu)}` : ""}` : a.mesure || (TRADUIT[a.etat] ?? a.etat)}</div>
      </div>
    </button>
  );
}
function Ligne({ a, ouvrir }: { a: Appareil; ouvrir: () => void }) {
  const on = a.reseau ? a.reseau.en_ligne || a.en_marche : a.en_marche;
  const lien = a.reseau ? (a.reseau.connexion === "wifi" ? `Wi-Fi ${a.reseau.bande.replace("g", " GHz")}${a.reseau.signal != null ? ` · ${a.reseau.signal} dBm` : ""}`
    : a.reseau.connexion === "ethernet" ? "câble" : "—") : "—";
  return (
    <button onClick={ouvrir} style={{ display: "grid", gridTemplateColumns: "44px 1.6fr 1fr 1fr 1.2fr 1.2fr", alignItems: "center", gap: 12, width: "100%",
      padding: "8px 14px", textAlign: "left", color: BLANC, cursor: "pointer", background: "rgba(6,14,28,.6)",
      border: `1px solid ${on ? `${CYAN}33` : "rgba(89,235,255,.1)"}`, borderLeft: `3px solid ${on ? VERT : "transparent"}` }}>
      <div style={{ width: 40, height: 40, display: "flex", alignItems: "center", justifyContent: "center" }}><Visuel a={a} taille={40} /></div>
      <span style={{ fontSize: 14.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{a.nom}</span>
      <span style={{ fontFamily: MONO, fontSize: 11.5, color: AIDE }}>{NOMS_TYPES[a.type] || a.type}</span>
      <span style={{ fontFamily: MONO, fontSize: 11.5, color: AIDE }}>{a.piece}</span>
      <span style={{ display: "flex", alignItems: "center", gap: 7, fontFamily: MONO, fontSize: 12, color: on ? CYAN : AIDE }}><Voyant on={on} />
        {a.reseau && !a.reseau.en_ligne && !a.en_marche ? `hors ligne${a.reseau.vu ? ` · ${depuis(a.reseau.vu)}` : ""}` : a.mesure || (TRADUIT[a.etat] ?? a.etat)}</span>
      <span style={{ fontFamily: MONO, fontSize: 11.5, color: AIDE }}>{lien}</span>
    </button>
  );
}
function TuileEquipement({ e }: { e: Equipement }) {
  const I = ICONE_EQUIPEMENT[e.cle] || Activity;
  const present = e.nombre > 0;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 14, padding: "14px 16px", border: `1px ${present ? "solid" : "dashed"} ${present ? `${CYAN}44` : "rgba(230,243,250,.16)"}`,
      background: present ? "rgba(6,14,28,.72)" : "rgba(6,14,28,.35)" }}>
      <I size={26} color={present ? CYAN : "rgba(230,243,250,.32)"} strokeWidth={1.5} />
      <div><div style={{ fontSize: 15, color: present ? BLANC : AIDE }}>{e.nom}</div>
        <div style={{ fontFamily: MONO, fontSize: 10.5, letterSpacing: ".16em", marginTop: 4, color: present ? VERT : "rgba(230,243,250,.4)" }}>
          {present ? `${e.nombre} DÉTECTÉ${e.nombre > 1 ? "S" : ""}` : "NON DÉTECTÉ · AUCUN ÉQUIPEMENT APPAIRÉ"}</div></div>
    </div>
  );
}

/** La maison, lue toutes les cinq secondes, et ce qu'on peut lui demander. Partagé par ce cockpit et par la scène en orbite (MaisonScene). */
export function useMaison() {
  const [d, setD] = useState<Donnees | null>(null);
  const [erreur, setErreur] = useState("");
  const lireTout = useCallback(() => {
    lireMaison("/etats").then((r) => r.json()).then((x) => {
      setErreur(x.erreur || "");
      if (Array.isArray(x.appareils)) setD(x);
    }).catch(() => setErreur("Le Core ne répond pas"));
  }, []);
  useEffect(() => { lireTout(); const t = setInterval(lireTout, 5000); return () => clearInterval(t); }, [lireTout]);

  const poster = useCallback((url: string, corps: unknown) => {
    posterJson(url, corps)
      .then((r) => r.json()).then((x) => { setErreur(x.erreur || ""); setTimeout(lireTout, 700); })
      .catch(() => setErreur("Le Core ne répond pas"));
  }, [lireTout]);
  const commander = useCallback((corps: unknown) => {
    envoyer(corps).then((x) => { setErreur(x.erreur || ""); setTimeout(lireTout, 700); }).catch(() => setErreur("Le Core ne répond pas"));
  }, [lireTout]);
  /* un bouton de fiche : un service Home Assistant sur son entité, ou une phrase dite à Jarvis (il répond ici) */
  const agirFiche: AgirFiche = useCallback((x) => {
    if (x.voie === "ha" && x.entite) commander({ entite: x.entite, action: "fiche", service: x.service, donnees: x.donnees || {} });
    else if (x.voie === "jarvis" && x.demande) {
      if (DISTANT) poster("/maison/demande", { texte: x.demande });
      else (window as any).webkit?.messageHandlers?.jarvis?.postMessage("ask:" + x.demande);   // comme la fenêtre d'écriture
    }
  }, [poster, commander]);
  const chargerFiche = useCallback((id: string): Promise<Appareil> => lireMaison(`/fiche/${encodeURIComponent(id)}`).then((r) => r.json()).then((f: Fiche) => ({
    id: `fiche:${f.id}`, nom: f.nom, piece: "Bibliothèque", type: DESSIN[f.famille] || f.famille, categorie: f.categorie || "", modele: f.nom,
    fabricant: f.fabricant, etat: "en réserve", photo: f.photo, en_marche: false, critique: false, composants: [], fiche: f,
  })), []);
  const agir: Agir = useCallback((c, action, valeur) => {
    envoyer({ entite: c.id, action, valeur })
      .then((x) => { if (x.erreur) setErreur(x.erreur); setTimeout(lireTout, 700); })
      .catch(() => setErreur("Le Core ne répond pas"));
  }, [lireTout]);
  return { d, erreur, setErreur, lireTout, agir, agirFiche, chargerFiche };
}

export default function MaisonTablette({ orbe, etat, onJarvis, commande, onEtat }: {
  orbe: React.ReactNode; etat: string; onJarvis: () => void; commande?: CommandeMaison | null; onEtat?: (e: Record<string, unknown>) => void;
}) {
  const { d, erreur, setErreur, lireTout, agir, agirFiche, chargerFiche } = useMaison();
  const [cat, setCat] = useState("multimedia");
  const [groupe, setGroupe] = useState<"categorie" | "piece" | "etage">("categorie");
  const [mode, setMode] = useState<"cartes" | "liste">("cartes");
  // Téléphone : une colonne, un écran à la fois — les rubriques, puis les appareils de la rubrique choisie.
  const tel = useTelephone();
  const [rail, setRail] = useState(true);
  const [ouvert, setOuvert] = useState<string | null>(null);
  const [fiche, setFiche] = useState<Appareil | null>(null);          // une fiche de la bibliothèque, ouverte seule
  const BIBLIO = "__bibliotheque__";

  const ouvrirFiche = useCallback((id: string) => { chargerFiche(id).then(setFiche, () => setErreur("Fiche illisible")); }, [chargerFiche, setErreur]);

  const cleDe = useCallback((a: Appareil) => (groupe === "piece" ? a.piece : groupe === "etage" ? a.etage || "Étage non renseigné" : a.categorie), [groupe]);
  const parCat = useMemo(() => {
    const m: Record<string, Appareil[]> = {};
    for (const a of d?.appareils || []) (m[cleDe(a)] ||= []).push(a);
    const actif = (a: Appareil) => Number(!!a.reseau?.en_ligne || a.en_marche);
    for (const k of Object.keys(m)) m[k].sort((x, y) => actif(y) - actif(x));
    return m;
  }, [d, cleDe]);
  const rubriques = groupe === "categorie" ? d?.categories || []
    : Object.keys(parCat).sort((x, y) => Number(x === "Réseau") - Number(y === "Réseau") || x.localeCompare(y)).map((k) => ({ cle: k, nom: k }));
  useEffect(() => { if (cat !== BIBLIO && rubriques.length && !rubriques.some((r) => r.cle === cat)) setCat(rubriques[0].cle); }, [rubriques, cat]);
  const choisi = fiche || d?.appareils.find((a) => a.id === ouvert) || null;
  const enBiblio = cat === BIBLIO;
  // Jarvis navigue (outil « maison ») ; une commande attend que les données soient là.
  const [ongletVoulu, setOngletVoulu] = useState<{ v: string; n: number } | null>(null);
  const faite = useRef(0);
  useEffect(() => {
    if (!commande || faite.current === commande.n || !d) return;
    faite.current = commande.n;
    const vers = (g: "categorie" | "piece", c: string) => { setGroupe(g); setCat(c); setOuvert(null); setFiche(null); setRail(false); };
    const { op } = commande;
    if (op === "categorie" && commande.cle) vers("categorie", commande.cle);
    else if (op === "piece" && commande.cle) vers("piece", commande.cle);
    else if (op === "bibliotheque") vers("categorie", BIBLIO);
    else if (op === "appareil" && commande.id) {
      const a = d.appareils.find((x) => x.id === commande.id);
      if (a) { setGroupe("categorie"); setCat(a.categorie); setFiche(null); setOuvert(a.id); setRail(false); }
      if (commande.onglet) setOngletVoulu({ v: commande.onglet, n: commande.n });
    } else if (op === "fiche" && commande.id) { setCat(BIBLIO); setRail(false); ouvrirFiche(commande.id); }
    else if (op === "onglet" && commande.onglet) setOngletVoulu({ v: commande.onglet, n: commande.n });
    else if (op === "retour") { setOuvert(null); setFiche(null); }
    else if (op === "relire") lireTout();
    else if (op === "defiler") {
      const zones = document.querySelectorAll<HTMLElement>("[data-maison-defile]");
      const z = zones[zones.length - 1];
      if (z) {
        const fois = Math.max(1, commande.fois || 1), page = z.clientHeight * 0.85, pas = 160 * fois;
        const s = commande.sens;
        if (s === "debut") z.scrollTop = 0;
        else if (s === "fin") z.scrollTop = z.scrollHeight;
        else z.scrollBy({ top: s === "haut" ? -pas : s === "page_haut" ? -page * fois : s === "page_bas" ? page * fois : pas, behavior: "smooth" });
      }
    }
  }, [commande, d, BIBLIO, ouvrirFiche, lireTout]);
  // Ce qui est à l'écran, pour Jarvis (outil « maison », action etat).
  useEffect(() => {
    onEtat?.({ ouvert: true, groupe, rubrique: cat === BIBLIO ? "Bibliothèque" : cat, appareil: choisi?.nom || "" });
  }, [onEtat, groupe, cat, BIBLIO, choisi?.nom]);
  useEffect(() => () => onEtat?.({ ouvert: false }), [onEtat]);
  const equipements = groupe === "categorie" ? (d?.equipements || []).filter((e) => e.categorie === cat) : [];
  const appareils = parCat[cat] || [];
  const s = d?.synthese;
  const ecoute = etat === "listening" || etat === "thinking" || etat === "speaking";
  const sansAlarme = (d?.equipements || []).filter((e) => e.categorie === "securite" && e.nombre > 0).length === 0;
  const puissance = (d?.appareils || []).flatMap((a) => a.composants).filter((c) => c.classe === "power" && c.unite === "W")
    .reduce((t, c) => t + (Number(c.etat) || 0), 0);

  const kpi = (I: LucideIcon, libelle: string, valeur: string, couleur = CYAN) => (
    <div style={{ flex: 1, minWidth: 0, display: "flex", alignItems: "center", gap: tel ? 8 : 12, padding: tel ? "8px 10px" : "12px 16px", border: `1px solid ${CYAN}22`, background: "rgba(4,10,22,.66)" }}>
      <I size={tel ? 18 : 22} color={couleur} strokeWidth={1.6} />
      <div style={{ minWidth: 0 }}><div style={{ fontFamily: MONO, fontSize: tel ? 8.5 : 10, letterSpacing: tel ? ".12em" : ".22em", color: AIDE }}>{libelle}</div>
        <div style={{ fontFamily: MONO, fontSize: tel ? 13 : 17, color: BLANC, marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{valeur}</div></div>
    </div>
  );

  return (
    <div style={{ position: "absolute", inset: 0, zIndex: 50, pointerEvents: "none", color: BLANC, fontFamily: "system-ui, sans-serif" }}>
      <style>{"@keyframes mtIn{from{opacity:0;transform:scale(.98)}to{opacity:1;transform:none}}"}</style>
      <div style={{ position: "absolute", top: tel ? 206 : 160, left: tel ? 10 : 40, right: tel ? 10 : 40, bottom: tel ? 92 : 140, display: "flex",
        flexDirection: "column", gap: tel ? 10 : 16, pointerEvents: "auto" }}>
        {/* la synthèse */}
        <div style={tel ? { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 } : { display: "flex", gap: 12 }}>
          {kpi(Globe, "INTERNET", s?.internet == null ? "—" : s.internet ? "en ligne" : "coupé", s?.internet === false ? ORANGE : VERT)}
          {kpi(Network, "RÉSEAU LOCAL", s ? (tel ? `${s.reseau} connectés` : `${s.reseau} connectés maintenant`) : "—")}
          {kpi(Power, "EN MARCHE", s ? `${s.en_marche} appareils` : "—")}
          {kpi(Shield, "SÉCURITÉ", sansAlarme ? "aucun équipement" : "surveillée", sansAlarme ? AIDE : VERT)}
          {kpi(Zap, "PUISSANCE MESURÉE", `${Math.round(puissance)} W`)}
        </div>
        {erreur && <div style={{ color: ORANGE, fontFamily: MONO, fontSize: 13 }}>{erreur}</div>}
        <div style={{ flex: 1, minHeight: 0, display: "flex", gap: 16, position: "relative" }}>
          {/* le rail des catégories */}
          <nav style={{ flex: tel ? "1 1 auto" : "0 0 250px", display: tel && !rail ? "none" : "flex", flexDirection: "column", gap: 6, overflowY: "auto" }}>
            <div style={{ display: "flex", gap: 6, marginBottom: 6 }}>
              {([["categorie", "Catégorie"], ["piece", "Pièce"], ["etage", "Étage"]] as const).map(([k, n]) => (
                <button key={k} onClick={() => { setGroupe(k); setOuvert(null); }} style={{ flex: 1, padding: "8px 4px", cursor: "pointer", fontFamily: MONO,
                  fontSize: 10.5, letterSpacing: ".12em", textTransform: "uppercase", color: groupe === k ? CYAN : AIDE,
                  background: groupe === k ? `${CYAN}1c` : "rgba(4,10,22,.55)", border: `1px solid ${groupe === k ? `${CYAN}77` : `${CYAN}18`}` }}>{n}</button>))}
            </div>
            {rubriques.map((c) => {
              const I = groupe === "categorie" ? ICONE_CATEGORIE[c.cle] || Activity : groupe === "piece" ? House : Warehouse;
              const liste = parCat[c.cle] || [];
              const enLigne = liste.filter((a) => a.reseau?.en_ligne || a.en_marche).length;
              const actif = cat === c.cle;
              return (
                <button key={c.cle} onClick={() => { setCat(c.cle); setOuvert(null); setRail(false); }} style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 14px",
                  cursor: "pointer", textAlign: "left", color: actif ? CYAN : BLANC,
                  background: actif ? `linear-gradient(90deg, ${CYAN}22, rgba(4,10,22,.7))` : "rgba(4,10,22,.55)",
                  border: `1px solid ${actif ? `${CYAN}77` : `${CYAN}18`}`, borderLeft: `3px solid ${actif ? CYAN : "transparent"}` }}>
                  <I size={20} strokeWidth={1.6} />
                  <span style={{ flex: 1, fontSize: 14 }}>{c.nom}</span>
                  <span style={{ fontFamily: MONO, fontSize: 11, color: liste.length ? AIDE : "rgba(230,243,250,.3)" }}>{liste.length ? `${enLigne}/${liste.length}` : "—"}</span>
                </button>
              );
            })}
            <button onClick={() => { setCat(BIBLIO); setOuvert(null); setFiche(null); setRail(false); }} style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 14px", marginTop: 8,
              cursor: "pointer", textAlign: "left", color: enBiblio ? CYAN : BLANC,
              background: enBiblio ? `linear-gradient(90deg, ${CYAN}22, rgba(4,10,22,.7))` : "rgba(4,10,22,.55)",
              border: `1px solid ${enBiblio ? `${CYAN}77` : `${CYAN}18`}`, borderLeft: `3px solid ${enBiblio ? CYAN : "transparent"}` }}>
              <BookOpen size={20} strokeWidth={1.6} /><span style={{ flex: 1, fontSize: 14 }}>Bibliothèque</span>
              <span style={{ fontFamily: MONO, fontSize: 11, color: AIDE }}>{d?.bibliotheque?.length ?? "—"}</span>
            </button>
          </nav>
          {/* la catégorie choisie, et l'écran d'un appareil par-dessus */}
          <div style={{ flex: 1, minWidth: 0, position: "relative", display: tel && rail ? "none" : undefined }}>
            <section data-maison-defile="" style={{ position: "absolute", inset: 0, overflowY: "auto", padding: "4px 4px 20px" }}>
              {tel && <button onClick={() => { setRail(true); setOuvert(null); setFiche(null); }} style={{ marginBottom: 10, padding: "7px 12px", cursor: "pointer",
                fontFamily: MONO, fontSize: 10.5, letterSpacing: ".16em", color: CYAN, background: "rgba(4,10,22,.7)", border: `1px solid ${CYAN}55` }}>‹ RUBRIQUES</button>}
              {(d?.decouverts || []).length > 0 && !enBiblio && (
                <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 14px", marginBottom: 12, border: `1px solid ${ORANGE}55`, background: `${ORANGE}10`, fontSize: 13.5 }}>
                  <Link2 size={18} color={ORANGE} />
                  <span>Home Assistant a découvert {d!.decouverts!.length === 1 ? "un appareil" : `${d!.decouverts!.length} appareils`} à raccorder :{" "}
                    {d!.decouverts!.map((x) => `${x.nom || x.integration} (${x.technologie})`).join(", ")}. Le raccordement se fait dans Home Assistant.</span>
                </div>)}
              {enBiblio ? <Bibliotheque fiches={d?.bibliotheque || []} categories={d?.categories || []} ouvrir={ouvrirFiche} /> : <>
              <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
                <span style={{ flex: 1, fontFamily: MONO, fontSize: 12, letterSpacing: ".24em", color: CYAN, textTransform: "uppercase" }}>
                  {rubriques.find((r) => r.cle === cat)?.nom || ""} <span style={{ color: AIDE, letterSpacing: ".1em" }}>· {appareils.length} appareil{appareils.length > 1 ? "s" : ""}</span></span>
                {!tel && (["cartes", "liste"] as const).map((k) => (
                  <button key={k} onClick={() => setMode(k)} style={{ padding: "7px 14px", cursor: "pointer", fontFamily: MONO, fontSize: 10.5, letterSpacing: ".16em",
                    textTransform: "uppercase", color: mode === k ? CYAN : AIDE, background: mode === k ? `${CYAN}1c` : "rgba(4,10,22,.55)",
                    border: `1px solid ${mode === k ? `${CYAN}77` : `${CYAN}18`}` }}>{k === "cartes" ? "▦ Cartes" : "☰ Liste"}</button>))}
              </div>
              {appareils.length > 0 && (mode === "cartes" || tel
                ? <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(300px, 100%), 1fr))", gap: tel ? 8 : 12 }}>
                    {appareils.map((a) => <Tuile key={a.id} a={a} ouvrir={() => setOuvert(a.id)} />)}</div>
                : <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    <div style={{ display: "grid", gridTemplateColumns: "44px 1.6fr 1fr 1fr 1.2fr 1.2fr", gap: 12, padding: "0 14px", fontFamily: MONO, fontSize: 10,
                      letterSpacing: ".2em", color: `${CYAN}99` }}><span /><span>APPAREIL</span><span>TYPE</span><span>PIÈCE</span><span>ÉTAT</span><span>CONNEXION</span></div>
                    {appareils.map((a) => <Ligne key={a.id} a={a} ouvrir={() => setOuvert(a.id)} />)}</div>)}
              {equipements.length > 0 && <><Titre>ÉQUIPEMENTS</Titre>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(300px, 100%), 1fr))", gap: tel ? 8 : 12 }}>
                  {equipements.map((e) => <TuileEquipement key={e.cle} e={e} />)}</div></>}
              {d && !appareils.length && !equipements.length && <div style={{ color: AIDE, fontFamily: MONO, fontSize: 13, marginTop: 10 }}>Aucun appareil dans cette catégorie.</div>}
              {!d && !erreur && <div style={{ color: AIDE, fontFamily: MONO, fontSize: 13 }}>Lecture de la maison…</div>}
              </>}
            </section>
            {choisi && <EcranAppareil key={choisi.id} a={choisi} agir={agir} agirFiche={agirFiche} ongletVoulu={ongletVoulu} fermer={() => { setOuvert(null); setFiche(null); }} />}
          </div>
        </div>
      </div>
      {/* la petite orbe, en bas au centre : elle écoute ; la toucher ramène l'interface Jarvis */}
      <div role="button" aria-label="Parler à Jarvis" title="Parler à Jarvis"
        onClick={() => { (window as any).webkit?.messageHandlers?.jarvis?.postMessage("orb"); onJarvis(); }}
        style={{ position: "absolute", left: "50%", bottom: tel ? 22 : 30, width: tel ? 62 : 86, height: tel ? 62 : 86, transform: "translateX(-50%)", cursor: "pointer", pointerEvents: "auto" }}>
        <div style={{ position: "absolute", left: "-30%", right: "-30%", bottom: -12, height: 24, borderRadius: "50%", pointerEvents: "none",
          background: `radial-gradient(ellipse, ${CYAN}${ecoute ? "66" : "22"}, transparent 70%)`, transition: "background .5s" }} />
        <div style={{ position: "absolute", inset: 0 }}>{orbe}</div>
      </div>
    </div>
  );
}
