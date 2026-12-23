"use client";

/**
 * L'hôte des vues de famille (22/12) : il tient la toile, le temps, les mots et le doigt ; chaque famille (scenes-*.ts) ne décrit que ce qu'elle montre.
 * Le déroulé est le même pour toutes (moteur.ts) : la forme de la famille attend au centre tant que Jarvis lit, puis s'ouvre en traînées qui se
 * posent, le verre prend, les mots arrivent. Quand on part, les mots s'effacent et la matière est aspirée par l'orbe.
 */
import { useEffect, useRef } from "react";
import type { Expert } from "@/components/hud/useJarvisLive";
import type { Sys } from "@/components/hud/SystemHud";
import { jouer } from "@/components/hud/sons";
import { boite, borne, lisse, moteur, px, type Corps, type Moteur, type V3 } from "./moteur";
import { ECHEC, SCENES } from "./scenes";
import "./familles.css";

export type Vif = { sys: Sys | null; experts: Expert[] };
export type Contenu = Record<string, unknown>;
export type Pose = { s?: number; a?: number; z?: number; ry?: number; rx?: number; flou?: number };
export type Plaque = Corps & { el: HTMLElement; poser: (x: number, y: number, k: number, p?: Pose & { o?: number }) => void };
export type Outils = Moteur & {
  v: Contenu; vif: Vif; t: number; dt: number; calme: boolean;
  /** Un texte (la première ligne en gras) ; avec `clic`, c'est un bouton. */
  mot: (cle: string, lignes: (string | false | null | undefined)[], classe?: string, clic?: () => void) => HTMLElement;
  /** Pose un mot dans la scène ; `a` : −1 à gauche du point, 0 à sa droite, 1 centré. */
  M: (cle: string, x: number, y: number, o: number, p?: Pose) => void;
  /** Une surface : ses points d'abord, puis ce qu'elle porte. */
  plaque: (cle: string, w: number, h: number, classe: string, clic?: () => void) => Plaque;
  trait: (cle: string, d: string, o: number, classe?: string) => void;
  /** Où en est la naissance d'un corps, `r` secondes après l'ouverture ; `k` la multiplie. */
  naitre: (c: Corps, r?: number, d?: number, k?: number) => void;
  op: (r?: number, d?: number) => number;
  /** Une valeur qui rejoint doucement sa cible ; une autre qui avance à vitesse constante. Toutes deux partent de 0. */
  vers: (cle: string, cible: number, vit?: number, depart?: number) => number; avance: (cle: string, cible: number, duree?: number) => number; rejouer: (...cles: string[]) => void;
  agir: (action: string, apres?: number) => void; surScene: (f: { debut?: (x: number, y: number) => void; bouge: (dx: number, dy: number, x: number, y: number) => void; fin?: (x: number, y: number) => void }) => void;
  son: typeof jouer;
};
export type Scene = (o: Outils) => () => void;
export const aUneVue = (cle: string | null) => !!cle && cle in SCENES;
/** Le temps que la forme de la famille arrive au centre avant de s'ouvrir, et celui de l'aspiration. */
const ARRIVEE = 0.75, ASPIRE = 0.72;

export default function VueFamille({ cle, nom, contenu, vif, part, centre, orbe, W, H, onPret, onAgir }: { cle: string; nom: string; contenu: Contenu | null; vif: Vif; part: boolean; centre: { x: number; y: number }; orbe: { x: number; y: number }; W: number; H: number; onPret: (cle: string) => void; onAgir: (action: string) => void }) {
  const hote = useRef<HTMLDivElement>(null), mots = useRef<HTMLDivElement>(null), svg = useRef<SVGSVGElement>(null), prise = useRef<HTMLDivElement>(null), ici = useRef({ contenu, vif, part, centre, orbe, W, H, onPret, onAgir }); ici.current = { contenu, vif, part, centre, orbe, W, H, onPret, onAgir };
  useEffect(() => {
    let m: Moteur; try { m = moteur(); } catch { return; }
    const calme = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches, els = new Map<string, HTMLElement>(), traits = new Map<string, SVGPathElement>(), val = new Map<string, number>(), minuteurs: ReturnType<typeof setTimeout>[] = []; let image: (() => void) | null = null, raf = 0, avant = performance.now(), ne = avant / 1000, asp = 0, geste: { bouge: (dx: number, dy: number, x: number, y: number) => void; debut?: (x: number, y: number) => void; fin?: (x: number, y: number) => void } | null = null;
    m.vider(); m.taille(ici.current.W, ici.current.H); m.toile.className = "fv-toile"; hote.current!.prepend(m.toile);
    const monde = (p: { x: number; y: number }) => { const [x, y] = m.scene(p.x, p.y); return px(x, y); }, vus = new Set<string>();
    const o = Object.assign(Object.create(m) as Moteur, {
      v: {}, vif: ici.current.vif, t: 0, dt: 0, calme, son: jouer,
      mot(k: string, lignes: (string | false | null | undefined)[], classe = "", clic?: () => void) {
        let el = els.get(k); const l = lignes.filter((x): x is string => !!x), txt = l.join("\n");
        if (!el) { el = document.createElement(clic ? "button" : "div"); el.className = `fv-m ${classe}`; el.dataset.mot = k; mots.current!.append(el); els.set(k, el); }
        const c = `fv-m ${classe}`; if (!el.classList.contains("fv-plaque") && el.className !== c) el.className = c; if (clic) el.onclick = clic; if (el.dataset.txt !== txt) { el.dataset.txt = txt; el.replaceChildren(...l.map((x, i) => { const n = document.createElement(i ? "span" : "b"); n.textContent = x; return n; })); }
        return el;
      },
      M(k: string, x: number, y: number, op: number, { s = 1, a = 0, z = 0, ry = 0, rx = 0, flou = 0 }: Pose = {}) {
        const el = els.get(k); if (!el) return; vus.add(k); const O = borne(op) * borne(1 - asp * 5), [X, Y] = m.page(x, y), E = m.e; el.style.opacity = O.toFixed(3); el.style.visibility = O < 0.01 ? "hidden" : "visible"; el.style.pointerEvents = O > 0.5 && (el.onclick || el.dataset.vivant) ? "auto" : "none"; if (O < 0.01) return;
        el.style.transform = `translate3d(${X.toFixed(1)}px,${Y.toFixed(1)}px,${(z * 133.7 * E).toFixed(1)}px)${ry ? ` rotateY(${ry.toFixed(3)}rad)` : ""}${rx ? ` rotateX(${rx.toFixed(3)}rad)` : ""} scale(${(s * E).toFixed(4)}) translate(${a === 1 ? -50 : a === -1 ? -100 : 0}%,-50%)`; el.style.filter = flou > 0.2 ? `blur(${flou.toFixed(1)}px)` : "";
      },
      plaque(k: string, w: number, h: number, classe: string, clic?: () => void): Plaque {
        const c = m.ajouter(m.objet([boiteFine(w, h)], Math.round(700 + (w * h) / 60), { bords: 0.5, R: h / 267, verre: 1.3 })), el = o.mot(k, [], `fv-plaque ${classe}`, clic); el.style.width = `${w}px`; el.style.height = `${h}px`; let k0 = 0;
        return { ...c, el, poser(x, y, n, p = {}) { const q = px(x, y, p.z || 0); c.o.position.copy(q); c.o.rotation.set(-(p.rx || 0), p.ry || 0, 0); c.o.scale.setScalar(p.s ?? 1); c.u.uNe.value = calme ? (n > 0.5 ? 1 : 0) : n; c.o.visible = n > 0.002; k0 = lisse((n - 0.8) / 0.2); c.u.uEcl.value = (p.o ?? 1) * (1 - 0.55 * k0); o.M(k, x, y, k0 * (p.o ?? 1), { ...p, a: 1 }); } };
      },
      trait(k: string, d: string, op: number, classe = "") { let p = traits.get(k); if (!p) { p = document.createElementNS("http://www.w3.org/2000/svg", "path"); svg.current!.append(p); traits.set(k, p); } vus.add(`~${k}`); if (p.getAttribute("class") !== classe) p.setAttribute("class", classe); p.setAttribute("d", d || "M0 0"); p.style.opacity = (borne(op) * borne(1 - asp * 5)).toFixed(3); },
      naitre(c: Corps, r = 0, d = 1.25, k = 1) { const n = calme ? 1 : borne((o.t - r) / d); c.u.uNe.value = n * k; c.o.visible = n * k > 0.002; },
      op: (r = 0, d = 0.5) => lisse((o.t - 1 - r) / d),
      vers(k: string, cible: number, vit = 5, depart = 0) { const v = val.get(k) ?? depart, n = calme ? cible : v + (cible - v) * (1 - Math.exp(-o.dt * vit)); val.set(k, n); return n; },
      avance(k: string, cible: number, duree = 1) { const v = val.get(k) ?? 0, p = calme ? 1 : o.dt / duree, n = v < cible ? Math.min(cible, v + p) : Math.max(cible, v - p); val.set(k, n); return n; },
      rejouer(...k: string[]) { k.forEach((x) => val.delete(x)); },
      agir(a: string, apres = 0) { minuteurs.push(setTimeout(() => ici.current.onAgir(a), apres)); },
      surScene(f: NonNullable<typeof geste>) { geste = f; prise.current!.style.pointerEvents = "auto"; },
    }) as Outils;
    const p = prise.current!, ou = (e: PointerEvent) => m.scene(e.clientX - hote.current!.getBoundingClientRect().left, e.clientY - hote.current!.getBoundingClientRect().top); let tient: [number, number] | null = null;
    const bas = (e: PointerEvent) => { if (!geste) return; p.setPointerCapture(e.pointerId); tient = ou(e); geste.debut?.(...tient); }, va = (e: PointerEvent) => { if (!tient || !geste) return; const q = ou(e); geste.bouge(q[0] - tient[0], q[1] - tient[1], ...q); tient = q; }, lache = (e: PointerEvent) => { if (tient) geste?.fin?.(...ou(e)); tient = null; };
    p.addEventListener("pointerdown", bas); p.addEventListener("pointermove", va); p.addEventListener("pointerup", lache); p.addEventListener("pointercancel", lache);
    const tour = (now: number) => {
      raf = requestAnimationFrame(tour); const dt = Math.min(0.05, (now - avant) / 1000); if (dt < 0.012 || !mots.current || !svg.current) return; avant = now; const I = ici.current, s = now / 1000; m.taille(I.W, I.H); mots.current!.style.perspective = `${(2005 * m.e).toFixed(0)}px`; svg.current!.setAttribute("viewBox", `${m.scene(0, 0)[0]} ${m.scene(0, 0)[1]} ${I.W / m.e} ${I.H / m.e}`);
      if (!image) { if (!I.contenu || I.part || s - ne < (calme ? 0 : ARRIVEE)) return; o.v = I.contenu; (m.G.uDe.value as V3).copy(monde(I.centre)); m.G.uAsp.value = 0; image = (I.contenu.erreur ? ECHEC : SCENES[cle])(o); ne = s; I.onPret(cle); jouer("familles"); }
      o.v = I.contenu || o.v; o.vif = I.vif; o.dt = dt; o.t = s - ne; m.G.uT.value = s % 3600; (m.G.uVers.value as V3).copy(monde(I.orbe)); asp = I.part ? borne(asp + dt / (calme ? 0.01 : ASPIRE)) : 0; m.G.uAsp.value = asp;
      vus.clear(); image(); els.forEach((el, k) => { if (!vus.has(k)) { el.style.visibility = "hidden"; el.style.opacity = "0"; el.style.pointerEvents = "none"; } }); traits.forEach((el, k) => { if (!vus.has(`~${k}`)) el.style.opacity = "0"; }); m.rendre();
      if (hote.current) hote.current.dataset.pret = o.t > 2 ? "1" : "";
    };
    raf = requestAnimationFrame(tour);
    return () => { cancelAnimationFrame(raf); minuteurs.forEach(clearTimeout); p.removeEventListener("pointerdown", bas); p.removeEventListener("pointermove", va); p.removeEventListener("pointerup", lache); p.removeEventListener("pointercancel", lache); m.toile.remove(); m.vider(); };
  }, [cle]);
  return <div ref={hote} className="fv" data-famille={cle} data-part={part || undefined} aria-label={nom}><div ref={prise} className="fv-prise" /><svg ref={svg} aria-hidden="true" /><div ref={mots} className="fv-mots" /></div>;
}

const boiteFine = (w: number, h: number) => boite((w / 1600) * 11.968, (h / 1000) * 7.48, 0.02);
