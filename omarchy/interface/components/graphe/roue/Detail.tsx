"use client";

/**
 * Le détail d'un point, en constellation autour de la carte détachée de la roue (22/12). Pas de fenêtre ni de grille : chaque
 * carte a la forme de ce qu'elle contient (une mesure, un appareil, un maillon, une tâche, une phrase à Jarvis), des fils coudés
 * les relient et portent un mot, le maillon cassé clignote. Tout se déplace à la main. La carte de la roue, elle, est dans la
 * scène 3D : on la jette dans l'orbe. Inspiration du dessin : Gsms-isomorph, sans rien reprendre de son code.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type MutableRefObject, type PointerEvent as Pointe, type ReactNode } from "react";
import { coude, type Boite, type Pt } from "@/lib/espace/fils";
import { post } from "../espaces";
import type { Place } from "./scene";
import { RANG, type Chemin, type Constat, type PointRoue, type Serie } from "./types";

export type Poser = (p: Place) => void;
type Fil = { de: string; vers: string; mot: string; genre: "" | "casse" | "coupe" | "jarvis" };

const heure = (i: number) => `${(new Date().getHours() - 23 + i + 48) % 24} h`;

/** Le fil de Jarvis : il descend de l'orbe, puis rejoint sa carte par le côté, sans passer derrière les autres. */
function descente(a: Boite, b: Boite): { d: string; m: Pt; p: Pt; q: Pt } {
  const p = { x: a.x, y: a.y + a.h / 2 }, q = { x: b.x - b.l / 2, y: b.y }, r = Math.max(0, Math.min(26, (q.x - p.x) / 2, (q.y - p.y) / 2));
  return { d: `M${p.x} ${p.y}V${q.y - r}Q${p.x} ${q.y} ${p.x + r} ${q.y}H${q.x}`, m: q, p, q };
}

/** Une mesure sur 24 heures : un trait par heure, ce qui dépasse le seuil en couleur, le plus haut nommé. */
function Mesure({ g }: { g: Serie }) {
  const n = g.d.length, b = g.b || 0, m = Math.max(...g.d, g.s || 0, b + 1), y = (v: number) => 66 - (Math.max(0, v - b) / (m - b)) * 50, l = 340 / n, haut = g.d.indexOf(Math.max(...g.d));
  return (
    <svg viewBox="0 0 340 86" role="img" aria-label={g.t}>
      {!!g.s && <><line x1={0} x2={340} y1={y(g.s)} y2={y(g.s)} stroke="var(--doux)" strokeDasharray="2 6" /></>}
      {g.d.map((v, i) => <line key={i} x1={(i + 0.5) * l} x2={(i + 0.5) * l} y1={66} y2={y(v)} stroke={!g.s || v >= g.s ? "var(--c)" : "var(--doux)"} strokeOpacity={!g.s || v >= g.s ? 1 : 0.45} strokeWidth={Math.min(7, l * 0.55)} strokeLinecap="round"><title>{`${g.l?.[i] ?? heure(i)} : ${v}${g.u}`}</title></line>)}
      <text x={Math.max(20, Math.min(320, (haut + 0.5) * l))} y={6} textAnchor="middle" fontSize={15} fontWeight={600} fill="var(--c)">{g.d[haut]}{g.u}</text>
      <text x={0} y={84} fontSize={12} fill="var(--doux)">{g.l?.[0] ?? heure(0)}</text><text x={340} y={84} fontSize={12} textAnchor="end" fill="var(--doux)">{g.l?.[n - 1] ?? heure(n - 1)}</text>
    </svg>);
}

/** Les boîtes du chemin, de gauche à droite selon ce qui mène à quoi. */
function ranger(c: Chemin): Map<string, [number, number]> {
  const rang = new Map(c.boites.map((b) => [b.id, 0])); for (let k = 0; k < c.boites.length; k++) for (const l of c.liens) rang.set(l.vers, Math.max(rang.get(l.vers) || 0, (rang.get(l.de) || 0) + 1));
  const par = new Map<number, string[]>(); for (const b of c.boites) { const r = rang.get(b.id) || 0; par.set(r, [...(par.get(r) || []), b.id]); }
  return new Map([...par].flatMap(([x, ids]) => ids.map((id, y) => [id, [x, y]] as [string, [number, number]])));
}

export function Detail({ p, chemin, poser, demande, onConfier }: { p: PointRoue; chemin?: Chemin; poser: MutableRefObject<Poser | null>; demande: MutableRefObject<string>; onConfier: () => void }) {
  const r = p.r as Constat, calque = useRef<HTMLDivElement>(null), plan = useRef<HTMLDivElement>(null), svg = useRef<SVGSVGElement>(null), lache = useRef<HTMLDivElement>(null), cible = useRef<SVGCircleElement>(null);
  const [etape, setEtape] = useState(0), [relit, setRelit] = useState(false), [q, setQ] = useState(r.q || `Surveille « ${p.n} » et préviens-moi si ça change.`);
  demande.current = q;
  const mal = RANG[r.v] >= 2 || p.v === "pause", cote = p.v === "pause";
  useEffect(() => { setRelit(false); setEtape(0); }, [r]);
  const refaire = useCallback(() => { setRelit(true); post(`graphe:controle refaire ${p.code}`); }, [p.code]);

  // Où va chaque carte, sur un plan de 1920 × 993 : posées librement, jamais en grille.
  const place = useMemo(() => {
    const m = new Map<string, Pt>([["sens", { x: 1500, y: 300 }], ["jarvis", { x: 985, y: 818 }], ["tache", { x: 1475, y: 800 }]]);
    if (chemin) { const g = ranger(chemin), cols = Math.max(...[...g.values()].map((v) => v[0])) + 1, pas = Math.min(300, 1010 / cols); for (const [id, [x, y]] of g) m.set(`b-${id}`, { x: 935 + x * pas + y * 34, y: 500 + y * 104 + (x % 2) * 22 }); if ([...g.values()].some((v) => v[1] > 0)) { m.get("tache")!.y += 36; m.get("jarvis")!.y += 30; } }
    return m;
  }, [chemin]);
  const fils = useMemo<Fil[]>(() => {
    const f: Fil[] = [{ de: "carte", vers: "sens", mot: r.serie ? "mesure" : r.appareils.length ? "appareils" : "constat", genre: "" }, { de: "orbe", vers: "jarvis", mot: "", genre: "jarvis" }], casse = chemin?.liens.find((l) => l.casse);
    if (chemin?.boites[0]) f.push({ de: "carte", vers: `b-${chemin.boites[0].id}`, mot: "chemin", genre: "" }, ...chemin.liens.map((l): Fil => ({ de: `b-${l.de}`, vers: `b-${l.vers}`, mot: l.mot, genre: l.casse ? "casse" : l.coupe ? "coupe" : "" })));
    f.push({ de: casse ? `b-${casse.de}` : "carte", vers: "tache", mot: "à vous", genre: "" });
    return f;
  }, [chemin, r]);

  // Les cartes naissent de celle de la roue, puis rejoignent leur place avec un peu d'élan ; les fils suivent, même quand on les déplace.
  const etat = useRef({ de: null as Place | null, x: new Map<string, { x: number; y: number; vx: number; vy: number; a: number; t: number }>(), tir: new Map<string, Pt>(), cartes: new Map<string, HTMLDivElement>(), avant: 0, sx: 0, sy: 0 });
  const vivant = useRef({ place, fils }); vivant.current = { place, fils };
  const ref = useCallback((id: string) => (el: HTMLDivElement | null) => { if (el) etat.current.cartes.set(id, el); else etat.current.cartes.delete(id); }, []);
  useLayoutEffect(() => {
    const E = etat.current, calme = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches; E.avant = performance.now();
    poser.current = (de) => {
      const c = calque.current, now = performance.now(), dt = Math.min(0.04, (now - E.avant) / 1000); if (!c || !svg.current) return; E.avant = now; E.de = de;
      const W = c.clientWidth, H = c.clientHeight, f = Math.min(W / 1920, H / 993), ox = (W - 1920 * f) / 2, oy = (H - 993 * f) / 2, B = new Map<string, Boite>([["carte", { x: de.x, y: de.y, l: de.l, h: de.h }], ["orbe", { x: de.ox, y: de.oy, l: de.or * 2, h: de.or * 2 }]]), op = new Map<string, number>();
      [...E.cartes].forEach(([id, el]) => {
        const but = vivant.current.place.get(id); if (!but) return; const tir = E.tir.get(id) || { x: 0, y: 0 }, bx = ox + but.x * f + tir.x, by = oy + but.y * f + tir.y;
        let s = E.x.get(id); if (!s) { s = { x: de.x, y: de.y, vx: 0, vy: 0, a: 0, t: -0.55 - E.x.size * 0.075 }; E.x.set(id, s); }
        s.t += dt; if (s.t > 0 || calme) { s.a = calme ? 1 : Math.min(1, s.a + dt * 2.6); if (calme) { s.x = bx; s.y = by; } else for (let k = 0; k < 2; k++) { const h = dt / 2; s.vx += ((bx - s.x) * 95 - s.vx * 14.5) * h; s.vy += ((by - s.y) * 95 - s.vy * 14.5) * h; s.x += s.vx * h; s.y += s.vy * h; } }
        const g = (0.25 + 0.75 * s.a) * Math.max(0.78, Math.min(1.1, f)), fl = calme ? 0 : Math.sin(now / 1300 + but.x) * 3; el.style.transform = `translate(${s.x}px, ${s.y + fl}px) translate(-50%, -50%) scale(${g})`; el.style.opacity = String(s.a);
        B.set(id, { x: s.x, y: s.y + fl, l: el.offsetWidth * g, h: el.offsetHeight * g }); op.set(id, s.a);
      });
      const gs = svg.current.querySelectorAll<SVGGElement>("g[data-fil]");
      vivant.current.fils.forEach((l, i) => {
        const a = B.get(l.de), b = B.get(l.vers), g = gs[i]; if (!g) return; if (!a || !b) { g.style.opacity = "0"; return; }
        const { d, m, p: u, q: v } = l.genre === "jarvis" ? descente(a, b) : coude(a, b), [t, mot, b1, b2, lum] = [...g.children] as SVGElement[]; t.setAttribute("d", d); mot.setAttribute("x", String(m.x)); mot.setAttribute("y", String(m.y)); b1.setAttribute("cx", String(u.x)); b1.setAttribute("cy", String(u.y)); b2.setAttribute("cx", String(v.x)); b2.setAttribute("cy", String(v.y));
        g.style.opacity = String(Math.pow(Math.min(op.get(l.de) ?? 1, op.get(l.vers) ?? 1), 3));
        const L = (t as SVGPathElement).getTotalLength(), k = (now / 1500 + i * 0.31) % 1, w = (t as SVGPathElement).getPointAtLength(L * (l.genre === "casse" ? Math.min(k, 0.46) : k)); lum.setAttribute("cx", String(w.x)); lum.setAttribute("cy", String(w.y)); lum.style.opacity = l.genre === "coupe" ? "0" : l.genre === "casse" && k > 0.46 ? String(Math.max(0, 1 - (k - 0.46) * 4)) : "1";   // la lumière bute sur le maillon cassé
      });
      cible.current?.setAttribute("cx", String(de.ox)); cible.current?.setAttribute("cy", String(de.oy)); cible.current?.setAttribute("r", String(de.or * 1.5)); if (lache.current) lache.current.style.transform = `translate(${de.ox}px, ${de.oy + de.or * 1.5 + 14}px) translateX(-50%)`;
    };
    return () => { poser.current = null; };
  }, [poser]);

  // Prendre une carte et la poser ailleurs.
  const prendre = (id: string) => (e: Pointe<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest("button,textarea")) return; const el = e.currentTarget, t = etat.current.tir.get(id) || { x: 0, y: 0 }, x0 = e.clientX - t.x, y0 = e.clientY - t.y; el.setPointerCapture(e.pointerId); el.style.zIndex = "5";
    const va = (v: PointerEvent) => etat.current.tir.set(id, { x: v.clientX - x0, y: v.clientY - y0 }), fin = () => { el.removeEventListener("pointermove", va); el.style.zIndex = ""; };
    el.addEventListener("pointermove", va); el.addEventListener("pointerup", fin, { once: true }); el.addEventListener("pointercancel", fin, { once: true });
  };
  const carte = (id: string, genre: string, l: number, corps: ReactNode) => <div key={id} ref={ref(id)} data-carte-iso={id} className={`ro-k ${genre} v-${p.v}`} style={{ width: l, opacity: 0 }} onPointerDown={prendre(id)}>{corps}</div>;
  const suite = r.etapes[etape], dernier = etape >= r.etapes.length - 1;

  return (
    <div ref={calque} className="ro-iso" data-detail-roue={p.code}>
      <svg ref={svg}>{fils.map((l) => <g key={`${l.de}>${l.vers}`} data-fil="" className={`v-${p.v}`} style={{ opacity: 0 }}><path className={`ro-fil ${l.genre}`} /><text className={`ro-mot ${l.genre}`}>{l.mot}</text><circle className="ro-bout" r={3.4} /><circle className="ro-bout" r={3.4} /><circle r={3} fill={l.genre === "casse" ? "var(--c)" : "var(--accent)"} /></g>)}
        <circle ref={cible} className="ro-cible" /></svg>
      <div ref={plan} className="ro-plan">
        {carte("sens", "sens", r.serie ? 382 : 330, <><p>{r.w || (r.v === "rien" ? "Je n'ai pas pu lire ce point. Ça ne veut pas dire qu'il va mal." : `${r.d}. Rien à signaler.`)}</p>{r.serie && <Mesure g={r.serie} />}
          {r.appareils.map((a) => <div key={a.cle} className="app"><span><b>{a.nom}</b><span className="petit">{a.marque}</span></span><button onClick={() => post(`graphe:controle reconnu ${a.cle}`)}>C'est à moi</button></div>)}</>)}
        {chemin?.boites.map((b) => carte(`b-${b.id}`, `boite${chemin.liens.some((l) => l.casse && l.vers === b.id) ? " mal" : ""}`, 178, <><b>{b.nom}</b><span className="petit">{b.quoi}</span></>))}
        {carte("tache", "tache", 340, suite && !relit
          ? <><button className="ro-rond" aria-label={`Fait : ${suite}`} title="C'est fait" onClick={() => (dernier ? refaire() : setEtape(etape + 1))} /><div><b key={etape}>{suite}</b><p className="petit">{r.etapes.length > 1 ? `Étape ${etape + 1} sur ${r.etapes.length}. ` : ""}{dernier ? "Je revérifie ensuite." : "Cochez quand c'est fait."}</p>{mal && <button className="ro-lien" onClick={() => post(`graphe:controle cote ${p.code}`)}>{cote ? "Remettre dans la roue" : "Mettre de côté"}</button>}</div></>
          : <div><b>{relit ? "Je revérifie…" : mal ? "Rien à faire de votre côté" : r.v === "rien" ? "À revérifier" : "Tout va bien ici"}</b><div className="ro-rang"><button className="ro-lien" disabled={relit} onClick={refaire}>Revérifier</button>{mal && <button className="ro-lien" onClick={() => post(`graphe:controle cote ${p.code}`)}>{cote ? "Remettre dans la roue" : "Mettre de côté"}</button>}</div></div>)}
        {carte("jarvis", "jarvis", 400, <><p className="petit">Jarvis peut s'en occuper</p><textarea aria-label="La demande à Jarvis" rows={2} value={q} onChange={(e) => setQ(e.target.value)} onFocus={() => post("kbd:chat")} onBlur={() => post("kbd:off")} /><div className="ro-rang"><button className="fort" disabled={!q.trim()} onClick={onConfier}>Confier à Jarvis</button><span className="petit">ou jetez la carte dans l'orbe</span></div></>)}
      </div>
      <div ref={lache} className="ro-lache">Lâchez, je m'en occupe</div>
    </div>);
}
