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
import { useEffect, useRef, useState } from "react";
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
import ExpertsAuTravail from "./ExpertsAuTravail";
import PersonaEnScene from "./PersonaEnScene";
import Stage, { enPages, seule, type PanelSpec } from "./Stage";
import { buildScene, SCENE_CSS, type Theme } from "./Scenes";
import Dock, { pastille, type Groupe, type NoteWin } from "./Dock";
import Bureaux from "./Bureaux";
import BoutonParametres from "@/components/parametres/BoutonParametres";
import AmbianceBg from "./AmbianceBg";
import I18n from "./I18n";
import type { Media } from "./useJarvisLive";
import type { Sys, Env } from "./SystemHud";
import { DISTANT, RELAIS, estTelephone, lireRelais } from "@/lib/api";
import type { EtatGraphe } from "@/components/graphe/types";
import MaisonTablette, { type CommandeMaison } from "@/components/maison/MaisonTablette";

const GrapheVue = dynamic(() => import("@/components/graphe/GrapheVue"), { ssr: false });
const JarvisOrb = dynamic(() => import("./JarvisOrb"), { ssr: false }) as unknown as React.ComponentType<{
  analyser?: unknown; tempo?: number; sensitivity?: number; background?: string;
}>;

const CYAN = "#59ebff", BLUE = "#3861f2", VIOLET = "#7a2eeb", MAGENTA = "#c13fe0", RED = "#f2246b", ORANGE = "#ff941f";
const STATE_LABEL: Record<string, string> = { idle: "EN VEILLE", listening: "JE VOUS ÉCOUTE", thinking: "JE RÉFLÉCHIS", speaking: "JE RÉPONDS" };
const STATE_COLOR: Record<string, string> = { idle: BLUE, listening: CYAN, thinking: MAGENTA, speaking: ORANGE };
const ICON: Record<string, LucideIcon> = {
  cerveau: Brain, memoire: BookUser, web: Search, navigateur: Globe, personnages: Theater, ecran: Monitor,
  vscode: Code2, github: Github, serveurs: Server, youtube: Play, plex: Film, maison: House, console: Terminal,
  reseau: Network, video: Clapperboard, ciel: Plane, notifs: Bell, notes: NotebookPen,
};

/** Outils qui composent leur propre scène (pas de fenêtre de résultat brute). */
const SCENE_TOOLS = new Set(["recette", "sentinelle", "weather", "plex_library", "project_brief", "ichivol", "deploy", "brief", "presentation", "journee", "diagnostic", "revision", "quiz", "capabilities", "self_overview", "document", "spreadsheet", "gmail", "agenda", "vps_health", "camera_look", "who_is_there", "face_enroll", "camera_live", "object_focus", "camera_scan", "scan_boxes", "social", "diagram", "project_diagrams", "display", "persona_cards", "password_prompt", "coding_agents", "system_monitor", "docker_view", "security_check", "player", "home_overview", "studio", "project_diagram", "documentary", "youtube_play",
  "flight_map", "plex_play", "ambiance", "persona", "people", "notify", "actus"]);

type Card = { id: number; key: string; tool: string; name: string; color: string; detail: string; result?: string; side: "L" | "R" };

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
            <path d={arc(cx, cy, R, a0, a1)} stroke={g.color} strokeWidth={6} fill="none" opacity={0.12} strokeLinecap="round" />
            <path d={arc(cx, cy, R, a0, av)} stroke={g.color} strokeWidth={6} fill="none" strokeLinecap="round" filter="url(#hg)"
              style={{ transition: "d .8s ease" }} />
            <g transform={`translate(${mid.x + (Math.abs(mid.x - cx) < 40 ? -7 : right ? -22 : 8)},${mid.y - 32})`} opacity={0.9}>
              <g.Icon width={14} height={14} color={g.color} strokeWidth={1.6} />
            </g>
            <text x={mid.x} y={mid.y - 6} textAnchor={Math.abs(mid.x - cx) < 40 ? "middle" : right ? "start" : "end"}
              fontFamily="ui-monospace, monospace" fontSize={fLabel} letterSpacing={compact ? "0.12em" : "0.22em"} fill={g.color} opacity={0.8}>{g.label}</text>
            <text x={mid.x} y={mid.y + 10} textAnchor={Math.abs(mid.x - cx) < 40 ? "middle" : right ? "start" : "end"}
              fontFamily="ui-monospace, monospace" fontSize={fVal} fill="#e6f3fa">{g.txt}</text>
          </g>
        );
      })}
    </svg>
  );
}

/* ── 3. Panneaux holographiques ────────────────────────────────────────── */
function Corners({ color }: { color: string }) {
  const c = (s: React.CSSProperties) => <span style={{ position: "absolute", width: 14, height: 14, borderColor: color, borderStyle: "solid", ...s }} />;
  return <>{c({ top: -1, left: -1, borderWidth: "2px 0 0 2px" })}{c({ top: -1, right: -1, borderWidth: "2px 2px 0 0" })}
    {c({ bottom: -1, left: -1, borderWidth: "0 0 2px 2px" })}{c({ bottom: -1, right: -1, borderWidth: "0 2px 2px 0" })}</>;
}
function Holo({ color, children, style }: { color: string; children: React.ReactNode; style: React.CSSProperties }) {
  return (
    <div style={{
      position: "absolute", width: 340, background: `linear-gradient(160deg, ${color}14 0%, rgba(6,10,22,0.84) 40%, rgba(6,10,22,0.9) 100%)`,
      border: `1px solid ${color}40`, boxShadow: `0 0 40px ${color}22, inset 0 0 30px ${color}0d`, backdropFilter: "blur(20px) saturate(170%)", WebkitBackdropFilter: "blur(20px) saturate(170%)",
      padding: "14px 16px", color: "#e6f3fa", fontFamily: "system-ui, sans-serif", ...style,
    }}>
      <Corners color={color} />
      <div aria-hidden style={{ position: "absolute", inset: 0, pointerEvents: "none", opacity: 0.25,
        background: "repeating-linear-gradient(0deg, transparent 0 3px, rgba(255,255,255,0.03) 3px 4px)" }} />
      {children}
    </div>
  );
}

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
/* Ce qui occupe l'écran : l'interface Jarvis (orbe et fenêtres), ou une vue plein écran qui prend leur place. */
type Vue = "jarvis" | "maison" | "graphe";
/** Fenêtres mises à jour en continu : seule leur APPARITION ramène à l'interface Jarvis, pas leurs mises à jour. */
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
  // Sur le téléphone, l'image du trou noir est rognée à la hauteur de l'écran : on la décale pour que le trou soit au
  // milieu de la largeur, et l'orbe se pose PILE dans le trou (centre de l’œil mesuré dans black-hole.jpg : 53,6 % × 44 %).
  // Le fond déborde de 3 % de chaque côté (inset -3 %, pour son lent zoom).
  const fondTel = (() => {
    if (!TELEPHONE) return null;
    const Wd = geo.W * 1.06, Hd = geo.H * 1.06, s = Math.max(Wd / 3840, Hd / 2160), wi = 3840 * s, hi = 2160 * s;
    const ox = geo.W * 0.53 - 0.536 * wi, oy = (Hd - hi) * 0.4;
    return { position: `${ox}px ${oy}px`, y: -geo.H * 0.03 + oy + 0.44 * hi };
  })();
  // Téléphone : l'orbe aussi grand que la largeur le permet, étiquettes des jauges comprises (≈ 125 px de chaque côté).
  const k = TELEPHONE ? Math.max(0.18, Math.min((geo.W / 2 - 125) / 270, geo.H / 1500)) : Math.min(geo.W / 1920, geo.H / 1080), cx = geo.W / 2,
    cy = fondTel ? fondTel.y : geo.H * 0.5, R = 270 * k;
  // Rien ne se pose sur l'orbe ni sur l'anneau des jauges et leurs chiffres (température, réseau, mémoire, disque) ;
  // la zone de saisie reste au milieu, sous l'orbe, et les fenêtres se répartissent à sa gauche et à sa droite.
  const protege = R + 95 * k, demiSaisie = TELEPHONE ? geo.W / 2 - 12 : Math.min(protege - 20 * k, geo.W * 0.3);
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
  const [graphe, setGraphe] = useState<EtatGraphe | null>(null);   // les cartes et les liens, envoyés par le Core
  const vueRef = useRef(vue);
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
      parScene.set(cle, [...(parScene.get(cle) || []), { ...p, grand: false, delay: 0 }]);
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
  const poser = (scene: PanelSpec[], th: Theme | null = null) => {
    if (!scene.length) return;
    const ids = new Set(scene.map((p) => p.id)), cle = scene[0].id;
    if (th) themes.current.set(cle, th);
    // Une scène en icône qui revient (même fenêtre redemandée) quitte la barre du bas.
    setFond((f) => f.map((g) => (g.key === "chantier" ? g : { ...g, panels: g.panels.filter((p) => !ids.has(p.id)) })).filter((g) => g.panels.length));
    const restants = panelsRef.current.filter((p) => !ids.has(p.id));
    let nouveaux = enColonnes(scene, panelsRef.current).map((p) => ({ ...p, scene: cle, visite: visiteRef.current || undefined }))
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
  useEffect(() => {
    // Les messages arrivés depuis le dernier rendu, TOUS et dans l'ordre (sinon seul le dernier était vu).
    for (const m of live.prendreMedias ? live.prendreMedias() : live.media ? [live.media] : []) {
      const avant = new Set(panelsRef.current.map((p) => p.id));
      const montree = traiterMedia(m);
      // Une fenêtre s'ouvre : la vue plein écran (Maison) laisse la place à l'interface Jarvis, sinon la fenêtre serait
      // cachée derrière. Pas au rejeu des fenêtres à la reconnexion : personne ne vient de les demander.
      if (!m.rejeu && (montree || panelsRef.current.some((p) => !avant.has(p.id)))) setVue("jarvis");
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
    else if (m.kind === "graphe_fermer") setVue((v) => (v === "graphe" ? "jarvis" : v));
    else if (m.kind === "parametres_cmd") window.dispatchEvent(new CustomEvent("jarvis-parametres-cmd", { detail: m }));
    else if (m.kind === "diagram_cmd") window.dispatchEvent(new CustomEvent("jarvis-diagram", { detail: m }));
    else if (m.kind === "player_cmd") window.dispatchEvent(new CustomEvent("jarvis-player", { detail: m }));
    else if (m.kind === "notice") setReq((r) => ({ text: r?.text ?? "", answer: String(m.text || "") }));
    else if (m.kind === "focus") { auPremierPlan(String(m.cible || "chantier")); return panelsRef.current.length > 0; }
    else if (m.kind === "ui_layout") {                    // outil « affichage » : Jarvis range ou ferme UN de ses panneaux
      const id = String(m.id || ""), cible = panelsRef.current.filter((p) => p.id === id);
      if (id === "tout" && (m.op === "ranger" || m.op === "fermer")) { if (m.op === "ranger") toutReplier(); else setPanels([]); return; }
      if (id === "notes" && m.op !== "rouvrir") { setNotesOuvertes(false); return; }
      if (m.op === "rouvrir") { auPremierPlan(id); return; }                         // une icône de la barre revient à l'écran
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
      if (m.op === "agrandir" || m.op === "reduire") {   // même panneau, même place dans l'arbre : la vidéo continue
        setPanels((ps) => ps.map((p) => ({ ...p, grand: p.id === id ? m.op === "agrandir" : false })));
        return m.op === "agrandir";
      }
      if (m.op === "ranger") versFond(cible);
      setPanels((ps) => ps.filter((p) => p.id !== id));
    }      // « montre le chantier » : il revient devant
    else {
      const sc = buildScene(m);
      // Scène composée ou VIDÉO (YouTube, Plex, caméra…) : elle reste — l'effacement des 25 s la coupait.
      if (sc) keepRef.current = m.kind === "display" || ["youtube", "plex", "camera", "flights", "monde"].includes(String(m.kind));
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
        setPanels((ps) => { const out = ps.map((p) => ids.has(p.id) ? { ...sc.panels.find((q) => q.id === p.id)!, scene: p.scene, zone: p.zone } : p);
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
  const seq = useRef(0);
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
    const sansRes = panelsRef.current.filter((x) => !x.id.startsWith("res-"));
    if (sansRes.length < panelsRef.current.length) setPanels(sansRes);
    poser([{ id: `res-${r.n}`, zone: "B", width: 440, color: node.color, title: titre, subtitle: JARVIS_INFO[node.key]?.role,
      body: <ResultWidget name={r.name} text={r.text} color={node.color} /> }]);
  }, [live.result]);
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
    document.addEventListener("scroll", sur, true);
    return () => { document.removeEventListener("scroll", sur, true); clearTimeout(t); };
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
        fenetres: panels.map((p) => ({ id: p.id, type: typeDe(p), titre: p.title || "", sous_titre: p.subtitle || "", zone: p.zone,
          lecture: estMedia(p) ? lecture(p.id) ?? null : undefined, defilement: defilement(p.id), age_s: Math.round((now - (nes.current.get(p.id) || now)) / 1000) })),
        rangees: [...fond.map((g) => ({ cle: g.key, titre: g.titre, fenetres: g.panels.length, ids: g.panels.map((p) => p.id) })),
          ...(notes?.stack.length ? [{ cle: "notes", titre: "Notes Obsidian", fenetres: notes.stack.length }] : [])],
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
    const envoyes: Record<string, string> = {}, avant: Record<string, string> = {};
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
        const r = el.getBoundingClientRect(), v = [vueRef.current === "jarvis" ? r.left : -6000, r.top, r.width, r.height].map(Math.round) as [number, number, number, number];
        const k = v.join(",");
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
        delete envoyes[cle]; delete avant[cle];
        setTrous((t) => { const n = { ...t }; delete n[cle]; return n; });
        tell(`trou:${cle}:off`);
      });
    }, 250);
    return () => { clearInterval(i); };
  }, [aTrou]);
  const rects = vue === "jarvis" ? Object.values(trous) : [];
  const decoupe = rects.length ? `path(evenodd, "M0 0H${innerWidth}V${innerHeight}H0Z ${rects.map((t) => `M${t[0]} ${t[1]}h${t[2]}v${t[3]}h${-t[2]}Z`).join(" ")}")` : undefined;

  const sc = STATE_COLOR[st];
  const busy = panels.length > 0;

  return (
    <div style={{ position: "absolute", inset: 0, overflow: "hidden", userSelect: "none",
      background: "#04070d", clipPath: decoupe, WebkitClipPath: decoupe }}>
      <I18n />
      {/* Fond par défaut : le trou noir d'Event Horizon (OldJobobo, thème Omarchy),
          assombri pour la lisibilité, lent zoom. Les décors de personnage passent devant. */}
      <div aria-hidden style={{ position: "absolute", inset: "-3%", zIndex: 0, pointerEvents: "none",
        backgroundImage: "url(/backgrounds/black-hole.jpg)", backgroundSize: "cover", backgroundPosition: fondTel ? fondTel.position : "center 40%",
        animation: fondTel ? "bhZoomTel 60s ease-in-out infinite alternate" : "bhZoom 60s ease-in-out infinite alternate",
        transformOrigin: fondTel ? `${geo.W * 0.53}px ${cy + geo.H * 0.03}px` : undefined, opacity: amb.query ? 0 : 1, transition: "opacity 1.5s" }} />
      <div aria-hidden style={{ position: "absolute", inset: 0, zIndex: 0, pointerEvents: "none",
        background: "radial-gradient(ellipse 70% 70% at 50% 50%, rgba(4,7,13,0.35) 0%, rgba(4,7,13,0.78) 100%)" }} />
      <AmbianceBg query={amb.query} color={amb.color} />
      <EdgeAurora state={st} energy={live.energy} />

      {/* halo d'état derrière l'orbe */}
      <div aria-hidden style={{ position: "absolute", inset: 0, pointerEvents: "none", transition: "background .8s",
        background: `radial-gradient(circle at 50% 50%, ${sc}26 0%, transparent ${Math.round(30 * k + 10)}%)` }} />

      {!pleinEcran && <>{/* en vue Maison ou Graphe, la vue prend la place de l'orbe et des jauges */}
      {/* jauges : s'effacent quand la scène a des fenêtres */}
      <div style={{ position: "absolute", inset: 0, opacity: busy ? 0.12 : 1, transition: "opacity 1s", pointerEvents: "none" }}>
        <GaugeRing cx={cx} cy={cy} R={R} sys={live.sys} env={live.env} stateColor={sc} compact={TELEPHONE} />
      </div>

      {/* l'orbe */}
      <div style={{ position: "absolute", left: cx, top: cy, width: 480 * k, height: 480 * k, transform: "translate(-50%,-50%)", zIndex: 2, pointerEvents: "none" }}>
        <JarvisOrb analyser={live.analyser} background="transparent"
          tempo={st === "idle" ? 1.0 : st === "thinking" ? 1.3 : 1.15} sensitivity={1.15} />
      </div>

      {/* UN CLIC sur l'orbe : ouvre / ferme la fenêtre « Écrire à Jarvis » ; s'il parle ou réfléchit, il s'arrête aussi
          (et la fenêtre s'ouvre pour lui écrire la suite) */}
      <div role="button" aria-label="Écrire à Jarvis / stop" onClick={() => {
          const busyNow = st === "speaking" || st === "thinking" || st === "listening";
          if (busyNow) (window as any).webkit?.messageHandlers?.jarvis?.postMessage("orb");
          setChat((c) => busyNow ? true : !c);
          setFlash(true); setTimeout(() => setFlash(false), 600);
        }}
        style={{ position: "absolute", left: cx, top: cy, width: 330 * k, height: 330 * k, transform: "translate(-50%,-50%)", zIndex: 30,
          borderRadius: "50%", cursor: "pointer", pointerEvents: "auto",
          boxShadow: flash ? `0 0 0 6px ${CYAN}, 0 0 60px ${CYAN}` : "none", transition: "box-shadow .4s" }} />
      </>}

      {/* état, sous l'orbe dans l'anneau (pas en vue Maison : l'orbe n'y est pas) */}
      <div style={{ display: pleinEcran ? "none" : undefined, position: "absolute", left: cx, top: cy + R - 52 * k, transform: "translateX(-50%)", zIndex: 3,
        fontFamily: "ui-monospace, monospace", fontSize: 11, letterSpacing: "0.45em", color: sc, textShadow: `0 0 12px ${sc}`,
        transition: "color .6s", whiteSpace: "nowrap" }}>{STATE_LABEL[st]}</div>

      {/* coin haut gauche : identité, heure, météo */}
      <div style={{ position: "absolute", zIndex: 5, fontFamily: "ui-monospace, monospace",
        top: 30, left: TELEPHONE ? 20 : 38 }}>
        <div style={{ fontSize: 14, letterSpacing: "0.7em", color: amb.color || CYAN, textShadow: `0 0 16px ${amb.color || CYAN}`, transition: "color 1s" }}>
          J.A.R.V.I.S{amb.persona && <span style={{ letterSpacing: "0.2em", marginLeft: 6, opacity: 0.85 }}>· {amb.persona.toUpperCase()}</span>}</div>
        {now && <div style={{ fontSize: 34, fontWeight: 200, color: "#f0ede8", marginTop: 10, fontFamily: "system-ui, sans-serif" }}>
          {now.toLocaleTimeString(loc(), { hour: "2-digit", minute: "2-digit" })}</div>}
        {now && <div style={{ fontSize: 10.5, letterSpacing: "0.22em", color: "rgba(240,237,232,0.5)", textTransform: "uppercase", marginTop: 4 }}>
          {now.toLocaleDateString(loc(), { weekday: "long", day: "numeric", month: "long" })}
          {wx && <span style={{ color: CYAN, marginLeft: 12 }}>{Math.round(wx.t)}°C · {wx.city}</span>}</div>}
      </div>

      {/* coin haut droit : la maison */}
      {live.env && (
        <div style={{ position: "absolute", zIndex: 5, display: "flex", fontFamily: "ui-monospace, monospace", color: "rgba(230,243,250,0.6)",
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
      {(theme || req) && (
        <div key={theme?.title || "req"} style={{ position: "absolute", top: 26 * k, left: "50%", transform: "translateX(-50%)", zIndex: 20, textAlign: "center",
          maxWidth: TELEPHONE ? "92vw" : "32vw", pointerEvents: "none", animation: "thIn .8s cubic-bezier(.2,.9,.3,1) both" }}>
          {/* une seule ligne, coupée au besoin : le titre ne déborde jamais sur la barre d'état à droite */}
          {theme?.title && <div style={{ fontSize: 19 * Math.max(.85, k), fontWeight: 300, letterSpacing: "0.22em", textTransform: "uppercase", color: "#f0ede8",
            whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis",
            textShadow: `0 0 24px ${theme.color}, 0 0 60px ${theme.color}66` }}>{theme.title}</div>}
          <div style={{ height: 1, margin: "8px auto", width: theme?.title ? "70%" : "40%", background: `linear-gradient(90deg, transparent, ${theme?.color || CYAN}, transparent)` }} />
          <div style={{ fontSize: 13, color: "rgba(230,243,250,.7)", letterSpacing: "0.04em", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
            {visite ? [`${visite.n} / ${visite.total}`, theme?.subtitle].filter(Boolean).join(" · ") : theme?.subtitle || req?.text}</div>
          {chips.length > 0 && !visite && <div style={{ display: "flex", gap: 8, justifyContent: "center", marginTop: 8 }}>
            {chips.map((c) => { const Icon = ICON[c.nodeKey] ?? Brain; return (
              <span key={c.id} style={{ display: "inline-flex", alignItems: "center", gap: 5, padding: "3px 9px", borderRadius: 12, fontSize: 9.5,
                fontFamily: "ui-monospace, monospace", letterSpacing: ".14em", color: c.color, border: `1px solid ${c.color}55`, background: `${c.color}12`,
                animation: c.done ? "none" : "hoPulse 1s infinite" }}><Icon size={11} /> {c.name.toUpperCase()} {c.done ? "✓" : ""}</span>); })}
          </div>}
        </div>
      )}

      {/* ce que la personne vient de dire ou de cliquer */}
      {heard?.text && !TELEPHONE && (
        <div key={heard.text} style={{ position: "absolute", zIndex: 21, animation: "thIn .5s ease-out both", pointerEvents: "none",
          ...(TELEPHONE
            // téléphone : en bas, sur toute la largeur, en rouge, 3 lignes au plus (en haut, elle cachait l'heure et les jauges)
            ? { left: 12, right: 12, bottom: 64, padding: "8px 12px", borderRadius: 14, background: "rgba(244,63,94,.16)", border: "1px solid rgba(244,63,94,.55)",
                fontSize: 14, color: "#ffd5dc", textAlign: "left" as const, display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical" as const, overflow: "hidden" }
            : { top: (theme?.title ? 128 : 110) * k, left: "50%", transform: "translateX(-50%)", maxWidth: "50vw", padding: "8px 18px", borderRadius: 22,
                background: "rgba(255,111,181,.14)", border: "1px solid rgba(255,111,181,.45)", fontSize: 17, color: "#fff", textAlign: "center" as const }) }}>
          <span style={{ fontFamily: "ui-monospace, monospace", fontSize: 11, letterSpacing: ".2em", color: "#ff6fb5", marginRight: 10 }}>
            {(heard.who || "VOUS").toUpperCase()} ›</span>{heard.text}</div>
      )}

      {/* la réponse, discrète, sous l'orbe */}
      {req?.answer && !busy && !TELEPHONE && (
        <div style={{ position: "absolute", left: "50%", top: cy + R + 70 * k, transform: "translateX(-50%)", width: "min(760px, 60vw)", zIndex: 6, textAlign: "center",
          fontSize: 15, lineHeight: 1.5, color: "rgba(230,243,250,.82)", textShadow: "0 1px 8px #000", animation: "hoIn .5s" }}>{req.answer}</div>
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
            <div style={{ fontSize: 9.5, color: "rgba(230,243,250,.4)", marginBottom: 8 }}>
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
        {!DISTANT && <Bureaux />}{/* la tablette n'a pas de bureaux Omarchy : ni icônes de bureaux ni retour au bureau */}
        <BoutonParametres />
        <button onClick={() => setVue((v) => (v === "maison" ? "jarvis" : "maison"))} style={pastille(vueMaison ? CYAN : "#ffffff")}
          title={vueMaison ? "Revenir à Jarvis" : "La maison : tous les composants de Home Assistant"}>
          {vueMaison ? "◉ JARVIS" : "⌂ MAISON"}</button>
        {/* le graphe ne s'affiche qu'au PC, pour le propriétaire (le Core le vérifie) */}
        {!DISTANT && <button onClick={() => setVue((v) => (v === "graphe" ? "jarvis" : "graphe"))} style={pastille(vue === "graphe" ? CYAN : "#ffffff")}
          title={vue === "graphe" ? "Revenir à Jarvis" : "Le graphe : mails, tâches, personnes et leurs liens"}>
          {vue === "graphe" ? "◉ JARVIS" : "◇ GRAPHE"}</button>}
        {DISTANT && (window as any).JarvisApp && <button onClick={() => (window as any).JarvisApp.reduire()}
          title="Revenir à l'écran de la tablette (Jarvis reste à l'écoute)"
          style={{ display: "inline-flex", alignItems: "center", gap: 8,
            padding: "7px 14px", borderRadius: 18, cursor: "pointer", fontFamily: "ui-monospace, monospace", fontSize: 11,
            letterSpacing: ".18em", color: "#e6f3fa", background: "rgba(6,10,22,.75)", border: "1px solid rgba(255,255,255,.25)",
            backdropFilter: "blur(12px) saturate(170%)", WebkitBackdropFilter: "blur(12px) saturate(170%)" }}>{TELEPHONE ? "✕ RÉDUIRE" : "✕ TABLETTE"}</button>}
        {!DISTANT && <button onClick={() => (window as any).webkit?.messageHandlers?.jarvis?.postMessage("close")}
          title="Retour au bureau (F12 ou « ferme l'interface »)" style={pastille("#ffffff")}>✕ BUREAU</button>}
      </div>

      {vue === "graphe" && <GrapheVue etat={graphe} onJarvis={() => setVue("jarvis")}
        orbe={<JarvisOrb analyser={live.analyser} background="transparent" tempo={st === "idle" ? 1.0 : 1.3} sensitivity={1.15} />} />}
      {vueMaison && (
        <div style={{ display: "contents", colorScheme: "dark" }}>{/* barres de défilement sombres */}
          <MaisonTablette etat={st} onJarvis={() => setVue("jarvis")} commande={maisonCmd} onEtat={setMaisonEtat}
            orbe={<JarvisOrb analyser={live.analyser} background="transparent" tempo={st === "idle" ? 1.0 : 1.3} sensitivity={1.15} />} />
        </div>
      )}
      {/* hauteur fixe : la fenêtre s'arrête sous l'anneau de l'orbe (bas à 28 px), elle défile à l'intérieur */}
      <PromptBox open={chat} onClose={() => setChat(false)} said={live.said} state={st} width={2 * demiSaisie}
        height={TELEPHONE ? Math.min(300, Math.max(200, geo.H * 0.36)) : Math.max(170, geo.H - (cy + R + 26 * k) - BARRE_BAS)} bas={BARRE_BAS} />

      <ExpertsAuTravail experts={live.experts} />
      <PersonaEnScene cle={amb.cle} nom={amb.persona} couleur={amb.color} />

      {/* Cachées pendant une vue plein écran, jamais démontées : une vidéo continue, et tout est là au retour. */}
      <div style={{ display: "contents", visibility: vue === "jarvis" ? undefined : "hidden" }}>
      <Stage panels={panels} W={geo.W} H={geo.H} cx={cx} cy={cy} k={k} orbR={protege} reserveBas={BARRE_BAS} reserveBasL={amb.persona ? 216 : 0}
        onFermer={(id) => setPanels((ps) => ps.filter((p) => p.id !== id))}
        onAgrandir={(id) => setPanels((ps) => ps.map((p) => ({ ...p, grand: p.id === id && !p.grand })))}
        onRanger={(id) => { versFond(panelsRef.current.filter((p) => p.id === id)); setPanels((ps) => ps.filter((p) => p.id !== id)); }} />
      </div>

      <style>{`
        @property --a { syntax: '<angle>'; inherits: false; initial-value: 0deg; }
        @keyframes hgSpin { to { transform: rotate(360deg) } }
        @keyframes bhZoom { from { transform: scale(1) } to { transform: scale(1.08) translate(-1%, 1%) } }
        @keyframes bhZoomTel { from { transform: scale(1) } to { transform: scale(1.08) } }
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
