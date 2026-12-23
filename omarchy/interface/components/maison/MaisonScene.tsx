"use client";

/**
 * L'interface de la maison (22/12, samir) : à part de Jarvis, faite pour la tablette du mur. Rien que la maison : la villa au centre, ses familles
 * (ou ses pièces) en orbite ; toucher une famille, ses appareils en sortent ; toucher un appareil, ses commandes. L'orbe, en bas : revenir à Jarvis.
 * Les données et les commandes sont celles du cockpit (useMaison) ; Jarvis la parcourt avec les mêmes ordres (outil « maison »).
 * Allumer ou éteindre demande confirmation, à côté de l'appareil ; ce qui est critique reste au PC, à la voix et au visage.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { DISTANT, MAISON } from "@/lib/api";
import VueFamille from "@/components/familles/Vue";
import Orbitale, { useTaille, type Astre } from "@/components/hud/Orbitale";
import { Bibliotheque, OngletFiche, PanneauLaveLinge, TRADUIT, debit, depuis, lire, sansPrefixe, signalTexte, useMaison, type ActionFiche, type Agir, type Appareil, type CommandeMaison, type Composant } from "./MaisonTablette";

const RIEN = { sys: null, experts: [] };
const VILLA = "maison", BIBLIO = "biblio", LISTE = "liste";
const FORME_FAMILLE: Record<string, string> = { multimedia: "ap_tv", securite: "lames_coeur", eclairage: "ap_lampe", climat: "ap_radiateur", ouvrants: "ap_volet", electromenager: "ap_linge", energie: "reacteur", reseau: "ap_routeur", informatique: "ap_ordi", mobiles: "ap_telephone", capteurs: "ap_capteur" };
const FORME_TYPE: Record<string, string> = {
  tv: "ap_tv", box: "ap_boitier", apple_tv: "ap_boitier", console: "ap_boitier", routeur: "ap_routeur", repeteur: "ap_routeur", passerelle: "ap_routeur", lave_linge: "ap_linge", seche_linge: "ap_linge", lave_vaisselle: "ap_linge", four: "ap_linge", refrigerateur: "ap_frigo", imprimante: "ap_imprimante",
  serveur: "ap_ordi", ordinateur: "ap_ordi", portable: "ap_tablette", nas: "ap_ordi", tablette: "ap_tablette", telephone: "ap_telephone", montre: "ap_capteur", camera: "ap_camera", sonnette: "ap_camera", interphone: "ap_camera", thermostat: "ap_radiateur", radiateur: "ap_radiateur", climatiseur: "ap_radiateur",
  lumiere: "ap_lampe", prise: "ap_prise", interrupteur: "ap_prise", compteur: "reacteur", borne: "reacteur", solaire: "reacteur", volet: "ap_volet", store: "ap_volet", portail: "ap_porte", garage: "ap_porte", serrure: "ap_serrure", alarme: "lames_coeur", capteur: "ap_capteur", detecteur: "ap_capteur", ventilateur: "petales", enceinte: "ap_enceinte", assistant: "ap_enceinte", aspirateur: "ap_aspirateur",
};
/** Un appareil se montre par sa vraie photo (samir, 22/12) ; sans photo, par son objet en verre. */
const forme = (a: Appareil) => { const f = FORME_TYPE[a.type] || FORME_TYPE[a.fiche?.famille || ""] || "hypercube"; return a.photo ? `photo:${MAISON}/photo/${encodeURIComponent(a.photo)}.png|${f}` : f; };
const la = (a: Appareil) => !!a.reseau?.en_ligne || a.en_marche;
const n1 = (x: number) => x.toFixed(1).replace(".", ",");
const climat = (a: Appareil) => a.composants.find((c) => c.domaine === "climate");
const dit = (e: string) => TRADUIT[e] ?? e;
/** Ce qu'on lit sous un appareil, en quelques mots. */
function mot(a: Appareil): string {
  const c = climat(a); if (c?.actuelle != null) return `${n1(Number(c.actuelle))}°${c.consigne != null ? `, réglé sur ${n1(Number(c.consigne))}°` : ""}`;
  if (a.reseau && !la(a)) return a.reseau.vu ? `hors ligne ${depuis(a.reseau.vu)}` : "hors ligne";
  const m = a.composants.find((x) => x.domaine === "media_player" && x.etat === "playing"); return m?.titre || a.mesure || dit(a.etat);
}

const Bloc = ({ titre, note, i = 0, children }: { titre?: string; note?: string; i?: number; children: ReactNode }) => <section className="or-bloc" style={{ ["--i" as string]: i } as CSSProperties}>{titre && <h4>{titre}{note && <small>{note}</small>}</h4>}{children}</section>;
const Fait = ({ quoi, valeur }: { quoi: string; valeur: string }) => <div><small>{quoi}</small><b>{valeur}</b></div>;

/** Le cadran d'un chauffage : on tourne la consigne du doigt ; elle part quand on lâche. */
function Consigne({ c, agir }: { c: Composant; agir: Agir }) {
  const mini = c.mini ?? 7, maxi = Math.min(c.maxi ?? 28, 28), depart = Number(c.consigne) || 19, [v, setV] = useState(depart), tient = useRef(false), envoi = useRef<ReturnType<typeof setTimeout> | null>(null), svg = useRef<SVGSVGElement>(null);
  useEffect(() => { if (!tient.current && !envoi.current) setV(depart); }, [depart]);
  useEffect(() => () => { if (envoi.current) clearTimeout(envoi.current); }, []);
  const borne = (x: number) => Math.max(mini, Math.min(maxi, Math.round(x * 2) / 2)), envoyer = (x: number) => { if (envoi.current) clearTimeout(envoi.current); envoi.current = setTimeout(() => { envoi.current = null; if (x !== depart) agir(c, "consigne", x); }, 700); }, regler = (x: number) => { setV(borne(x)); envoyer(borne(x)); };
  const A = (t: number) => ((((Math.max(mini, Math.min(maxi, t)) - mini) / (maxi - mini)) * 250 - 215) * Math.PI) / 180, p = (t: number, r: number) => `${(150 + Math.cos(A(t)) * r).toFixed(1)} ${(142 + Math.sin(A(t)) * r).toFixed(1)}`, arc = (a: number, b: number) => `M${p(a, 118)}A118 118 0 ${A(b) - A(a) > Math.PI ? 1 : 0} 1 ${p(b, 118)}`;
  const lireDoigt = (e: React.PointerEvent) => { const r = svg.current!.getBoundingClientRect(), x = ((e.clientX - r.left) / r.width) * 300 - 150, y = ((e.clientY - r.top) / r.height) * 250 - 142; let d = (Math.atan2(y, x) * 180) / Math.PI + 215; d = ((d % 360) + 360) % 360; setV(borne(mini + (Math.min(250, d > 305 ? 0 : d) / 250) * (maxi - mini))); };
  return <>
    <svg ref={svg} className="or-cadran" viewBox="0 0 300 250" role="slider" tabIndex={0} aria-label="Température voulue" aria-valuemin={mini} aria-valuemax={maxi} aria-valuenow={v} aria-valuetext={`${n1(v)} degrés`}
      onKeyDown={(e) => { const s = ["ArrowUp", "ArrowRight"].includes(e.key) ? 0.5 : ["ArrowDown", "ArrowLeft"].includes(e.key) ? -0.5 : 0; if (s) { e.preventDefault(); e.stopPropagation(); regler(v + s); } }}
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); tient.current = true; lireDoigt(e); }} onPointerMove={(e) => { if (tient.current) lireDoigt(e); }} onPointerUp={() => { tient.current = false; envoyer(v); }} onPointerCancel={() => { tient.current = false; setV(depart); }}>
      <defs><linearGradient id="orChaud" x1="0" x2="1"><stop offset="0" stopColor="#59d6ff" /><stop offset=".55" stopColor="#8f61ff" /><stop offset="1" stopColor="#ff8a5c" /></linearGradient></defs>
      <path className="fond" d={arc(mini, maxi)} /><path className="plein" d={arc(mini, Math.max(mini + 0.05, v))} />{c.actuelle != null && <path className="ici" d={`M${p(Number(c.actuelle), 96)}L${p(Number(c.actuelle), 106)}`} />}<circle cx={p(v, 118).split(" ")[0]} cy={p(v, 118).split(" ")[1]} r="13" />
      <text x="150" y="152">{n1(v)}°</text><text className="p" x="150" y="182">{c.actuelle != null ? `il fait ${n1(Number(c.actuelle))}°` : "voulu"}</text></svg>
    <div className="or-rang" style={{ justifyContent: "center", marginTop: -34 }}><button className="or-b rond" aria-label="Moins chaud" onClick={() => regler(v - 0.5)}>−</button><button className="or-b rond" aria-label="Plus chaud" onClick={() => regler(v + 0.5)}>+</button></div></>;
}

/** Les commandes d'un appareil, rangées par ce qu'elles font. `onglet` : ce qu'on regarde (contrôle, fiche, réseau et mesures). */
function Commandes({ a, onglet, agir, agirFiche, accord }: { a: Appareil; onglet: string; agir: Agir; agirFiche: (x: ActionFiche) => void; accord: (texte: string, faire: () => void) => void }) {
  const f = a.fiche, ch = climat(a), lecteurs = a.composants.filter((c) => c.domaine === "media_player"), alim = a.composants.find((c) => c.domaine === "switch" && c.pilotable && /\b(alimentation|power)\b/i.test(c.nom)), linge = a.type === "lave_linge";
  const autres = a.composants.filter((c) => c !== alim && c !== ch && c.domaine !== "media_player"), leviers = linge ? [] : autres.filter((c) => (c.pilotable || c.critique) && !c.reglable), mesures = autres.filter((c) => !c.pilotable && !c.critique && !c.reglable), groupes = useMemo(() => { const g = new Map<string, ActionFiche[]>(); (f?.actions || []).forEach((x) => { if (x.disponible) g.set(x.groupe || "Commandes", [...(g.get(x.groupe || "Commandes") || []), x]); }); return [...g]; }, [f]), absents = (f?.actions || []).filter((x) => !x.disponible);
  const faire = (x: ActionFiche) => (x.confirmer ? accord(`${x.libelle} : ${a.nom} ?`, () => agirFiche(x)) : agirFiche(x)), demander = (c: Composant, action: string, texte: string) => accord(texte, () => agir(c, action)); let i = 0;
  if (onglet === "fiche") return f ? <div className="or-repris"><OngletFiche a={a} f={f} agir={agir} /></div> : <Bloc><p style={{ margin: 0 }}>Pas encore de fiche pour cet appareil.</p></Bloc>;
  if (onglet === "reseau") return <>
    <Bloc titre="Réseau">{a.reseau ? <div className="or-grille"><Fait quoi="Liaison" valeur={a.reseau.en_ligne ? "connecté" : "déconnecté"} /><Fait quoi="Connexion" valeur={a.reseau.connexion === "wifi" ? `Wi-Fi ${a.reseau.bande.replace("g", " GHz")}` : a.reseau.connexion === "ethernet" ? "câble" : "inconnue"} />{a.reseau.signal != null && <Fait quoi="Signal" valeur={`${signalTexte(a.reseau.signal)}, ${a.reseau.signal} dBm`} />}<Fait quoi="Débit" valeur={`reçoit ${debit(a.reseau.debit_rx)}, envoie ${debit(a.reseau.debit_tx)}`} /><Fait quoi="Adresse" valeur={(a.reseau.ips || [a.reseau.ip]).join(", ") || "inconnue"} /><Fait quoi="Identifiant matériel" valeur={(a.reseau.macs || [a.reseau.mac]).join(", ") || "inconnu"} />{a.reseau.nom && a.reseau.nom !== a.nom && <Fait quoi="Nom sur le réseau" valeur={a.reseau.nom} />}</div> : <p style={{ margin: 0 }}>{a.etat === "déconnecté" ? "Absent du réseau en ce moment." : "Relié par le nuage de son fabricant, pas par le réseau de la maison."}</p>}</Bloc>
    {mesures.length > 0 && <Bloc titre="Mesures" i={1}><div className="or-grille">{mesures.map((c) => <Fait key={c.id} quoi={sansPrefixe(c.nom, a.nom)} valeur={lire(c)} />)}</div></Bloc>}</>;
  return <>
    {ch && <Bloc titre="Chaleur" note={ch.etat === "off" ? "éteint" : undefined} i={i++}>{ch.pilotable ? <Consigne c={ch} agir={agir} /> : <p style={{ margin: 0 }}>{lire(ch)}</p>}</Bloc>}
    {lecteurs.map((c) => { const lit = c.etat === "playing"; return <Bloc key={c.id} i={i++}><div className="or-rang"><div className="grand">{c.titre || c.appli || "Rien en lecture"}<small>{dit(c.etat)}{c.appli && c.titre ? `, sur ${c.appli}` : ""}{c.volume != null ? `, volume ${c.volume} %` : ""}</small></div>
      {c.pilotable && <><button className="or-b rond petit" data-on={lit || undefined} aria-label={lit ? "Mettre en pause" : "Lire"} onClick={() => agir(c, "lecture")}>{lit ? "❚❚" : "▶"}</button><button className="or-b rond" aria-label="Baisser le son" onClick={() => agir(c, "moins")}>−</button><button className="or-b rond" aria-label="Monter le son" onClick={() => agir(c, "plus")}>+</button></>}</div></Bloc>; })}
    {linge && <div className="or-repris"><PanneauLaveLinge a={a} demander={demander} /></div>}
    {alim && <Bloc i={i++}><div className="or-rang"><div className="grand">Alimentation<small>{lire(alim)}</small></div><button className="or-b" data-on={alim.etat === "on" || undefined} onClick={() => demander(alim, "basculer", `${alim.etat === "on" ? "Éteindre" : "Allumer"} ${a.nom} ?`)}>{alim.etat === "on" ? "Éteindre" : "Allumer"}</button></div></Bloc>}
    {groupes.map(([g, xs]) => <Bloc key={g} titre={g} i={i++}><div className="or-rang" style={{ gap: 10 }}>{xs.map((x) => <button key={x.cle} className="or-b" title={x.voie === "jarvis" ? `Demandé à Jarvis : « ${x.demande} »` : undefined} onClick={() => faire(x)}>{x.libelle}</button>)}</div></Bloc>)}
    {leviers.length > 0 && <Bloc titre={groupes.length ? "Autres commandes" : "Commandes"} i={i++}>{leviers.map((c) => { const n = sansPrefixe(c.nom, a.nom), on = c.etat === "on";
      return c.critique ? <div key={c.id} className="or-inter" style={{ cursor: "default" }}><span>{n}</span><small>au PC, à la voix et au visage</small></div>
        : c.domaine === "scene" || c.domaine === "button" ? <div key={c.id} className="or-inter" style={{ cursor: "default" }}><span>{n}</span><button className="or-b" onClick={() => demander(c, c.domaine === "scene" ? "activer" : "basculer", `${n} ?`)}>Lancer</button></div>
        : <button key={c.id} className="or-inter" role="switch" aria-checked={on} onClick={() => demander(c, "basculer", `${on ? "Désactiver" : "Activer"} « ${n} » ?`)}><span>{n}</span><i aria-hidden="true" /></button>; })}</Bloc>}
    {absents.length > 0 && <Bloc titre="Pas encore possible d'ici" i={i++}><div className="or-grille">{absents.map((x) => <Fait key={x.cle} quoi={x.raison || (x.critique ? "au PC, à la voix et au visage" : x.voie === "appareil" ? "sur l'appareil" : "à raccorder")} valeur={x.libelle} />)}</div></Bloc>}
    {!i && !linge && <Bloc><p style={{ margin: 0 }}>Rien à commander ici pour l&apos;instant.</p></Bloc>}</>;
}

type Regroupement = "plan" | "categorie" | "piece" | "etage";
export default function MaisonScene({ orbe, onJarvis, commande, onEtat }: { orbe: ReactNode; onJarvis: () => void; commande?: CommandeMaison | null; onEtat?: (e: Record<string, unknown>) => void }) {
  const { d, erreur, setErreur, lireTout, agir, agirFiche, chargerFiche } = useMaison();
  const [groupe, setGroupe] = useState<Regroupement>("plan"), [famille, setFamille] = useState<string | null>(null), [ouvert, setOuvert] = useState<string | null>(null), [fiche, setFiche] = useState<Appareil | null>(null), [onglet, setOnglet] = useState("controle"), [acc, setAcc] = useState<{ texte: string; faire: () => void } | null>(null);
  const cleDe = useCallback((a: Appareil) => (groupe === "piece" ? a.piece : groupe === "etage" ? a.etage || "Sans étage" : a.categorie) || "Ailleurs", [groupe]);
  const parFamille = useMemo(() => { const m = new Map<string, Appareil[]>(); (d?.appareils || []).forEach((a) => m.set(cleDe(a), [...(m.get(cleDe(a)) || []), a])); m.forEach((l) => l.sort((x, y) => Number(la(y)) - Number(la(x)) || x.nom.localeCompare(y.nom))); return m; }, [d, cleDe]);
  const familles = useMemo(() => (groupe === "categorie" || groupe === "plan" ? d?.categories || [] : [...parFamille.keys()].sort((x, y) => x.localeCompare(y)).map((x) => ({ cle: x, nom: groupe === "piece" && x === "Maison" ? "Toute la maison" : x }))), [groupe, d, parFamille]);
  const choisi = fiche || d?.appareils.find((a) => a.id === ouvert) || null, etages = (d?.appareils || []).some((a) => a.etage), special = famille === BIBLIO || famille === LISTE;
  const entrer = useCallback((f: string | null) => { setFamille(f); setOuvert(null); setFiche(null); setAcc(null); setOnglet("controle"); }, []);
  const ouvrir = useCallback((a: Appareil) => { setFiche(null); setAcc(null); setOnglet("controle"); setFamille((f) => (f && f !== LISTE && f !== BIBLIO ? f : cleDe(a))); setOuvert(a.id); }, [cleDe]);
  const reculer = useCallback(() => { if (acc) setAcc(null); else if (fiche) setFiche(null); else if (ouvert) { setOuvert(null); setOnglet("controle"); } else if (famille) entrer(null); else return false; return true; }, [acc, fiche, ouvert, famille, entrer]);
  useEffect(() => { const f = (e: KeyboardEvent) => { if (e.key === "Escape" && reculer()) { e.preventDefault(); e.stopImmediatePropagation(); } }; window.addEventListener("keydown", f, true); return () => window.removeEventListener("keydown", f, true); }, [reculer]);
  useEffect(() => { if (!erreur) return; const t = setTimeout(() => setErreur(""), 6000); return () => clearTimeout(t); }, [erreur, setErreur]);

  // Jarvis la parcourt (outil « maison ») ; un ordre attend que la maison soit lue.
  const faite = useRef(0);
  useEffect(() => {
    if (!commande || faite.current === commande.n || !d) return; faite.current = commande.n; const { op } = commande;
    const vers = (g: Regroupement, f: string) => { setGroupe(g); entrer(f); };
    if (op === "categorie" && commande.cle) vers("categorie", commande.cle); else if (op === "piece" && commande.cle) vers("piece", commande.cle); else if (op === "bibliotheque") entrer(BIBLIO);
    else if (op === "appareil" && commande.id) { const a = d.appareils.find((x) => x.id === commande.id); if (a) { setGroupe("categorie"); entrer(a.categorie); setOuvert(a.id); if (commande.onglet) setOnglet(commande.onglet); } }
    else if (op === "fiche" && commande.id) { entrer(BIBLIO); setOnglet("fiche"); chargerFiche(commande.id).then(setFiche, () => setErreur("Fiche illisible")); }
    else if (op === "onglet" && commande.onglet) setOnglet(commande.onglet); else if (op === "retour") reculer(); else if (op === "relire") lireTout();
    else if (op === "defiler") { const z = document.querySelector<HTMLElement>("[data-maison-defile]"); if (z) { const fois = Math.max(1, commande.fois || 1), page = z.clientHeight * 0.85, s = commande.sens; if (s === "debut") z.scrollTo({ top: 0, behavior: "smooth" }); else if (s === "fin") z.scrollTo({ top: z.scrollHeight, behavior: "smooth" }); else z.scrollBy({ top: s === "haut" ? -160 * fois : s === "page_haut" ? -page * fois : s === "page_bas" ? page * fois : 160 * fois, behavior: "smooth" }); } }
  }, [commande, d, entrer, reculer, lireTout, chargerFiche, setErreur]);
  useEffect(() => { onEtat?.({ ouvert: true, groupe, rubrique: famille === BIBLIO ? "Bibliothèque" : famille || "la maison", appareil: choisi?.nom || "" }); }, [onEtat, groupe, famille, choisi?.nom]);
  useEffect(() => () => onEtat?.({ ouvert: false }), [onEtat]);

  // Les astres : la villa, ses familles, leurs appareils.
  const s = d?.synthese, watts = Math.round((d?.appareils || []).flatMap((a) => a.composants).filter((c) => c.classe === "power" && c.unite === "W").reduce((t, c) => t + (Number(c.etat) || 0), 0));
  const villa: Astre = { cle: VILLA, nom: "Maison", forme: "maison", vif: true, sous: s ? [`${s.en_marche} appareils en marche`, s.internet == null ? "" : s.internet ? "internet en ligne" : "internet coupé", watts ? `${watts} W` : ""].filter(Boolean).join(" · ") : erreur ? "Je n'arrive pas à la lire" : "Je lis la maison…" };
  const astreFamille = (f: { cle: string; nom: string }): Astre => { const l = parFamille.get(f.cle) || [], actifs = l.filter(la).length, t = f.cle === "climat" ? l.map((a) => climat(a)?.actuelle).filter((x): x is number => x != null).map(Number) : []; return { cle: `f:${groupe}:${f.cle}`, nom: f.nom, parent: VILLA, forme: groupe === "categorie" || groupe === "plan" ? FORME_FAMILLE[f.cle] || "hypercube" : "ap_piece", vif: actifs > 0, eteint: !l.length, sous: t.length ? `${n1(t.reduce((a, b) => a + b, 0) / t.length)}° en moyenne` : !l.length ? "rien d'appairé" : actifs === l.length ? `${l.length} en marche` : `${actifs} sur ${l.length} en marche` }; };
  const astreAppareil = (a: Appareil, parent: string): Astre => ({ cle: `a:${a.id}`, nom: a.nom, parent, forme: forme(a), vif: la(a), eteint: !la(a), sous: mot(a) });
  const SPECIAUX: Record<string, Astre> = { [BIBLIO]: { cle: `f:${BIBLIO}`, nom: "Bibliothèque", parent: VILLA, forme: "calques", vif: true, sous: `${d?.bibliotheque?.length || 0} fiches d'appareils` }, [LISTE]: { cle: `f:${LISTE}`, nom: "Tous les appareils", parent: VILLA, forme: "grappe", vif: true, sous: `${d?.appareils.length || 0} appareils` } };
  const fam = famille ? (special ? SPECIAUX[famille] : astreFamille(familles.find((f) => f.cle === famille) || { cle: famille, nom: famille })) : null, liste = famille && !special ? parFamille.get(famille) || [] : [], sujet = !!choisi || special;
  const pivot: Astre = choisi ? { ...astreAppareil(choisi, fam?.cle || VILLA), sous: [mot(choisi), choisi.piece].filter(Boolean).join(" · ") } : fam ? { ...fam, sous: fam.sous } : villa;
  const manque = (groupe === "categorie" || groupe === "plan") && famille ? (d?.equipements || []).filter((e) => e.categorie === famille && !e.nombre).map((e) => e.nom.toLowerCase()) : [];
  const versAstre = (cle: string) => { if (cle === VILLA) { if (famille) entrer(null); } else if (cle.startsWith("a:")) { const a = d?.appareils.find((x) => `a:${x.id}` === cle); if (a && a.id !== ouvert) ouvrir(a); } else if (cle === fam?.cle) { if (choisi) { setOuvert(null); setFiche(null); setAcc(null); } } else { const f = familles.find((x) => `f:${groupe}:${x.cle}` === cle); if (f) entrer(f.cle); } };
  const onglets: [string, string][] = choisi ? (choisi.id.startsWith("fiche:") ? [["fiche", "Fiche"]] : [["controle", "Commandes"], ["fiche", "Fiche"], ["reseau", "Réseau et mesures"]]) : [];
  const haut = sujet ? (onglets.length > 1 && <div className="or-choix" role="group" aria-label="Ce qu'on regarde">{onglets.map(([o, n]) => <button key={o} data-onglet={o} aria-pressed={onglet === o} onClick={() => setOnglet(o)}>{n}</button>)}</div>)
    : !famille && <div className="or-choix" role="group" aria-label="Ranger la maison">{([["plan", "Plan"], ["categorie", "Familles"], ["piece", "Pièces"], ...(etages ? [["etage", "Étages"]] : [])] as [Regroupement, string][]).map(([g, n]) => <button key={g} data-groupe={g} aria-pressed={groupe === g} onClick={() => setGroupe(g)}>{n}</button>)}<button data-liste="" aria-pressed={false} onClick={() => entrer(LISTE)}>Liste</button><button data-biblio="" aria-pressed={false} onClick={() => entrer(BIBLIO)}>Bibliothèque</button></div>;
  // Le plan aux rayons X (components/familles) sort de la villa et y rentre ; toucher un appareil l'ouvre ici, avec ses commandes.
  const { W, H, k } = useTaille(), plan = groupe === "plan" && !famille && !choisi, [monte, setMonte] = useState(false), [dedans, setDedans] = useState<string | null>(null);
  useEffect(() => { if (plan) { setMonte(true); return; } setDedans(null); const t = setTimeout(() => setMonte(false), 740); return () => clearTimeout(t); }, [plan]);
  const vuePlan = useMemo(() => { if (!d) return null; const m = new Map<string, unknown[]>(); d.appareils.forEach((a) => { const c = climat(a), p = a.piece || "Ailleurs"; m.set(p, [...(m.get(p) || []), { id: a.id, nom: a.nom, type: a.type, la: la(a), etat: mot(a), degres: c?.actuelle ?? null, consigne: c?.consigne ?? null, photo: a.photo || "" }]); }); return { pieces: [...m].map(([nom, appareils]) => ({ nom, appareils })).sort((x, y) => y.appareils.length - x.appareils.length || x.nom.localeCompare(y.nom)) }; }, [d]);
  return (
    <Orbitale pivot={pivot} chemin={[...(fam ? [villa] : []), ...(choisi && fam ? [fam] : [])]} voile={dedans && !plan ? null : dedans} ronde={sujet || (plan && !fam) ? [] : fam ? liste.map((a) => astreAppareil(a, fam.cle)) : d ? familles.map(astreFamille) : []} sujet={sujet} leger={DISTANT} orbe={orbe} titreOrbe="Revenir à Jarvis" onAstre={versAstre} onOrbe={onJarvis} haut={haut || undefined}
      dessus={<>{monte && <VueFamille cle="maison" nom="Maison" contenu={vuePlan} vif={RIEN} part={!plan} centre={{ x: W / 2, y: H * 0.315 }} orbe={{ x: W / 2, y: H - 84 * k - 10 }} W={W} H={H} onPret={() => setDedans(VILLA)} onAgir={(x) => { const a = d?.appareils.find((y) => `maison:${y.id}` === x); if (a) ouvrir(a); }} />}{acc && <Accord texte={acc.texte} oui={() => { acc.faire(); setAcc(null); }} non={() => setAcc(null)} />}{erreur && <p className="or-erreur" role="alert">{erreur}</p>}</>}>
      {choisi ? <><Commandes key={onglet} a={choisi} onglet={fiche ? "fiche" : onglet} agir={agir} agirFiche={agirFiche} accord={(texte, faire) => setAcc({ texte, faire })} /></>
        : famille === BIBLIO ? <div className="or-repris"><Bibliotheque fiches={d?.bibliotheque || []} categories={d?.categories || []} ouvrir={(id) => { chargerFiche(id).then(setFiche, () => setErreur("Fiche illisible")); }} /></div>
        : famille === LISTE ? <div className="or-bloc">{(d?.appareils || []).map((a) => <button key={a.id} className="or-inter" onClick={() => ouvrir(a)}><span>{a.nom}</span><small>{[a.piece, mot(a)].filter(Boolean).join(" · ")}</small></button>)}</div>
        : famille && d && (!liste.length || manque.length > 0) ? <p className="or-mot" style={liste.length ? { top: "auto", bottom: `calc(150px * var(--k) + 26px)`, fontSize: 15, opacity: 0.8 } : undefined}>{liste.length ? "" : "Rien n'est appairé ici pour l'instant. "}{manque.length > 0 && `Pas encore dans la maison : ${manque.join(", ")}.`}</p> : null}
      {!famille && (d?.decouverts || []).length > 0 && <p className="or-mot" style={{ top: "auto", bottom: `calc(150px * var(--k) + 26px)`, fontSize: 15 }}>À raccorder dans Home Assistant : {d!.decouverts!.map((x) => x.nom || x.integration).join(", ")}.</p>}
    </Orbitale>);
}

const Accord = ({ texte, oui, non }: { texte: string; oui: () => void; non: () => void }) => <div className="or-accord" role="alertdialog" aria-label={texte}><p>{texte}</p><div><button className="or-b" onClick={non}>Annuler</button><button className="or-b" data-on="" autoFocus onClick={oui}>Confirmer</button></div></div>;
