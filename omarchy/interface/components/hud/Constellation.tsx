"use client";

/**
 * L'interface principale en constellation (essai du 22/12, règles : docs/VISION-INTERFACE.md). Elle prend la place de Stage.tsx quand
 * l'essai est allumé, avec les MÊMES fenêtres et le même contenu ; seule leur vie change :
 *   - une fenêtre naît de l'orbe et lui reste reliée par un fil ; deux par côté, décalées, avec du vide autour ;
 *   - on la prend par son titre et on la pose où l'on veut ; jetée dans l'orbe, elle est rangée ; jetée hors de l'écran, elle se ferme ;
 *   - les boutons font la même chose, pour qui ne glisse pas.
 *   - une fiche très large prend le milieu : l'orbe descend, petite, en bas, et les autres fiches se rangent en une colonne à côté ;
 *   - devant, derrière, repliée sur son titre : à la voix, au clic ou au toucher (onOrdre, JarvisHolo). En retrait, elle recule et s'estompe.
 * L'orbe et l'anneau de ses jauges ne sont jamais couverts au départ. Ce qui ne tient pas se lit par pages, comme avant.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as Pointe } from "react";
import "@/components/polices.css";
import "./constellation.css";
import { depuisOrbe, parLeBas, type Boite } from "@/lib/espace/fils";
import { enPages, zones } from "@/lib/espace/zones";
import { jouer } from "./sons";
import { profondeurs, type Appel, type PanelSpec } from "./Stage";

type Etat = { x: number; y: number; vx: number; vy: number; a: number; part: number; g: number };
/** Le mot du fil : ce que cette fenêtre est pour la demande. */
const mot = (id: string) => (/^md-|^live-/.test(id) ? "lecture" : /^res-/.test(id) ? "trouvé" : /^mail|^gm/.test(id) ? "reçu" : /^ag-/.test(id) ? "prévu" : /^wx/.test(id) ? "météo" : /^term|^wf/.test(id) ? "en cours" : /^lib/.test(id) ? "à choisir" : /^pw-/.test(id) ? "à vous" : "");

export default function Constellation({ panels, W, H, cx, cy, k, orbR, R, reserveBas, reserveBasL = 0, orbe: bas, centre = null, appel, onFermer, onRanger, onAgrandir, onOrdre }: {
  centre?: { x: number; y: number; r: number } | null;   // pendant un service : les fenêtres sortent de la forme qui a pris la place de l'orbe
  orbe: { y: number; e: number }; appel: Appel | null; onOrdre: (id: string, op: string) => void;   // où l'orbe se tient, et son échelle
  panels: PanelSpec[]; W: number; H: number; cx: number; cy: number; k: number; orbR: number; R: number; reserveBas: number; reserveBasL?: number;
  onFermer: (id: string) => void; onRanger: (id: string) => void; onAgrandir: (id: string) => void;
}) {
  const nes = useRef(new Map<string, number>()), [, tic] = useState(0), t = Date.now();
  for (const id of [...nes.current.keys()]) if (!panels.some((p) => p.id === id)) nes.current.delete(id);
  panels.forEach((p) => { if (!nes.current.has(p.id)) nes.current.set(p.id, t + (p.delay ?? 0)); });
  const nee = (p: PanelSpec) => (nes.current.get(p.id) ?? 0) <= t, attend = panels.some((p) => !nee(p));
  useEffect(() => { if (!attend) return; const i = setInterval(() => tic((x) => x + 1), 200); return () => clearInterval(i); }, [attend, panels]);
  const [choix, setChoix] = useState<Record<string, { page: number; cle: string }>>({}), [glisse, setGlisse] = useState<"" | "loin" | "pres">("");

  const visibles = panels.filter(nee), cle = visibles.map((p) => p.id).join("|"), geo = useMemo(() => zones({ W, H, cx, k, orbR, reserveBas, reserveBasL }), [W, H, cx, k, orbR, reserveBas, reserveBasL]);
  // Une fiche large devant : elle prend son côté et le milieu, les autres font une seule colonne de l'autre côté. En retrait, elle reste au centre, derrière.
  const large = visibles.find((p) => p.grand), front = !!large && (large.plan ?? 0) >= 0, autres = front && visibles.length > 1, colZ = large?.zone === "R" ? "L" : "R", plans = profondeurs(visibles);
  const largeL = large ? Math.min(W - 2 * geo.margin - (autres ? 300 + geo.margin : 0), (large.ajustee ? Math.max(960, large.width) : 1240) * k) : 0, colW = autres ? Math.min(geo.colW, W - 3 * geo.margin - largeL) : geo.colW;
  const cotes = (["L", "R"] as const).map((z) => {
    const pages = enPages(visibles.filter((p) => !p.grand && (front ? colZ === z : (p.zone === "R") === (z === "R")))), c = choix[z], page = c && c.cle === cle && c.page < pages.length ? c.page : Math.max(0, pages.length - 1);
    return { z, pages, page };
  });
  const montrees = new Map<string, { z: "L" | "R" | "G"; i: number; n: number }>();
  cotes.forEach(({ z, pages, page }) => pages[page]?.forEach((p, i) => montrees.set(p.id, { z, i, n: pages[page].length })));
  visibles.filter((p) => p.grand).forEach((p) => montrees.set(p.id, { z: "G", i: 0, n: 1 }));
  const largeur = (p: PanelSpec) => (p.grand ? largeL : Math.min(p.width * k, colW) * (montrees.get(p.id)?.i === 1 ? 0.94 : 1));
  const hautMax = (p: PanelSpec) => { const m = montrees.get(p.id), h = H - reserveBas - geo.haut; return m && m.n > 1 ? (h - 46 * k) / 2 : h; };

  // Le mouvement : chaque carte rejoint sa place comme tirée par un ressort. La boucle s'arrête quand plus rien ne bouge.
  const boite = useRef<HTMLDivElement>(null), svg = useRef<SVGSVGElement>(null), cartes = useRef(new Map<string, HTMLDivElement>()), etats = useRef(new Map<string, Etat>()), tirees = useRef(new Map<string, { x: number; y: number }>()), raf = useRef(0), avant = useRef(0), prise = useRef<string | null>(null), proche = useRef<string | null>(null);
  const orbeIci = useRef({ x: cx, y: cy, r: R }), signature = useRef("");
  const vue = useRef({ montrees, geo, colW, colZ, autres, basse: bas.e < 1, W, H, cx, cy, R, k, reserveBas, reserveBasL, visibles, centre }); vue.current = { montrees, geo, colW, colZ, autres, basse: bas.e < 1, W, H, cx, cy, R, k, reserveBas, reserveBasL, visibles, centre };
  const pas = useCallback((now: number) => {
    const V = vue.current, dt = Math.min(0.034, Math.max(0.001, (now - avant.current) / 1000)), calme = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches; avant.current = now; let bouge = !!prise.current;
    // L'orbe, là où elle est vraiment à cet instant (elle descend et remonte) : les fils et les cartes partent d'elle.
    const O = orbeIci.current, ob = V.centre ? null : document.querySelector("[data-orbe-boite]")?.getBoundingClientRect();
    if (ob?.width) { const n = { x: ob.left + ob.width / 2, y: ob.top + ob.height / 2, r: (V.R * ob.width) / (480 * V.k) }; if (Math.abs(n.y - O.y) + Math.abs(n.r - O.r) > 0.3) bouge = true; Object.assign(O, n); }
    if (V.centre) { if (O.y !== V.centre.y) bouge = true; Object.assign(O, { x: V.centre.x, y: V.centre.y, r: V.centre.r / 0.66 }); }
    const h = (id: string) => cartes.current.get(id)?.offsetHeight || 0, l = (id: string) => cartes.current.get(id)?.offsetWidth || 0;
    V.visibles.forEach((p) => {
      const el = cartes.current.get(p.id), m = V.montrees.get(p.id); if (!el) return;
      let s = etats.current.get(p.id); if (!s) { s = { x: O.x, y: O.y, vx: 0, vy: 0, a: 0, part: 0, g: 1 }; etats.current.set(p.id, s); jouer("carte", { i: V.visibles.indexOf(p), cote: m?.z === "L" ? -0.6 : 0.6 }); }
      if (!m) { el.style.transform = "translate(-6000px, 0)"; s.a = 0; s.x = O.x; s.y = O.y; s.vx = s.vy = 0; return; }
      const w = l(p.id), libre = Math.max(0, V.colW - w), bas = V.H - V.reserveBas - (m.z === "L" ? V.reserveBasL : 0), A = bas - V.geo.haut; let x: number, y: number;
      if (m.z === "G") { x = V.autres ? (V.colZ === "R" ? V.W - V.colW - V.geo.margin : V.W + V.colW + V.geo.margin) / 2 : V.W / 2; y = V.geo.haut + A / 2; } else {
        const pair = V.visibles.filter((q) => { const n = V.montrees.get(q.id); return n?.z === m.z; }).map((q) => h(q.id)), tot = pair.reduce((a, b) => a + b, 0) + (pair.length - 1) * 46 * V.k, y0 = V.geo.haut + Math.max(0, (A - tot) * (pair.length > 1 ? 0.45 : 0.42)), dec = pair.length > 1 ? (m.i ? 0.92 : 0.12) : 0.6;
        y = y0 + (m.i ? pair[0] + 46 * V.k : 0) + h(p.id) / 2; x = m.z === "L" ? V.geo.margin + libre * dec + w / 2 : V.W - V.geo.margin - libre * dec - w / 2;
      }
      const d = tirees.current.get(p.id); if (d) { x += d.x; y += d.y; }
      if (s.part) { x = O.x; y = O.y; }                        // jetée dans l'orbe : elle y plonge
      const raide = prise.current === p.id ? 900 : 38, frein = prise.current === p.id ? 52 : 8.9;
      if (calme) { s.x = x; s.y = y; s.a = s.part ? 0 : 1; } else { for (let i = 0; i < 3; i++) { const q = dt / 3; s.vx += ((x - s.x) * raide - s.vx * frein) * q; s.vy += ((y - s.y) * raide - s.vy * frein) * q; s.x += s.vx * q; s.y += s.vy * q; } s.a = s.part ? Math.max(0, s.a - dt * 1.85) : Math.min(1, s.a + dt * 1.5); }
      const recul = (p.plan ?? 0) < 0 && prise.current !== p.id, petit = proche.current === p.id || s.part ? 0.42 : recul ? 0.88 : 1; s.g = calme ? petit : s.g + (petit - s.g) * (1 - Math.exp(-dt * 7.5)); if (Math.abs(petit - s.g) < 0.004) s.g = petit;   // près de l'orbe, elle se fait petite
      const pose = s.g === petit && Math.abs(x - s.x) + Math.abs(y - s.y) < 0.4 && Math.abs(s.vx) + Math.abs(s.vy) < 4 && s.a >= 1; if (pose) { s.x = x; s.y = y; s.vx = s.vy = 0; } else bouge = true;
      const g = (0.12 + 0.88 * s.a * (2 - s.a)) * s.g, H2 = h(p.id), X = s.x - w / 2, Y = s.y - H2 / 2, inc = pose ? "" : ` rotateY(${Math.max(-18, Math.min(18, s.vx * 0.012)).toFixed(2)}deg)`;
      el.style.transform = pose && petit === 1 ? `translate(${Math.round(X)}px, ${Math.round(Y)}px)` : `translate(${X.toFixed(1)}px, ${Y.toFixed(1)}px) perspective(1400px) scale(${g.toFixed(3)})${inc}`; el.style.opacity = String(Math.min(1, s.a * 1.6) * (recul ? 0.5 : 1)); el.classList.toggle("nette", pose && petit === 1);   // posée : pixels entiers, texte net
      const f = svg.current?.querySelector<SVGGElement>(`g[data-fil="${CSS.escape(p.id)}"]`); if (!f) return;
      const b: Boite = { x: s.x, y: s.y, l: w * g, h: H2 * g }, T = V.basse ? parLeBas(O, O.r * 0.66, b) : depuisOrbe(O, O.r * 0.66, b), [t1, t2, w1, b1, b2] = [...f.children] as SVGElement[]; t1.setAttribute("d", T.d); t2.setAttribute("d", T.d); w1.style.opacity = V.basse ? "0" : "1"; w1.setAttribute("x", String(T.m.x)); w1.setAttribute("y", String(T.m.y));
      b1.setAttribute("cx", String(T.p.x)); b1.setAttribute("cy", String(T.p.y)); b2.setAttribute("cx", String(T.q.x)); b2.setAttribute("cy", String(T.q.y)); f.style.opacity = String((m.z === "G" && !V.basse) || s.part || recul ? 0 : Math.pow(s.a, 3));
    });
    raf.current = bouge ? requestAnimationFrame(pas) : 0;
    // Tout est posé, ailleurs qu'avant : la page le redit au Core (JarvisHolo, « etat »).
    if (!bouge) { const sg = V.visibles.map((p) => { const s = etats.current.get(p.id); return `${p.id}:${Math.round(s?.x || 0)},${Math.round(s?.y || 0)},${s?.g}`; }).join("|"); if (sg !== signature.current) { signature.current = sg; window.dispatchEvent(new Event("jarvis-scene-posee")); } }
  }, []);
  const lancer = useCallback(() => { if (!raf.current) { avant.current = performance.now(); raf.current = requestAnimationFrame(pas); } }, [pas]);
  useLayoutEffect(() => { for (const id of [...etats.current.keys()]) if (!panels.some((p) => p.id === id)) { etats.current.delete(id); tirees.current.delete(id); } lancer(); });
  const ro = useRef<ResizeObserver | null>(null);
  useEffect(() => { const o = (ro.current = new ResizeObserver(() => lancer())); cartes.current.forEach((e) => o.observe(e)); return () => { o.disconnect(); cancelAnimationFrame(raf.current); raf.current = 0; }; }, [lancer]);
  const poser = useRef(new Map<string, (e: HTMLDivElement | null) => void>()), ref = (id: string) => { let f = poser.current.get(id); if (!f) { f = (e) => { const a = cartes.current.get(id); if (a) ro.current?.unobserve(a); if (e) { cartes.current.set(id, e); ro.current?.observe(e); } else cartes.current.delete(id); }; poser.current.set(id, f); } return f; };

  useLayoutEffect(() => {
    if (!appel) return; if (appel.place) tirees.current.delete(appel.id); const c = cotes.find((x) => x.pages.some((pg) => pg.some((p) => p.id === appel.id)));
    if (c) setChoix((v) => ({ ...v, [c.z]: { page: c.pages.findIndex((pg) => pg.some((p) => p.id === appel.id)), cle } })); lancer();
  }, [appel]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Ranger : la carte plonge dans l'orbe, qui frémit, puis la scène se replie comme avant.
  const orbe = (force: number) => window.dispatchEvent(new CustomEvent("jarvis-orbe", { detail: { force } }));
  const ranger = useCallback((id: string) => { const s = etats.current.get(id); if (!s || s.part) return; s.part = 1; orbe(1); jouer("ranger"); lancer(); setTimeout(() => onRanger(id), 640); }, [lancer, onRanger]);
  const prendre = (id: string) => (e: Pointe<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest("button") || prise.current) return; const el = e.currentTarget, carte = cartes.current.get(id)!, d0 = tirees.current.get(id) || { x: 0, y: 0 }, x0 = e.clientX - d0.x, y0 = e.clientY - d0.y; el.setPointerCapture(e.pointerId); prise.current = id; carte.classList.add("prise"); let pres = false, bougee = false;
    const va = (v: PointerEvent) => { if (!bougee && Math.hypot(v.clientX - e.clientX, v.clientY - e.clientY) < 5) return; bougee = true; tirees.current.set(id, { x: v.clientX - x0, y: v.clientY - y0 }); const O = orbeIci.current, p = Math.hypot(v.clientX - O.x, v.clientY - O.y) < Math.max(80, O.r * 0.95); if (p !== pres) orbe(p ? 0.6 : 0); pres = p; proche.current = p ? id : null; setGlisse(p ? "pres" : "loin"); lancer(); };
    const fin = (v: PointerEvent) => {
      el.removeEventListener("pointermove", va); el.removeEventListener("pointerup", fin); el.removeEventListener("pointercancel", fin); carte.classList.remove("prise"); prise.current = null; proche.current = null; setGlisse(""); if (!bougee) { if (carte.dataset.replie) onOrdre(id, "deplier"); lancer(); return; } if (v.type === "pointercancel") tirees.current.delete(id);
      else if (pres) return ranger(id); else if (v.clientX < 12 || v.clientX > innerWidth - 12 || v.clientY > innerHeight - 12) return onFermer(id); lancer();
    };
    el.addEventListener("pointermove", va); el.addEventListener("pointerup", fin); el.addEventListener("pointercancel", fin);
  };

  return (
    <div ref={boite} className="co" data-constellation="" data-glisse={glisse}>
      <svg ref={svg} aria-hidden="true">
        {visibles.filter((p) => montrees.has(p.id)).map((p) => <g key={p.id} data-fil={p.id} style={{ ["--c" as string]: p.color, opacity: 0 }}><path className="co-fil" /><path className="co-lum" /><text className="co-mot">{mot(p.id)}</text><circle className="co-bout" r={3.5} /><circle className="co-bout" r={3.5} /></g>)}
        <circle className="co-cible" cx={cx} cy={bas.y} r={Math.max(66, R * bas.e) * (glisse === "pres" ? 0.86 : 0.8)} />
      </svg>
      {visibles.map((p) => {
        const la = montrees.has(p.id), secret = p.id.startsWith("pw-");
        return (
          <div key={p.id} ref={ref(p.id)} className="co-carte" data-panel={p.id} data-cachee={!la || undefined} data-plan={(p.plan ?? 0) < 0 ? "derriere" : (p.plan ?? 0) > 0 && plans.get(p.id) === Math.max(...plans.values()) ? "devant" : undefined} data-replie={p.replie || undefined} data-grand={p.grand || undefined}
            onPointerDownCapture={(e) => { if (!secret && !(e.target as HTMLElement).closest(".co-tete button") && visibles.length > 1 && plans.get(p.id) !== Math.max(...plans.values())) onOrdre(p.id, "devant"); }} aria-hidden={!la || undefined} style={{ ["--c" as string]: p.color, width: largeur(p), maxHeight: hautMax(p), zIndex: secret ? 90 : plans.get(p.id) } as CSSProperties}>
            <div className="co-tete" onPointerDown={secret ? undefined : prendre(p.id)} onDoubleClick={() => !secret && onAgrandir(p.id)}><b>{p.title || ""}</b><span>{p.subtitle}</span>
              {!secret && <>{visibles.length > 1 && <button title={(p.plan ?? 0) < 0 ? "Remettre devant" : "Mettre derrière"} aria-label={(p.plan ?? 0) < 0 ? "Remettre devant" : "Mettre derrière"} data-acte="plan" onClick={() => onOrdre(p.id, (p.plan ?? 0) < 0 ? "devant" : "derriere")}>❐</button>}<button title={p.replie ? "Déplier" : "Replier sur son titre"} aria-label={p.replie ? "Déplier" : "Replier"} data-acte="replier" onClick={() => onOrdre(p.id, p.replie ? "deplier" : "replier")}>{p.replie ? "▿" : "–"}</button><button data-acte="taille" title={p.grand ? "Remettre à sa place" : "Agrandir"} aria-label={p.grand ? "Remettre à sa place" : "Agrandir"} onClick={() => onAgrandir(p.id)}>{p.grand ? "⤡" : "⤢"}</button><button title="Ranger dans l'orbe" aria-label="Ranger" onClick={() => ranger(p.id)}>◉</button><button title="Fermer" aria-label="Fermer" onClick={() => onFermer(p.id)}>✕</button></>}</div>
            <div className={`co-corps${p.title ? "" : " nu"}`}>{p.body}</div>
          </div>);
      })}
      {cotes.map(({ z, pages, page }) => pages.length > 1 && (
        <div key={z} className="co-pages" data-pages={z} style={{ top: geo.haut + (H - reserveBas - geo.haut) / 2, [z === "L" ? "left" : "right"]: z === "L" ? 26 : 12 * k }}>
          {pages.map((pg, i) => <button key={pg[0].id} className={i === page ? "la" : ""} style={{ ["--c" as string]: pg[0].color }} title={pg.map((p) => p.title).filter(Boolean).join(" · ")} aria-label={`Page ${i + 1} sur ${pages.length}`} onClick={() => setChoix((c) => ({ ...c, [z]: { page: i, cle } }))} />)}
        </div>))}
      <div className="co-lache" style={{ left: cx, top: bas.e < 1 ? bas.y - R * bas.e - 34 : cy + R * 0.9 + 10 }}>Lâchez, je la range</div>
    </div>);
}
