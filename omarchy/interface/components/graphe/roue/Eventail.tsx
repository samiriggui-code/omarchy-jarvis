"use client";

/**
 * L'éventail de la roue vue de profil (22/12, d'après la capture du tableau de bord de samir) : tous les rayons partent du même
 * point lumineux, au bord de l'orbe, et s'ouvrent vers l'anneau. Au bout, le nom du point à l'horizontale, son code et trois
 * barrettes. L'arc s'efface en haut et en bas : la roue continue. La scène donne les positions à chaque image.
 */
import { memo, useLayoutEffect, useRef, type MutableRefObject } from "react";
import type { Poser } from "./Detail";
import { MOT, type PointRoue, type Verdict } from "./types";

const BARRES: Record<Verdict, number> = { ok: 3, warn: 2, crit: 1, rien: 0, pause: 0, jarvis: 2 };

export const Eventail = memo(function Eventail({ points, etats, choisi, poser, onOuvrir }: { points: PointRoue[]; etats: string; choisi: number; poser: MutableRefObject<Poser | null>; onOuvrir: (i: number) => void }) {
  const svg = useRef<SVGSVGElement>(null), noms = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    poser.current = (q) => {
      const g = svg.current, n = noms.current; if (!g || !n) return;
      const sx = q.ox + q.or, sy = q.oy, traits = g.querySelectorAll<SVGPathElement>("path"), source = g.querySelector("circle")!; let force = 0;
      q.arc.forEach((b, i) => {
        const t = traits[i], e = n.children[i] as HTMLElement | undefined; if (!t || !e) return; force = Math.max(force, b.a);
        if (b.a < 0.02) { t.style.display = e.style.display = "none"; return; }
        t.style.display = e.style.display = ""; const d = b.x - sx;
        t.setAttribute("d", `M${sx.toFixed(1)} ${sy.toFixed(1)}C${(sx + d * 0.62).toFixed(1)} ${(sy + (b.y - sy) * 0.08).toFixed(1)} ${(sx + d * 0.42).toFixed(1)} ${b.y.toFixed(1)} ${b.x.toFixed(1)} ${b.y.toFixed(1)}`); t.style.opacity = String(b.a);
        e.style.transform = `translate(${(b.x + 15).toFixed(1)}px, ${b.y.toFixed(1)}px) translateY(-50%)`; e.style.opacity = String(b.a);
      });
      source.setAttribute("cx", String(sx)); source.setAttribute("cy", String(sy)); source.style.opacity = String(force); g.querySelector("radialGradient")!.setAttribute("gradientTransform", `translate(${sx} ${sy})`);
    };
    return () => { poser.current = null; };
  }, [poser]);
  return (
    <div className="ro-eventail" data-etats={etats.length}>
      <svg ref={svg} aria-hidden="true">
        <defs><radialGradient id="ro-feu" gradientUnits="userSpaceOnUse" cx={0} cy={0} r={230}><stop offset="0" stopColor="var(--feu)" /><stop offset=".45" stopColor="var(--or)" stopOpacity=".75" /><stop offset="1" stopColor="var(--or)" stopOpacity=".45" /></radialGradient>
          <radialGradient id="ro-point"><stop offset="0" stopColor="var(--feu)" /><stop offset=".3" stopColor="var(--or)" stopOpacity=".6" /><stop offset="1" stopColor="var(--or)" stopOpacity="0" /></radialGradient></defs>
        {points.map((p, i) => <path key={p.code} className={i === choisi ? "la" : ""} />)}
        <circle r={26} fill="url(#ro-point)" />
      </svg>
      <div ref={noms}>{points.map((p, i) => (
        <button key={p.code} className={`ro-nom v-${p.v}${i === choisi ? " la" : ""}`} data-eventail={p.code} aria-label={`${p.n} : ${MOT[p.v]}`} onClick={() => onOuvrir(i)}>
          <b>{p.n}</b><span><code>{p.code}</code>{[0, 1, 2].map((k) => <i key={k} className={k < BARRES[p.v] ? "plein" : ""} />)}</span></button>))}</div>
    </div>);
});
