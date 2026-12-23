"use client";

/**
 * Une scène en orbite (22/12), commune à la Maison et aux Paramètres : un astre au centre, ce qu'il contient tourne autour de lui. En toucher
 * un, c'est y entrer : il vient au centre, celui d'avant se range près de l'orbe, et ce qu'il contient jaillit DE LUI. Revenir fait le
 * chemin inverse. Une seule règle pour toutes les transitions : chaque chose sort de son parent et y rentre.
 * `sujet` : l'astre du centre se décale à gauche, relié à ses commandes (les enfants), dans une colonne qui défile.
 * La matière est celle de l'orbe (matiere.ts) : en particules quand ça bouge, en verre quand c'est posé.
 */
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import "./orbitale.css";
import { creerMatiere, type Matiere } from "./matiere";
import { jouer } from "./sons";

export type Astre = { cle: string; nom: string; forme: string; sous?: string; parent?: string; vif?: boolean; eteint?: boolean };
type Role = "centre" | "sujet" | "chemin" | "ronde";
type Corps = Astre & { role: Role; i: number; n: number; part: number };
type Phys = { x: number; y: number; s: number; vx: number; vy: number; ang: number; ne: number; part: number; vif: number; solide: number; arc: number; dit: string; attend: number; voile: number };

const TEMPO = 0.65, FORMATION = 0.9 / TEMPO, RETOUR = 0.62 / TEMPO, GRAVITE = 0.1, TAU = Math.PI * 2;
/** Au-dessus de ce nombre, ils font le tour du centre ; en dessous, ils se tiennent devant lui, en arc, et se balancent. */
const ANNEAU = 7;
const doux = (x: number) => { const u = Math.max(0, Math.min(1, x)); return u * u * (3 - 2 * u); };

export function useTaille(): { W: number; H: number; k: number } {
  const [t, setT] = useState({ W: 1920, H: 1080, k: 1 });
  useEffect(() => { const f = () => setT({ W: innerWidth, H: innerHeight, k: Math.min(innerWidth / 1920, innerHeight / 1080) }); f(); window.addEventListener("resize", f); return () => window.removeEventListener("resize", f); }, []);
  return t;
}

export default function Orbitale({ pivot, chemin, ronde, voile = null, sujet = false, leger = false, orbe, titreOrbe, onAstre, onOrbe, haut, dessus, children }: {
  pivot: Astre; chemin: Astre[]; ronde: Astre[]; sujet?: boolean; voile?: string | null;   // voile : une vue de famille est sortie de cet astre, qui s'efface
  leger?: boolean;                              // tablette : moins de points, même forme
  orbe: ReactNode; titreOrbe: string; onAstre: (cle: string) => void; onOrbe: () => void;
  haut?: ReactNode; dessus?: ReactNode; children?: ReactNode;   // haut : la ligne du haut (choix, recherche) ; dessus : un accord, un mot ; enfants : la colonne du sujet
}) {
  const { W, H, k } = useTaille(), [corps, setCorps] = useState<Corps[]>([]), ref = useRef<Corps[]>([]), phys = useRef(new Map<string, Phys>()), toile = useRef<HTMLCanvasElement>(null), els = useRef(new Map<string, HTMLDivElement>());
  const xo = sujet ? W * 0.265 : W / 2, yo = H - 84 * k - 10, geo = useRef({ W, H, k, xo, yo }), roue = useRef({ a: 0.4, but: 0.4, tient: false, main: false, x: 0, t: 0, vit: 0, trajet: 0, touche: 0, allure: 1 });
  const voileIci = useRef(voile); voileIci.current = voile;
  const seul = useRef(false); seul.current = ronde.length < ANNEAU;
  ref.current = corps; geo.current = { W, H, k, xo, yo };

  // Ce qui doit être là → les corps. Celui qui change de place voyage (il ne disparaît pas) ; les autres rentrent chez leur parent.
  const voulu = JSON.stringify([pivot, chemin, ronde, sujet]);
  useEffect(() => {
    const [pi, ch, ro, su] = JSON.parse(voulu) as [Astre, Astre[], Astre[], boolean], m = new Map<string, Corps>(), t = performance.now();
    ro.forEach((a, i) => m.set(a.cle, { ...a, role: "ronde", i, n: ro.length, part: 0 })); ch.forEach((a, i) => m.set(a.cle, { ...a, role: "chemin", i, n: ch.length, part: 0 })); m.set(pi.cle, { ...pi, role: su ? "sujet" : "centre", i: 0, n: 1, part: 0 });
    setCorps((avant) => { const out: Corps[] = avant.map((b) => { const v = m.get(b.cle); return v ? { ...b, ...v } : { ...b, part: b.part || t }; }); m.forEach((v) => { if (!out.some((b) => b.cle === v.cle)) out.push(v); }); return out; });
    roue.current.touche = 0;
  }, [voulu]);

  const vide = !corps.length;
  useEffect(() => {
    if (vide || !toile.current) return;
    let mat: Matiere | null = null; try { mat = creerMatiere(toile.current); } catch { /* pas de carte graphique : les noms suffisent */ }
    const calme = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches, P = phys.current, vivants = new Set<string>(), regard = { x: 0, y: 0 }, vise = { x: 0, y: 0 };
    let raf = 0, avant = performance.now(), tl = 0, th = 0;
    const souris = (e: PointerEvent) => { if (e.pointerType === "mouse") { vise.x = e.clientX / innerWidth - 0.5; vise.y = e.clientY / innerHeight - 0.5; } }; window.addEventListener("pointermove", souris);
    const image = (now: number) => {
      raf = requestAnimationFrame(image); const dt = Math.min(0.05, (now - avant) / 1000); if (dt < (leger ? 0.028 : 0.015)) return; avant = now;
      const { W, H, k, xo, yo } = geo.current, O = { x: xo, y: yo, r: 62 * k }, Q = roue.current, L = ref.current;
      const ob = document.querySelector("[data-orbitale-orbe]")?.getBoundingClientRect(); if (ob?.width) { O.x = ob.left + ob.width / 2; O.y = ob.top + ob.height / 2; }
      if (W !== tl || H !== th) { tl = W; th = H; mat?.taille(W, H); }
      regard.x += (vise.x - regard.x) * dt * 3; regard.y += (vise.y - regard.y) * dt * 3;
      if (!Q.tient) { if (Math.abs(Q.vit) > 0.2) { Q.but += Q.vit * dt; Q.vit *= Math.exp(-dt * 2.6); Q.touche = now; } else { Q.vit = 0; const libre = !calme && !Q.main && now - Q.touche > 1500; Q.allure += ((libre ? 1 : 0) - Q.allure) * Math.min(1, dt * 3); Q.but -= GRAVITE * Q.allure * dt; } }
      Q.a += (Q.but - Q.a) * (calme ? 1 : 1 - Math.exp(-dt * 9));
      const finis: string[] = [];
      L.forEach((c) => {
        const p0 = P.get(c.cle), par = c.parent ? P.get(c.parent) : undefined, source = par && par.ne > 0.2 ? { x: par.x, y: par.y, r: Math.max(16, par.s * 0.62) } : O;
        const large = c.n >= ANNEAU, u = c.n > 1 ? (c.i / (c.n - 1)) * 2 - 1 : 0; let ang = (c.i / Math.max(1, c.n)) * TAU + Q.a;
        const cible = (): { x: number; y: number; s: number; d: number } => {
          if (c.role === "centre") return seul.current ? { x: W / 2, y: H * 0.315, s: 142, d: 1 } : { x: W / 2, y: H * 0.35, s: 164, d: 1 };   // peu d'enfants : ils se tiennent devant, il se recule
          if (c.role === "sujet") return { x: xo, y: H * 0.4, s: 196, d: 1 };
          if (c.role === "chemin") return { x: O.x - (118 + (c.n - 1 - c.i) * 108) * k, y: O.y - 4 * k, s: 32, d: 0.55 };
          if (!large) { const e = Math.min(320 * k, (W * 0.84) / Math.max(1, c.n)), b = Math.sin(now / 2600 + c.i * 0.35) * (calme ? 0 : 16 * k); return { x: W / 2 + (c.i - (c.n - 1) / 2) * e + b, y: H * (0.675 - 0.085 * u * u) + Math.sin(now / 1500 + c.i * 1.9) * (calme ? 0 : 5 * k), s: 88 - 12 * u * u, d: 1 }; }
          const d = Math.cos(ang); return { x: W / 2 + Math.sin(ang) * Math.min(W * 0.4, H * 0.86), y: H * (0.435 + 0.25 * d) + Math.sin(now / 1200 + c.i * 1.7) * 5 * k, s: 30 + 66 * Math.pow((d + 1) / 2, 1.8), d };
        };
        let p = p0; const l = cible(), but = l.s * k;
        if (!p) { p = { x: l.x, y: l.y, s: but, vx: 0, vy: 0, ang, ne: 0, part: 0, vif: 1, solide: 0, arc: (l.x < W / 2 ? 1 : -1) * 0.75, dit: "", attend: c.role === "ronde" ? 0.42 + Math.min(0.5, c.i * 0.045) : 0, voile: 0 }; P.set(c.cle, p); }
        if (p.attend > 0) p.attend -= dt; else p.ne = Math.min(1, p.ne + dt / (calme ? 0.01 : FORMATION));
        if (c.part) p.part = Math.min(1, p.part + dt / (calme ? 0.01 : RETOUR)); else { p.part = Math.max(0, p.part - dt / 0.4);
          const rai = c.role === "ronde" ? 60 : 17, fr = c.role === "ronde" ? 13.5 : 7; if (calme) { p.x = l.x; p.y = l.y; p.s = but; } else for (let q = 0; q < 2; q++) { const e = dt / 2; p.vx += ((l.x - p.x) * rai - p.vx * fr) * e; p.vy += ((l.y - p.y) * rai - p.vy * fr) * e; p.x += p.vx * e; p.y += p.vy * e; p.s += (but - p.s) * Math.min(1, e * 4.2); } }
        const loin = Math.hypot(l.x - p.x, l.y - p.y), pose = p.ne > 0.86 && !c.part && loin < (c.role === "ronde" ? 60 : 26) * Math.max(0.5, k); p.solide = calme ? (pose ? 1 : 0) : Math.max(0, Math.min(1, p.solide + (pose ? dt / 1.25 : -dt / 0.42)));
        p.vif += ((c.eteint && c.role === "ronde" ? 0.12 : c.vif ? 0.9 : 0.45) - p.vif) * Math.min(1, dt * 3);
        p.voile += ((voileIci.current === c.cle ? 1 : 0) - p.voile) * Math.min(1, dt * 7);
        const etape = c.part ? "part" : c.role; if (etape !== p.dit && p.attend <= 0) { const cote = (l.x / W) * 2 - 1; if (etape === "part") { if (c.i % 3 === 0) jouer("ranger", { cote: cote * 0.5 }); } else if (etape === "chemin") jouer("passage", { cote, i: c.i }); else if (etape === "ronde") jouer("carte", { cote, i: c.i }); else jouer("centre"); p.dit = etape; }
        if (p.part >= 1) finis.push(c.cle);
        const fond = c.role === "ronde" && large ? 0.4 + 0.6 * Math.pow((l.d + 1) / 2, 1.2) : 1, terne = c.eteint && c.role === "ronde" ? 0.5 : 1;
        mat?.poser(c.cle, c.forme, "#a9e4ff", { x: p.x, y: p.y, taille: p.voile > 0.96 ? 0.01 : p.s, arc: p.arc, ne: p.ne, part: p.part, vif: p.vif, trouve: 0, solide: doux((p.solide * (1 - p.voile)) / 0.5), marbre: doux((p.solide * (1 - p.voile) - 0.34) / 0.66), eclat: fond * terne * (1 - p.voile), de: source, fleuve: c.role === "centre" || c.role === "sujet" ? 1 - 0.72 * p.solide : 1 }, c.role === "centre" || c.role === "sujet" ? (leger ? 12000 : undefined) : c.role === "chemin" ? 2600 : leger ? 3200 : 7000); vivants.add(c.cle);
        const el = els.current.get(c.cle); if (el) {
          const vu = (1 - p.voile) * Math.max(0, Math.min(1, (p.ne - 0.5) * 2.8)) * (1 - Math.min(1, p.part * 3.5)) * (c.role === "ronde" && large ? Math.max(0, Math.min(1, l.d * 1.7 - 0.05)) : 1);
          el.style.opacity = vu.toFixed(2); el.style.transform = `translate(${p.x.toFixed(1)}px, ${(p.y + p.s * (c.role === "chemin" ? 1.12 : 1.16)).toFixed(1)}px)`; el.style.setProperty("--r", `${(p.s * 1.02).toFixed(0)}px`); el.style.zIndex = String(10 + Math.round(l.d * 5)); const prise = !c.part && p.ne > 0.6 && (!large || c.role !== "ronde" || l.d > -0.35); if (el.dataset.prise !== String(prise)) el.dataset.prise = String(prise);
          if (c.role === "ronde" && large) el.style.setProperty("--t", (0.72 + 0.28 * Math.max(0, l.d)).toFixed(2)); else el.style.setProperty("--t", "1");
        }
      });
      vivants.forEach((c) => { if (!L.some((x) => x.cle === c)) { mat?.oter(c); vivants.delete(c); P.delete(c); } });
      mat?.rendre(now / 1000, O, regard);
      if (finis.length) setCorps((l) => l.filter((c) => !finis.includes(c.cle) || !c.part));
    };
    raf = requestAnimationFrame(image);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("pointermove", souris); mat?.fermer(); P.clear(); vivants.clear(); };
  }, [vide, leger]);

  const large = ronde.length >= ANNEAU;
  return (
    <div className="or" data-orbitale={pivot.cle} data-sujet={sujet || undefined} style={{ ["--k" as string]: k } as CSSProperties}>
      {large && !sujet && <div className="or-roue" onWheel={(e) => { const Q = roue.current, t = performance.now(); if (t - Q.t < 120) return; Q.t = t; Q.touche = t; Q.but += Math.sign(e.deltaY || e.deltaX) * (TAU / ronde.length); }} />}
      <canvas ref={toile} aria-hidden="true" />
      <div className="or-astres" onPointerDown={(e) => { if (!large || sujet) return; const Q = roue.current; Object.assign(Q, { tient: true, x: e.clientX, trajet: 0, vit: 0, t: performance.now() });
          const va = (v: PointerEvent) => { const t = performance.now(), d = (v.clientX - Q.x) / Math.min(W * 0.4, H * 0.86); Q.trajet += Math.abs(v.clientX - Q.x); Q.but += d; Q.vit = Q.vit * 0.6 + (d / Math.max(0.008, (t - Q.t) / 1000)) * 0.4; Q.x = v.clientX; Q.t = t; }, fin = () => { Q.tient = false; Q.touche = performance.now(); if (performance.now() - Q.t > 90) Q.vit = 0; window.removeEventListener("pointermove", va); window.removeEventListener("pointerup", fin); window.removeEventListener("pointercancel", fin); setTimeout(() => { Q.trajet = 0; }, 60); };
          window.addEventListener("pointermove", va); window.addEventListener("pointerup", fin); window.addEventListener("pointercancel", fin); }}>
        {large && !sujet && <div className="or-prise-roue" />}
        {corps.map((c) => (
          <div key={c.cle} ref={(e) => { if (e) els.current.set(c.cle, e); else els.current.delete(c.cle); }} className="or-mots" data-astre={c.cle} data-role={c.role} data-vif={c.vif || undefined} data-eteint={c.eteint || undefined} data-part={c.part ? "" : undefined} style={{ opacity: 0 }}>
            <button className="or-prise" aria-label={c.role === "chemin" ? `Revenir à ${c.nom}` : c.nom} tabIndex={c.role === "sujet" ? -1 : 0} disabled={!!c.part || c.role === "sujet"} onPointerEnter={(e) => { if (e.pointerType === "mouse" && c.role === "ronde") roue.current.main = true; }} onPointerLeave={() => { roue.current.main = false; }} onClick={() => { if (roue.current.trajet < 8) { roue.current.main = false; onAstre(c.cle); } }} />
            <b>{c.nom}</b>{c.sous && c.role !== "chemin" && <span>{c.sous}</span>}
          </div>))}
      </div>
      {haut && <div className="or-haut">{haut}</div>}
      {sujet && <Colonne key={pivot.cle} W={W} H={H} k={k} xo={xo}>{children}</Colonne>}
      {!sujet && children}{dessus}
      <button className="or-orbe" data-orbitale-orbe="" aria-label={titreOrbe} title={titreOrbe} onClick={onOrbe} style={{ left: xo, top: yo, width: 480 * k * 0.4, height: 480 * k * 0.4 }}>{orbe}</button>
    </div>);
}

/** Les commandes du sujet : des blocs de verre le long d'un fil de lumière qui part de lui. */
function Colonne({ W, H, k, xo, children }: { W: number; H: number; k: number; xo: number; children: ReactNode }) {
  const g = W * 0.505, x0 = xo + 205 * k, y0 = H * 0.4, xf = g - 26 * k;
  return <>
    <svg className="or-fil" aria-hidden="true"><path pathLength={100} d={`M${x0} ${y0}C${x0 + (xf - x0) * 0.55} ${y0} ${xf} ${y0 - 60 * k} ${xf} ${H * 0.3}V${96 * k + 40}`} /><path pathLength={100} d={`M${x0} ${y0}C${x0 + (xf - x0) * 0.55} ${y0} ${xf} ${y0 + 60 * k} ${xf} ${H * 0.52}V${H - 40}`} /></svg>
    <div className="or-colonne" data-maison-defile="" style={{ left: g, right: Math.max(18, 40 * k) }}>{children}</div>
  </>;
}
