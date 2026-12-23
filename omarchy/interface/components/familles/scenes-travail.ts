/** Agents, personnages, projets, atelier, automatisations. */
import type { Objet } from "@/components/hud/Monde";
import type { Outils, Scene } from "./Vue";
import { boite, boule, lisse, mix, px, rnd, V, THREE, type Corps } from "./moteur";
import { heure, titre, vide } from "./scenes-vie";

const image = (el: HTMLElement, src: string, dessous: (string | undefined)[]) => { if (el.dataset.src === src + dessous.join()) return; el.dataset.src = src + dessous.join(); const im = document.createElement("img"); im.alt = ""; im.draggable = false; im.onerror = () => im.remove(); im.src = src; el.replaceChildren(im, ...dessous.filter(Boolean).map((x, i) => { const n = document.createElement(i ? "span" : "b"); n.textContent = x!; return n; })); };
const poussiere = (o: Outils, r: number, n = 700) => { const P: number[] = []; for (let i = 0; i < n; i++) { const a = rnd() * 6.2832, q = Math.sqrt(rnd()) * r; P.push(Math.cos(a) * q, Math.sin(a) * q, (rnd() - 0.5) * 0.1); } return o.ajouter(o.nuage(P, { R: r })); };
/** Une image née de ses points : la poussière s'efface quand le portrait est là. */
const naissance = (o: Outils, c: Corps, r: number, k = 1) => { o.naitre(c, r, 1.2, k); const n = lisse((o.t - r - 0.9) / 0.5); c.u.uEcl.value = 1 - 0.9 * n; return n; };

/** Le système nerveux : l'orbe, en bas, tient ses experts par des nerfs ; un expert au travail les fait battre. */
export const agents: Scene = (o) => {
  const L = ((o.v.objets as Objet[]) || []).slice(0, 14), n = L.length, dehors = Math.ceil(n * 0.58); let sel = -1;
  const S = L.map((x, i) => { const haut = i < dehors, m = haut ? dehors : n - dehors, j = haut ? i : i - dehors, a = Math.PI * (0.06 + (0.88 * (j + 0.5)) / m), rx = haut ? 650 : 400, ry = haut ? 560 : 330; return { x, X: 800 - Math.cos(a) * rx, Y: 850 - Math.sin(a) * ry, d: poussiere(o, 0.4), nerf: o.ajouter(o.courant(620, { large: 0.13, vit: 0.42 })), h: rnd() }; });
  return () => {
    const T = o.vif.experts.filter((e) => e.etat === "travail"), prets = L.filter((x) => x.actif).length; titre(o, "Agents", T.length ? `${T.length} au travail` : n ? `${prets} prêt${prets > 1 ? "s" : ""}, ${n - prets} au repos` : ""); if (!n) { vide(o, String(o.v.vide || "")); return; }
    const fo = o.vers("fo", sel >= 0 ? 1 : 0); S.forEach((s, i) => { const w = T.find((e) => e.id === s.x.cle), y = s.Y + 5 * Math.sin(o.t * 0.8 + i), vif = w ? 2.2 : s.x.actif ? 1.5 : 0.5; s.d.o.position.copy(px(s.X, y - 14)); const k = naissance(o, s.d, 0.35 + i * 0.07); s.nerf.poser([px(800, 862), px(mix(800, s.X, 0.18), mix(862, s.Y, 0.5)), px(mix(800, s.X, 0.72), mix(862, s.Y, 0.78) + 10), px(s.X, y + 46)]); s.nerf.u.uA.value = o.avance(`n${i}`, o.t > 0.5 + i * 0.05 ? 1 : 0, 1); s.nerf.u.uEcl.value = o.vers(`v${i}`, vif * (sel >= 0 && sel !== i ? 0.35 : sel === i ? 1.8 : 1)); s.nerf.u.uV.value = 0.42; s.nerf.u.uOr.value = o.vers(`w${i}`, w ? 0.9 : 0);
      const el = o.mot(`a${i}`, [], "fv-expert", () => { sel = sel === i ? -1 : i; o.son("carte", { i, cote: (s.X - 800) / 700 }); }); image(el, s.x.image || "", [s.x.nom, w ? "au travail" : undefined]); o.M(`a${i}`, s.X, y, k * (s.x.actif || w ? 1 : 0.6) * (i === sel ? 1 : 1 - 0.72 * fo), { a: 1, s: o.vers(`s${i}`, sel === i ? 1.25 : 1, 8, 1) }); });
    const s = S[sel], w = s && T.find((e) => e.id === s.x.cle); if (s) { o.mot("qui", [s.x.nom, w ? w.mission.slice(0, 90) : s.x.actif ? "prêt à travailler" : "au repos, il ne prend pas de mission"], "fv-gros fv-c"); o.M("qui", 800, 640, 1, { a: 1 }); o.mot("parler", ["Que sait-il faire ?"], "fv-b", () => o.agir(`dire:Que sait faire l'expert ${s.x.nom} ?`)); o.M("parler", 800, 738, 1, { a: 1 }); }
  };
};

/** Les visages suspendus : une petite foule dans la profondeur ; celui qu'on choisit vient devant, son nom en très grand derrière lui. */
export const personas: Scene = (o) => {
  const L = ((o.v.objets as Objet[]) || []).slice(0, 12), n = L.length; let sel = -1; const haut = Math.ceil(n / 2), S = L.map((x, i) => { const b = i >= haut, m = b ? n - haut : haut, j = b ? i - haut : i; return { x, X: 800 + (j - (m - 1) / 2) * Math.min(250, 1300 / m), Y: (b ? 640 : 360) + (j % 2 ? 24 : -14), z: -0.9 * ((i * 0.377) % 1) + (b ? 0.2 : -0.3), d: poussiere(o, 0.62, 900) }; });
  return () => {
    titre(o, "Personnages", n ? "touchez-en un pour lui passer la main" : ""); if (!n) { vide(o, String(o.v.vide || "")); return; } const f = o.vers("f", sel >= 0 ? 1 : 0, 5), s0 = S[sel];
    S.forEach((s, i) => { const la = i === sel, X = o.vers(`x${i}`, la ? 800 : s.X, 5, s.X), Y = o.vers(`y${i}`, la ? 405 : s.Y, 5, s.Y) + 8 * Math.sin(o.t * 0.7 + i), z = o.vers(`z${i}`, la ? 1.5 : s.z, 5, s.z), k = naissance(o, s.d, 0.1 + i * 0.09); s.d.o.position.copy(px(X, Y - 10, z)); const el = o.mot(`p${i}`, [], "fv-visage", () => { sel = la ? -1 : i; if (sel >= 0) o.rejouer("nom"); o.son(la ? "ranger" : "centre"); }); image(el, s.x.image || "", la ? [] : [s.x.nom]); o.M(`p${i}`, X, Y, k * (la ? 1 : 1 - 0.75 * f), { a: 1, z, s: la ? 1 + 0.75 * f : 1, flou: la ? 0 : 5 * f + -s.z * 0.5 }); el.style.zIndex = la ? "20" : "10"; });
    if (s0) { const k = lisse(o.avance("nom", 1, 0.7)); const [court, ...role] = s0.x.nom.split(", "); o.mot("nom", [court], "fv-geant fv-c").style.zIndex = "12"; o.M("nom", 800, 430, k * 0.92, { a: 1, s: Math.min(1, 11 / court.length) * (0.94 + 0.06 * k), flou: 12 * (1 - k) }); o.mot("dit", [[role.join(", "), s0.x.texte].filter(Boolean).join(" : ")], "fv-note fv-c fv-large"); o.M("dit", 800, 672, k, { a: 1 }); o.mot("passe", [`Passe-moi ${court}`], "fv-b", () => o.agir(s0.x.action || "")); o.M("passe", 800, 762, k, { a: 1 }); }
  };
};

/** La constellation des dépôts : le plus vivant au centre, les autres d'autant plus loin qu'ils dorment. */
type Depot = { nom: string; quand: number; dernier: string; branche: string; rythme: number; modifies: number };
const depuis = (t: number) => { const j = Math.floor((Date.now() / 1000 - t) / 86400); return j < 1 ? "aujourd'hui" : j === 1 ? "hier" : j < 31 ? `il y a ${j} jours` : `il y a ${Math.round(j / 30)} mois`; };
export const projets: Scene = (o) => {
  const L = (o.v.depots as Depot[]) || [], n = L.length; let sel = 0; const S = L.map((d, i) => { const s = 0.18 + 0.05 * Math.min(4, Math.log2(d.rythme + 1)); return { d, r: s, c: o.ajouter(o.objet([boite(1, 1, 1), boite(0.55, 0.55, 0.55), boule(0.16)], i ? 1100 : 2600, { bords: 0.8, R: 0.8 })), f: o.ajouter(o.courant(380, { large: 0.05, vit: 0.2 })) }; });
  return () => {
    titre(o, "Projets et code", n ? `${o.v.total} dépôts, les ${n} plus vivants` : ""); if (!n) { vide(o, "Aucun dépôt trouvé."); return; } const autres = S.map((_, i) => i).filter((i) => i !== sel), D = L[sel];
    S.forEach((s, i) => { const j = autres.indexOf(i), a = Math.PI * 0.5 + 0.5 + ((j + 0.5) / Math.max(1, n - 1)) * (Math.PI * 2 - 1) + 0.03 * Math.sin(o.t * 0.3), la = i === sel, X = o.vers(`x${i}`, la ? 800 : 800 + Math.cos(a) * 590, 4.5, 800), Y = o.vers(`y${i}`, la ? 366 : 452 + Math.sin(a) * 236, 4.5, 440), e = o.vers(`e${i}`, la ? 0.95 : s.r * 1.5, 5, s.r); s.c.o.position.copy(px(X, Y)); s.c.o.scale.setScalar(e); s.c.o.rotation.set(0.5, o.t * (la ? 0.35 : 0.2) + i, 0); o.naitre(s.c, 0.08 * i, 1.2); s.c.u.uEcl.value = la ? 1.4 : 0.9; s.c.u.uOr.value = o.vers(`o${i}`, L[i].modifies ? 0.6 : 0);
      s.f.poser([px(800, 420), px(mix(800, X, 0.5), mix(420, Y, 0.45)), px(X, Y)]); s.f.u.uA.value = la ? 0 : o.avance(`f${i}`, o.t > 1 + i * 0.05 ? 1 : 0, 0.8); s.f.u.uEcl.value = 0.45; const b = o.mot(`n${i}`, [s.d.nom], "fv-lieu", () => { sel = i; o.rejouer("fiche", `f${i}`); o.son("centre"); }); b.style.fontWeight = "500"; if (!la) o.M(`n${i}`, X, Y + 54, o.op(0.5 + i * 0.04) * 0.9, { a: 1, s: 0.86 }); });
    const k = lisse(o.avance("fiche", o.t > 1 ? 1 : 0, 0.8)); o.mot("nom", [D.nom, `${depuis(D.quand)}, ${D.rythme} changement${D.rythme > 1 ? "s" : ""} en un mois`], "fv-gros fv-c"); o.M("nom", 800, 508, k, { a: 1, s: D.nom.length > 20 ? 0.8 : 1 }); o.mot("dernier", [D.dernier, `branche ${D.branche}${D.modifies ? `, ${D.modifies} fichier${D.modifies > 1 ? "s" : ""} en cours` : ""}`], "fv-large fv-c fv-note"); o.M("dernier", 800, 590, k, { a: 1 });
    o.mot("point", ["Fais le point"], "fv-b", () => o.agir(`dire:Fais le point sur le projet ${D.nom}.`)); o.M("point", 696, 776, k, { a: 1 }); o.mot("ouvre", ["Ouvre-le"], "fv-b second", () => o.agir(`dire:Ouvre le projet ${D.nom}.`)); o.M("ouvre", 892, 776, k, { a: 1 });
  };
};

/** L'application démontée : ses pièces, l'une au-dessus de l'autre ; elles se rassemblent quand on en choisit une autre. */
type Appli = { nom: string; pieces: string[]; conteneurs: number; total: number; extras: string[]; manque: string[] };
export const atelier: Scene = (o) => {
  const L = ((o.v.applis as Appli[]) || []).slice(0, 9); let sel = 0, vers = 0; const g = o.groupe(), dalles = Array.from({ length: 6 }, () => o.ajouter(o.objet([boite(2.5, 0.07, 2.5), boite(1.1, 0.05, 0.7, -0.5, 0.06, -0.5), boite(0.5, 0.05, 0.9, 0.7, 0.06, 0.4)], 2600, { R: 1.4 }), g)), socle = o.ajouter(o.objet([boite(2.7, 0.12, 2.7)], 2400, { R: 1.4 }), g), cubes = Array.from({ length: 16 }, (_, i) => { const c = o.ajouter(o.objet([boite(0.42, 0.3, 0.42)], 420, { R: 0.5, verre: 1.7 }), g); c.o.position.set((i % 4 - 1.5) * 0.58, 0, (Math.floor(i / 4) - 1.5) * 0.58); return c; });
  return () => {
    titre(o, "Atelier", L.length ? "de quoi chaque application est faite" : ""); if (!L.length) { vide(o, "Aucune application à lancer."); return; } if (vers !== sel && o.avance("ouvert", 0, 0.45) <= 0) { sel = vers; o.rejouer("texte"); } const x = L[sel], k = lisse(vers === sel ? o.avance("ouvert", o.t > 0.9 ? 1 : 0, 0.9) : o.avance("ouvert", 0, 0.45)), n = x.pieces.length, e = Math.min(1.05, 3.1 / (n + 1.2)), base = -((n + 0.6) * e * k) / 2;
    g.position.copy(px(690, 460)); g.rotation.set(0.4, -0.6 + o.t * 0.12, 0); g.updateMatrixWorld(); o.naitre(socle); socle.o.position.y = base; cubes.forEach((c, i) => { const la = i < x.conteneurs; o.naitre(c, 0.2 + i * 0.05, 1.1, lisse(o.avance(`c${i}`, la ? 1 : 0, 0.7))); c.o.position.y = base + 0.22 + 0.12 * k; c.u.uEcl.value = 1.2; });
    dalles.forEach((d, i) => { const la = i < n; o.naitre(d, 0.35 + i * 0.12, 1.2, lisse(o.avance(`d${i}`, la ? 1 : 0, 0.7))); d.o.position.y = mix(0.5 + i * 0.1, base + (i + 1.1) * e, k); d.u.uEcl.value = 1.1; if (la) { const [X, Y] = o.scene(...o.ecran(d.o.getWorldPosition(V(0, 0)).add(V(1.5, 0)))); o.trait(`t${i}`, `M${X} ${Y}H1000`, k * o.op(0.6) * 0.6, "fin"); o.mot(`p${i}`, [x.pieces[i]], ""); o.M(`p${i}`, 1016, Y, k * o.op(0.6)); } });
    if (x.conteneurs) { const [X, Y] = o.scene(...o.ecran(socle.o.getWorldPosition(V(0, 0)).add(V(1.55, 0.15)))); o.trait("ts", `M${X} ${Y}H1000`, k * o.op(0.6) * 0.6, "fin"); o.mot("ps", [`${x.conteneurs} service${x.conteneurs > 1 ? "s" : ""} autour`, x.total > x.conteneurs ? `${x.total} au complet` : null], ""); o.M("ps", 1016, Y, k * o.op(0.6)); }
    L.forEach((a, i) => { const b = o.mot(`l${i}`, [a.nom], "fv-ligne", () => { if (vers === sel && i !== sel) { vers = i; o.son("ranger"); } }); b.toggleAttribute("data-ici", i === vers); o.M(`l${i}`, 98, 300 + i * 50, o.op(0.2 + i * 0.05)); }); o.mot("lance", ["Lance-la"], "fv-b", () => o.agir(`dire:Lance l'application ${x.nom}.`)); o.M("lance", 1300, 740, o.op(0.8), { a: 1 }); if (x.manque.length) { o.mot("manque", [`Il manque ${x.manque.join(", ")}`], "fv-note fv-or fv-c"); o.M("manque", 1300, 676, k * o.op(0.8), { a: 1 }); }
  };
};

/** Le trajet qui s'enroule : ce qui déclenche, ce que Jarvis fait, où il le dit. Une boucle par étape ; la lumière passe. */
type Circuit = { cle: string; nom: string; quand: string; action: string; ou: string; actif: boolean; prochaine: number; derniere: number; issue: string };
const OU: Record<string, string> = { voix: "il le dit", ecran: "il l'affiche", telephone: "sur le téléphone", ntfy: "sur le téléphone", notification: "une notification" };
export const automatisations: Scene = (o) => {
  const L = ((o.v.circuits as Circuit[]) || []).slice(0, 7), X = [430, 800, 1170], Y = 430, R = 104; let sel = 0; const pts = [px(150, Y + 60)]; X.forEach((x) => { for (let i = 0; i <= 10; i++) { const a = Math.PI * 0.75 + (i / 10) * Math.PI * 2; pts.push(px(x + Math.cos(a) * R, Y + Math.sin(a) * R)); } }); pts.push(px(1450, Y - 40));
  const c = new THREE.CatmullRomCurve3(pts), P: number[] = [], D: number[] = [], q = V(0, 0); for (let i = 0; i < 11000; i++) { const k = i / 11000; c.getPoint(k, q); const e = 0.03 + 0.05 * rnd() * rnd(); P.push(q.x + (rnd() - 0.5) * e * 2, q.y + (rnd() - 0.5) * e * 2, 0); D.push(k); } const fil = o.ajouter(o.nuage(P, { D, R: 2.4, plus: "float f = fract(uX), lu = exp(-pow((aD - f) * 30., 2.)); aa = .42 + 1.6 * lu; pos.xy += .05 * lu * vec2(sin(aD * 90. + uT * 9.), cos(aD * 80. + uT * 8.));" }));
  return () => {
    titre(o, "Automatisations", L.length ? `${L.filter((x) => x.actif).length} en service` : ""); o.naitre(fil, 0, 1.6); fil.u.uX.value = (o.t * 0.16) % 1; fil.u.uEcl.value = o.vers("e", L[sel]?.actif === false || !L.length ? 0.35 : 1); if (!L.length) { vide(o, "Aucune pour l'instant. Dites-moi par exemple : chaque matin à 8 h, donne-moi la météo.", 640); return; }
    const a = L[sel], k = lisse(o.avance(`k${sel}`, o.t > 0.8 ? 1 : 0, 0.7)), p = a.prochaine ? new Date(a.prochaine * 1000) : null, dit = p ? `${p.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })} à ${heure(p)}` : "sur un événement"; const clair = /cron/.test(a.quand) ? (p ? `prochaine fois ${dit}` : "") : a.quand;
    ([["Quand", clair || dit], ["Il fait", a.action.replace(/^«\s*|\s*»$/g, "")], ["Résultat", OU[a.ou] || a.ou]] as const).forEach(([t, d], i) => { o.mot(`e${i}`, [t], "fv-gros fv-c"); o.M(`e${i}`, X[i], Y, k, { a: 1, s: 0.8 }); o.mot(`f${i}`, [d], "fv-note fv-c fv-large").style.width = "320px"; o.M(`f${i}`, X[i], Y + 196, k * o.op(0.3 + i * 0.25), { a: 1 }); });
    o.mot("nom", [a.nom, a.actif ? null : "en pause"], "fv-gros fv-c"); o.M("nom", 800, 262, k, { a: 1 }); if (L.length > 1) L.forEach((x, i) => { const b = o.mot(`l${i}`, [x.nom.length > 24 ? `${x.nom.slice(0, 23)}…` : x.nom], "fv-ligne", () => { if (i !== sel) { sel = i; o.rejouer(`k${i}`); o.son("carte", { i }); } }); b.toggleAttribute("data-ici", i === sel); o.M(`l${i}`, 800 + (i - (L.length - 1) / 2) * Math.min(300, 1360 / L.length), 772, o.op(0.6 + i * 0.05), { a: 1, s: 0.84 }); });
  };
};
