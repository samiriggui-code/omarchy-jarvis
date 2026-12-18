"use client";

/**
 * Visuels de l'écran système (SystemeScreen), au choix : chacun montre la progression `pct` (0-100) et le pourcentage.
 *   reacteur  anneaux en rotation, arc de progression
 *   sentinelle-glb  la Sentinelle 3D (modèle GLB privé, SentinelleGLB.tsx), sans anneau : barre de progression sous la liste ;
 *               si WebGL ou le fichier manque, l'orbe ci-dessous la remplace
 *   sentinelle  la Sentinelle de Matrix procédurale (Sentinelle.tsx, Three.js, fond transparent), sans anneau : barre de progression
 *               sous la liste des services (SystemeScreen)
 *   orbe      l'orbe de particules de Jarvis (JarvisOrb, Three.js) entourée d'un arc de progression
 *   globe     globe en fil de fer qui tourne, les parallèles s'allument du bas vers le haut
 *   ruche     ruche d'hexagones qui s'allument du centre vers l'extérieur
 *   spectre   spectre circulaire (barres radiales façon onde vocale), la partie faite s'éclaire
 *   radar     balayage radar, un point par étape (allumé quand elle est faite)
 */
import dynamic from "next/dynamic";
import { useState } from "react";
import type { Etape } from "./useJarvisLive";

const JarvisOrb = dynamic(() => import("./JarvisOrb"), { ssr: false }) as unknown as React.ComponentType<{
  analyser: AnalyserNode | null; background?: string; tempo?: number; sensitivity?: number }>;
const Sentinelle = dynamic(() => import("./Sentinelle"), { ssr: false }) as unknown as React.ComponentType<{ fond?: boolean }>;
const SentinelleGLB = dynamic(() => import("./SentinelleGLB"), { ssr: false }) as unknown as React.ComponentType<{ onEchec: () => void }>;

const ICE = "#c8f7ff";
const SANS = "system-ui, 'Inter', sans-serif";
const MONO = "ui-monospace, 'JetBrains Mono', monospace";
const TAILLE = "min(42vh, 380px)";

export const VISUELS = ["sentinelle-glb", "sentinelle", "reacteur", "orbe", "globe", "ruche", "spectre", "radar"] as const;
export type Visuel = (typeof VISUELS)[number];

type P = { pct: number; couleur: string; actif: boolean; fin: boolean; etapes: Etape[] };

function Pourcent({ pct, couleur, y = 14 }: { pct: number; couleur: string; y?: number }) {
  return <>
    <text y={y} textAnchor="middle" fill={ICE} style={{ font: `200 64px ${SANS}`, letterSpacing: "-.02em" }}>{pct}</text>
    <text y={y + 30} textAnchor="middle" fill={couleur} style={{ font: `500 11px ${MONO}`, letterSpacing: ".4em" }}>POURCENT</text>
  </>;
}

function Arc({ pct, couleur, r = 150, w = 6 }: { pct: number; couleur: string; r?: number; w?: number }) {
  const C = 2 * Math.PI * r;
  return <>
    <circle r={r} fill="none" stroke={couleur} strokeOpacity=".12" strokeWidth={w} />
    <circle r={r} fill="none" stroke={couleur} strokeWidth={w} strokeLinecap="round" transform="rotate(-90)"
      strokeDasharray={C} strokeDashoffset={C * (1 - pct / 100)} style={{ transition: "stroke-dashoffset .9s cubic-bezier(.2,.8,.2,1)" }} />
  </>;
}

const svgStyle = (couleur: string): React.CSSProperties => ({ width: TAILLE, height: TAILLE, overflow: "visible", flex: "none",
  filter: `drop-shadow(0 0 18px ${couleur}55)` });

export function Reacteur({ pct, couleur, actif, fin }: P) {
  return (
    <svg viewBox="-200 -200 400 400" aria-hidden style={svgStyle(couleur)}>
      <defs>
        <radialGradient id="ssCoeur" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="scale(120)">
          <stop offset="0" stopColor={couleur} stopOpacity={fin ? 0.5 : 0.28} /><stop offset="1" stopColor={couleur} stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle r="118" fill="url(#ssCoeur)" className="ss-pulse" />
      {Array.from({ length: 72 }, (_, i) => {
        const a = (i / 72) * 2 * Math.PI, long = i % 6 === 0;
        return <line key={i} x1={Math.cos(a) * 178} y1={Math.sin(a) * 178} x2={Math.cos(a) * (long ? 166 : 172)} y2={Math.sin(a) * (long ? 166 : 172)}
          stroke={couleur} strokeOpacity={long ? 0.7 : 0.25} strokeWidth={long ? 2 : 1} />;
      })}
      <g className="ss-rot-a"><circle r="186" fill="none" stroke={couleur} strokeOpacity=".35" strokeWidth="1.2" strokeDasharray="2 10 40 10" /></g>
      <g className="ss-rot-b"><circle r="132" fill="none" stroke={couleur} strokeOpacity=".5" strokeWidth="3" strokeDasharray="60 14 6 14" /></g>
      <g className="ss-rot-c"><circle r="108" fill="none" stroke={ICE} strokeOpacity=".22" strokeWidth="1" strokeDasharray="1 5" /></g>
      <Arc pct={pct} couleur={couleur} />
      <g className={actif ? "ss-rot-b" : ""} opacity=".55">
        {[0, 120, 240].map((d) => <path key={d} d="M0,-102 L7,-90 L-7,-90 Z" fill={couleur} transform={`rotate(${d})`} />)}
      </g>
      <Pourcent pct={pct} couleur={couleur} />
    </svg>
  );
}

export function Orbe({ pct, couleur, actif }: P) {
  return (
    <div style={{ position: "relative", width: TAILLE, height: TAILLE, flex: "none" }}>
      <div style={{ position: "absolute", inset: "6%" }}>
        <JarvisOrb analyser={null} background="transparent" tempo={actif ? 1.35 : 1.0} sensitivity={1.1} />
      </div>
      <svg viewBox="-200 -200 400 400" aria-hidden style={{ position: "absolute", inset: 0, width: "100%", height: "100%", overflow: "visible",
        filter: `drop-shadow(0 0 14px ${couleur}66)`, pointerEvents: "none" }}>
        <Arc pct={pct} couleur={couleur} r={188} w={3} />
        {Array.from({ length: 60 }, (_, i) => {
          const a = (i / 60) * 2 * Math.PI;
          return <line key={i} x1={Math.cos(a) * 196} y1={Math.sin(a) * 196} x2={Math.cos(a) * (i % 5 ? 199 : 204)} y2={Math.sin(a) * (i % 5 ? 199 : 204)}
            stroke={couleur} strokeOpacity={i % 5 ? 0.25 : 0.6} />;
        })}
        <text y="232" textAnchor="middle" fill={ICE} style={{ font: `200 30px ${SANS}` }}>{pct}<tspan fill={couleur} style={{ font: `500 12px ${MONO}` }}> %</tspan></text>
      </svg>
    </div>
  );
}

/** La Sentinelle seule, sans anneau (la progression est une barre sous la liste des services, dans SystemeScreen) ;
 *  zone de rendu bien plus grande que son emplacement, bords fondus : les tentacules s'effacent sur la pluie de code. */
export function SentinelleVisuel(_: P) {
  return (
    <div style={{ position: "relative", width: TAILLE, height: TAILLE, flex: "none" }}>
      <div style={{ position: "absolute", inset: "-55%", pointerEvents: "none",
        WebkitMaskImage: "radial-gradient(closest-side, #000 62%, transparent 100%)", maskImage: "radial-gradient(closest-side, #000 62%, transparent 100%)" }}>
        <Sentinelle fond={false} />
      </div>
    </div>
  );
}

/** La Sentinelle 3D (GLB) à la place de l'orbe ; repli sur l'orbe et son anneau si WebGL ou le fichier manque. */
export function SentinelleGLBVisuel(p: P) {
  const [echec, setEchec] = useState(false);
  if (echec) return <Orbe {...p} />;
  return (
    <div style={{ position: "relative", width: TAILLE, height: TAILLE, flex: "none" }}>
      <div style={{ position: "absolute", inset: "-30%", pointerEvents: "none",
        WebkitMaskImage: "radial-gradient(closest-side, #000 70%, transparent 100%)", maskImage: "radial-gradient(closest-side, #000 70%, transparent 100%)" }}>
        <SentinelleGLB onEchec={() => setEchec(true)} />
      </div>
    </div>
  );
}

export function Globe({ pct, couleur }: P) {
  const R = 150, lat = 9, lon = 12;
  const allumes = Math.round((pct / 100) * lat);
  return (
    <svg viewBox="-200 -200 400 400" aria-hidden style={svgStyle(couleur)}>
      <defs>
        <radialGradient id="ssGlobe" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(-40 -50) scale(220)">
          <stop offset="0" stopColor={couleur} stopOpacity=".22" /><stop offset="1" stopColor={couleur} stopOpacity="0" />
        </radialGradient>
        <clipPath id="ssGlobeClip"><circle r={R} /></clipPath>
      </defs>
      <circle r={R} fill="url(#ssGlobe)" stroke={couleur} strokeOpacity=".6" strokeWidth="1.5" />
      <g clipPath="url(#ssGlobeClip)">
        {Array.from({ length: lat }, (_, i) => {
          const y = -R + ((i + 1) * 2 * R) / (lat + 1), rx = Math.sqrt(R * R - y * y);
          const on = lat - i <= allumes;
          return <ellipse key={i} cx="0" cy={y} rx={rx} ry={rx * 0.16} fill="none" stroke={on ? couleur : ICE}
            strokeOpacity={on ? 0.9 : 0.15} strokeWidth={on ? 1.6 : 1} style={{ transition: "all .6s" }} />;
        })}
        {Array.from({ length: lon }, (_, i) => (
          <ellipse key={i} className="ss-meridien" cx="0" cy="0" rx={R} ry={R} fill="none" stroke={couleur} strokeOpacity=".28"
            style={{ animationDelay: `${(-i * 16) / lon}s` }} />
        ))}
      </g>
      <g className="ss-rot-a"><circle r="176" fill="none" stroke={couleur} strokeOpacity=".3" strokeDasharray="3 9" /></g>
      <ellipse rx="190" ry="34" fill="none" stroke={couleur} strokeOpacity=".35" transform="rotate(-18)" />
      <rect x="-56" y="-38" width="112" height="76" fill="#020409" opacity=".72" rx="4" />
      <Pourcent pct={pct} couleur={couleur} />
    </svg>
  );
}

export function Ruche({ pct, couleur }: P) {
  const s = 26, h = Math.sqrt(3) * s;                               // hexagones « pointe en haut »
  const cells: { x: number; y: number; d: number }[] = [];
  for (let q = -4; q <= 4; q++) for (let r = -4; r <= 4; r++) {
    const d = Math.max(Math.abs(q), Math.abs(r), Math.abs(-q - r));
    if (d > 4) continue;
    cells.push({ x: h * (q + r / 2), y: 1.5 * s * r, d });
  }
  cells.sort((a, b) => a.d - b.d || Math.atan2(a.y, a.x) - Math.atan2(b.y, b.x));
  const on = Math.round((pct / 100) * cells.length);
  const hex = Array.from({ length: 6 }, (_, i) => {
    const a = (Math.PI / 3) * i - Math.PI / 2;
    return `${(Math.cos(a) * (s - 3)).toFixed(1)},${(Math.sin(a) * (s - 3)).toFixed(1)}`;
  }).join(" ");
  return (
    <svg viewBox="-220 -220 440 440" aria-hidden style={svgStyle(couleur)}>
      {cells.map((c, i) => (
        <polygon key={i} points={hex} transform={`translate(${c.x} ${c.y})`} fill={i < on ? `${couleur}${c.d === 0 ? "55" : "22"}` : "none"}
          stroke={i < on ? couleur : ICE} strokeOpacity={i < on ? 0.9 : 0.12} strokeWidth={i < on ? 1.4 : 1}
          className={i === on - 1 ? "ss-blink" : ""} style={{ transition: "all .5s" }} />
      ))}
      <rect x="-60" y="-40" width="120" height="80" fill="#020409" opacity=".75" rx="4" />
      <Pourcent pct={pct} couleur={couleur} />
    </svg>
  );
}

export function Spectre({ pct, couleur }: P) {
  const n = 96;
  return (
    <svg viewBox="-200 -200 400 400" aria-hidden style={svgStyle(couleur)}>
      {Array.from({ length: n }, (_, i) => {
        const a = (i / n) * 2 * Math.PI - Math.PI / 2;
        const on = i / n < pct / 100;
        const base = 112, amp = 24 + 34 * Math.abs(Math.sin(i * 0.37) * Math.cos(i * 0.11));
        return <line key={i} className="ss-barre" x1={Math.cos(a) * base} y1={Math.sin(a) * base}
          x2={Math.cos(a) * (base + amp)} y2={Math.sin(a) * (base + amp)} stroke={on ? couleur : ICE} strokeOpacity={on ? 0.95 : 0.14}
          strokeWidth="3" strokeLinecap="round" style={{ animationDelay: `${(i % 12) * -0.11}s`, transformOrigin: `${Math.cos(a) * base}px ${Math.sin(a) * base}px` }} />;
      })}
      <circle r="100" fill="none" stroke={couleur} strokeOpacity=".3" />
      <circle r="96" fill={`${couleur}0f`} className="ss-pulse" />
      <Pourcent pct={pct} couleur={couleur} />
    </svg>
  );
}

export function Radar({ pct, couleur, etapes }: P) {
  const R = 160;
  return (
    <svg viewBox="-200 -200 400 400" aria-hidden style={svgStyle(couleur)}>
      <defs>
        <linearGradient id="ssBalai" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor={couleur} stopOpacity="0" /><stop offset="1" stopColor={couleur} stopOpacity=".45" />
        </linearGradient>
      </defs>
      {[1, 0.75, 0.5, 0.25].map((k) => <circle key={k} r={R * k} fill="none" stroke={couleur} strokeOpacity={k === 1 ? 0.6 : 0.2} />)}
      <line x1={-R} y1="0" x2={R} y2="0" stroke={couleur} strokeOpacity=".15" />
      <line x1="0" y1={-R} x2="0" y2={R} stroke={couleur} strokeOpacity=".15" />
      <g className="ss-radar"><path d={`M0,0 L${R},0 A${R},${R} 0 0,0 ${R * Math.cos(-0.7)},${R * Math.sin(-0.7)} Z`} fill="url(#ssBalai)" />
        <line x1="0" y1="0" x2={R} y2="0" stroke={couleur} strokeWidth="1.5" /></g>
      {etapes.map((e, i) => {
        const a = (i / Math.max(1, etapes.length)) * 2 * Math.PI - Math.PI / 2, r = R * (0.38 + 0.5 * ((i * 37) % 10) / 10);
        const c = e.etat === "ok" ? couleur : e.etat === "echec" ? "#f5a623" : e.etat === "en_cours" ? ICE : `${ICE}33`;
        return <g key={e.nom} transform={`translate(${Math.cos(a) * r} ${Math.sin(a) * r})`}>
          <circle r={e.etat === "attente" ? 3 : 5} fill={c} className={e.etat === "en_cours" ? "ss-blink" : ""} />
          {e.etat === "ok" && <circle r="11" fill="none" stroke={couleur} strokeOpacity=".5" />}
        </g>;
      })}
      <Arc pct={pct} couleur={couleur} r={184} w={3} />
      <rect x="-56" y="-36" width="112" height="76" fill="#020409" opacity=".7" rx="4" />
      <Pourcent pct={pct} couleur={couleur} />
    </svg>
  );
}

export function Visuel({ nom, ...p }: P & { nom: Visuel }) {
  switch (nom) {
    case "sentinelle-glb": return <SentinelleGLBVisuel {...p} />;
    case "sentinelle": return <SentinelleVisuel {...p} />;
    case "orbe": return <Orbe {...p} />;
    case "globe": return <Globe {...p} />;
    case "ruche": return <Ruche {...p} />;
    case "spectre": return <Spectre {...p} />;
    case "radar": return <Radar {...p} />;
    default: return <Reacteur {...p} />;
  }
}

export const VISUELS_CSS = `
  @keyframes ssMeridien { 0% { transform: scaleX(1) } 50% { transform: scaleX(0.02) } 100% { transform: scaleX(-1) } }
  @keyframes ssBarre { 0%, 100% { transform: scale(1) } 50% { transform: scale(1.18) } }
  @keyframes ssRadar { to { transform: rotate(360deg) } }
  .ss-meridien { animation: ssMeridien 16s linear infinite; transform-origin: 0 0; }
  .ss-barre { animation: ssBarre 1.3s ease-in-out infinite; }
  .ss-radar { animation: ssRadar 4s linear infinite; transform-origin: 0 0; }
  @media (prefers-reduced-motion: reduce) { .ss-meridien, .ss-barre, .ss-radar { animation: none !important; } }
`;
