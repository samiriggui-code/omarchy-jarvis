"use client";

/**
 * Jarvis au travail (22/12, constellation) : la matière de l'orbe jaillit, traverse l'écran et DEVIENT ce qu'il consulte (matiere.ts), avec
 * ce qu'il cherche, le temps que ça prend et ce qu'il a trouvé. Tout l'écran sert : chaque source prend une grande place libre, loin de
 * l'orbe ; s'il n'y en a plus (des fiches sont là), elle se fait petite près de l'orbe. À la fin du tour, tout retourne dans l'orbe.
 *
 * Deux états (samir, 22/12) : en particules tant que ça se forme, bouge, cherche ou disparaît ; solide quand c'est là (solides.ts).
 * Un monde ouvert (`monde`) : la source choisie prend la place de l'orbe, descendue en bas ; les autres attendent en rang près d'elle. On passe
 * de l'une à l'autre : l'orbe aspire celle du centre, et la même matière en ressort sous la nouvelle forme. Ce qu'elle contient : Monde.tsx.
 *
 * Rien n'est inventé : une forme = une source que le Core dit avoir appelée (« tool ») ; « trouvé » = son résultat (« result »). Le détail et la
 * réponse arrivent déjà nettoyés par le Core (privacy) ; ce qui touche aux proches et aux messages n'est jamais écrit ici (DISCRETS).
 */
import { useEffect, useRef, useState, type CSSProperties } from "react";
import "./deploiement.css";
import "./monde.css";
import { FAMILLES, parCle, source } from "./sources";
import { creerMatiere, type Matiere } from "./matiere";
import type { Peau } from "./solides";
import { jouer } from "./sons";
import type { Appel, Expert } from "./useJarvisLive";

type Role = "tour" | "centre" | "rang" | "famille";   // du tour en cours, au centre de l'écran, en attente près de l'orbe, ou dans la vue d'ensemble
/** La vue d'ensemble : toutes les grandes familles sur une roue, couchée autour de l'orbe (samir, 22/12 : la roue du check). Elle gravite sans cesse, lentement ; la main qui
 * s'approche d'une famille l'arrête. On la fait aussi tourner à la souris, au doigt, à la molette ou aux flèches ; celle de devant est grande, celles du fond se devinent ; un clic entre dans une famille. */
export const TOUT = "tout";
/** Une seule teinte pour les mots et les fils (samir, 22/12 : pas de couleurs) : la lumière froide de l'orbe. */
export const GLACE = "#a9e4ff";
const PAS = (Math.PI * 2) / FAMILLES.length, GRAVITE = 0.13;   // radians par seconde : un tour en trois quarts de minute
type Corps = { cle: string; src: string; nom: string; c: string; n: number; detail: string; lignes: string[]; actif: boolean; ne: number; fin: number; part: number; role: Role; expert?: Expert };
type Phys = { x: number; y: number; s: number; vx: number; vy: number; ne: number; part: number; vif: number; trouve: number; place: number; arc: number; dit: string; solide: number; voile: number };
type Boite = { g: number; h: number; d: number; b: number };
/** Le rythme de samir (22/12) : entre la vitesse d'origine (1) et le ralenti (0,35). */
export const TEMPO = 0.65;
const TENUE = 1800, APRES = 4200, FORMATION = 0.92 / TEMPO, RETOUR = 0.72 / TEMPO;   // ms : vue au moins ; reste après la réponse. s : se former, rentrer
/** Les proches, les messages, les comptes : la source se voit, son contenu non. */
export const DISCRETS = new Set(["mails", "messages", "memoire", "visages", "comptes", "notes"]);
/** Les grandes places, en parts d'écran, des plus belles aux secours : [x, y, profondeur]. */
const PLACES: [number, number, number][] = [[0.268, 0.3, 1.05], [0.732, 0.3, 1.05], [0.15, 0.695, 1.12], [0.85, 0.695, 1.12], [0.093, 0.29, 0.78], [0.907, 0.29, 0.78], [0.312, 0.74, 0.74], [0.688, 0.74, 0.74]];
const ANNEAU = [-90, -52, -128, -16, -164, 20, 160];

/** Trois lignes lisibles d'une réponse : les intitulés d'une liste, les valeurs d'un objet, ou les premières phrases. */
export function extrait(texte: string): string[] {
  const court = (s: string) => { const x = s.replace(/[*#`_>|]+/g, " ").replace(/\s+/g, " ").trim(); return x.length > 74 ? `${x.slice(0, 72).trimEnd()}…` : x; }, titre = (o: Record<string, unknown>) => ["titre", "title", "nom", "name", "quoi", "objet", "label", "texte"].map((k) => o[k]).find((v) => typeof v === "string" && v) as string | undefined;
  try {
    const j: unknown = JSON.parse(texte), out: string[] = [];
    const lire = (v: unknown, cle = "") => {
      if (out.length > 2 || v == null || v === "") return;
      if (Array.isArray(v)) { const t = v.map((x) => (typeof x === "string" ? x : x && typeof x === "object" ? titre(x as Record<string, unknown>) : undefined)).filter(Boolean) as string[]; if (t.length) t.slice(0, 3 - out.length).forEach((x) => out.push(court(x))); else if (v.length) out.push(`${v.length} ${cle || "éléments"}`); }
      else if (typeof v === "object") Object.entries(v as Record<string, unknown>).forEach(([k, x]) => lire(x, k.replace(/_/g, " ")));
      else if (!/^(id|cle|uid|address|url|path)$/i.test(cle)) out.push(court(typeof v === "boolean" ? `${cle} : ${v ? "oui" : "non"}` : cle ? `${cle} : ${String(v)}` : String(v)));
    };
    lire(j); return out.slice(0, 3);
  } catch { return texte.split(/\n+|(?<=[.!?;])\s+/).map(court).filter((x) => x.length > 2 && !/^[[{"\]}]/.test(x)).slice(0, 3); }
}

/** De la poussière au réel, en deux temps qui se chevauchent : les points se figent sur la surface, puis la sculpture prend. */
const etapes = (x: number) => { const d = (v: number) => { const u = Math.max(0, Math.min(1, v)); return u * u * (3 - 2 * u); }; return { solide: d(x / 0.5), marbre: d((x - 0.34) / 0.66) }; };
/** La peau des objets : essai `?peau=` (22/12), le temps que samir choisisse. */
const peauChoisie = (): Peau => { const p = new URLSearchParams(window.location.search).get("peau"); return p === "trame" || p === "lignes" ? p : "poussiere"; };

export default function Deploiement({ appels, experts, repos, W, H, k, orbe, monde = null, ouvert = null, rang = [], centre = null, onMonde }: {
  appels: Appel[]; experts: Expert[]; repos: boolean;      // repos : le tour est fini, plus rien ne cherche
  W: number; H: number; k: number; monde?: string | null; ouvert?: string | null; rang?: string[]; onMonde?: (cle: string) => void; centre?: { y: number; r: number } | null;   // centre : pendant un service, la forme se tient plus haut (Service.tsx)
  orbe: { x: number; y: number; r: number };   // où l'orbe se tient (la vraie position est relue à chaque image)
}) {
  const [corps, setCorps] = useState<Corps[]>([]), refCorps = useRef<Corps[]>([]), phys = useRef(new Map<string, Phys>()), toile = useRef<HTMLCanvasElement>(null), els = useRef(new Map<string, HTMLDivElement>()), geo = useRef({ W, H, k, orbe, centre }), reposA = useRef(0), [refaire, setRefaire] = useState(0), rangs = useRef<string[]>([]), roue = useRef({ a: 1.3, but: 0, tient: false, x: 0, trajet: 0, vit: 0, t: 0, allure: 1, main: false, touche: 0 }), mondeIci = useRef(monde), ouvertIci = useRef(ouvert), vus = useRef(new Set<string>());
  mondeIci.current = monde; ouvertIci.current = ouvert;   // ouvert : la vue de cette famille est sortie de sa forme, qui s'efface
  refCorps.current = corps; geo.current = { W, H, k, orbe, centre };

  // Ce que le Core a dit → les corps. Un corps parti ne ressort que pour un nouvel appel.
  useEffect(() => {
    const t = performance.now(); if (repos && !reposA.current) reposA.current = t; if (!repos) reposA.current = 0;
    setCorps((avant) => {
      const m = new Map<string, Corps>();
      appels.forEach((a) => {
        const s = source(a.outil), v = m.get(s.cle), secret = DISCRETS.has(s.cle), actif = !a.rendu && !repos, l = secret || a.prive ? [] : extrait(a.texte);
        m.set(s.cle, { cle: s.cle, src: s.cle, nom: s.nom, c: GLACE, n: (v?.n || 0) + 1, detail: secret ? "" : a.detail || v?.detail || "", lignes: l.length ? l : v?.lignes || [], actif: actif || !!v?.actif, ne: v?.ne ?? a.t0, fin: Math.max(v?.fin || 0, a.t1), part: 0, role: "tour" });
      });
      experts.forEach((e) => m.set(`x-${e.cid}`, { cle: `x-${e.cid}`, src: "expert", nom: e.metier || e.nom, c: e.etat === "main" ? "#ffc857" : GLACE, n: 1, detail: e.mission, lignes: e.etat === "travail" ? [] : [e.etat === "main" ? "Il rend la main" : "Mission terminée"], actif: e.etat === "travail", ne: 0, fin: 0, part: 0, role: monde ? "rang" : "tour", expert: e }));
      if (monde === TOUT) { m.forEach((v, cle) => { if (!v.expert && !v.actif && !FAMILLES.some(([f]) => f === cle)) m.delete(cle); else v.role = "famille"; if (v.expert) m.delete(cle); });
        FAMILLES.forEach(([cle, nom]) => { const s = parCle(cle)!, v = m.get(cle); m.set(cle, { cle, src: cle, nom: nom || s.nom, c: GLACE, n: 1, detail: "", lignes: [], actif: !!v?.actif, ne: 0, fin: 0, part: 0, role: "famille" }); }); }
      else if (monde) { m.forEach((v, cle) => { if (!v.actif && cle !== monde && !rang.includes(cle)) m.delete(cle); else v.role = "rang"; });
        [monde, ...rang].forEach((cle) => { const s = parCle(cle), v = m.get(cle), role: Role = cle === monde ? "centre" : "rang"; if (v) v.role = role; else if (s) m.set(cle, { cle, src: cle, nom: s.nom, c: GLACE, n: 1, detail: "", lignes: [], actif: false, ne: 0, fin: 0, part: 0, role }); }); }
      rangs.current = [...m.values()].filter((v) => v.role === "rang").map((v) => v.cle);
      const out = avant.map((b) => { const v = m.get(b.cle); if (!v || (b.part && b.role !== v.role)) return { ...b, actif: false, part: b.part || t };
        // Changer de place, c'est repasser par l'orbe ; sauf la première qu'on choisit, déjà là : elle va droit au centre.
        if (v.role !== b.role && !(b.role !== "rang" && v.role === "centre")) return { ...b, part: t };
        return { ...b, ...v, ne: b.ne, fin: v.actif ? 0 : b.fin || t, part: v.actif ? 0 : b.part }; });
      m.forEach((v, cle) => { const id = `${cle}:${v.n}:${v.ne}`; if (out.some((b) => b.cle === cle) || (v.role === "tour" && !v.actif && vus.current.has(id))) return; out.push({ ...v, ne: t, fin: v.actif ? 0 : t }); });
      m.forEach((v, cle) => vus.current.add(`${cle}:${v.n}:${v.ne}`)); if (vus.current.size > 300) vus.current.clear();
      return out;
    });
  }, [appels, experts, repos, monde, rang, refaire]);

  useEffect(() => { if (monde !== TOUT) return; const f = (e: KeyboardEvent) => { const s = e.key === "ArrowRight" ? -1 : e.key === "ArrowLeft" ? 1 : 0; if (s) { roue.current.touche = performance.now(); roue.current.but += s * PAS; jouer("carte", { i: Math.round(roue.current.but / PAS) }); } }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [monde]);
  const vide = !corps.length;
  useEffect(() => {
    if (vide || !toile.current) return;
    let mat: Matiere | null = null; try { mat = creerMatiere(toile.current, peauChoisie()); } catch { /* pas de carte graphique : les textes suffisent */ }
    const calme = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches, P = phys.current, regard = { x: 0, y: 0 }, vise = { x: 0, y: 0 }, O = { ...geo.current.orbe }; let raf = 0, avant = performance.now(), placees = 0, tl = 0, th = 0, fiches = new Set<string>(), vivants = new Set<string>();
    const souris = (e: PointerEvent) => { vise.x = e.clientX / innerWidth - 0.5; vise.y = e.clientY / innerHeight - 0.5; }; window.addEventListener("pointermove", souris);
    const lieu = (i: number): { x: number; y: number; s: number } => {
      const { W, H, k, orbe: o } = geo.current, bas = o.y > H * 0.65;
      if (i < PLACES.length) return { x: PLACES[i][0] * W, y: PLACES[i][1] * H, s: PLACES[i][2] };
      const j = i - PLACES.length; if (bas) return { x: o.x + (j % 2 ? -1 : 1) * (190 + (j >> 1) * 150) * k, y: o.y + 46 * k, s: 0.17 };
      const a = (ANNEAU[j % 7] * Math.PI) / 180; return { x: o.x + Math.cos(a) * 315 * k, y: o.y + Math.sin(a) * 300 * k, s: 0.3 };
    };
    // Les places : une grande si rien ne la couvre (fiches, sous-titres, orbe), sinon une petite près de l'orbe. On garde la sienne tant qu'elle est libre.
    const placer = () => {
      const { W, H, k } = geo.current, murs: Boite[] = [...document.querySelectorAll<HTMLElement>("[data-panel]:not([data-cachee]), [data-demande], [data-reponse], [data-chat], [data-barre], .tl[data-ouverte]")].map((e) => e.getBoundingClientRect()).filter((r) => r.width > 0 && r.right > 0).map((r) => ({ g: r.left - 16, h: r.top - 12, d: r.right + 16, b: r.bottom + 12 })); murs.push({ g: O.x - O.r * 1.45, h: O.y - O.r * 1.45, d: O.x + O.r * 1.45, b: O.y + O.r * 1.45 });
      const libre = (i: number) => { const l = lieu(i), w = 168 * k * l.s, b = { g: l.x - w, h: l.y - 116 * k * l.s, d: l.x + w, b: l.y + 142 * k * l.s + 112 }; return b.h > 104 && b.b < H - 8 && b.g > 26 && b.d < W - 12 && !murs.some((m) => m.g < b.d && m.d > b.g && m.h < b.b && m.b > b.h); };
      fiches = new Set([...document.querySelectorAll(".co-carte:not([data-cachee]) .co-tete b")].map((e) => e.textContent || ""));   // sa fiche est née : la forme n'a plus rien à dire
      const pris = new Set<number>(); refCorps.current.forEach((c) => { const p = P.get(c.cle); if (!p || c.part) return; if (p.place >= 0 && p.place < PLACES.length && libre(p.place) && !pris.has(p.place)) pris.add(p.place); else p.place = -1; });
      refCorps.current.forEach((c) => { const p = P.get(c.cle); if (!p || p.place >= 0 || c.part) return; let i = PLACES.findIndex((_, q) => !pris.has(q) && libre(q)); if (i < 0) { i = PLACES.length; while (pris.has(i)) i++; } p.place = i; pris.add(i); });
    };
    const image = (now: number) => {
      raf = requestAnimationFrame(image); const dt = Math.min(0.05, (now - avant) / 1000); if (dt < 0.015) return; avant = now; const { W, H, k } = geo.current;
      if (W !== tl || H !== th) { tl = W; th = H; mat?.taille(W, H); placees = 0; }
      const ob = document.querySelector("[data-orbe-boite]")?.getBoundingClientRect(); if (ob?.width) { O.x = ob.left + ob.width / 2; O.y = ob.top + ob.height / 2; O.r = ob.width * 0.33; }
      regard.x += (vise.x - regard.x) * dt * 3; regard.y += (vise.y - regard.y) * dt * 3;
      const L = refCorps.current; L.forEach((c) => { if (!P.has(c.cle)) { P.set(c.cle, { x: 0, y: 0, s: 0, vx: 0, vy: 0, ne: 0, part: 0, vif: 1, trouve: 0, place: -1, arc: 0, dit: "", solide: 0, voile: 0 }); placees = 0; } });
      if (now - placees > 260) { placees = now; placer(); }
      // La roue gravite d'elle-même autour de l'orbe ; une main dessus la retient, un geste l'entraîne et elle garde son élan, puis elle repart.
      const Q = roue.current; if (mondeIci.current === TOUT) { if (!Q.tient) { if (Math.abs(Q.vit) > 0.25) { Q.but += Q.vit * dt; Q.vit *= Math.exp(-dt * 2.6); Q.touche = now; } else { Q.vit = 0; const libre = !calme && !Q.main && now - Q.touche > 1600; Q.allure += ((libre ? 1 : 0) - Q.allure) * Math.min(1, dt * (libre ? 0.9 : 3.5)); Q.but -= GRAVITE * Q.allure * dt; } } Q.a += (Q.but - Q.a) * (calme ? 1 : 1 - Math.exp(-dt * 4.2)); } else { Q.a = Q.but + 1.3; Q.vit = 0; Q.main = false; }
      const partir: string[] = [], finis: string[] = []; let rang = 0;
      L.forEach((c) => {
        const p = P.get(c.cle)!, i = p.place < 0 ? PLACES.length : p.place, j = Math.max(0, rangs.current.indexOf(c.cle)), f = FAMILLES.findIndex(([x]) => x === c.cle), devant = Math.cos(f * PAS + Q.a), l = c.role === "centre" ? { x: W / 2, y: geo.current.centre?.y ?? H * 0.41, s: geo.current.centre ? geo.current.centre.r / (100 * k) : 1.62 } : c.role === "rang" ? { x: geo.current.orbe.x + (j % 2 ? 1 : -1) * (185 + (j >> 1) * 140) * k, y: geo.current.orbe.y - 6 * k, s: 0.27 } : c.role === "famille" ? { x: W / 2 + Math.sin(f * PAS + Q.a) * Math.min(W * 0.415, H * 0.86), y: H * (0.48 + 0.275 * devant + 0.006 * Math.sin(now / 1100 + f * 1.7)), s: 0.32 + 0.72 * Math.pow((devant + 1) / 2, 2) } : lieu(i), grand = c.role === "centre" || (c.role === "tour" && i < PLACES.length), but = l.s * 100 * k;
        if (!p.s) { p.x = l.x; p.y = l.y; p.s = but; p.arc = c.role === "centre" ? 2.9 : (l.x < O.x ? 1 : -1) * (l.y < O.y ? 1 : -1) * (0.7 + (c.n % 3) * 0.12); }
        if (calme || (c.role === "famille" && p.s)) { p.vx = (l.x - p.x) / dt; p.vy = (l.y - p.y) / dt; p.x = l.x; p.y = l.y; p.s = but; } else for (let q = 0; q < 2; q++) { const d = dt / 2; p.vx += ((l.x - p.x) * 20 - p.vx * 7.4) * d; p.vy += ((l.y - p.y) * 20 - p.vy * 7.4) * d; p.x += p.vx * d; p.y += p.vy * d; p.s += (but - p.s) * Math.min(1, d * 3.6); }
        p.ne = Math.min(1, p.ne + dt / (calme ? 0.01 : FORMATION)); if (c.part) p.part = Math.min(1, p.part + dt / (calme ? 0.01 : RETOUR)); else p.part = Math.max(0, p.part - dt / 0.4);
        p.voile += ((c.role === "centre" && (ouvertIci.current === c.cle || (c.part && p.voile > 0.5)) ? 1 : 0) - p.voile) * Math.min(1, dt * 7);   // aspirée, la vue rentre elle-même : sa forme ne revient pas
        p.vif += ((c.actif ? 1 : c.role === "famille" ? 0.8 : c.role === "centre" ? 0.62 : 0.3) - p.vif) * Math.min(1, dt * 3); p.trouve += ((!c.actif && now - c.fin < 1300 ? 1 : 0) - p.trouve) * Math.min(1, dt * 7);
        // En particules : il se forme, il voyage, il cherche encore, il s'en va. Solide : il est là, et ce qu'il contient est vrai.
        const pose = p.ne > 0.86 && !c.part && !c.actif && Math.hypot(p.vx, p.vy) < (c.role === "famille" ? 240 : 46); p.solide = calme ? (pose ? 1 : 0) : Math.max(0, Math.min(1, p.solide + (pose ? dt / 1.5 : -dt / 0.5)));
        // Les sons suivent ce qui se passe vraiment : il naît, il a trouvé, il rentre.
        const etape = c.part ? "part" : c.role === "centre" ? "centre" : c.actif || !p.dit || !c.fin ? "ne" : "trouve"; if (etape !== p.dit) { const cote = (l.x / W) * 2 - 1, n = FAMILLES.findIndex(([x]) => x === c.src) + 3; if (etape === "part") jouer(c.role === "rang" ? "ranger" : "aspirer", { cote: cote * 0.5 }); else if (etape === "centre") jouer("centre"); else if (etape === "trouve" && p.dit === "ne") jouer("trouver", { cote, i: n }); else if (c.role === "famille") jouer("familles"); else if (c.role === "tour" && p.dit !== "trouve") jouer("jaillir", { cote, i: n }); p.dit = etape; }
        // Quand part-il ? Petit : dès qu'il a rendu. Grand : un moment après la fin du tour, l'un après l'autre.
        const vuAssez = now - c.ne > TENUE && now - c.fin > TENUE * 0.6; if (c.role === "tour" && !c.actif && !c.part && vuAssez && (!grand || c.expert || fiches.has(c.nom) || (reposA.current && now - reposA.current > APRES + 130 * rang))) partir.push(c.cle); rang++;
        if (p.part >= 1) finis.push(c.cle);
        mat?.poser(c.cle, c.src, c.c, { x: p.x, y: p.y, taille: p.voile > 0.96 ? 0.01 : p.s, arc: p.arc, ne: p.ne, part: p.part, vif: p.vif, trouve: p.trouve, ...etapes(p.solide * (1 - p.voile)), eclat: (1 - p.voile) * (c.role === "famille" ? 0.4 + 0.6 * Math.pow((devant + 1) / 2, 1.2) : 1) }, c.role === "famille" || c.role === "rang" ? 9000 : undefined); vivants.add(c.cle);
        const el = els.current.get(c.cle); if (el) { const a = (1 - p.voile) * Math.max(0, Math.min(1, (p.ne - 0.45) * 2.6)) * (1 - Math.min(1, p.part * 3)) * (c.role === "famille" ? Math.max(0, Math.min(1, -0.25 + devant * 1.9)) : 1); if (c.role === "famille") { const d = String(Math.round(15 + 11 * (devant + 1) / 2)); if (el.dataset.corpsT !== d) { el.dataset.corpsT = d; el.style.setProperty("--t", `${d}px`); } el.style.zIndex = String(Math.round(devant * 10) + 20); el.toggleAttribute("data-devant", devant > 0.98); } el.style.transform = `translate(${Math.round(p.x)}px, ${Math.round(p.y + p.s * 1.42 + 6)}px)`; el.style.opacity = a.toFixed(3); const R = `${Math.round(p.s)}px`; if (el.style.getPropertyValue("--r") !== R) el.style.setProperty("--r", R); el.toggleAttribute("data-petit", !grand && c.role !== "famille"); const h = el.querySelector<HTMLElement>("[data-chrono]"); if (h) { const s = ((c.actif ? now : c.fin) - c.ne) / 1000, x = `${s.toFixed(1).replace(".", ",")} s`; if (h.textContent !== x) h.textContent = x; } }
      });
      vivants.forEach((c) => { if (!L.some((x) => x.cle === c)) { mat?.oter(c); vivants.delete(c); P.delete(c); } });
      mat?.rendre(now / 1000, O, regard);
      if (partir.length) setCorps((l) => l.map((c) => (partir.includes(c.cle) && !c.actif ? { ...c, part: now } : c)));
      if (finis.length) { window.dispatchEvent(new CustomEvent("jarvis-orbe", { detail: { force: 1 } })); setCorps((l) => l.filter((c) => !finis.includes(c.cle) || !c.part)); setRefaire((x) => x + 1); }
    };
    raf = requestAnimationFrame(image);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("pointermove", souris); mat?.fermer(); P.clear(); vivants.clear(); };
  }, [vide]);

  if (vide) return null;
  return (
    <div className="dp" data-deploiement="" onPointerDown={(e) => { if (monde !== TOUT) return; const Q = roue.current; Object.assign(Q, { tient: true, x: e.clientX, trajet: 0, vit: 0, t: performance.now() });
      const va = (v: PointerEvent) => { const t = performance.now(), d = ((v.clientX - Q.x) / Math.min(W * 0.415, H * 0.86)) * 1.05; Q.trajet += Math.abs(v.clientX - Q.x); Q.but += d; Q.vit = Q.vit * 0.6 + (d / Math.max(0.008, (t - Q.t) / 1000)) * 0.4; Q.x = v.clientX; Q.t = t; }, fin = () => { Q.tient = false; Q.touche = performance.now(); setTimeout(() => { Q.trajet = 0; }, 60); if (performance.now() - Q.t > 90) Q.vit = 0; window.removeEventListener("pointermove", va); window.removeEventListener("pointerup", fin); window.removeEventListener("pointercancel", fin); };
      window.addEventListener("pointermove", va); window.addEventListener("pointerup", fin); window.addEventListener("pointercancel", fin); }}
      onWheel={(e) => { if (monde === TOUT) { const t = performance.now(); if (t - roue.current.t > 130) { roue.current.t = t; roue.current.touche = t; roue.current.but += Math.sign(e.deltaY || e.deltaX) * PAS; jouer("carte", { i: Math.round(roue.current.but / PAS) }); } } }}>
      {monde === TOUT && <div className="dp-roue" />}
      <canvas ref={toile} aria-hidden="true" />
      {corps.map((c) => (
        <div key={c.cle} ref={(e) => { if (e) els.current.set(c.cle, e); else els.current.delete(c.cle); }} className="dp-mots" data-corps={c.cle} data-actif={c.actif || undefined} data-part={c.part ? "" : undefined} data-role={c.role} style={{ ["--c" as string]: c.c, opacity: 0 } as CSSProperties}>
          <h3>{c.expert && <Visage e={c.expert} />}{c.nom}{c.n > 1 && <i>× {c.n}</i>}</h3>
          {onMonde && !c.expert && c.role !== "centre" && <button className="dp-prise" aria-label={`Ouvrir ${c.nom}`} onPointerEnter={() => { roue.current.main = true; }} onPointerLeave={() => { roue.current.main = false; }} onFocus={() => { roue.current.main = true; }} onBlur={() => { roue.current.main = false; }} onClick={() => { if (roue.current.trajet < 6 || monde !== TOUT) onMonde(c.cle); roue.current.trajet = 0; }} />}
          {(c.actif || c.role === "tour") && <p className="dp-etat"><span>{c.actif ? (c.expert ? "au travail" : "cherche") : c.expert ? "a fini" : "trouvé"}</span><b data-chrono="" /></p>}
          {c.role === "centre" && !c.actif ? null : c.lignes.length ? <ul key="r">{c.lignes.map((l, i) => <li key={i} style={{ animationDelay: `${i * 0.09}s` }}>{l}</li>)}</ul> : c.detail && <p className="dp-detail">{c.expert ? c.detail : `« ${c.detail} »`}</p>}
        </div>))}
    </div>);
}

function Visage({ e }: { e: Expert }) {
  const [absent, setAbsent] = useState(false);
  // eslint-disable-next-line @next/next/no-img-element
  return absent ? null : <img src={`/experts/${encodeURIComponent(e.id)}.png`} alt="" draggable={false} onError={() => setAbsent(true)} />;
}
