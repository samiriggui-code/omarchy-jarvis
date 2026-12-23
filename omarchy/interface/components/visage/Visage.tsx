"use client";

/**
 * Le visage à la place de l'orbe, à la demande (« montre ton visage », bouton Visage) : l'orbe se défait en points, qui deviennent un visage ; la
 * peau prend, il parle. Pour partir, il redevient points, puis orbe. La bouche suit le son au moment où il se joue (message « bouche » du Core) ; sans lui
 * (voix classique), elle suit le niveau sonore. L'orbe elle-même n'est jamais touchée : `onPresent` dit quand la cacher.
 */
import { useEffect, useRef, type RefObject } from "react";
import { creerVisage, vivre, type Bouche, type MoteurVisage } from "./moteur-visage";

const DEVENIR = 1.25, PEAU = 0.75;   // secondes : les points font le visage ; la peau prend
export default function Visage({ voulu, etat, niveau, bouche, taille, rayon, onPresent, onParti }: { voulu: boolean; etat: string; niveau: RefObject<number>; bouche: RefObject<{ f: number[]; quand: number }>; taille: number; rayon: number; onPresent: (la: boolean) => void; onParti: () => void }) {
  const toile = useRef<HTMLCanvasElement>(null), ici = useRef({ voulu, etat, taille, rayon, onPresent, onParti }); ici.current = { voulu, etat, taille, rayon, onPresent, onParti };
  useEffect(() => {
    let m: MoteurVisage | null = null, raf = 0, fini = false, ne = 0, plein = 0, avant = performance.now(), T = 0, la = false, energie = 0; const b: Bouche = { ouvert: 0, rond: 0, large: 0, dents: 0 }, cles = ["ouvert", "rond", "large", "dents"] as const;
    const tour = (now: number) => {
      raf = requestAnimationFrame(tour); const dt = Math.min(0.05, (now - avant) / 1000); if (dt < 0.012 || !m) return; avant = now; const I = ici.current; if (I.taille !== T) { T = I.taille; m.taille(T, T); }
      if (I.voulu) { ne = Math.min(1, ne + dt / DEVENIR); if (ne > 0.86) plein = Math.min(1, plein + dt / PEAU); } else { plein = Math.max(0, plein - dt / (PEAU * 0.7)); if (plein < 0.45) ne = Math.max(0, ne - dt / (DEVENIR * 0.75)); }
      if (!la && ne > 0) { la = true; I.onPresent(true); } if (!I.voulu && ne <= 0) { I.onPresent(false); I.onParti(); return; }
      // La bouche : ce qui se joue ; elle s'ouvre vite, se referme un peu moins vite, et se ferme seule quand plus rien n'arrive.
      const s = bouche.current, vif = now - s.quand < 140, n = niveau.current || 0, but = vif ? s.f : I.etat === "speaking" && now - s.quand > 1200 ? [Math.min(1, n * 0.95), n * 0.25 * (0.5 + 0.5 * Math.sin(now / 170)), n * 0.3 * (0.5 + 0.5 * Math.sin(now / 230)), 0] : [0, 0, 0, 0];
      cles.forEach((c, i) => { b[c] += (but[i] - b[c]) * (1 - Math.exp(-dt / (but[i] > b[c] ? 0.032 : 0.062))); }); energie += (b.ouvert - energie) * Math.min(1, dt * 5);
      m.orbe((2 * I.rayon) / I.taille); m.rendre(now / 1000, vivre(now / 1000, I.etat, b, energie), ne, plein); toile.current!.dataset.bouche = b.ouvert.toFixed(2); toile.current!.dataset.plein = plein.toFixed(2);
    };
    creerVisage(toile.current!).then((x) => { if (fini) { x.fermer(); return; } m = x; avant = performance.now(); raf = requestAnimationFrame(tour); }).catch(() => ici.current.onParti());   // sans carte graphique : l'orbe reste
    return () => { fini = true; cancelAnimationFrame(raf); m?.fermer(); };
  }, [bouche, niveau]);
  return <canvas ref={toile} data-visage="" aria-hidden="true" style={{ position: "absolute", left: "50%", top: "50%", width: taille, height: taille, transform: "translate(-50%, -50%)", pointerEvents: "none" }} />;
}
