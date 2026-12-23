"use client";

/**
 * JARVIS · HOLO — l'interface plein écran.
 *
 * Références : le halo de bord d'écran de Siri (Apple Intelligence), les
 * widgets de résultats de ChatGPT/Gemini Live, et le HUD du JARVIS des films
 * (Cantina Creative, Jayse Hansen) où les panneaux flottent sur une sphère
 * invisible autour de lui.
 *
 *   1. Aurore de bord d'écran aux couleurs de l'orbe : s'allume à l'écoute,
 *      vibre avec la voix.
 *   2. Anneau de jauges autour de l'orbe (CPU, mémoire, température, réseau,
 *      disque), graduations qui tournent.
 *   3. Panneaux holographiques en perspective sur une sphère invisible : la
 *      demande en haut, un panneau par outil, avec son RÉSULTAT mis en forme,
 *      empilés en profondeur comme Time Machine (le plus récent devant).
 *   4. Fenêtre média : YouTube, carte des vols, lecteur Plex, caméra.
 *   5. Décor : une image du thème (Wikimedia) remplace le bleu.
 */
import { loc } from "@/lib/locale";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import {
  Brain, BookUser, Search, Globe, Theater, Monitor, Code2, Github, Server, Play, Film, House, Terminal,
  Network, Clapperboard, Plane, Bell, NotebookPen, Cpu, MemoryStick, Thermometer, Wifi, HardDrive, Sparkles, type LucideIcon,
} from "lucide-react";
import { JARVIS_LIST, JARVIS_INFO, toolNodes } from "./jarvisNodes";
import { useJarvisLive } from "./useJarvisLive";
import { fmtVoice, voiceTitle } from "./SystemHud";
import ResultWidget from "./ResultWidget";
import PromptBox from "./PromptBox";
import Constellation from "./Constellation";
import Paroles from "./Paroles";
import Observatoire, { OBSERVATOIRE, estObservatoire, type VueObservatoire } from "./Observatoire";
import type { MessageControle } from "@/components/graphe/roue/types";
import ExpertsAuTravail from "./ExpertsAuTravail";
import PersonaEnScene from "./PersonaEnScene";
import Stage, { enPages, seule, type Appel, type PanelSpec } from "./Stage";
import { zones } from "@/lib/espace/zones";
import { bandeSon, couperSons, etatSons, jouer, sonsCoupes } from "./sons";
import Timeline, { useMoments } from "./Timeline";
import Deploiement, { DISCRETS, extrait, GLACE, TOUT } from "./Deploiement";
import { source } from "./sources";
import Visage from "@/components/visage/Visage";
import VueFamille, { aUneVue } from "@/components/familles/Vue";
import Service, { enService as estService, infosDe, placeService, type Trace } from "./Service";
import type { Appel as AppelOutil } from "./useJarvisLive";
import Monde, { liens, SORTIE_MONDE, type ContenuMonde, type Objet } from "./Monde";
import { parCle } from "./sources";
import { buildScene, SCENE_CSS, type Theme } from "./Scenes";
import Dock, { pastille, type Groupe, type NoteWin } from "./Dock";
import Bureaux from "./Bureaux";
import BoutonParametres from "@/components/parametres/BoutonParametres";
import AmbianceBg from "./AmbianceBg";
import I18n from "./I18n";
import type { Media } from "./useJarvisLive";
import type { Sys, Env } from "./SystemHud";
import { DISTANT, estTelephone, lireRelais } from "@/lib/api";
import type { EtatGraphe } from "@/components/graphe/types";
import { lireVeille, type EtatVeille } from "@/components/veille/types";
import type { Illustration } from "@/components/graphe/Illustrations";
import MaisonTablette, { type CommandeMaison } from "@/components/maison/MaisonTablette";
import MaisonScene from "@/components/maison/MaisonScene";
import { setOrbeVariante } from "@/lib/orbe";

const GrapheVue = dynamic(() => import("@/components/graphe/GrapheVue"), { ssr: false });
const Roue = dynamic(() => import("@/components/graphe/roue/Roue"), { ssr: false });
const VeilleVue = dynamic(() => import("@/components/veille/VeilleVue"), { ssr: false });
const JarvisOrb = dynamic(() => import("./JarvisOrb"), { ssr: false }) as unknown as React.ComponentType<{
  analyser?: unknown; tempo?: number; sensitivity?: number; background?: string; etat?: string;
}>;

const CYAN = "#59ebff", BLUE = "#3861f2", VIOLET = "#7a2eeb", MAGENTA = "#c13fe0", RED = "#f2246b", ORANGE = "#ff941f";
/** Une couleur vive éclaircie pour se LIRE sur le fond bleu (22/12) : les traits gardent la couleur pleine. */
const lisible = (c: string) => `color-mix(in oklab, ${c} 45%, #fff)`;
const STATE_LABEL: Record<string, string> = { idle: "EN VEILLE", listening: "JE VOUS ÉCOUTE", thinking: "JE RÉFLÉCHIS", speaking: "JE RÉPONDS" };
const STATE_COLOR: Record<string, string> = { idle: BLUE, listening: CYAN, thinking: MAGENTA, speaking: ORANGE };
const ICON: Record<string, LucideIcon> = {
  cerveau: Brain, memoire: BookUser, web: Search, navigateur: Globe, personnages: Theater, ecran: Monitor,
  vscode: Code2, github: Github, serveurs: Server, youtube: Play, plex: Film, maison: House, console: Terminal,
  reseau: Network, video: Clapperboard, ciel: Plane, notifs: Bell, notes: NotebookPen,
};

/** Outils qui composent leur propre scène (pas de fenêtre de résultat brute). */
const SCENE_TOOLS = new Set(["afficher_artefact", "recette", "sentinelle", "weather", "plex_library", "project_brief", "ichivol", "deploy", "brief", "presentation", "journee", "diagnostic", "revision", "quiz", "capabilities", "self_overview", "document", "spreadsheet", "gmail", "agenda", "vps_health", "camera_look", "who_is_there", "face_enroll", "camera_live", "object_focus", "camera_scan", "scan_boxes", "social", "diagram", "project_diagrams", "display", "persona_cards", "coding_agents", "system_monitor", "docker_view", "security_check", "player", "home_overview", "studio", "project_diagram", "documentary", "youtube_play",
  "flight_map", "plex_play", "ambiance", "persona", "people", "notify", "actus"]);


/* ── 1. Aurore de bord d'écran ─────────────────────────────────────────── */
function EdgeAurora({ state, energy }: { state: string; energy: () => number }) {
  const ref = useRef<HTMLDivElement>(null);
  const glow = useRef<HTMLDivElement>(null);
  const st = useRef(state); st.current = state;
  useEffect(() => {
    let raf = 0, a = 0, last = performance.now(), smooth = 0;
    const loop = (t: number) => {
      const dt = (t - last) / 1000; last = t;
      const s = st.current, e = energy();
      smooth += (e - smooth) * 0.15;
      a = (a + dt * (s === "thinking" ? 120 : s === "speaking" ? 70 : 35)) % 360;
      const base = s === "idle" ? 0 : s === "thinking" ? 0.55 + 0.25 * Math.sin(t / 260) : 0.6;
      const op = Math.min(1, base + (s === "idle" ? 0 : smooth * 0.8));
      for (const el of [ref.current, glow.current]) {
        if (!el) continue;
        el.style.setProperty("--a", `${a}deg`);
        el.style.opacity = String(op);
      }
      if (glow.current) glow.current.style.filter = `blur(${18 + smooth * 30}px)`;
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [energy]);
  const ring: React.CSSProperties = {
    position: "absolute", inset: 0, pointerEvents: "none", zIndex: 40, padding: 3, borderRadius: 2,
    background: `conic-gradient(from var(--a, 0deg), ${CYAN}, ${BLUE}, ${VIOLET}, ${MAGENTA}, ${RED}, ${ORANGE}, ${CYAN})`,
    WebkitMask: "linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0)",
    WebkitMaskComposite: "xor", maskComposite: "exclude", transition: "opacity .4s",
  };
  return <><div ref={glow} style={{ ...ring, padding: 10, opacity: 0 }} /><div ref={ref} style={{ ...ring, opacity: 0 }} /></>;
}

/* ── 2. Anneau de jauges ───────────────────────────────────────────────── */
function polar(cx: number, cy: number, r: number, deg: number) {
  const a = ((deg - 90) * Math.PI) / 180;
  return { x: cx + r * Math.cos(a), y: cy + r * Math.sin(a) };
}
function arc(cx: number, cy: number, r: number, a0: number, a1: number) {
  const p0 = polar(cx, cy, r, a0), p1 = polar(cx, cy, r, a1);
  return `M${p0.x} ${p0.y} A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${p1.x} ${p1.y}`;
}
/** Un nombre utilisable, sinon 0 (une valeur absente ou NaN donnait un arc « A… NaN NaN » refusé par le moteur). */
const fini = (x: unknown) => { const n = Number(x); return Number.isFinite(n) ? n : 0; };
function GaugeRing({ cx, cy, R, sys, env, stateColor, compact = false }: { cx: number; cy: number; R: number; sys: Sys | null; env: Env | null; stateColor: string; compact?: boolean }) {
  // compact (téléphone) : les étiquettes plus près de l'anneau et un peu plus petites, pour tenir dans la largeur
  const ecart = compact ? 44 : 66, fLabel = compact ? 8 : 9.5, fVal = compact ? 12 : 14;
  // Débit jamais négatif : le Core additionne toutes les interfaces, et quand l'une disparaît (veth docker…) le total
  // baisse, d'où un débit négatif et log10(négatif) = NaN.
  const debit = sys ? Math.max(0, fini(sys.rx) + fini(sys.tx)) : 0;
  const net = Math.min(1, Math.log10(1 + debit / 1000) / 4);   // 0 → 10 Mo/s, échelle log
  // Cerveau actif (bascule) : ne plus hardcoder « CLAUDE » — Friday/Grok affichaient encore Claude sur l'anneau.
  const moteurCle = (env?.moteur || "").trim().toLowerCase().replace(/^claude-api$/, "claude");
  const brainLabel = moteurCle === "grok" ? "GROK" : moteurCle === "mistral" ? "MISTRAL"
    : moteurCle.startsWith("claude") ? "CLAUDE" : (moteurCle || "CERVEAU").toUpperCase();
  const brainTxt = moteurCle === "grok" || moteurCle === "mistral"
    ? (env?.model || env?.cerveau || moteurCle).replace(/^.*·\s*/, "").slice(0, 14)
    : env?.claude ? `${env.claude.pct}% auj.` : "—";
  const brainV = moteurCle === "grok" || moteurCle === "mistral" ? 1
    : Math.min(1, (env?.claude?.pct ?? 0) / 100);
  const gauges = [
    { label: "CPU", Icon: Cpu, v: (sys?.cpu ?? 0) / 100, txt: sys ? `${sys.cpu.toFixed(0)}%` : "—", color: CYAN },
    { label: "MÉMOIRE", Icon: MemoryStick, v: sys ? sys.mem / sys.mem_total : 0, txt: sys ? `${(sys.mem / 2 ** 30).toFixed(1)} Go` : "—", color: VIOLET },
    { label: "TEMPÉRATURE", Icon: Thermometer, v: Math.min(1, (sys?.temp ?? 0) / 100), txt: sys?.temp != null ? `${sys.temp.toFixed(0)}°C` : "—", color: RED },
    { label: "RÉSEAU", Icon: Wifi, v: net, txt: sys ? `${(debit / 1e6).toFixed(1)} Mo/s` : "—", color: BLUE },
    { label: "DISQUE", Icon: HardDrive, v: (sys?.disk ?? 0) / 100, txt: sys ? `${sys.disk.toFixed(0)}%` : "—", color: ORANGE },
    { label: brainLabel, Icon: Brain, v: brainV, txt: brainTxt, color: MAGENTA },
    { label: "CRÉDIT API", Icon: Sparkles, v: Math.min(1, (env?.credit_api?.pct ?? 0) / 100), txt: env?.credit_api ? (env.credit_api.taux ? `${(env.credit_api.depense * env.credit_api.taux).toFixed(2)} €` : `${env.credit_api.depense.toFixed(2)} $`) : "—", color: VIOLET },
  ];
  // Les jauges font le tour SANS se chevaucher (6 × (54 + 18) = 432° : cerveau retombait sur CPU), avec un espace libre en
  // bas (0° = en haut, 180° = en bas) pour l'état de l'orbe (« EN VEILLE ») : elles se partagent le reste du cercle.
  const libre = 50, gap = 14, span = (360 - libre - (gauges.length - 1) * gap) / gauges.length, start = 180 + libre / 2;
  const ticks = Array.from({ length: 120 }, (_, i) => i * 3);
  return (
    <svg style={{ position: "absolute", inset: 0, width: "100%", height: "100%", zIndex: 1, pointerEvents: "none", overflow: "visible" }}>
      <defs>
        <filter id="hg" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="2.5" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
      </defs>
      {/* graduations extérieures qui tournent */}
      <g style={{ transformOrigin: `${cx}px ${cy}px`, animation: "hgSpin 120s linear infinite" }}>
        {ticks.map((d) => {
          const long = d % 30 === 0, p0 = polar(cx, cy, R + 34, d), p1 = polar(cx, cy, R + (long ? 46 : 40), d);
          return <line key={d} x1={p0.x} y1={p0.y} x2={p1.x} y2={p1.y} stroke={CYAN} strokeWidth={long ? 1.4 : 0.8} opacity={long ? 0.55 : 0.22} />;
        })}
      </g>
      {/* anneau pointillé intérieur, sens inverse, couleur de l'état */}
      <g style={{ transformOrigin: `${cx}px ${cy}px`, animation: "hgSpin 70s linear infinite reverse" }}>
        <circle cx={cx} cy={cy} r={Math.max(0, R - 26)} fill="none" stroke={stateColor} strokeWidth={1} strokeDasharray="2 10" opacity={0.5} style={{ transition: "stroke .6s" }} />
      </g>
      {/* jauges */}
      {gauges.map((g, i) => {
        const a0 = start + i * (span + gap), a1 = a0 + span, av = a0 + span * Math.max(0.02, Math.min(1, fini(g.v)));
        const mid = polar(cx, cy, R + ecart, a0 + span / 2), right = mid.x >= cx;
        return (
          <g key={g.label}>
            <path d={arc(cx, cy, R, a0, a1)} stroke={lisible(g.color)} strokeWidth={6} fill="none" opacity={0.2} strokeLinecap="round" />
            <path d={arc(cx, cy, R, a0, av)} stroke={g.color} strokeWidth={6} fill="none" strokeLinecap="round" filter="url(#hg)"
              style={{ transition: "d .8s ease" }} />
            <g transform={`translate(${mid.x + (Math.abs(mid.x - cx) < 40 ? -7 : right ? -22 : 8)},${mid.y - 32})`} opacity={0.9}>
              <g.Icon width={14} height={14} color={lisible(g.color)} strokeWidth={1.6} />
            </g>
            <text x={mid.x} y={mid.y - 6} textAnchor={Math.abs(mid.x - cx) < 40 ? "middle" : right ? "start" : "end"}
              fontFamily="ui-monospace, monospace" fontSize={fLabel} letterSpacing={compact ? "0.12em" : "0.22em"} fill={lisible(g.color)}>{g.label}</text>
            <text x={mid.x} y={mid.y + 10} textAnchor={Math.abs(mid.x - cx) < 40 ? "middle" : right ? "start" : "end"}
              fontFamily="ui-monospace, monospace" fontSize={fVal} fill="#e6f3fa">{g.txt}</text>
          </g>
        );
      })}
    </svg>
  );
}

/* ── 3. Panneaux holographiques ────────────────────────────────────────── */

/** Panneau qui lit une vidéo ou un son (YouTube, Plex, lecteur, caméra) : il ne s'efface pas tout seul. */
const estMedia = (p: PanelSpec) => /^md-|^live-|^dp-\d+-(video|player|audio)-/.test(p.id);
/** Une vidéo qui joue RESTE à l'écran quand une autre scène arrive (météo pendant la bande-annonce…) : elle garde sa
 * colonne, seule, et les nouvelles fenêtres prennent l'autre — rien ne la recouvre ni ne la démonte (le démontage
 * coupait la vidéo). Une nouvelle vidéo, elle, remplace l'ancienne. */
const estAppli = (p: PanelSpec) => p.id.startsWith("md-appli-");
const avecLecteur = (nouveaux: PanelSpec[], actuels: PanelSpec[]): PanelSpec[] => {
  // Les fenêtres d'applications ne sont pas des vidéos : elles ne se remplacent pas entre elles (voir poser).
  const media = actuels.filter((p) => estMedia(p) && !estAppli(p) && !nouveaux.some((q) => q.id === p.id));
  if (!media.length || nouveaux.some((p) => estMedia(p) && !estAppli(p))) return nouveaux;
  const zm = media[0].grand ? "R" : media[0].zone === "L" ? "L" : "R", autre = zm === "L" ? "R" : "L";
  return [...media.map((p) => ({ ...p, zone: zm as PanelSpec["zone"] })),
    ...nouveaux.map((p) => (p.zone === zm || p.zone === "T" || p.zone === "B" ? { ...p, zone: autre as PanelSpec["zone"] } : p))];
};
/** La zone qui défile dans une fenêtre (grille d'affiches, liste, texte long) : la plus grande zone à défilement réel. */
const zoneDefilante = (id: string): HTMLElement | null => {
  const p = document.querySelector(`[data-panel="${CSS.escape(id)}"]`);
  if (!p) return null;
  const zones = [p as HTMLElement, ...Array.from(p.querySelectorAll<HTMLElement>("*"))].filter((e) =>
    /(auto|scroll)/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight + 4);
  return zones.sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))[0] || null;
};
/** Où en est le défilement d'une fenêtre (pour Jarvis : « il en reste », « tout en bas »). */
const defilement = (id: string) => {
  const z = zoneDefilante(id);
  if (!z) return undefined;
  const max = z.scrollHeight - z.clientHeight;
  return { pct: Math.round((100 * z.scrollTop) / max), en_haut: z.scrollTop <= 2, en_bas: z.scrollTop >= max - 2,
    visible_px: z.clientHeight, total_px: z.scrollHeight };
};
/** Les fiches telles qu'on les montre : une seule large à la fois (la dernière), demandée ou d'elle-même quand son contenu dépasse `seuil`.
 * `grand` vaut undefined tant que personne n'a choisi : false veut dire « remise dans sa colonne ». */
const effectives = (ps: PanelSpec[], seuil: number): PanelSpec[] => {
  const la = ps.filter((p) => p.grand ?? (p.width > seuil && !p.replie)).at(-1);
  return ps.map((p) => ({ ...p, grand: p === la, ajustee: p === la && !p.grand }));
};
/** Où est VRAIMENT une fiche, mesuré à l'écran (outil « affichage etat ») : visible ou sur une autre page, son cadre, son plan. */
const situation = (id: string) => {
  const e = document.querySelector<HTMLElement>(`[data-panel="${CSS.escape(id)}"]`);
  if (!e || e.dataset.cachee) return { visible: false };
  const r = e.getBoundingClientRect(), x = (r.left + r.width / 2) / innerWidth, y = (r.top + r.height / 2) / innerHeight;
  return { visible: true, ou: [x < 0.38 ? "gauche" : x > 0.62 ? "droite" : "centre", y < 0.38 ? "haut" : y > 0.62 ? "bas" : "milieu"].join(", "), cadre: [r.left, r.top, r.width, r.height].map(Math.round),
    plan: e.dataset.plan || "normal", repliee: !!e.dataset.replie || undefined, agrandie: !!e.dataset.grand || undefined };
};
/* Ce qui occupe l'écran : l'interface Jarvis (orbe et fenêtres), ou une vue plein écran qui prend leur place. */
const BANC = typeof window !== "undefined" && /[?&](ws|essai)\b/.test(window.location.search);   // les bancs d'essai : le bouton ✦ reste
type Vue = "jarvis" | "maison" | VueObservatoire;   // l'Observatoire réunit le graphe, le check système et la veille
/** Fenêtres mises à jour en continu : seule leur APPARITION ramène à l'interface Jarvis, pas leurs mises à jour. */
/** Un message du Core qui ouvre une vue plein écran (Maison, Observatoire). */
const ouvreUneVue = (m: Media) => (m.kind === "maison_cmd" && m.op !== "fermer") || ((m.kind === "graphe_etat" || m.kind === "veille_etat") && !!m.ouvrir) || (m.kind === "controle_etat" && m.phase === "debut") || m.kind === "graphe_illustration";
const SUIVIS = new Set(["terminal", "workflow", "launch_board", "camera_live", "diagram_stack", "face_enroll"]);
const BARRE_BAS = 62;   // hauteur gardée en bas pour la barre des scènes repliées (Dock.tsx)
/** Une fenêtre sans colonne (ancien bandeau haut ou bas) prend la moins chargée ; déjà ouverte, elle garde la sienne. */
const enColonnes = (ps: PanelSpec[], actuels: PanelSpec[]): PanelSpec[] => {
  const avant = new Map(actuels.map((p) => [p.id, p.zone])), n = { L: 0, R: 0 };
  ps.forEach((p) => { if (p.zone === "L" || p.zone === "R") n[p.zone]++; });
  return ps.map((p) => {
    if (p.zone === "L" || p.zone === "R") return p;
    const z = (avant.get(p.id) as "L" | "R") || (n.L <= n.R ? "L" : "R");
    n[z]++;
    return { ...p, zone: z };
  });
};
const typeDe = (p: PanelSpec) => p.id.startsWith("wf") ? "chantier" : p.id.startsWith("md-") ? p.id.slice(3)
  : p.id.startsWith("dp-") ? p.id.split("-")[2] || "affichage" : p.id.startsWith("res-") ? "résultat" : p.id.split("-")[0];

/** Les pages contactées par une demande : les liens des recherches, et les pages que Jarvis a ouvertes pour les lire. */
const pagesDe = (appels: AppelOutil[]) => {
  const w = appels.filter((a) => source(a.outil).cle === "web"), l = w.flatMap((a) => liens(a.texte)), lues = w.filter((a) => /^https:\/\//.test(a.detail) && a.detail.length < 80 && !l.some((x) => x.url === a.detail)).map((a) => ({ titre: a.detail.replace(/^https:\/\/(www\.)?/, ""), url: a.detail }));
  return [...new Map([...lues, ...l].map((x) => [x.url, x])).values()].slice(0, 6);
};

export default function JarvisHolo() {
  const live = useJarvisLive();
  const st = live.state;
  const [geo, setGeo] = useState({ W: 1920, H: 1080 });
  // Téléphone : le clavier qui s'ouvre raccourcit la fenêtre ; on garde alors la mise en page (l'orbe et le fond ne sautent
  // pas), seule la conversation, posée en bas, remonte au-dessus du clavier.
  useEffect(() => { const f = () => setGeo((g) => (estTelephone() && window.innerWidth === g.W && window.innerHeight < g.H)
    ? g : { W: window.innerWidth, H: window.innerHeight }); f(); window.addEventListener("resize", f); return () => window.removeEventListener("resize", f); }, []);
  // Téléphone (écran distant, petit côté < 600 px) : l'orbe en haut, la conversation sur toute la largeur en dessous ;
  // le PC et la tablette gardent leur disposition.
  const TELEPHONE = DISTANT && Math.min(geo.W, geo.H) < 600;
  // Téléphone : l'orbe aussi grand que la largeur le permet, étiquettes des jauges comprises (≈ 125 px de chaque côté).
  const k = TELEPHONE ? Math.max(0.18, Math.min((geo.W / 2 - 125) / 270, geo.H / 1500)) : Math.min(geo.W / 1920, geo.H / 1080), cx = geo.W / 2,
    cy = geo.H * (TELEPHONE ? 0.436 : 0.5), R = 270 * k;
  // Rien ne se pose sur l'orbe ni sur l'anneau des jauges et leurs chiffres (température, réseau, mémoire, disque) ;
  // la zone de saisie reste au milieu, sous l'orbe, et les fenêtres se répartissent à sa gauche et à sa droite.
  const protege = R + 95 * k, demiSaisie = TELEPHONE ? geo.W / 2 - 12 : Math.min(protege - 20 * k, geo.W * 0.3);
  // Une fiche très large ne se tasse pas dans une colonne et ne couvre pas l'orbe : c'est l'orbe qui descend, petite, en bas (22/12).
  const colonne = zones({ W: geo.W, H: geo.H, cx, k, orbR: protege, reserveBas: BARRE_BAS }).colW, seuilLarge = useRef(1e9);
  seuilLarge.current = TELEPHONE ? 1e9 : (1.5 * colonne) / k;
  // Heure + météo
  const [now, setNow] = useState<Date | null>(null);
  const [wx, setWx] = useState<{ t: number; city: string } | null>(null);
  useEffect(() => {
    setNow(new Date()); const i = setInterval(() => setNow(new Date()), 15000);
    let alive = true;
    const ok = (r: Response) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); };
    // La maison réglée une fois (monde.json), lue par le Core : jamais de position par adresse IP.
    lireRelais("/meteo/maison.json").then(ok)
      .then((d) => { const t = d?.t; if (alive && Number.isFinite(t)) setWx({ t, city: d.city || "" }); })
      .catch(() => {});
    return () => { alive = false; clearInterval(i); };
  }, []);

  // Demande + réponse
  const [req, setReq] = useState<{ text: string; answer: string } | null>(null);
  // Téléphone : toute la conversation (ce qu'on dit, ce qu'on écrit, ce que Jarvis répond) va dans la fenêtre du chat,
  // en bas ; elle s'ouvre d'elle-même au premier mot (sans faire surgir le clavier).
  useEffect(() => {
    if (TELEPHONE && live.said?.text && !live.said.quiet && !live.said.text.startsWith("▸")) setChat(true);
  }, [live.said, TELEPHONE]);
  useEffect(() => {
    if (!live.said) return;
    // Ce qu'a dit (ou cliqué) la personne s'affiche en haut, sous le titre.
    if (live.said.role === "user") {
      const t = live.said.text, clic = t.match(/« ([^»]+) » — (JUSTE|FAUX)/);
      setHeard({ who: live.said.who || "", text: clic ? `${clic[1]} ${clic[2] === "JUSTE" ? "✅" : "❌"}` : t.startsWith("▸") ? "" : t });
    }
    // Un clic de l'enfant (quiz) revient comme une phrase « ▸ … » : la scène reste.
    if (live.said.role === "user" && live.said.text.startsWith("▸")) return;
    if (live.said.role === "user") {
      // Nouvelle demande : on vide la scène pour rendre la place à l'orbe.
      // …sauf le chantier en cours (Mission Dev) : il reste jusqu'à la fin du travail.
      // Nouvelle demande : la scène affichée passe à l'ARRIÈRE-PLAN (dock), l'orbe reprend la place ; la phrase n'est
      // montrée qu'une fois (bulle « entendu »), pas aussi en sous-titre du bandeau.
      // …sauf une vidéo en cours : une question pendant qu'elle joue ne la coupe pas (12/10 : elle disparaissait).
      // Les fenêtres affichées RESTENT (12/10 : elles partaient en icône à chaque demande) : seules la bulle et les puces changent.
      setReq({ text: live.said.text, answer: "" }); setChips([]);
      termRef.current = null;
      setTheme({ title: "", subtitle: "", color: CYAN });
    }
    else if (!live.said.quiet) setReq((r) => (r ? { ...r, answer: live.said!.text } : { text: "", answer: live.said!.text }));   // brief : pas de sous-titres
  }, [live.said]);

  // Fenêtre média et décor (messages « media » du Core).
  const [panels, setPanelsBrut] = useState<PanelSpec[]>([]);
  // Appliqué tout de suite à panelsRef : plusieurs messages traités d'affilée voient chacun le résultat du précédent.
  const setPanels = (v: PanelSpec[] | ((ps: PanelSpec[]) => PanelSpec[])) => {
    const next = enColonnes(typeof v === "function" ? v(panelsRef.current) : v, panelsRef.current);
    panelsRef.current = next; setPanelsBrut(next);
  };
  const termRef = useRef<string | null>(null);
  const [chat, setChat] = useState(false);          // fenêtre « Écrire à Jarvis » (clic sur l'orbe)
  // La vue « Maison » (composants de Home Assistant). Elle reste ouverte quand on parle à Jarvis : il la lit et la
  // parcourt (outil « maison »). Elle se ferme au bouton, à la petite orbe, sur demande, ou quand une fenêtre s'ouvre.
  const [vue, setVue] = useState<Vue>("jarvis");
  const vueMaison = vue === "maison", pleinEcran = vue !== "jarvis";
  // La tablette de la maison rouvre sur ce qu'elle montrait (Maison ou Jarvis) ; `?vue=maison` l'y met d'emblée.
  useEffect(() => { let v = new URLSearchParams(window.location.search).get("vue"); try { v = v || (DISTANT ? localStorage.getItem("jarvis-vue") : null); } catch { /* pas de stockage */ } if (v === "maison") setVue("maison"); }, []);
  const vueGardee = useRef(false);
  useEffect(() => { if (!vueGardee.current) { vueGardee.current = true; return; } if (DISTANT) try { localStorage.setItem("jarvis-vue", vue === "maison" ? "maison" : ""); } catch { /* idem */ } }, [vue]);
  const [veille, setVeille] = useState<EtatVeille | null>(null);   // les menaces et les compteurs de la veille, envoyés par le Core
  const [graphe, setGraphe] = useState<EtatGraphe | null>(null);   // les cartes et les liens, envoyés par le Core
  const [illustration, setIllustration] = useState<Illustration | null>(null);   // la dernière illustration Archify reçue
  const vueRef = useRef(vue);
  // L'interface en constellation : celle du PC par défaut (22/12) ; les bancs d'essai la demandent par `?scene=vivante`.
  const [vivante, setVivante] = useState(false);
  useEffect(() => { let v = new URLSearchParams(window.location.search).get("scene") === "vivante"; try { v = v || (BANC || DISTANT ? localStorage.getItem("jarvis-scene") === "vivante" : localStorage.getItem("jarvis-scene") !== ""); } catch { v = v || !(BANC || DISTANT); /* pas de stockage */ } setVivante(v); }, []);
  const essayer = () => setVivante((v) => { try { localStorage.setItem("jarvis-scene", v ? "" : "vivante"); } catch { /* idem */ } return !v; });
  const [controle, setControle] = useState<MessageControle[]>([]), [eclat, setEclat] = useState(false);   // le check système : ce que le Core en a dit
  const derniereVue = useRef<VueObservatoire>("graphe");
  if (estObservatoire(vue)) derniereVue.current = vue;
  vueRef.current = vue;
  const [maisonCmd, setMaisonCmd] = useState<CommandeMaison | null>(null);
  const [maisonEtat, setMaisonEtat] = useState<Record<string, unknown>>({ ouvert: false });
  const [flash, setFlash] = useState(false);       // retour visuel du clic sur l'orbe
  const workRef = useRef<string | null>(null);   // chantier Mission Dev en cours (fenêtre qui reste)
  // Premier plan / repli : la scène affichée (panels) et les scènes repliées dans la barre du bas (fond). Une fenêtre reste
  // tant qu'il y a de la place ; un clic, ou un événement (chantier qui démarre ou finit, « montre le chantier »), ramène
  // une scène repliée. `work` = le chantier en cours (sa carte montre la progression).
  const [work, setWork] = useState<any>(null);
  const workRefMsg = useRef<any>(null);
  workRefMsg.current = work;
  const [fond, setFond] = useState<Groupe[]>([]);
  const panelsRef = useRef<PanelSpec[]>([]);
  const fondRef = useRef<Groupe[]>([]);
  const themeRef = useRef<Theme | null>(null);
  // Une scène repliée = UNE icône, même si ses fenêtres partent l'une après l'autre.
  const themes = useRef(new Map<string, Theme>());
  const versFond = (ps: PanelSpec[]) => {
    const parScene = new Map<string, PanelSpec[]>();
    for (const p of ps) {
      if (p.id.startsWith("pw-")) continue;                           // la fenêtre de mot de passe ne se range jamais
      const cle = p.id.startsWith("wf") ? "chantier" : p.scene || p.id;
      parScene.set(cle, [...(parScene.get(cle) || []), { ...p, grand: undefined, plan: undefined, replie: undefined, delay: 0 }]);
    }
    if (!parScene.size) return;
    setFond((f) => {
      let out = f;
      for (const [key, vis] of parScene) {
        const avant = out.find((g) => g.key === key), ids = new Set(vis.map((p) => p.id));
        const tous = [...(avant?.panels.filter((p) => !ids.has(p.id)) || []), ...vis], th = themes.current.get(key) || avant?.theme || null;
        const seul = tous.length === 1 && tous[0].title;
        out = [...out.filter((g) => g.key !== key), { key, titre: key === "chantier" ? "Chantier" : (seul ? tous[0].title : th?.title || tous[0].title) || "Scène",
          couleur: seul ? tous[0].color : th?.color || tous[0].color, theme: th, panels: tous, t: Date.now() }];
      }
      return out;                                                     // aucune icône ne disparaît d'elle-même
    });
  };
  // Présentation guidée (message « visite » du Core, presentation.py) : un chapitre à la fois, écran vidé entre deux.
  const [visite, setVisite] = useState<{ n: number; total: number; titre: string } | null>(null);
  const visiteRef = useRef(false);
  // Une nouvelle scène prend sa place ; ce qui est déjà là RESTE tant que sa colonne a de la place (deux fenêtres, ou une
  // grande seule), sinon se replie dans la barre du bas — jamais effacé, jamais empilé (13/12). Une vidéo ou une appli
  // ouverte n'est jamais repliée d'office. Pendant la présentation, une colonne reprise est simplement vidée.
  const choisi = (id: string) => { const a = panelsRef.current.find((p) => p.id === id); return a ? { grand: a.grand, plan: a.plan, replie: a.replie } : {}; };   // une fenêtre remise à jour garde sa taille et son plan
  const poser = (scene: PanelSpec[], th: Theme | null = null) => {
    if (!scene.length) return;
    const ids = new Set(scene.map((p) => p.id)), cle = scene[0].id;
    if (th) themes.current.set(cle, th);
    // Une scène en icône qui revient (même fenêtre redemandée) quitte la barre du bas.
    setFond((f) => f.map((g) => (g.key === "chantier" ? g : { ...g, panels: g.panels.filter((p) => !ids.has(p.id)) })).filter((g) => g.panels.length));
    const restants = panelsRef.current.filter((p) => !ids.has(p.id));
    let nouveaux = enColonnes(scene, panelsRef.current).map((p) => ({ ...p, ...choisi(p.id), scene: cle, visite: visiteRef.current || undefined }))
      // présentation publique : jamais le temps d'écran des enfants ni la liste des appareils
      .filter((p) => !visiteRef.current || (p.id !== "h-tab" && p.id !== "h-net"));
    const tient = (z: "L" | "R") => {
      const la = restants.filter((p) => p.zone === z), nv = nouveaux.filter((p) => p.zone === z);
      return !nv.length || enPages([...la, ...nv]).length <= 1;
    };
    // Une fenêtre seule, sa colonne est prise et l'autre est vide : elle s'y met, rien n'a besoin de se replier.
    if (!visiteRef.current && nouveaux.length === 1 && !estAppli(nouveaux[0])) {
      const z = nouveaux[0].zone as "L" | "R", autre = z === "L" ? "R" : "L";
      if (!tient(z) && !restants.some((p) => p.zone === autre)) nouveaux = [{ ...nouveaux[0], zone: autre }];
    }
    // Applications posées dans l'interface : quand une nouvelle arrive, les précédentes passent dans l'autre colonne.
    const nouvelleAppli = nouveaux.find(estAppli);
    const applis = restants.filter(estAppli).map((p) => (nouvelleAppli && p.zone === nouvelleAppli.zone ? { ...p, zone: (p.zone === "L" ? "R" : "L") as PanelSpec["zone"] } : p));
    const tous = avecLecteur(restants.filter((p) => !estMedia(p)).concat(applis, nouveaux), restants.filter((p) => !estAppli(p)));
    const partent = new Set<string>();
    for (const z of ["L", "R"] as const) {
      const col = tous.filter((p) => p.zone === z), nv = col.filter((p) => ids.has(p.id));
      const la = col.filter((p) => !ids.has(p.id) && !estMedia(p) && !p.id.startsWith("pw-"));
      if (!nv.length) { if (col.some(estMedia)) la.forEach((p) => partent.add(p.id)); continue; }
      // La plus récente des anciennes reste si elle tient avec la nouvelle ; les autres partent.
      const reste = !visiteRef.current && nv.length === 1 && !seule(nv[0]) && la.length && !seule(la[la.length - 1]) ? la[la.length - 1].id : "";
      la.forEach((p) => { if (p.id !== reste) partent.add(p.id); });
    }
    if (partent.size) versFond(tous.filter((p) => partent.has(p.id) && !p.visite));
    setPanels(tous.filter((p) => !partent.has(p.id)));
  };
  // Les ordres sur UNE fiche, les mêmes à la voix (outil « affichage »), au clic et au toucher : devant, derrière, repliée sur son titre,
  // agrandie, posée d'un côté. `appel` dit à la scène d'aller à la page de cette fiche (et d'oublier où on l'avait glissée).
  const [appel, setAppel] = useState<Appel | null>(null);
  const ordonner = (id: string, op: string, ou = "") => {
    const vus = effectives(panelsRef.current, seuilLarge.current), moi = vus.find((p) => p.id === id);
    if (!moi) return;
    const plans = vus.map((p) => p.plan ?? 0), haut = Math.max(0, ...plans) + 1, bas = Math.min(0, ...plans) - 1;
    if (op === "agrandir" || op === "reduire") setPanels((ps) => ps.map((p) => ({ ...p, grand: p.id === id && op === "agrandir", ...(p.id === id ? { plan: haut, replie: undefined } : {}) })));
    else if (op === "devant") { if (moi.plan === haut - 1 && haut > 1 && !moi.replie) { setAppel({ id, t: Date.now() }); return; } setPanels((ps) => ps.map((p) => (p.id === id ? { ...p, plan: haut, replie: undefined } : p))); }
    else if (op === "derriere") setPanels((ps) => ps.map((p) => (p.id === id ? { ...p, plan: bas } : p)));
    else if (op === "replier" || op === "deplier") setPanels((ps) => ps.map((p) => (p.id === id ? { ...p, replie: op === "replier" || undefined, grand: op === "replier" ? false : p.grand } : p)));
    else if (op === "poser") {
      if (/centre/.test(ou)) return ordonner(id, "agrandir");
      setPanels((ps) => {
        const p = ps.find((x) => x.id === id); if (!p) return ps;
        const zone = (/gauche/.test(ou) ? "L" : /droite/.test(ou) ? "R" : p.zone) as PanelSpec["zone"], neuf = { ...p, zone, grand: false, plan: haut }, reste = ps.filter((x) => x.id !== id);
        // En haut : juste avant la dernière de sa colonne ; en bas : après elle. Les deux tiennent sur la même page.
        const der = reste.map((x) => x.zone === zone).lastIndexOf(true), i = /haut/.test(ou) && der >= 0 ? der : /bas/.test(ou) || zone !== p.zone ? reste.length : ps.indexOf(p);
        return [...reste.slice(0, i), neuf, ...reste.slice(i)];
      });
    }
    if (op !== "derriere") setAppel({ id, t: Date.now(), place: op === "poser" || op === "agrandir" || op === "reduire" });
  };
  // La timeline du bord gauche : revenir sur une fiche montrée plus tôt, où qu'elle soit passée.
  const { moments, souvenir } = useMoments(panels);
  const ouEst = (id: string) => (panels.some((p) => p.id === id) ? "à l'écran" : fond.some((g) => g.panels.some((p) => p.id === id)) ? "rangée" : souvenir(id) ? "fermée" : "");
  const revenir = (id: string) => {
    const g = fondRef.current.find((x) => x.panels.some((p) => p.id === id)), s = souvenir(id);
    if (panelsRef.current.some((p) => p.id === id)) ordonner(id, "devant"); else if (g) auPremierPlan(g.key);
    else if (s) poser([{ ...s, grand: undefined, plan: undefined, replie: undefined, delay: 0 }], themes.current.get(s.scene || s.id) || null);
  };
  const toutReplier = () => { versFond(panelsRef.current); setPanels((ps) => ps.filter((p) => p.id.startsWith("pw-"))); };
  const auPremierPlan = (key: string) => {
    if (key === "notes") { setNotesOuvertes(true); return; }
    const g = fondRef.current.find((x) => x.key === key);
    if (!g) return;
    setFond((f) => f.filter((x) => x.key !== key));
    // Le chantier revient À JOUR (dernier état reçu, avec son titre) ; une autre scène, telle qu'elle était.
    const sc = key === "chantier" && workRefMsg.current ? buildScene(workRefMsg.current) : null;
    termRef.current = (sc || g).panels[0]?.id ?? null;
    setTheme(sc ? sc.theme : g.theme); poser(sc ? sc.panels : g.panels, sc ? sc.theme : g.theme);
  };
  const rouvrir = (key: string) => { setVue("jarvis"); auPremierPlan(key); };   // une icône du dock
  const keepRef = useRef(false);                  // scène composée par Jarvis (display, lecteur) : reste jusqu'à la suite
  const [heard, setHeard] = useState<{ who: string; text: string } | null>(null);
  // Notes Obsidian : une icône dans la barre du bas (la dernière note s'y lit), la fiche s'ouvre au-dessus.
  // `stack` : une note par sujet (brief, projet, sujet), la plus récente en dernier.
  const [notesOuvertes, setNotesOuvertes] = useState(false);
  const [notes, setNotes] = useState<{ active: boolean; items: string[]; file: string; stack: NoteWin[] } | null>(null);
  // Prompt préparé pour Claude Code : sa propre fenêtre Obsidian (orange), à droite, au-dessus de tout (chantier, saisie, dock).
  // Elle reste jusqu'au prochain prompt ou jusqu'à ce qu'on la ferme.
  const [cprompt, setCprompt] = useState<{ title: string; text: string; file: string; copied: boolean } | null>(null);
  const [cpCopied, setCpCopied] = useState(false);
  const [theme, setTheme] = useState<Theme | null>(null);
  const [amb, setAmb] = useState<{ query: string; color: string; persona: string; cle: string }>({ query: "", color: "", persona: "", cle: "" });
  // Avant de montrer quelque chose (samir, 22/12) : Jarvis regarde ce qui est ouvert, ferme le chat, les notes, la constellation et les
  // Paramètres, et range dans la barre du bas les fenêtres des demandes d'avant. Restent : une vidéo, une application, un mot de passe, le
  // chantier en cours. Une phrase en train d'être écrite garde le chat ouvert.
  const dAvant = useRef(new Set<string>());        // les fenêtres déjà là quand la dernière demande est arrivée
  const faireLaPlace = (neuves: Set<string>) => {
    if (TELEPHONE || visiteRef.current) return;
    const saisie = document.querySelector<HTMLTextAreaElement>("[data-chat] textarea");
    if (!saisie?.value.trim()) setChat(false);
    const sujet = (p: PanelSpec) => `${p.id.replace(/-\d+$/, "")}|${p.title || ""}`, arrivent = new Set(panelsRef.current.filter((p) => neuves.has(p.id) && p.title).map(sujet));
    // La même fenêtre redemandée (« mes mails » trois fois) remplace l'ancienne : jamais trois icônes « Mails » en bas.
    setFond((f) => f.map((g) => (g.key === "chantier" ? g : { ...g, panels: g.panels.filter((p) => !arrivent.has(sujet(p))) })).filter((g) => g.panels.length));
    setNotesOuvertes(false); setMonde(null); window.dispatchEvent(new CustomEvent("jarvis-parametres-cmd", { detail: { op: "fermer" } }));
    const partent = panelsRef.current.filter((p) => dAvant.current.has(p.id) && !neuves.has(p.id) && !estMedia(p) && !estAppli(p) && !p.id.startsWith("pw-") && p.id !== workRef.current);
    if (partent.length) { versFond(partent.filter((p) => !arrivent.has(sujet(p)))); setPanels((ps) => ps.filter((p) => !partent.some((x) => x.id === p.id))); }
  };
  useEffect(() => { if (live.said?.role === "user" && !live.said.text.startsWith("▸")) dAvant.current = new Set(panelsRef.current.map((p) => p.id)); }, [live.said]);
  useEffect(() => {
    // Les messages arrivés depuis le dernier rendu, TOUS et dans l'ordre (sinon seul le dernier était vu).
    for (const m of live.prendreMedias ? live.prendreMedias() : live.media ? [live.media] : []) {
      const avant = new Set(panelsRef.current.map((p) => p.id)), corps = new Map(panelsRef.current.map((p) => [p.id, p.body]));
      const montree = traiterMedia(m);
      const neuves = new Set(panelsRef.current.filter((p) => !corps.has(p.id) || corps.get(p.id) !== p.body).map((p) => p.id));
      if ((ouvreUneVue(m) || (montree && neuves.size > 0) || panelsRef.current.some((p) => !avant.has(p.id) && !p.id.startsWith("pw-")))) faireLaPlace(neuves);
      // Une fenêtre s'ouvre : la vue plein écran (Maison) laisse la place à l'interface Jarvis, sinon la fenêtre serait
      // cachée derrière.
      if ((montree || panelsRef.current.some((p) => !avant.has(p.id)))) setVue("jarvis");
    }
  }, [live.media]);
  /** → vrai si le message MONTRE une fenêtre (même déjà ouverte) ; une fenêtre nouvelle est vue par l'appelant. */
  const traiterMedia = (m: Media): boolean | void => {
    if (m.kind === "notes") {
      const items = (m.items as string[]) || [], file = String(m.file || "");
      const stack = Array.isArray(m.stack) ? (m.stack as NoteWin[]) : items.length || m.active ? [{ title: file.replace(/^Jarvis\//, ""), kind: "brief", file, items }] : [];
      setNotes({ active: !!m.active, items, file, stack });
      return;
    }
    if (m.kind === "visite") {                           // présentation guidée : le Core annonce chaque chapitre
      if (m.op === "etape") {
        versFond(panelsRef.current.filter((p) => !p.visite));     // ce qui était ouvert avant se replie, rien n'est perdu
        visiteRef.current = true; termRef.current = null; setPanels([]); setNotesOuvertes(false); setReq(null); setHeard(null); setVue("jarvis");
        const titre = String(m.titre || "Présentation");
        setVisite({ n: Number(m.etape) || 1, total: Number(m.total) || 1, titre });
        setTheme({ title: titre, subtitle: "", color: CYAN });
      } else if (visiteRef.current) {
        visiteRef.current = false; setVisite(null);
        if (m.op === "fin") { setPanels([]); setTheme(null); }
      }
      return;
    }
    if (m.kind === "claude_prompt") {
      setCprompt({ title: String(m.title || "Prompt"), text: String(m.text || ""), file: String(m.file || ""), copied: !!m.copied });
      setCpCopied(false);
      return;
    }
    if (m.kind === "ambiance") setAmb((a) => ({ query: String(m.query || ""), color: String(m.color || (m.persona === undefined ? a.color : "")),
      persona: m.persona === undefined ? a.persona : String(m.persona || ""),
      cle: m.persona === undefined ? a.cle : String(m.persona_cle || "") }));
    else if (m.kind === "maison_cmd") {
      if (m.op === "fermer") setVue("jarvis");
      else { setVue("maison"); setMaisonCmd({ ...m, n: Date.now() + Math.random() } as unknown as CommandeMaison); }
    }
    else if (m.kind === "graphe_etat") {
      setGraphe({ noeuds: (m.noeuds as EtatGraphe["noeuds"]) || [], liens: (m.liens as EtatGraphe["liens"]) || [], total: Number(m.total) || 0, refus: m.refus ? String(m.refus) : undefined });
      if (m.ouvrir) setVue("graphe");
    }
    else if (m.kind === "veille_etat") {
      setVeille(lireVeille(m));
      if (m.ouvrir) setVue("veille");
    }
    else if (m.kind === "controle_etat" || m.kind === "controle_chemin") {   // le check système : un nouveau départ efface l'ancien
      const x = m as unknown as MessageControle;
      if (x.phase === "debut") { setControle([x]); setVue("check"); } else setControle((l) => [...l, x]);
    }
    else if (m.kind === "graphe_fermer") setVue((v) => (v === "graphe" ? "jarvis" : v));
    else if (m.kind === "graphe_illustration") {         // une illustration Archify : elle s'ouvre dans la vue graphe
      setIllustration({ nom: String(m.nom || ""), titre: String(m.titre || ""), erreur: m.erreur ? String(m.erreur) : undefined, n: Date.now() });
      setVue("graphe");
    }
    else if (m.kind === "graphe_illustrations") window.dispatchEvent(new CustomEvent("jarvis-illustrations", { detail: m }));
    else if (m.kind === "parametres_cmd") window.dispatchEvent(new CustomEvent("jarvis-parametres-cmd", { detail: m }));
    else if (m.kind === "diagram_cmd") window.dispatchEvent(new CustomEvent("jarvis-diagram", { detail: m }));
    else if (m.kind === "player_cmd") window.dispatchEvent(new CustomEvent("jarvis-player", { detail: m }));
    else if (m.kind === "scene_reglages") setOrbeVariante(String(m.orbe || ""));   // [interface] orbe (21/12)
    else if (m.kind === "notice") setReq((r) => ({ text: r?.text ?? "", answer: String(m.text || "") }));
    else if (m.kind === "focus") { auPremierPlan(String(m.cible || "chantier")); return panelsRef.current.length > 0; }
    else if (m.kind === "visage") { window.dispatchEvent(new CustomEvent("jarvis-visage", { detail: m.montrer !== false })); return false; }
    else if (m.kind === "constellation") {                // « affiche ta constellation », et la fin du démarrage
      if (m.montrer === false) { setMonde(null); return false; }
      setVivante(true); faireLaPlace(new Set()); toutReplier(); setTrace(null); setVue("jarvis"); setMonde(TOUT);
      return false;
    }
    else if (m.kind === "fil_etat") { window.dispatchEvent(new CustomEvent("jarvis-fil", { detail: m })); return false; }   // la timeline
    else if (m.kind === "monde_etat") {                   // ce qu'une source contient, lu par le Core (mondes.py)
      const s = String(m.source || "");
      if (Array.isArray(m.objets)) setContenus((c) => ({ ...c, [s]: { objets: m.objets as Objet[], vide: String(m.erreur || "Rien à montrer."), vue: m.erreur ? { erreur: String(m.erreur) } : (m.vue as ContenuMonde["vue"]) } }));
      else if (m.apercu) setContenus((c) => (!c[s] ? c : { ...c, [s]: { ...c[s], objets: c[s].objets.map((o) => { const a = m.apercu as Partial<Objet> & { titre?: string }; return o.url !== m.url ? o : { ...o, genre: a.genre || o.genre, image: a.image || "", date: a.date, site: a.site || o.site, texte: a.texte || "", nom: a.titre || o.nom }; }) } }));
      return false;
    }
    else if (m.kind === "ui_layout") {                    // outil « affichage » : Jarvis range ou ferme UN de ses panneaux
      const id = String(m.id || ""), cible = panelsRef.current.filter((p) => p.id === id);
      if (id === "tout" && (m.op === "ranger" || m.op === "fermer")) { if (m.op === "ranger") toutReplier(); else setPanels([]); return; }
      if (id === "notes" && m.op !== "rouvrir") { setNotesOuvertes(false); return; }
      if (m.op === "rouvrir" || m.op === "devant") {   // « reviens sur… » : à l'écran, elle passe devant ; rangée, elle en revient
        const g = fondRef.current.find((x) => x.key === id || x.panels.some((p) => p.id === id));
        if (!cible.length) { if (g || id === "notes") auPremierPlan(g?.key || id); return true; }
        if (m.op === "rouvrir") { ordonner(id, "devant"); return true; }
      }                         // une icône de la barre revient à l'écran
      if (!cible.length) {
        if (m.op === "fermer") setFond((f) => f.filter((g) => g.key !== id));     // une icône fermée pour de bon
        return;
      }
      if (m.op === "defiler") {   // outil « affichage defiler » : sans souris, la zone qui défile de CETTE fenêtre
        const z = zoneDefilante(id);
        if (!z) return;
        const s = String(m.sens || "bas"), page = z.clientHeight * 0.9, cran = Math.max(120, z.clientHeight / 3);
        if (s === "debut") z.scrollTo({ top: 0, behavior: "smooth" });
        else if (s === "fin") z.scrollTo({ top: z.scrollHeight, behavior: "smooth" });
        else z.scrollBy({ top: (s.startsWith("page") ? page : cran) * (s.endsWith("haut") ? -1 : 1) * Math.max(1, Number(m.fois) || 1), behavior: "smooth" });
        return;
      }
      if (["agrandir", "reduire", "devant", "derriere", "replier", "deplier", "poser"].includes(String(m.op))) {
        ordonner(id, String(m.op), String(m.ou || ""));   // même panneau, même place dans l'arbre : la vidéo continue
        return m.op !== "reduire" && m.op !== "derriere" && m.op !== "replier";
      }
      if (m.op === "ranger") versFond(cible);
      setPanels((ps) => ps.filter((p) => p.id !== id));
    }      // « montre le chantier » : il revient devant
    else {
      const sc = buildScene(m);
      // Scène composée ou VIDÉO (YouTube, Plex, caméra…) : elle reste — l'effacement des 25 s la coupait.
      if (sc) keepRef.current = m.kind === "display" || ["youtube", "plex", "camera", "flights", "monde", "artefact"].includes(String(m.kind));
      // Mise à jour d'un terminal : seulement s'il est encore à l'écran (on est peut-être passé à la suite).
      if (sc && (m.kind === "terminal" || m.kind === "workflow" || m.kind === "launch_board")) {
        const live = m.kind === "workflow" || m.kind === "launch_board";   // chantier, lancement : la fenêtre reste
        const id = sc.panels[0].id, ids = new Set(sc.panels.map((p) => p.id));
        if (live) workRef.current = m.done ? null : id;
        if (m.kind === "workflow") {
          setWork(m.done ? null : m);
          if (!m.start && !m.done && fondRef.current.some((g) => g.key === "chantier")) {
            // Le chantier est au fond (une autre scène a l'écran) : il avance dans sa carte, sans rien écraser.
            setFond((f) => f.map((g) => (g.key !== "chantier" ? g : { ...g, panels: g.panels.map((p) => sc.panels.find((q) => q.id === p.id) || p) })));
            return;
          }
          if (m.start || m.done) {
            // Événement du chantier (démarrage, fin annoncée par Jarvis) : il PASSE DEVANT, la scène en cours va au fond.
            setFond((f) => f.filter((g) => g.key !== "chantier"));
            termRef.current = id; setTheme(sc.theme); poser(sc.panels, sc.theme);
            return;
          }
        }
        if (m.start) {
          termRef.current = id; setTheme(sc.theme);
          // chantier : nouvelle scène ; terminal (déploiement) : s'ajoute à la scène en cours (ex. marchés)
          poser(sc.panels, sc.theme);
          return;
        }
        if (termRef.current !== id && !live) return;   // terminal : on est passé à la suite, il continue sans fenêtre
        if (termRef.current !== id) { termRef.current = id; setTheme(sc.theme); }   // chantier : il revient à l'écran
        if (m.done) setTheme(sc.theme);
        if (m.kind === "launch_board") { setTheme(sc.theme); poser(sc.panels, sc.theme); return; }   // la scène entière suit (fenêtres ajoutées)
        setPanels((ps) => { const out = ps.map((p) => ids.has(p.id) ? { ...sc.panels.find((q) => q.id === p.id)!, scene: p.scene, zone: p.zone, grand: p.grand, plan: p.plan, replie: p.replie } : p);
          return out.some((p) => ids.has(p.id)) ? out : out.concat(sc.panels); });
      } else if (sc && m.kind === "password_prompt") {
        // La fenêtre de mot de passe s'ajoute à la scène en cours (elle ne la remplace pas) et se retire quand c'est fini.
        setPanels((ps) => ps.filter((p) => !p.id.startsWith("pw-")).concat(sc.panels));
      } else if (sc && m.kind === "camera_live" && m.done) {
        // Caméra éteinte : le dernier cadre ne reste pas figé à l'écran — la fenêtre se ferme après un instant.
        setTheme({ ...sc.theme, subtitle: sc.theme.subtitle || req?.text }); poser(sc.panels, sc.theme);
        setTimeout(() => setPanels((ps) => ps.filter((p) => !p.id.startsWith("live-"))), 2500);
      } else if (sc && m.kind === "display" && m.mode === "add") {          // composants ajoutés à la scène en cours
        poser(sc.panels, sc.theme);
      } else if (sc && visiteRef.current && m.kind === "camera_live" && !m.face && !m.detail && !m.analyse && !m.scan && !m.inventaire
        && panelsRef.current.some((p) => p.id === "live-cam") && panelsRef.current.some((p) => p.zone === "R")) {
        // Présentation : l'image bouge toute seule ; un simple rafraîchissement n'efface pas la fiche affichée à côté.
      } else if (sc) {
        termRef.current = null;   // la nouvelle scène s'ajoute : les fenêtres déjà affichées restent
        setTheme({ ...sc.theme, subtitle: sc.theme.subtitle || "" }); poser(sc.panels, sc.theme);
      }
      return !!sc && !m.live && !SUIVIS.has(m.kind);
    }
  };

  // Outils : une puce dans le bandeau du thème ; le résultat d'un outil
  // sans scène dédiée devient une fenêtre de la scène.
  const [chips, setChips] = useState<{ id: number; tool: string; name: string; nodeKey: string; color: string; done: boolean }[]>([]);
  const seq = useRef(0), resAttente = useRef<(() => void) | null>(null), stRef = useRef(st); stRef.current = st;
  useEffect(() => {
    if (!live.tool) return;
    const { ids } = toolNodes(live.tool.name, live.tool.detail);
    const node = JARVIS_LIST.find((x) => x.key === ids[0]);
    if (!node) return;
    const moteur = (live.env?.moteur || "").trim();
    const label = ids[0] === "cerveau" && moteur
      ? moteur.replace(/^claude-api$/, "Claude").replace(/^grok$/i, "Grok").replace(/^mistral$/i, "Mistral").replace(/^claude$/i, "Claude")
      : node.name;
    setChips((cs) => [...cs, { id: ++seq.current, tool: live.tool!.name, name: label, nodeKey: node.key, color: node.color, done: false }].slice(-6));
  }, [live.tool, live.env?.moteur]);
  useEffect(() => {
    if (!live.result) return;
    const r = live.result;
    setChips((cs) => cs.map((c) => (c.tool === r.name && !c.done ? { ...c, done: true } : c)));
    if (visiteRef.current || SCENE_TOOLS.has(r.name.replace(/^mcp__\w+__/, ""))) return;   // présentation : pas de réponse brute à l'écran
    const { ids } = toolNodes(r.name, "");
    const node = JARVIS_LIST.find((x) => x.key === ids[0]);
    if (!node || !r.text.trim()) return;
    const moteur = (live.env?.moteur || "").trim();
    const titre = ids[0] === "cerveau" && moteur
      ? moteur.replace(/^claude-api$/, "Claude").replace(/^grok$/i, "Grok").replace(/^mistral$/i, "Mistral").replace(/^claude$/i, "Claude")
      : node.name;
    // Une seule réponse brute à la fois : la nouvelle prend la place de la précédente.
    const montrer = () => {
    if (vivante && !TELEPHONE && source(r.name).cle === "web") return;   // les pages contactées sont déjà là (Service.tsx)
    const sansRes = panelsRef.current.filter((x) => !x.id.startsWith("res-"));
    if (sansRes.length < panelsRef.current.length) setPanels(sansRes);
    poser([{ id: `res-${r.n}`, zone: "B", width: 440, color: node.color, title: vivante ? source(r.name).nom : titre, subtitle: JARVIS_INFO[node.key]?.role,
      body: <ResultWidget name={r.name} text={r.text} color={node.color} /> }]);
    };
    // En constellation, les réponses se lisent d'abord sous leur forme (Deploiement) : la fiche naît quand Jarvis répond, une seule, la dernière.
    if (vivante && !TELEPHONE && stRef.current === "thinking") resAttente.current = montrer; else montrer();
  }, [live.result]);
  useEffect(() => { if (st !== "thinking" && resAttente.current) { const f = resAttente.current; resAttente.current = null; f(); } }, [st]);
  // Sortie de l'interface (mot, raccourci, bouton) : la scène est vidée.
  useEffect(() => {
    // Sortie de l'interface : les fenêtres et les icônes RESTENT (on les retrouve à la réouverture) ; les vidéos, coupées
    // par la sortie, se ferment.
    const clear = () => { setPanels((ps) => ps.filter((p) => !estMedia(p))); setChips([]); setReq(null);
      if (!panelsRef.current.some((p) => !estMedia(p))) setTheme(null); termRef.current = null; };
    window.addEventListener("jarvis-close", clear);
    return () => window.removeEventListener("jarvis-close", clear);
  }, []);

  panelsRef.current = panels;
  fondRef.current = fond;
  themeRef.current = theme;
  // État RÉEL de l'interface, envoyé au Core à chaque changement (outil affichage) : ce qui est à l'écran, pas ce que
  // les outils ont demandé. Une fenêtre qui disparaît s'y voit (le Core la note « fermée »).
  const nes = useRef(new Map<string, number>());
  // Un défilement (molette, Jarvis) relance l'envoi de l'état : Jarvis sait où il en est dans la liste.
  const [defile, setDefile] = useState(0);
  useEffect(() => {
    let t: ReturnType<typeof setTimeout> | undefined;
    const sur = () => { clearTimeout(t); t = setTimeout(() => setDefile((x) => x + 1), 400); };
    document.addEventListener("scroll", sur, true); window.addEventListener("jarvis-scene-posee", sur);   // une fiche glissée, une page tournée
    return () => { document.removeEventListener("scroll", sur, true); window.removeEventListener("jarvis-scene-posee", sur); clearTimeout(t); };
  }, []);
  // L'état du panneau Paramètres, pour l'outil « parametres » (etat).
  const [paramEtat, setParamEtat] = useState<Record<string, unknown>>({ ouvert: false });
  useEffect(() => {
    const f = (e: Event) => setParamEtat((p) => ({ ...p, ...(e as CustomEvent).detail }));
    window.addEventListener("jarvis-parametres-etat", f);
    return () => window.removeEventListener("jarvis-parametres-etat", f);
  }, []);
  useEffect(() => {
    const t = setTimeout(() => {
      const now = Date.now();
      for (const p of panels) if (!nes.current.has(p.id)) nes.current.set(p.id, now);
      for (const id of [...nes.current.keys()]) if (!panels.some((p) => p.id === id)) nes.current.delete(id);
      const lecture = (id: string) => {
        const el = document.querySelector(`[data-panel="${CSS.escape(id)}"]`);
        const v = el?.querySelector("video, audio") as HTMLMediaElement | null;
        if (v) return !v.paused && !v.ended;
        const yt = el?.querySelector("[data-yt-etat]")?.getAttribute("data-yt-etat");   // YouTube : état donné par son API
        if (yt) return yt === "lecture" ? true : yt === "attente" ? null : false;
        return el?.querySelector("iframe") ? null : undefined;
      };
      const etat = {
        fenetres: panels.map((p) => ({ id: p.id, type: typeDe(p), titre: p.title || "", sous_titre: p.subtitle || "", zone: p.zone, ...situation(p.id),
          lecture: estMedia(p) ? lecture(p.id) ?? null : undefined, defilement: defilement(p.id), age_s: Math.round((now - (nes.current.get(p.id) || now)) / 1000) })),
        rangees: [...fond.map((g) => ({ cle: g.key, titre: g.titre, fenetres: g.panels.length, ids: g.panels.map((p) => p.id) })),
          ...(notes?.stack.length ? [{ cle: "notes", titre: "Notes Obsidian", fenetres: notes.stack.length }] : [])],
        orbe: document.querySelector("[data-orbe-boite][data-basse]") ? "en bas, petite" : "au centre",
        titre: theme?.title || "", saisie: chat, parametres: paramEtat, maison: maisonEtat,
        // Secondes avant que la DERNIÈRE fenêtre de la scène apparaisse (21/11) : la visite guidée attend ce délai avant
        // l'étape suivante, sinon la voix finissait et la scène était effacée avant d'avoir tout montré.
        revelation_s: Math.max(0, ...panels.map((p) => ((p.delay ?? 0) - (now - (nes.current.get(p.id) || now))) / 1000)),
      };
      (window as any).webkit?.messageHandlers?.jarvis?.postMessage("etat:" + JSON.stringify(etat));
    }, 400);
    return () => clearTimeout(t);
  }, [panels, fond, notes, chat, theme?.title, defile, paramEtat, maisonEtat]);
  // La scène par-dessus est refermée et Jarvis a fini de répondre (écran vide) : le chantier en cours reprend sa place.
  useEffect(() => {
    if (vue !== "jarvis" || st !== "idle" || panels.length || !work || work.done || !fond.some((g) => g.key === "chantier")) return;
    const t = setTimeout(() => auPremierPlan("chantier"), 2500);
    return () => clearTimeout(t);
  }, [vue, st, panels.length, work, fond]);

  // Les icônes ne disparaissent plus d'elles-mêmes (12/10) : on les rouvre ou on les ferme (✕), soi-même ou par Jarvis.

  // Des fenêtres à l'écran (quiz, fiche, vidéo…) ou la fenêtre d'écriture : l'interface reste affichée.
  useEffect(() => {
    const tell = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);
    tell(panels.length || chat || pleinEcran ? "hold" : "release");
  }, [panels.length > 0, chat, pleinEcran]);

  // Tout s'efface 25 s après la fin de la conversation — sauf avec un personnage
  // (révision en cours : le quiz reste le temps qu'il faut).
  useEffect(() => {
    if (st !== "idle" || amb.persona) return;
    if (workRef.current || keepRef.current) return;   // un chantier tourne, ou une scène composée : elle reste
    // Une vidéo qui joue n'est jamais effacée ici (la météo demandée pendant la lecture s'efface, la vidéo reste).
    // Les fenêtres restent (12/10) : seules la bulle de la demande et les puces d'outils s'effacent.
    const t = setTimeout(() => { setChips([]); setReq(null); }, 25000);
    const t2 = setTimeout(() => setAmb((a) => (a.persona ? a : { query: "", color: "", persona: "", cle: "" })), 60000);
    return () => { clearTimeout(t); clearTimeout(t2); };
  }, [st, amb.persona]);

  // Fenêtres d'applications DANS l'interface (Netflix & co, et toute appli que Jarvis y pose) : chaque cadre [data-trou=clé]
  // est découpé dans l'interface (clip-path) et sa place est envoyée à la surcouche (« trou:clé:x,y,l,h,largeur_page »),
  // qui y pose la vraie fenêtre et y laisse passer les clics. clé = « streaming » (Chromium Widevine) ou l'adresse
  // Hyprland de la fenêtre de l'appli. Une place n'est envoyée qu'une fois stable (panneau entré ou agrandi) ; un cadre
  // disparu envoie « trou:clé:off » (streaming : fenêtre fermée ; appli : rendue au bureau). Pendant une vue plein écran,
  // la vraie fenêtre attend hors de l'écran (place à x = -6000) : sans quoi elle resterait posée devant la vue.
  const [trous, setTrous] = useState<Record<string, [number, number, number, number]>>({});
  const aTrou = panels.some((p) => p.id === "md-streaming" || p.id.startsWith("md-appli-"));
  useEffect(() => {
    const tell = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);
    const envoyes: Record<string, string> = {}, avant: Record<string, string> = {}, lieu: Record<string, string> = {}, tailles: Record<string, number[]> = {};
    // La surcouche signale une appli qui refuse d'être plus petite : le cadre prend ses proportions réelles.
    (window as any).__jarvisTrouFormat = (cle: string, l: number, h: number) => {
      const el = document.querySelector<HTMLElement>(`[data-trou="${CSS.escape(cle)}"]`);
      if (el && l > 0 && h > 0) el.style.aspectRatio = `${l} / ${h}`;
    };
    const toutFermer = () => setTrous((t) => { Object.keys(t).forEach((c) => tell(`trou:${c}:off`)); return {}; });
    if (!aTrou) { toutFermer(); return; }
    const i = setInterval(() => {
      const vus = new Set<string>();
      document.querySelectorAll<HTMLElement>("[data-trou]").forEach((el) => {
        const cle = el.dataset.trou || "";
        if (!cle) return;
        vus.add(cle);
        // La vraie fenêtre est peinte PAR-DESSUS tout ce qui est découpé : si sa fiche est repliée, en retrait ou sous une autre (22/12),
        // elle attend hors de l'écran, à sa dernière taille ; en mouvement dans la constellation aussi, le temps que la fiche se pose.
        const r = el.getBoundingClientRect(), carte = el.closest<HTMLElement>("[data-panel]"), z = Number(carte?.style.zIndex) || 0, n = Object.values(tailles[cle] || {});
        const dessous = !!carte && (carte.dataset.plan === "derriere" || !!carte.dataset.replie || [...document.querySelectorAll<HTMLElement>("[data-panel]:not([data-cachee])")].some((o) => { if (o === carte || Number(o.style.zIndex) <= z) return false; const q = o.getBoundingClientRect(); return q.left < r.right && q.right > r.left && q.top < r.bottom && q.bottom > r.top; }));
        const gare = vueRef.current !== "jarvis" || !!mondeRef.current || dessous, grande = r.width > 40 && r.height > 40, ici = [r.left, r.top, r.width, r.height].map(Math.round).join(","), bouge = !!carte?.classList.contains("co-carte") && !!envoyes[cle] && !gare && lieu[cle] !== undefined && lieu[cle] !== ici;
        lieu[cle] = ici; if (grande && !dessous) tailles[cle] = [Math.round(r.width), Math.round(r.height)];
        const v = (gare || bouge ? [-6000, r.top, ...(n.length && dessous ? n : [r.width, r.height])] : [r.left, r.top, r.width, r.height]).map(Math.round) as [number, number, number, number];
        el.toggleAttribute("data-gare", gare || bouge); const k = v.join(","); if (bouge) avant[cle] = k;   // elle part tout de suite, elle revient une fois posée
        // La largeur de la page part avec la place : la surcouche convertit en pixels d'écran (la page peut être zoomée).
        if (k === avant[cle] && k !== envoyes[cle] && v[2] > 40 && v[3] > 40) {
          envoyes[cle] = k;
          setTrous((t) => ({ ...t, [cle]: v }));
          tell(`trou:${cle}:${k},${innerWidth}`);
        }
        avant[cle] = k;
      });
      Object.keys(envoyes).forEach((cle) => {
        if (vus.has(cle)) return;
        delete envoyes[cle]; delete avant[cle]; delete lieu[cle]; delete tailles[cle];
        setTrous((t) => { const n = { ...t }; delete n[cle]; return n; });
        tell(`trou:${cle}:off`);
      });
    }, 250);
    return () => { clearInterval(i); };
  }, [aTrou]);
  // Lot 2 (19/12) : une appli posée dans un panneau s'est fermée d'elle-même (la surcouche suit Hyprland) — son panneau
  // se ferme comme avec ✕, au lieu de rester vide. Le panneau est retrouvé par son cadre [data-trou=adresse].
  useEffect(() => {
    const f = (e: Event) => {
      const d = (e as CustomEvent).detail as { adresse?: string; evt?: string } | null;
      if (!d || d.evt !== "fermee" || !d.adresse) return;
      const id = document.querySelector<HTMLElement>(`[data-trou="${CSS.escape(d.adresse)}"]`)?.closest<HTMLElement>("[data-panel]")?.dataset.panel;
      if (id) setPanels((ps) => ps.filter((p) => p.id !== id));
    };
    window.addEventListener("jarvis-fenetre-native", f);
    return () => window.removeEventListener("jarvis-fenetre-native", f);
  }, []);
  const rects = vue === "jarvis" ? Object.values(trous) : [];
  const decoupe = rects.length ? `path(evenodd, "M0 0H${innerWidth}V${innerHeight}H0Z ${rects.map((t) => `M${t[0]} ${t[1]}h${t[2]}v${t[3]}h${-t[2]}Z`).join(" ")}")` : undefined;

  const sc = STATE_COLOR[st];
  const busy = panels.length > 0, vus = effectives(panels, vivante ? seuilLarge.current : 1e9);
  // ── Les mondes (22/12) : une source prend la place de l'orbe et montre ce qu'elle contient. ──
  const [monde, setMonde] = useState<string | null>(null), [affiche, setAffiche] = useState<string | null>(null), [contenus, setContenus] = useState<Record<string, ContenuMonde>>({}), [recentes, setRecentes] = useState<string[]>([]);
  // Le déroulé d'une demande (Service.tsx) : la famille consultée est au centre, avec sa timeline, ses fenêtres et son résumé.
  const [trace, setTrace] = useState<Trace | null>(null), appelTrace = useRef(0);
  const mondeRef = useRef(monde); mondeRef.current = monde; 
  const ouvrirMonde = useCallback((cle: string | null) => { if (cle === "parametres") { window.dispatchEvent(new Event("jarvis-parametres")); setMonde(null); return; } setMonde(cle); setTrace(null); if (cle) setChat(false); }, []);   // la place est au monde : le chat se range
  const rang = useMemo(() => [...new Set(["maison", "web", ...recentes])].filter((c) => c !== monde).slice(0, 6), [recentes, monde]);
  const demander = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(`graphe:monde ${m}`);
  // Les cartes du monde quitté rentrent d'abord dans leur forme ; celles du nouveau en sortiront.
  useEffect(() => { if (affiche === monde) return; const t = setTimeout(() => setAffiche(monde), affiche ? (aUneVue(affiche) ? 740 : SORTIE_MONDE) + (monde && !aUneVue(affiche) ? 700 : 0) : 0); return () => clearTimeout(t); }, [monde, affiche]);
  // Une famille se relit à chaque entrée : sa forme attend au centre, et s'ouvre quand le Core a répondu (components/familles). La maison se tient à jour.
  const [dedans, setDedans] = useState<string | null>(null);
  // Son visage, à la demande (components/visage) : `visage` ce qu'on veut, `monteV` tant qu'il est là, `presentV` quand il a pris la place de l'orbe.
  const [visage, setVisage] = useState(false), [monteV, setMonteV] = useState(false), [presentV, setPresentV] = useState(false), partiV = useCallback(() => { setMonteV(false); setVisage(false); setPresentV(false); }, []);
  useEffect(() => { if (visage) setMonteV(true); }, [visage]);
  useEffect(() => { const f = (e: Event) => setVisage(!!(e as CustomEvent).detail); window.addEventListener("jarvis-visage", f); return () => window.removeEventListener("jarvis-visage", f); }, []);
  useEffect(() => { setDedans(null); if (!aUneVue(monde) || monde === "web" || !monde) return; setContenus(({ [monde]: _, ...c }) => c); demander(monde); if (monde !== "maison") return; const i = setInterval(() => demander("maison"), 20000); return () => clearInterval(i); }, [monde]);
  const agirMonde = useCallback((a: string) => {
    const dire = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m), [quoi, reste] = [a.slice(0, a.indexOf(":")), a.slice(a.indexOf(":") + 1)];
    if (quoi === "vue") { setMonde(null); setVue(reste as Vue); } else if (quoi === "dire") { dire(`ask:${reste}`); ouvrirMonde(null); } else if (quoi === "url") dire(`graphe:monde ouvrir ${reste}`);
    else if (quoi === "maison") { setMonde(null); setVue("maison"); setMaisonCmd({ op: "appareil", id: reste, n: Date.now() + Math.random() } as unknown as CommandeMaison); }
  }, [ouvrirMonde]);
  useEffect(() => { if (!monde) return; const f = (e: KeyboardEvent) => { if (e.key === "Escape") setMonde((m) => (m === TOUT ? null : TOUT)); }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [monde]);
  // Les sons (sons.ts) : seulement en constellation ; le bouton les coupe, et c'est retenu.
  const [muet, setMuet] = useState(false), vueAvant = useRef(vue);
  useEffect(() => { setMuet(sonsCoupes()); if (new URLSearchParams(window.location.search).get("ws")) (window as any).__bandeSon = bandeSon; }, []);   // faux Core local : les films récupèrent leur bande-son
  useEffect(() => etatSons(vivante ? st : "listening"), [st, vivante]);
  useEffect(() => { const f = (e: MouseEvent) => { if (e.isTrusted && (e.target as HTMLElement).closest?.("button, [role=button], [role=tab]")) jouer("clic"); }; window.addEventListener("click", f, true); return () => window.removeEventListener("click", f, true); }, []);   // chaque bouton répond d'un petit son
  useEffect(() => { if (vueAvant.current !== vue) jouer("passage", { i: vue === "jarvis" ? 0 : 3 }); vueAvant.current = vue; }, [vue]);
  // Une demande : la première famille consultée prend la place de l'orbe ; quand elle a répondu, la suivante lui succède (jamais avant 2,6 s).
  useEffect(() => {
    const l = live.appels.filter(estService); if (!l.length || visiteRef.current || TELEPHONE) return;
    const actives = l.filter((a) => !a.rendu).map((a) => source(a.outil).cle), t = performance.now();
    if (appelTrace.current !== l[0].n) { appelTrace.current = l[0].n; faireLaPlace(new Set()); }   // ce qui était ouvert avant la demande se range en bas
    setMonde(null);
    setTrace((v) => { const suite = v && v.appels[0]?.n === live.appels[0].n; if (!suite) return { cle: source(l[0].outil).cle, question: req?.text || "", appels: live.appels, resume: "", depuis: t };
      return { ...v, appels: live.appels, ...(actives.length && !actives.includes(v.cle) && t - v.depuis > 2600 ? { cle: actives.at(-1)!, depuis: t } : {}) }; });
  }, [live.appels]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (req?.answer) setTrace((v) => (v ? { ...v, resume: req.answer, question: req.text || v.question } : v)); }, [req]);
  useEffect(() => { if (!trace) return; const f = (e: KeyboardEvent) => { if (e.key === "Escape") setTrace(null); }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [trace]);
  // Ce que Jarvis vient de consulter entre dans les mondes.
  const nAppels = useRef(0);
  useEffect(() => {
    const der = live.appels.at(-1); if (!der) { nAppels.current = 0; return; } const s = source(der.outil);
    if (!parCle(s.cle)) return;
    if (live.appels.length > nAppels.current) { setRecentes((r) => (r[0] === s.cle ? r : [s.cle, ...r.filter((x) => x !== s.cle)].slice(0, 8)));  }
    nAppels.current = live.appels.length;
    const l = pagesDe(live.appels);
    if (l.length) setContenus((c) => { const avant = new Map((c.web?.objets || []).map((o) => [o.url, o])); if (l.length === avant.size && l.every((x) => avant.has(x.url))) return c;
      l.forEach((x) => { if (!avant.has(x.url)) demander(`apercu ${x.url}`); });
      return { ...c, web: { objets: l.map((x) => avant.get(x.url) || { cle: x.url, genre: "page", nom: x.titre, url: x.url, site: x.url.replace(/^https:\/\/(www\.)?/, "").split("/")[0] }) } }; });
  }, [live.appels]);
  /** Une source sans lecture dédiée montre les dernières réponses reçues ; les sources privées renvoient à Jarvis. */
  const contenuDe = (cle: string): ContenuMonde => {
    const a = appels.filter((x) => source(x.outil).cle === cle && x.rendu && !x.prive), l = DISCRETS.has(cle) ? [] : a.flatMap((x) => extrait(x.texte)).slice(0, 8);
    return { objets: l.map((x, i) => ({ cle: `${i}`, genre: "texte", nom: x })), vide: `Demandez-moi ce que vous voulez voir dans « ${parCle(cle)?.nom || cle} ».` };
  };
  // Une nouvelle fiche (autre qu'une réponse brute) demande la place : on referme le monde.
  const fichesVues = useRef("");
  useEffect(() => { const ids = panels.filter((p) => !p.id.startsWith("res-") && !p.id.startsWith("h-")).map((p) => p.id), avant = fichesVues.current.split("|"); fichesVues.current = ids.join("|"); if (mondeRef.current && ids.some((i) => !avant.includes(i))) setMonde(null); }, [panels]);

  // Un outil qui compose sa propre fiche la montre lui-même : le déploiement n'en répète pas le contenu.
  const appels = useMemo(() => live.appels.map((a) => (SCENE_TOOLS.has(a.outil.replace(/^mcp__\w+?__/, "")) ? { ...a, prive: true } : a)), [live.appels]);
  // Maison et Paramètres en orbite (Orbitale.tsx) : ils prennent tout l'écran, avec leur propre orbe ; la Maison ne montre que la maison.
  const enOrbite = (vivante || DISTANT) && !TELEPHONE, maisonSeule = vueMaison && enOrbite, parametresLa = vivante && !TELEPHONE && !!paramEtat.ouvert;
  const enScene = vivante && !TELEPHONE && vue === "jarvis", enMonde = enScene && !!monde && !visite, service = enScene && !monde && !visite && !parametresLa && !vus.some((p) => p.grand) ? trace : null, cherche = enScene && (live.experts.length > 0 || (st !== "idle" && live.appels.some((a) => !a.rendu)));   // il consulte : les jauges s'effacent
  const centreS = placeService(geo.W, geo.H, k), rangService = useMemo(() => (trace ? [...new Set(trace.appels.filter(estService).map((a) => source(a.outil).cle))].filter((c) => c !== trace.cle).slice(0, 6) : []), [trace]);
  const pagesS: Objet[] = service?.cle === "web" ? pagesDe(service.appels).map((x) => contenus.web?.objets.find((o) => o.url === x.url) || { cle: x.url, genre: "page", nom: x.titre, url: x.url }) : [];
  // L'orbe en bas : la même, transformée d'un bloc (elle reste une sphère exacte) ; elle remonte quand la fiche large s'en va.
  const basse = vue === "jarvis" && !TELEPHONE && ((enMonde && monde !== TOUT) || !!service || vus.some((p) => p.grand)), echelle = basse ? 0.4 : 1, cyOrbe = basse ? geo.H - BARRE_BAS - 78 * k : cy;
  const descente: React.CSSProperties = { transform: `translate(-50%, -50%) translateY(${(cyOrbe - cy).toFixed(1)}px) scale(${echelle})`, transition: "transform 1.4s cubic-bezier(.35,.8,.25,1), box-shadow .4s" };

  return (
    <div data-vivante={vivante || undefined} style={{ position: "absolute", inset: 0, overflow: "hidden", userSelect: "none",
      background: "var(--jv-lumiere)", clipPath: decoupe, WebkitClipPath: decoupe }}>
      <I18n />
      {/* Fond uni (22/12, demande de samir) : plus d'image ni de halo derrière l'orbe et ses jauges. Les décors demandés passent devant. */}
      <AmbianceBg query={amb.query} color={amb.color} />
      <EdgeAurora state={st} energy={live.energy} />

      {!pleinEcran && !parametresLa && <>{/* en vue Maison ou Graphe, la vue prend la place de l'orbe et des jauges */}
      {/* jauges : s'effacent quand la scène a des fenêtres */}
      <div style={{ position: "absolute", inset: 0, opacity: basse || cherche || enMonde || !!service || monteV ? 0 : busy ? 0.12 : 1, transition: "opacity .7s", pointerEvents: "none" }}>
        <GaugeRing cx={cx} cy={cy} R={R} sys={live.sys} env={live.env} stateColor={sc} compact={TELEPHONE} />
      </div>

      {/* l'orbe */}
      <div data-orbe-boite="" data-basse={basse || undefined} className="jv-orbe" style={{ position: "absolute", left: cx, top: cy, width: 480 * k, height: 480 * k, ...descente, zIndex: 2, pointerEvents: "none" }}>
        <div style={{ position: "absolute", inset: 0, opacity: presentV ? 0 : 1, transition: `opacity ${presentV ? 0.28 : 0.4}s` }}><JarvisOrb analyser={live.analyser} etat={live.state} background="transparent"
          tempo={st === "idle" ? 1.0 : st === "thinking" ? 1.3 : 1.15} sensitivity={1.15} /></div>
        {monteV && <Visage voulu={visage} etat={live.state} niveau={live.level} bouche={live.bouche} taille={940 * k} rayon={160 * k} onPresent={setPresentV} onParti={partiV} />}
      </div>

      {/* UN CLIC sur l'orbe : ouvre / ferme la fenêtre « Écrire à Jarvis » ; s'il parle ou réfléchit, il s'arrête aussi
          (et la fenêtre s'ouvre pour lui écrire la suite) */}
      <div role="button" aria-label={enMonde || (service && st === "idle") ? "Revenir à Jarvis" : "Écrire à Jarvis / stop"} onClick={() => {
          // Le chat ne s'ouvre que si on le demande : un clic sur l'orbe de l'accueil. Dans un monde, l'orbe ramène, sans l'interrompre.
          if (enMonde) { ouvrirMonde(monde === TOUT ? null : TOUT); return; }
          const busyNow = st === "speaking" || st === "thinking" || st === "listening";
          if (service && !busyNow) { setTrace(null); return; }
          if (busyNow) (window as any).webkit?.messageHandlers?.jarvis?.postMessage("orb");
          setChat((c) => busyNow ? true : !c);
          setFlash(true); setTimeout(() => setFlash(false), 600);
        }}
        style={{ position: "absolute", left: cx, top: cy, width: 330 * k, height: 330 * k, zIndex: 30,
          borderRadius: "50%", cursor: "pointer", pointerEvents: "auto",
          boxShadow: flash ? `0 0 0 6px ${CYAN}, 0 0 60px ${CYAN}` : "none", ...descente }} className="jv-orbe" />
      </>}

      {/* état, sous l'orbe dans l'anneau (pas en vue Maison : l'orbe n'y est pas) */}
      <div style={{ display: pleinEcran ? "none" : undefined, position: "absolute", left: cx, top: cy + R - 52 * k, transform: "translateX(-50%)", zIndex: 3,
        fontFamily: "ui-monospace, monospace", fontSize: 11, letterSpacing: "0.45em", color: lisible(sc), textShadow: `0 0 12px ${sc}`,
        opacity: basse ? 0 : 1, transition: "color .6s, opacity .4s", whiteSpace: "nowrap" }}>{STATE_LABEL[st]}</div>

      {/* coin haut gauche : identité, heure, météo */}
      <div style={{ position: "absolute", zIndex: 5, fontFamily: "ui-monospace, monospace",
        top: 30, left: TELEPHONE ? 20 : 38 }}>
        <div style={{ display: maisonSeule ? "none" : undefined, fontSize: 14, letterSpacing: "0.7em", color: amb.color || CYAN, textShadow: `0 0 16px ${amb.color || CYAN}`, transition: "color 1s" }}>
          J.A.R.V.I.S{amb.persona && <span style={{ letterSpacing: "0.2em", marginLeft: 6, opacity: 0.85 }}>· {amb.persona.toUpperCase()}</span>}</div>
        {now && <div style={{ fontSize: 34, fontWeight: 200, color: "#f0ede8", marginTop: 10, fontFamily: "system-ui, sans-serif" }}>
          {now.toLocaleTimeString(loc(), { hour: "2-digit", minute: "2-digit" })}</div>}
        {now && <div style={{ fontSize: 10.5, letterSpacing: "0.22em", color: "rgba(240,237,232,0.8)", textTransform: "uppercase", marginTop: 4 }}>
          {now.toLocaleDateString(loc(), { weekday: "long", day: "numeric", month: "long" })}
          {wx && <span style={{ color: CYAN, marginLeft: 12 }}>{Math.round(wx.t)}°C · {wx.city}</span>}</div>}
      </div>

      {/* coin haut droit : la maison */}
      {live.env && !maisonSeule && (
        <div style={{ position: "absolute", zIndex: 5, display: "flex", fontFamily: "ui-monospace, monospace", color: "rgba(230,243,250,.84)",
          ...(TELEPHONE ? { left: 12, right: 12, bottom: 22, gap: "4px 12px", visibility: chat || vueMaison ? "hidden" as const : undefined, flexWrap: "wrap" as const, justifyContent: "center", fontSize: 9, letterSpacing: "0.14em" }
            : { top: 34, right: 40, gap: 18, fontSize: 10, letterSpacing: "0.2em" }) }}>
          {([["PLEX", live.env.plex], ["MAISON", live.env.ha], ["SERVEUR", live.env.server?.power === "On"]] as [string, boolean | undefined][])
            .map(([l, ok]) => <span key={l} style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
              <span style={{ width: 7, height: 7, borderRadius: "50%", background: ok ? "#34d399" : ok === false ? "#f43f5e" : "#546a7d", boxShadow: ok ? "0 0 8px #34d399" : "none" }} />{l}</span>)}
          {live.env.devices ? <span>{live.env.devices} APPAREILS</span> : null}
          {live.env.planes != null ? <span>{live.env.planes} AVIONS</span> : null}
          <span title={voiceTitle(live.env.voice)}>VOIX {fmtVoice(live.env.voice)}</span>
        </div>
      )}

      {/* le thème, annoncé en haut */}
      {(theme?.title || visite || (chips.length > 0 && !enScene)) && !enMonde && !service && !pleinEcran && (
        <div key={theme?.title || "puces"} style={{ position: "absolute", top: 26 * k, left: "50%", transform: "translateX(-50%)", zIndex: 20, textAlign: "center",
          maxWidth: TELEPHONE ? "92vw" : "32vw", pointerEvents: "none", animation: "thIn .8s cubic-bezier(.2,.9,.3,1) both" }}>
          {/* une seule ligne, coupée au besoin : le titre ne déborde jamais sur la barre d'état à droite */}
          {theme?.title && <div style={{ fontSize: 19 * Math.max(.85, k), fontWeight: 300, letterSpacing: "0.22em", textTransform: "uppercase", color: "#f0ede8",
            whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis",
            textShadow: `0 0 24px ${theme.color}, 0 0 60px ${theme.color}66` }}>{theme.title}</div>}
          <div style={{ height: 1, margin: "8px auto", width: theme?.title ? "70%" : "40%", background: `linear-gradient(90deg, transparent, ${theme?.color || CYAN}, transparent)` }} />
          <div style={{ fontSize: 13, color: "rgba(230,243,250,.84)", letterSpacing: "0.04em", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
            {visite ? [`${visite.n} / ${visite.total}`, theme?.subtitle].filter(Boolean).join(" · ") : theme?.subtitle}</div>
          {chips.length > 0 && !visite && !enScene && <div style={{ display: "flex", gap: 8, justifyContent: "center", marginTop: 8 }}>
            {chips.map((c) => { const Icon = ICON[c.nodeKey] ?? Brain; return (
              <span key={c.id} style={{ display: "inline-flex", alignItems: "center", gap: 5, padding: "3px 9px", borderRadius: 12, fontSize: 9.5,
                fontFamily: "ui-monospace, monospace", letterSpacing: ".14em", color: c.color, border: `1px solid ${c.color}55`, background: `${c.color}12`,
                animation: c.done ? "none" : "hoPulse 1s infinite" }}><Icon size={11} /> {c.name.toUpperCase()} {c.done ? "✓" : ""}</span>); })}
          </div>}
        </div>
      )}

      {/* la conversation en sous-titres : la demande puis la réponse, au même endroit (téléphone : tout est dans le chat) */}
      {!TELEPHONE && !chat && !(vue === "check" && eclat) && !(service && (req?.text ?? service.question) === service.question) && (
        <Paroles qui={heard?.who || ""} demande={heard?.text || ""} reponse={req?.answer || ""} etat={st} largeur={enMonde ? Math.min(2 * demiSaisie, 540 * k) : 2 * demiSaisie} fond={vue !== "jarvis"} ecart={basse && !enMonde ? 105 * k : 0}
          place={enMonde ? { top: Math.max(104, 108 * k) } : basse ? { top: cyOrbe } : vue === "jarvis" ? { top: cy + R + 70 * k } : { bottom: vue === "graphe" ? 130 : vue === "check" ? 24 : 40 }} />
      )}

      {/* Prompt pour Claude Code : fenêtre Obsidian orange, à droite sous « BUREAU », toujours au premier plan */}
      {cprompt && (() => {
        const OR = "#fb923c", pw = Math.min(460 * Math.max(.85, k), geo.W * 0.3);
        return (
          <div style={{ position: "absolute", right: 40, top: 118, width: pw, maxHeight: Math.max(220, geo.H - 118 - 40), zIndex: 90,
            display: "flex", flexDirection: "column", pointerEvents: "auto",
            background: "linear-gradient(160deg, rgba(251,146,60,.16), rgba(6,10,22,.92) 45%)", border: "1px solid rgba(251,146,60,.55)",
            boxShadow: "0 0 38px rgba(251,146,60,.25)", backdropFilter: "blur(20px) saturate(170%)", WebkitBackdropFilter: "blur(20px) saturate(170%)",
            padding: "8px 14px 12px", animation: "hoIn .6s", fontFamily: "system-ui, sans-serif", color: "#e6f3fa" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontFamily: "ui-monospace, monospace", fontSize: 10, letterSpacing: ".18em", color: OR, whiteSpace: "nowrap" }}>
              <NotebookPen size={13} style={{ flex: "none" }} /> OBSIDIAN · PROMPT CLAUDE CODE
              <span style={{ marginLeft: "auto", display: "inline-flex", gap: 6, flex: "none" }}>
                <button onClick={() => { navigator.clipboard?.writeText(cprompt.text).then(() => setCpCopied(true)).catch(() => {}); }}
                  style={{ cursor: "pointer", fontFamily: "inherit", fontSize: 9.5, letterSpacing: ".14em", color: OR, background: "transparent",
                    border: `1px solid ${OR}66`, padding: "2px 8px" }}>{cpCopied ? "COPIÉ ✓" : "COPIER"}</button>
                <button onClick={() => setCprompt(null)} title="Fermer"
                  style={{ cursor: "pointer", fontFamily: "inherit", fontSize: 10, color: "#e6f3fa", background: "transparent", border: "1px solid rgba(255,255,255,.25)", padding: "2px 7px" }}>✕</button>
              </span></div>
            <div style={{ fontSize: 13.5, fontWeight: 500, margin: "6px 0 2px" }}>{cprompt.title}</div>
            <div style={{ fontSize: 9.5, color: "rgba(230,243,250,.74)", marginBottom: 8 }}>
              {cprompt.file ? `${cprompt.file}.md` : ""}{cprompt.copied ? `${cprompt.file ? " · " : ""}copié dans le presse-papiers` : ""}</div>
            <div style={{ overflowY: "auto", minHeight: 0, flex: "1 1 auto", whiteSpace: "pre-wrap", fontFamily: "ui-monospace, monospace", fontSize: 12,
              lineHeight: 1.5, color: "rgba(230,243,250,.9)", userSelect: "text", borderTop: `1px solid ${OR}33`, paddingTop: 8 }}>{cprompt.text}</div>
          </div>);
      })()}

      {/* Barre du bas : scènes repliées, notes, « tout replier » (téléphone : sous les boutons, la conversation est en bas). */}
      {vue === "jarvis" && <Dock groupes={fond} work={work} onOpen={rouvrir} onFermer={(key) => setFond((f) => f.filter((g) => g.key !== key))}
        notes={notes} notesOuvertes={notesOuvertes} onNotes={setNotesOuvertes} nbFenetres={visite ? 0 : panels.length} onToutReplier={toutReplier}
        style={TELEPHONE ? { bottom: "auto", top: 200, maxWidth: "96vw", overflowX: "auto" } : undefined} />}
      {/* En haut à droite : les bureaux 1 à 5 puis la sortie vers le bureau Omarchy (aussi « ferme l'interface » ou F12). */}
      <div style={{ position: "absolute", zIndex: 60, display: "flex", alignItems: "center", gap: 8,
        ...(TELEPHONE ? { top: 158, left: 0, right: 0, justifyContent: "center" } : { top: 62, right: 40 }) }}>
        {!DISTANT && !maisonSeule && <Bureaux />}{/* la tablette n'a pas de bureaux Omarchy : ni icônes de bureaux ni retour au bureau */}
        {!maisonSeule && <BoutonParametres orbe={vivante && !TELEPHONE ? <JarvisOrb analyser={live.analyser} etat={live.state} background="transparent" tempo={st === "idle" ? 1.0 : 1.3} sensitivity={1.15} /> : undefined} />}
        <button onClick={() => setVue((v) => (v === "maison" ? "jarvis" : "maison"))} style={pastille(vueMaison ? CYAN : "#ffffff")}
          title={vueMaison ? "Revenir à Jarvis" : "La maison : tous les composants de Home Assistant"}>
          {vueMaison ? "◉ JARVIS" : "⌂ MAISON"}</button>
        {/* au PC seulement, pour le propriétaire (le Core le vérifie) */}
        {vivante && !TELEPHONE && !visite && !maisonSeule && <button data-explorer="" aria-pressed={enMonde} onClick={() => { if (enMonde) { ouvrirMonde(null); return; } setVue("jarvis"); ouvrirMonde(TOUT); }} style={pastille(enMonde ? CYAN : "#ffffff")} title={enMonde ? "Revenir à Jarvis" : "Tout ce que Jarvis connaît : la maison, l'agenda, le web… (« affiche ta constellation »)"}>✦ CONSTELLATION</button>}
        {BANC && enScene && !visite && <button data-visage-bouton="" aria-pressed={visage} onClick={() => setVisage((v) => !v)} style={pastille(visage ? CYAN : "#ffffff")} title={visage ? "Revenir à l'orbe" : "Montrer son visage"}>◉ VISAGE</button>}
        {enScene && !DISTANT && <button data-sons="" aria-pressed={!muet} aria-label={muet ? "Remettre les sons" : "Couper les sons"} onClick={() => { couperSons(!muet); setMuet(!muet); }} style={pastille(muet ? "#ffffff" : CYAN)} title={muet ? "Remettre les sons" : "Couper les sons"}>{muet ? "♪ COUPÉ" : "♪"}</button>}
        {BANC && !DISTANT && vue === "jarvis" && <button data-essai="" aria-pressed={vivante} onClick={essayer} style={pastille(vivante ? CYAN : "#ffffff")} title={vivante ? "Revenir à l'interface habituelle" : "Essayer l'interface en constellation"}>✦ ESSAI</button>}
        {!DISTANT && !maisonSeule && <button data-observatoire-ouvrir="" onClick={() => setVue((v) => (estObservatoire(v) ? "jarvis" : derniereVue.current))} style={pastille(estObservatoire(vue) ? CYAN : "#ffffff")}
          title={estObservatoire(vue) ? "Revenir à Jarvis" : "L'Observatoire : les liens, le check système et la veille"}>
          {estObservatoire(vue) ? "◉ JARVIS" : `◎ ${OBSERVATOIRE}`}</button>}
        {DISTANT && (window as any).JarvisApp && <button onClick={() => (window as any).JarvisApp.reduire()}
          title="Revenir à l'écran de la tablette (Jarvis reste à l'écoute)"
          style={{ display: "inline-flex", alignItems: "center", gap: 8,
            padding: "7px 14px", borderRadius: 18, cursor: "pointer", fontFamily: "ui-monospace, monospace", fontSize: 11,
            letterSpacing: ".18em", color: "#e6f3fa", background: "rgba(6,10,22,.75)", border: "1px solid rgba(255,255,255,.25)",
            backdropFilter: "blur(12px) saturate(170%)", WebkitBackdropFilter: "blur(12px) saturate(170%)" }}>{TELEPHONE ? "✕ RÉDUIRE" : "✕ TABLETTE"}</button>}
        {!DISTANT && <button onClick={() => (window as any).webkit?.messageHandlers?.jarvis?.postMessage("close")}
          title="Retour au bureau (F12 ou « ferme l'interface »)" style={pastille("#ffffff")}>✕ BUREAU</button>}
      </div>

      {estObservatoire(vue) && !DISTANT && <Observatoire vue={vue} alertes={veille?.compteurs.ouvertes || 0} onVue={setVue} />}
      {vue === "check" && <Roue messages={controle} analyser={live.analyser} etat={st} onEclat={setEclat} />}
      {vue === "graphe" && <GrapheVue etat={graphe} illustration={illustration} onJarvis={() => setVue("jarvis")}
        veille={veille ? veille.compteurs.ouvertes : null} onVeille={() => setVue("veille")}
        orbe={<JarvisOrb analyser={live.analyser} etat={live.state} background="transparent" tempo={st === "idle" ? 1.0 : 1.3} sensitivity={1.15} />} />}
      {/* l'orbe de veille remplace celle de Jarvis : pas de seconde orbe ici */}
      {vue === "veille" && <VeilleVue etat={veille} analyser={live.analyser} etatJarvis={live.state} />}
      {vueMaison && (
        <div style={{ display: "contents", colorScheme: "dark" }}>{/* barres de défilement sombres */}
          {enOrbite ? <MaisonScene onJarvis={() => setVue("jarvis")} commande={maisonCmd} onEtat={setMaisonEtat} orbe={<JarvisOrb analyser={live.analyser} etat={live.state} background="transparent" tempo={st === "idle" ? 1.0 : 1.3} sensitivity={1.15} />} />
          : <MaisonTablette etat={st} onJarvis={() => setVue("jarvis")} commande={maisonCmd} onEtat={setMaisonEtat}
            orbe={<JarvisOrb analyser={live.analyser} etat={live.state} background="transparent" tempo={st === "idle" ? 1.0 : 1.3} sensitivity={1.15} />} />}
        </div>
      )}
      {/* PC : une colonne du côté sans fenêtre, sous les boutons, sans toucher à l'anneau de l'orbe ; téléphone : en bas */}
      <PromptBox open={chat} onClose={() => setChat(false)} said={live.said} state={st} width={TELEPHONE ? 2 * demiSaisie : Math.min(460, Math.max(300, cx - protege - 60))}
        height={TELEPHONE ? Math.min(300, Math.max(200, geo.H * 0.36)) : geo.H - 124 - BARRE_BAS} bas={BARRE_BAS}
        cote={panels.some((p) => p.zone === "R") && !panels.some((p) => p.zone === "L") ? "gauche" : "droite"} />

      {!enScene && <ExpertsAuTravail experts={live.experts} />}
      {enScene && !visite && affiche && aUneVue(affiche) && <VueFamille key={affiche === "web" ? `web ${(contenus.web?.objets || []).map((o) => o.url).join(" ")}` : affiche} cle={affiche} nom={parCle(affiche)?.nom || affiche} contenu={affiche === "web" && live.appels.some((a) => !a.rendu && source(a.outil).cle === "web") && !contenus.web ? null : affiche === "web" ? { objets: contenus.web?.objets || [] } : contenus[affiche] ? contenus[affiche].vue || { objets: contenus[affiche].objets } : null} vif={{ sys: live.sys, experts: live.experts }} part={affiche !== monde}
        centre={{ x: cx, y: geo.H * 0.41 }} orbe={{ x: cx, y: cyOrbe }} W={geo.W} H={geo.H} onPret={setDedans} onAgir={agirMonde} />}
      {enScene && !visite && affiche && affiche !== TOUT && !aUneVue(affiche) && <Monde key={affiche} contenu={live.appels.some((a) => !a.rendu && source(a.outil).cle === affiche) && !contenus[affiche] ? null : contenus[affiche] || contenuDe(affiche)} couleur={GLACE} part={affiche !== monde} centre={{ x: cx, y: geo.H * 0.41, r: 162 * k }} W={geo.W} H={geo.H} k={k} haut={Math.max(122, 128 * k)}
        onObjet={(o: Objet) => { const a = o.action || ""; if (a.startsWith("vue:")) setVue(a.slice(4) as Vue); else if (a === "parametres") window.dispatchEvent(new Event("jarvis-parametres")); else if (a.startsWith("dire:")) { (window as any).webkit?.messageHandlers?.jarvis?.postMessage(`ask:${a.slice(5)}`); ouvrirMonde(null); } else if (o.url) (window as any).webkit?.messageHandlers?.jarvis?.postMessage(`graphe:monde ouvrir ${o.url}`); }} />}
      {enScene && !visite && !parametresLa && <Deploiement monde={service ? service.cle : monde} ouvert={dedans} rang={service ? rangService : rang} centre={service ? centreS : null} onMonde={(c) => (service && trace?.appels.some((a) => source(a.outil).cle === c) ? setTrace({ ...trace, cle: c, depuis: performance.now() }) : ouvrirMonde(c))} appels={appels} experts={live.experts} repos={st === "idle"} W={geo.W} H={geo.H} k={k} orbe={{ x: cx, y: cyOrbe, r: 160 * k * echelle }} />}
      {service && <><Service trace={service} infos={infosDe(service, pagesS, (a) => DISCRETS.has(source(a.outil).cle))} cherche={service.appels.some((a) => !a.rendu && source(a.outil).cle === service.cle)} W={geo.W} H={geo.H} k={k} bas={cyOrbe - 82 * k} onOuvrir={(u) => demander(`ouvrir ${u}`)} />
        {service.cle === "web" && !(vus.some((p) => p.zone === "R") && vus.some((p) => p.zone !== "R")) && <Monde seul={!vus.length ? null : vus.some((p) => p.zone === "R") ? "L" : "R"} contenu={pagesS.length ? { objets: pagesS } : null} couleur={GLACE} part={false} centre={centreS} W={geo.W} H={geo.H} k={k} haut={Math.max(122, 128 * k)} onObjet={(o) => o.url && demander(`ouvrir ${o.url}`)} />}</>}
      <PersonaEnScene cle={amb.cle} nom={amb.persona} couleur={amb.color} />

      {/* Cachées pendant une vue plein écran, jamais démontées : une vidéo continue, et tout est là au retour. */}
      {vue === "jarvis" && !TELEPHONE && !visite && <Timeline moments={moments} H={geo.H - 150 - BARRE_BAS - 20} ou={ouEst} onRevenir={(id) => { setMonde(null); revenir(id); }} />}
      <div style={{ display: "contents", visibility: vue === "jarvis" && !enMonde ? undefined : "hidden" }}>
      {(() => {
        const commun = { panels: vus, appel, W: geo.W, H: geo.H, cx, cy, k, orbR: protege, reserveBas: basse ? BARRE_BAS + 156 * k : BARRE_BAS, reserveBasL: amb.persona ? 216 : 0, onOrdre: ordonner,
          onFermer: (id: string) => setPanels((ps) => ps.filter((p) => p.id !== id)), onAgrandir: (id: string) => ordonner(id, vus.find((p) => p.id === id)?.grand ? "reduire" : "agrandir"),
          onRanger: (id: string) => { versFond(panelsRef.current.filter((p) => p.id === id)); setPanels((ps) => ps.filter((p) => p.id !== id)); } };
        return vivante && !TELEPHONE ? <Constellation R={R} orbe={service ? { y: centreS.y, e: 1 } : { y: cyOrbe, e: echelle }} centre={service ? centreS : null} {...commun} /> : <Stage {...commun} />;
      })()}
      </div>

      <style>{`
        @property --a { syntax: '<angle>'; inherits: false; initial-value: 0deg; }
        @keyframes hgSpin { to { transform: rotate(360deg) } }
        @keyframes hoIn { from { opacity: 0; filter: blur(6px); } }
        @keyframes hoPulse { 50% { opacity: .3 } }
        @keyframes hoBar { from { transform: translateX(-100%) } to { transform: translateX(250%) } }
        @keyframes rwIn { from { opacity: 0; transform: translateX(-6px) } }
        @keyframes thIn { from { opacity: 0; transform: translate(-50%, -14px); letter-spacing: .6em } }
        ${SCENE_CSS}
      `}</style>
    </div>
  );
}
