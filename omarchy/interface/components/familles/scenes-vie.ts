/** Agenda, mails, mémoire, révisions. */
import type { Outils, Scene } from "./Vue";
import { borne, boite, boule, cyl, lisse, mix, px, rnd, V, type V3 } from "./moteur";

export const heure = (d: Date) => `${d.getHours()} h${d.getMinutes() ? ` ${String(d.getMinutes()).padStart(2, "0")}` : ""}`;
export const jourDe = (d: Date, long = false) => d.toLocaleDateString("fr-FR", long ? { weekday: "long", day: "numeric", month: "long" } : { weekday: "short", day: "numeric" });
export const titre = (o: Outils, nom: string, sous = "") => { o.mot("titre", [nom, sous], "fv-titre"); o.M("titre", 104, 168, o.op(0, 0.6)); };
/** Rien à montrer : on le dit, au centre, sans rien inventer. */
export const vide = (o: Outils, phrase: string, y = 440) => { o.mot("vide", [phrase], "fv-note fv-c fv-large"); o.M("vide", 800, y, o.op(0.2), { a: 1 }); };

/** La journée en couronne : vingt-quatre lumières, les rendez-vous à leur heure ; dessous, la semaine. */
type Ev = { quand: string; quoi: string; ou: string; journee: boolean };
export const agenda: Scene = (o) => {
  const C = [800, 412], RAY = 236, evs = (o.v.evenements as Ev[]) || [], j0 = new Date(); j0.setHours(0, 0, 0, 0); let sel = 0;
  const heures = Array.from({ length: 24 }, () => o.ajouter(o.objet([boule(1)], 520, { bords: 0.05 }))), jours = Array.from({ length: 7 }, (_, i) => { const d = new Date(j0); d.setDate(d.getDate() + i); return { d, l: evs.filter((e) => new Date(e.quand).toDateString() === d.toDateString()), c: o.ajouter(o.objet([boule(1)], 700, { bords: 0.05 })) }; });
  const rdv = Array.from({ length: 8 }, () => o.ajouter(o.objet([boule(1)], 1000, { bords: 0.05, verre: 1.8 }))), place = (h: number, r = RAY): [number, number] => { const a = Math.PI / 2 - (h / 24) * Math.PI * 2; return [C[0] - Math.cos(a) * r * -1, C[1] - Math.sin(a) * r]; };
  return () => {
    const now = new Date(), h0 = now.getHours() + now.getMinutes() / 60, J = jours[sel], l = J.l.filter((e) => !e.journee), jour = J.l.filter((e) => e.journee), k = o.avance(`j${sel}`, 1, 1.1); titre(o, "Agenda", evs.length ? `${evs.length} rendez-vous d'ici sept jours` : o.v.vide ? String(o.v.vide) : "rien de prévu d'ici sept jours");
    heures.forEach((c, i) => { const [x, y] = place(i), la = sel === 0 && Math.floor(h0) === i; c.o.position.copy(px(x, y)); c.o.scale.setScalar(la ? 0.115 : 0.06); o.naitre(c, i * 0.03); c.u.uEcl.value = o.vers(`h${i}`, sel === 0 && i < Math.floor(h0) ? 0.35 : la ? 1.7 : 1, 4); if (i % 6 === 0) { const [X, Y] = place(i, RAY - 40); o.mot(`c${i}`, [`${i} h`], "fv-note"); o.M(`c${i}`, X, Y, o.op(0.3) * 0.8, { a: 1 }); } });
    rdv.forEach((c, i) => { const e = l[i]; if (!e) { c.o.visible = false; return; } const d = new Date(e.quand), h = d.getHours() + d.getMinutes() / 60, [x, y] = place(h), [X, Y] = place(h, RAY + 46), g = X < C[0] - 60, m = Math.abs(X - C[0]) < 60; c.o.position.copy(px(x, y)); c.o.scale.setScalar(0.17); o.naitre(c, 0.5 + i * 0.12, 1.2, sel === 0 ? 1 : k); c.u.uOr.value = 0.9; o.mot(`e${i}`, [heure(d), e.quoi, e.ou], "fv-or"); o.M(`e${i}`, X, Y, o.op(0.6 + i * 0.12) * lisse((k - 0.7) * 3.4), { a: m ? 1 : g ? -1 : 0 }); });
    const proch = sel === 0 ? l.find((e) => new Date(e.quand) > now) : l[0], dans = proch && sel === 0 ? Math.round((+new Date(proch.quand) - +now) / 60000) : 0; o.mot("mid", [sel ? jourDe(J.d) : heure(now), proch ? (sel ? `${l.length} rendez-vous` : `${proch.quoi.slice(0, 26)} dans ${dans < 60 ? `${dans} min` : `${Math.floor(dans / 60)} h ${String(dans % 60).padStart(2, "0")}`}`) : jour.length ? jour.map((e) => e.quoi).join(", ").slice(0, 40) : "journée libre"], "fv-gros fv-c"); o.M("mid", C[0], C[1], o.op(0.3) * lisse((k - 0.4) * 2), { a: 1 });
    jours.forEach((q, i) => { const x = 800 + (i - 3) * 118, n = q.l.length; q.c.o.position.copy(px(x, 716)); q.c.o.scale.setScalar(o.vers(`q${i}`, (n ? 0.1 + 0.015 * Math.min(4, n) : 0.07) * (i === sel ? 1.2 : 1), 6)); o.naitre(q.c, 0.6 + i * 0.06); q.c.u.uEcl.value = i === sel ? 1.7 : n ? 1 : 0.5; q.c.u.uOr.value = n ? 0.8 : 0; const b = o.mot(`d${i}`, [i ? jourDe(q.d) : "Aujourd'hui"], "fv-lieu fv-ligne", () => { if (sel !== i) { sel = i; o.rejouer(`j${i}`); o.son("carte", { i, cote: (i - 3) / 3 }); } }); b.toggleAttribute("data-ici", i === sel); o.M(`d${i}`, x, 764, o.op(0.7 + i * 0.05), { a: 1 }); });
  };
};

/** Les lettres sous la lampe : qui a écrit. Le contenu ne s'affiche pas seul : c'est Jarvis qui le lit, si on le lui demande. */
export const mails: Scene = (o) => {
  const lots = new Map<string, { de: string; quand: string; n: number }>(); ((o.v.lettres as { de: string; quand: string }[]) || []).forEach((l) => { const v = lots.get(l.de); if (v) v.n++; else lots.set(l.de, { ...l, n: 1 }); });
  const l = [...lots.values()].slice(0, 8), total = ((o.v.lettres as unknown[]) || []).length; let sel = 0;
  const page = o.plaque("page", 390, 480, "fv-lettre"), pile = [1, 2].map((i) => o.plaque(`p${i}`, 390, 480, "fv-lettre")), plis = l.map(() => o.ajouter(o.objet([boite(0.42, 0.28, 0.02), boite(0.27, 0.012, 0.03, -0.1, 0.045, 0.01, 0, 0, -0.55), boite(0.27, 0.012, 0.03, 0.1, 0.045, 0.01, 0, 0, 0.55)], 700, { R: 0.3 }))), riv = o.ajouter(o.courant(1700, { large: 0.42, vit: 0.34 }));
  page.el.style.zIndex = "5"; page.u.uOr.value = 0.85; pile.forEach((p) => { p.u.uOr.value = 0.85; });
  return () => {
    titre(o, "Mails", l.length ? `${total}${total === 12 ? " derniers" : ""} non lu${total > 1 ? "s" : ""}` : ""); if (!l.length) { vide(o, String(o.v.vide || "Tout est lu.")); return; }
    const k = o.avance(`s${sel}`, 1, 0.95), L = l[sel], y0 = 455 - (l.length - 1) * 33, ys = y0 + sel * 66; pile.forEach((p, i) => { p.poser(580 + (i + 1) * 13, 490 - (i + 1) * 11, l.length > i + 1 ? borne((o.t - 0.25) / 1.2) : 0, { z: -0.12 * (i + 1), ry: 0.22, o: 0.5 - i * 0.2 }); if (p.el.childElementCount) p.el.replaceChildren(); });
    page.u.uDe.value = o.t > 2 ? px(975, ys) : o.G.uDe.value; page.poser(580, 490, sel === 0 && o.t < 2 ? borne(o.t / 1.2) : k, { ry: 0.22 }); o.mot("page", [L.de, `reçu le ${L.quand.replace(" ", " à ")}`, L.n > 1 && `${L.n} messages`], "");
    plis.forEach((c, i) => { c.o.position.copy(px(975, y0 + i * 66)); c.o.rotation.y = 0.3 * Math.sin(o.t * 0.8 + i); o.naitre(c, 0.4 + i * 0.08); c.u.uEcl.value = i === sel ? 1.7 : 0.8; c.u.uOr.value = o.vers(`o${i}`, i === sel ? 0.9 : 0); const b = o.mot(`l${i}`, [l[i].n > 1 ? `${l[i].de}, ${l[i].n}` : l[i].de], "fv-ligne", () => { if (sel !== i) { sel = i; o.rejouer(`s${i}`, "r"); o.son("carte", { i, cote: 0.5 }); } }); b.toggleAttribute("data-ici", i === sel); o.M(`l${i}`, 1012, y0 + i * 66, o.op(0.4 + i * 0.08)); });
    riv.poser([px(946, ys), px(880, ys - 40), px(840, 560), px(782, 490)]); riv.u.uA.value = o.t > 1.4 ? o.avance("r", 1, 0.7) : 0; riv.u.uOr.value = 0.6; riv.u.uEcl.value = 0.7; o.mot("lire", ["Lis-le-moi"], "fv-b", () => o.agir(`dire:Lis-moi le dernier mail de ${L.de}.`)); o.M("lire", 580, 784, o.op(0.9), { a: 1 });
  };
};

/** Les arbres de lumière : une feuille par chose gardée, à sa date. On remonte le temps en glissant. */
export const memoire: Scene = (o) => {
  const B = ((o.v.branches as { nom: string; dates: number[] }[]) || []).slice(0, 6), fin = Date.now() / 1000, debut = Math.min(fin - 86400, ...B.flatMap((b) => b.dates)); let but = 1, tenu = false;
  const pousse = (P: number[], F: number[], D: number[], p: V3, a: number, l: number, d: number[], prof: number) => { const q = V(p.x + Math.cos(a) * l, p.y + Math.sin(a) * l, p.z + (rnd() - 0.5) * l * 0.8), ne = Math.min(...d), m = Math.round(80 * l) + 12; for (let i = 0; i < m; i++) { const k = i / m, e = 0.022 * prof; P.push(mix(p.x, q.x, k) + (rnd() - 0.5) * e, mix(p.y, q.y, k), mix(p.z, q.z, k) + (rnd() - 0.5) * e); F.push(0.5 + 0.1 * prof); D.push(ne); } if (d.length === 1 || prof <= 0) { d.forEach((x) => { const u = V(q.x + (rnd() - 0.5) * 0.12, q.y + (rnd() - 0.5) * 0.12, q.z); for (let i = 0; i < 10; i++) { P.push(u.x + (rnd() - 0.5) * 0.05, u.y + (rnd() - 0.5) * 0.05, u.z); F.push(1.8); D.push(x); } }); return; } const n = d.length > 5 && rnd() > 0.5 ? 3 : 2, t = Math.ceil(d.length / n); for (let i = 0; i < n; i++) { const s = d.slice(i * t, (i + 1) * t); if (s.length) pousse(P, F, D, q, a + (i - (n - 1) / 2) * 0.66 + (rnd() - 0.5) * 0.3, l * (0.7 + rnd() * 0.14), s, prof - 1); } };
  const arbres = B.map((b, i) => { const P: number[] = [], F: number[] = [], D: number[] = [], d = b.dates.slice(-220).map((x) => (x - debut) / (fin - debut)), melange = d.map((x) => [rnd(), x]).sort((x, y) => x[0] - y[0]).map((x) => x[1]); pousse(P, F, D, V(0, 0), Math.PI / 2, 0.4 + 0.095 * Math.min(4.4, Math.log2(d.length + 1)), melange, Math.min(6, Math.ceil(Math.log2(d.length + 1)))); const c = o.ajouter(o.nuage(P, { F, D, R: 3.2, plus: "aa = step(aD, uX); pos.x += .03 * sin(uT * .9 + pos.y * 1.6) * pos.y;" })), x = 800 + (i - (B.length - 1) / 2) * (1180 / Math.max(3, B.length)); c.o.position.copy(px(x, 668, (i % 2) * -0.7)); return { ...b, c, x }; });
  o.surScene({ debut: () => { tenu = true; }, bouge: (dx) => { but = borne(but + dx / 900); }, fin: () => { tenu = false; } });
  return () => {
    titre(o, "Mémoire", "chaque feuille est une chose que je garde"); if (!B.length) { vide(o, "Je n'ai encore rien gardé."); return; }
    const x = o.vers("x", but, 7, 1), d = new Date((debut + x * (fin - debut)) * 1000), passe = x < 0.985;
    arbres.forEach((a, i) => { o.naitre(a.c, i * 0.12, 1.5); a.c.u.uX.value = Math.min(x + 0.002, lisse((o.t - 0.4) / 2.6) * 1.01); const n = a.dates.filter((q) => (q - debut) / (fin - debut) <= x + 0.002).length; o.mot(`a${i}`, [a.nom, String(n)], "fv-lieu", () => o.agir("vue:graphe")); o.M(`a${i}`, a.x, 706, o.op(0.5 + i * 0.1), { a: 1 }); });
    o.mot("date", [passe ? jourDe(d, true) : "aujourd'hui", tenu || passe ? "ce que je savais à ce moment-là" : "glissez pour remonter le temps"], "fv-gros fv-c"); o.M("date", 800, 176, o.op(0.6), { a: 1 }); const X = 800 + (x - 0.5) * 900; o.trait("ligne", `M350 784H1250`, o.op(0.7) * 0.35, "fin"); o.trait("ici", `M${X.toFixed(1)} 772V796`, o.op(0.7));
  };
};

/** Le plateau : une rangée par matière, une pièce par notion de la période. */
type Enfant = { cle: string; nom: string; classe: string; periode: number; vacances: boolean; matieres: { nom: string; notions: string[] }[]; justes: number; fausses: number; a_revoir: number };
export const ecole: Scene = (o) => {
  const E = ((o.v.enfants as Enfant[]) || []).slice(0, 4), g = o.groupe(), CASE = 0.6; let qui = 0, mat = 0; const cases = []; for (let i = 0; i < 8; i++) for (let j = 0; j < 6; j++) if ((i + j) % 2) cases.push(boite(CASE * 0.94, 0.02, CASE * 0.94, (i - 3.5) * CASE, 0, (j - 2.5) * CASE));
  const plat = o.ajouter(o.objet([...cases, boite(CASE * 8.1, 0.03, CASE * 6.1, 0, -0.03, 0)], 7000, { R: 1.6 }), g), pions = Array.from({ length: 48 }, () => o.ajouter(o.objet([cyl(0.2, 0.1, 26, 0, 0.07, 0), cyl(0.13, 0.05, 20, 0, 0.145, 0)], 420, { verre: 2 }), g));
  return () => {
    titre(o, "Révisions", E.length ? `période ${E[qui].periode}${E[qui].vacances ? ", à la rentrée" : ""}` : ""); g.position.copy(px(620, 470)); g.rotation.set(0.82, 0.42 + 0.03 * Math.sin(o.t * 0.4), 0); o.naitre(plat, 0, 1.3); if (!E.length) { pions.forEach((p) => { p.o.visible = false; }); vide(o, String(o.v.vide || "")); return; }
    const e = E[qui], k = o.avance(`q${qui}`, 1, 1.3), M = e.matieres[Math.min(mat, e.matieres.length - 1)]; pions.forEach((p, n) => { const j = Math.floor(n / 8), i = n % 8, m = e.matieres[j], la = !!m && i < m.notions.length; if (!la) { p.o.visible = false; return; } o.naitre(p, 0.35 + n * 0.012, 1.2, qui === 0 && o.t < 3 ? 1 : k); p.o.position.set((i - 3.5) * CASE, o.vers(`y${n}`, j === mat ? 0.1 + 0.05 * Math.sin(o.t * 2 + i) : 0), (j - 2.5) * CASE); p.u.uEcl.value = o.vers(`p${n}`, j === mat ? 1.7 : 0.6); p.u.uOr.value = o.vers(`r${n}`, j === mat ? 0.8 : 0); });
    g.updateMatrixWorld(); e.matieres.forEach((m, j) => { const [X, Y] = o.scene(...o.ecran(g.localToWorld(V(-4.35 * CASE, 0, (j - 2.5) * CASE)))); const b = o.mot(`m${j}`, [m.nom], "fv-ligne", () => { mat = j; o.rejouer("n"); o.son("carte", { i: j }); }); b.toggleAttribute("data-ici", j === mat); o.M(`m${j}`, X, Y, o.op(0.4 + j * 0.07), { a: -1 }); });
    E.forEach((x, i) => { const b = o.mot(`e${i}`, [x.nom, x.classe], "fv-ligne fv-gros", () => { if (qui !== i) { qui = i; mat = 0; o.rejouer(`q${i}`, "n"); o.son("passage", { i }); } }); b.style.opacity = "1"; b.toggleAttribute("data-ici", i === qui); o.M(`e${i}`, 1060 + i * 190, 176, o.op(0.3) * (i === qui ? 1 : 0.55)); });
    const nk = o.avance("n", 1, 0.5), L = M?.notions.slice(0, 5) || [], el = o.mot("notions", [], "fv-liste"), cle = `${qui}:${mat}`; if (el.dataset.quoi !== cle) { el.dataset.quoi = cle; const ul = document.createElement("ul"); L.forEach((n) => { const li = document.createElement("li"); li.textContent = n; ul.append(li); }); el.replaceChildren(ul); } o.M("notions", 1076, 440, o.op(0.6) * nk);
    const total = e.justes + e.fausses; o.mot("bilan", [e.a_revoir ? `${e.a_revoir} question${e.a_revoir > 1 ? "s" : ""} à revoir` : total ? `${e.justes} bonnes réponses sur ${total} ce mois-ci` : "pas encore de quiz ce mois-ci"], `fv-note${e.a_revoir ? " fv-or" : ""}`); o.M("bilan", 1076, 668, o.op(0.8)); o.mot("quiz", ["Faire un quiz"], "fv-b", () => o.agir(`dire:Fais un quiz de ${M?.nom || "révision"} pour ${e.nom}, niveau ${e.classe}.`)); o.M("quiz", 1076, 735, o.op(0.9));
  };
};
