"use client";
/* Créer ou modifier une automatisation (17/11), et « Lancer maintenant » d'un persona ou d'un expert.
 * Le formulaire écrit UNE chaîne de déclencheur que le Core vérifie (cron:, interval:, date:, evenement:) ; l'aperçu de
 * la prochaine échéance vient du Core (GET /automatisations/apercu), rien n'est recalculé ici. Qui agit : Jarvis, un
 * persona (Jarvis l'incarne) ou un expert (seulement si les experts sont allumés). Tout passe par la garde du Core
 * (origine LOCAL pour un lancement depuis le PC) : jamais d'action critique, jamais d'accord donné d'un clic. */
import { useEffect, useMemo, useState } from "react";
import {
  apercuDeclencheur, avatarPersona, creerAutomatisation, enregistrerSection, lancerExpert, lancerPersona, lireEvenementsConnus,
  lireExperts, lirePersonas, modifierAutomatisation,
  type Apercu, type DestinationAuto, type EvenementConnu, type Expert, type Persona,
} from "@/lib/api";
import { DISTANT } from "@/lib/api/hote";
import { Bandeau, Bouton, C, MONO, champ, menu, option, pasEntree } from "./commun";
import { Avatar } from "./Experts";

/** Ce qu'on met d'avance dans le formulaire : une automatisation à modifier (id), un rituel proposé, une fiche… */
export interface PreRemplie {
  id?: string; nom?: string; declencheur?: string; texte?: string; persona?: string; expert?: string;
  destination?: DestinationAuto; actif?: boolean;
}

export const DESTINATIONS: { id: DestinationAuto; titre: string }[] = [
  { id: "voix", titre: "Voix" }, { id: "notification", titre: "Notification" }, { id: "ecran", titre: "Écran (HUD)" }, { id: "aucune", titre: "Aucune" },
];
export const LECTURE_SEULE = "Lecture seule depuis un appareil : créer et lancer se font sur le PC.";
const JOURS = [{ n: 1, l: "lun" }, { n: 2, l: "mar" }, { n: 3, l: "mer" }, { n: 4, l: "jeu" }, { n: 5, l: "ven" }, { n: 6, l: "sam" }, { n: 0, l: "dim" }];
const NOMS_JOURS: Record<string, number> = { sun: 0, mon: 1, tue: 2, wed: 3, thu: 4, fri: 5, sat: 6 };

type Sorte = "heure" | "intervalle" | "date" | "evenement" | "avance";
interface Forme { sorte: Sorte; jours: number[]; heure: string; n: string; unite: "m" | "h"; date: string; evenement: string; brut: string }
const VIDE: Forme = { sorte: "heure", jours: [1, 2, 3, 4, 5], heure: "", n: "30", unite: "m", date: "", evenement: "", brut: "" };
const SORTES: { id: Sorte; titre: string }[] = [
  { id: "heure", titre: "À heure fixe" }, { id: "intervalle", titre: "Toutes les…" }, { id: "date", titre: "Une fois" },
  { id: "evenement", titre: "Sur un évènement" }, { id: "avance", titre: "Avancé" },
];

function joursCron(champ: string): number[] | null {
  if (champ === "*") return [0, 1, 2, 3, 4, 5, 6];
  const out = new Set<number>();
  for (const item of champ.split(",")) {
    const m = item.match(/^([a-z]{3}|\d)(?:-([a-z]{3}|\d))?$/);
    if (!m) return null;
    const v = (x: string) => (/\d/.test(x) ? Number(x) % 7 : NOMS_JOURS[x]);
    const a = v(m[1]), b = m[2] !== undefined ? v(m[2]) : a;
    if (a === undefined || b === undefined) return null;
    for (let j = a; ; j = (j + 1) % 7) { out.add(j); if (j === b) break; }
  }
  return [...out];
}

/** La chaîne du Core → les champs du formulaire ; ce qu'on ne sait pas montrer passe en « Avancé » (texte brut). */
export function depuisDeclencheur(s: string): Forme {
  if (!s) return VIDE;
  const c = s.match(/^cron:(\d{1,2}) (\d{1,2}) \* \* (\S+)$/);
  if (c) {
    const jours = joursCron(c[3]);
    if (jours) return { ...VIDE, sorte: "heure", jours, heure: `${c[2].padStart(2, "0")}:${c[1].padStart(2, "0")}` };
  }
  const i = s.match(/^interval:(\d+)(m|h)$/);
  if (i) return { ...VIDE, sorte: "intervalle", n: i[1], unite: i[2] as "m" | "h" };
  if (s.startsWith("date:")) return { ...VIDE, sorte: "date", date: s.slice(5, 21) };
  if (s.startsWith("evenement:")) return { ...VIDE, sorte: "evenement", evenement: s };
  return { ...VIDE, sorte: "avance", brut: s };
}

export function versDeclencheur(f: Forme): string {
  if (f.sorte === "heure") {
    const m = f.heure.match(/^(\d{1,2}):(\d{2})$/);
    if (!m || !f.jours.length) return "";
    const jours = f.jours.length === 7 ? "*" : [...f.jours].sort((a, b) => a - b).join(",");
    return `cron:${Number(m[2])} ${Number(m[1])} * * ${jours}`;
  }
  if (f.sorte === "intervalle") return /^\d+$/.test(f.n.trim()) ? `interval:${Number(f.n)}${f.unite}` : "";
  if (f.sorte === "date") return f.date ? `date:${f.date}` : "";
  if (f.sorte === "evenement") return f.evenement;
  return f.brut.trim();
}

const echeance = (iso: string) => new Date(iso).toLocaleString("fr-FR", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

/** Un choix de boutons collés (même dessin que les choix courts de la page). */
export function Choix<T extends string>({ valeurs, valeur, onChange, desactive }: {
  valeurs: { id: T; titre: string }[]; valeur: T; onChange: (v: T) => void; desactive?: boolean;
}) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", border: `1px solid ${C.bord}` }} role="radiogroup">
      {valeurs.map((v) => (
        <button key={v.id} type="button" role="radio" aria-checked={valeur === v.id} disabled={desactive} onClick={() => onChange(v.id)}
          style={{ padding: "5px 11px", fontSize: 12, fontFamily: MONO, cursor: desactive ? "default" : "pointer", border: "none",
            borderRight: `1px solid ${C.bord}`, background: valeur === v.id ? `${C.accent}24` : "transparent", color: valeur === v.id ? C.accent : C.aide }}>
          {v.titre}
        </button>))}
    </div>
  );
}

function Champ({ titre, aide, children }: { titre: string; aide?: string; children: React.ReactNode }) {
  return (
    <div style={{ padding: "11px 16px", borderTop: `1px solid ${C.bord}` }}>
      <div style={{ fontSize: 10, fontFamily: MONO, letterSpacing: ".14em", textTransform: "uppercase", color: C.aide, marginBottom: 6 }}>{titre}</div>
      {children}
      {aide && <div style={{ fontSize: 11.5, color: C.aide, marginTop: 5 }}>{aide}</div>}
    </div>
  );
}

function Tuile({ choisi, raison, onClick, children }: { choisi: boolean; raison?: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" onClick={raison ? undefined : onClick} title={raison || undefined} aria-pressed={choisi} disabled={!!raison}
      style={{ display: "flex", gap: 8, alignItems: "center", padding: "6px 9px", minWidth: 0, textAlign: "left", color: C.texte, fontSize: 12.5,
        border: `1px solid ${choisi ? C.accent : C.bord}`, background: choisi ? `${C.accent}1c` : C.fond, cursor: raison ? "default" : "pointer",
        opacity: raison ? 0.45 : 1 }}>
      {children}
    </button>
  );
}

const zoneTexte: React.CSSProperties = { ...champ, width: "100%", minHeight: 64, resize: "vertical", fontFamily: "system-ui, sans-serif", lineHeight: 1.45 };

export function FormulaireAutomatisation({ pre, general, enMarche, onFini, onAnnuler, onInterrupteur }: {
  pre: PreRemplie; general: boolean; enMarche: boolean; onFini: (message: string) => void; onAnnuler: () => void; onInterrupteur: () => void;
}) {
  const [forme, setForme] = useState<Forme>(() => depuisDeclencheur(pre.declencheur || ""));
  const [qui, setQui] = useState<"jarvis" | "persona" | "expert">(pre.persona ? "persona" : pre.expert ? "expert" : "jarvis");
  const [persona, setPersona] = useState(pre.persona || "");
  const [expert, setExpert] = useState(pre.expert || "");
  const [texte, setTexte] = useState(pre.texte || "");
  const [nom, setNom] = useState(pre.nom || "");
  const [destination, setDestination] = useState<DestinationAuto>(pre.destination || "voix");
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [experts, setExperts] = useState<{ general: boolean; liste: Expert[] }>({ general: false, liste: [] });
  const [evenements, setEvenements] = useState<EvenementConnu[]>([]);
  const [apercu, setApercu] = useState<Apercu | null>(null);
  const [erreurApercu, setErreurApercu] = useState("");
  const [erreur, setErreur] = useState("");
  const [occupe, setOccupe] = useState(false);
  const [interrupteur, setInterrupteur] = useState("");
  useEffect(() => {
    lirePersonas().then((d) => setPersonas(d.personas), () => setPersonas([]));
    lireExperts().then((d) => setExperts({ general: d.general, liste: d.experts }), () => setExperts({ general: false, liste: [] }));
    lireEvenementsConnus().then(setEvenements, () => setEvenements([]));
  }, []);
  const declencheur = useMemo(() => versDeclencheur(forme), [forme]);
  useEffect(() => {
    setApercu(null); setErreurApercu("");
    if (!declencheur) return;
    const t = window.setTimeout(() => {
      apercuDeclencheur(declencheur).then(setApercu, (e: unknown) => setErreurApercu(e instanceof Error ? e.message : "illisible"));
    }, 300);
    return () => window.clearTimeout(t);
  }, [declencheur]);
  const poser = (p: Partial<Forme>) => setForme((f) => ({ ...f, ...p }));
  const choixQui = qui === "persona" ? persona : qui === "expert" ? expert : "jarvis";
  const pret = !!apercu && !!texte.trim() && !!choixQui && !occupe && !DISTANT;

  const enregistrer = async () => {
    if (!pret) return;
    setOccupe(true); setErreur("");
    const action = { type: "phrase" as const, texte: texte.trim(), ...(qui === "persona" ? { persona } : {}), ...(qui === "expert" ? { expert } : {}) };
    const saisie = { nom: nom.trim(), declencheur, destination, action };
    try {
      onFini(pre.id ? await modifierAutomatisation(pre.id, saisie) : await creerAutomatisation(saisie));
    } catch (e) {
      setErreur(e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable");
    } finally { setOccupe(false); }
  };
  const allumer = async () => {
    const r = await enregistrerSection("veilleur", { automatisations: true }).catch(() => ({ erreurs: { _: "Core injoignable" } }));
    setInterrupteur(r.erreurs ? Object.values(r.erreurs)[0] : "Planificateur allumé : il part au prochain démarrage de Jarvis.");
    onInterrupteur();
  };

  return (
    <section style={{ background: C.carte, border: `1px solid ${C.accent}55`, marginBottom: 18 }}>
      <Bandeau titre={pre.id ? "Modifier l'automatisation" : "Nouvelle automatisation"}
        aide="Un moment, quelqu'un qui agit, une consigne, et où rendre le résultat. Jarvis la fait en lecture seule : ce qui demande votre accord, il vous le demandera." />
      {(!general || !enMarche) && (
        <div style={{ padding: "10px 16px", fontSize: 12.5, color: C.orange, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <span style={{ flex: "1 1 300px" }}>
            {!general ? "Le planificateur est coupé : l'automatisation sera enregistrée, mais ne partira pas tant qu'il est éteint."
              : "Le planificateur est allumé dans les réglages mais pas encore démarré : il partira au prochain démarrage de Jarvis."}
          </span>
          {!general && !DISTANT && <Bouton onClick={() => void allumer()}>Allumer le planificateur</Bouton>}
          {interrupteur && <span style={{ color: C.accent }}>{interrupteur}</span>}
        </div>)}
      <Champ titre="Quand">
        <Choix valeurs={SORTES} valeur={forme.sorte} onChange={(s) => poser({ sorte: s })} />
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 10 }}>
          {forme.sorte === "heure" && <>
            <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
              {JOURS.map((j) => {
                const on = forme.jours.includes(j.n);
                return (
                  <button key={j.n} type="button" aria-pressed={on} onClick={() => poser({ jours: on ? forme.jours.filter((x) => x !== j.n) : [...forme.jours, j.n] })}
                    style={{ width: 42, padding: "4px 0", fontSize: 11.5, fontFamily: MONO, cursor: "pointer", border: `1px solid ${on ? C.accent : C.bord}`,
                      background: on ? `${C.accent}22` : "transparent", color: on ? C.accent : C.aide }}>{j.l}</button>);
              })}
            </div>
            <input type="time" aria-label="Heure" style={{ ...champ, width: 110 }} value={forme.heure} onChange={(e) => poser({ heure: e.target.value })} />
            {!forme.heure && <span style={{ fontSize: 12, color: C.orange }}>choisissez l&apos;heure</span>}
          </>}
          {forme.sorte === "intervalle" && <>
            <input style={{ ...champ, width: 80 }} inputMode="numeric" value={forme.n} aria-label="Nombre" onKeyDown={pasEntree} onChange={(e) => poser({ n: e.target.value })} />
            <Choix valeurs={[{ id: "m", titre: "minutes" }, { id: "h", titre: "heures" }]} valeur={forme.unite} onChange={(u) => poser({ unite: u })} />
          </>}
          {forme.sorte === "date" && <input type="datetime-local" aria-label="Date et heure" style={{ ...champ, width: 220 }} value={forme.date} onChange={(e) => poser({ date: e.target.value })} />}
          {forme.sorte === "evenement" && (
            <select style={{ ...menu, width: 380, maxWidth: "100%" }} value={forme.evenement} aria-label="Évènement" onChange={(e) => poser({ evenement: e.target.value })}>
              <option style={option} value="">(choisissez un évènement)</option>
              {forme.evenement && !evenements.some((e) => e.declencheur === forme.evenement) && <option style={option} value={forme.evenement}>{forme.evenement}</option>}
              {evenements.map((e) => <option style={option} key={e.declencheur} value={e.declencheur}>{e.libelle} · {e.source}{e.type ? `/${e.type}` : ""}</option>)}
            </select>)}
          {forme.sorte === "avance" && (
            <input style={{ ...champ, width: 320, maxWidth: "100%" }} value={forme.brut} spellCheck={false} placeholder="cron:0 7 * * 1-5" aria-label="Déclencheur"
              onKeyDown={pasEntree} onChange={(e) => poser({ brut: e.target.value })} />)}
        </div>
        <div style={{ marginTop: 9, fontSize: 12.5, fontFamily: MONO, minHeight: 18 }}>
          {erreurApercu ? <span style={{ color: C.rouge }}>{erreurApercu}</span>
            : apercu ? (apercu.evenement ? <span style={{ color: C.accent }}>{apercu.quand} (pas d&apos;horloge : elle part quand l&apos;évènement arrive)</span>
              : apercu.prochaines.length ? <span><span style={{ color: C.aide }}>{apercu.quand} · prochaine : </span><span style={{ color: C.accent }}>{apercu.prochaines.map(echeance).join("  ·  ")}</span></span>
                : <span style={{ color: C.orange }}>{apercu.quand} : aucune échéance à venir (date passée ?)</span>)
              : <span style={{ color: C.aide }}>{declencheur ? "…" : "Le moment n'est pas encore complet."}</span>}
        </div>
      </Champ>
      <Champ titre="Qui agit" aide={qui === "persona" ? "Jarvis incarne le persona (sa voix, son style, sa méthode) pour faire la consigne."
        : qui === "expert" ? "La mission est confiée à l'expert ; il n'a jamais plus de droits que Jarvis." : "Jarvis lui-même."}>
        <Choix valeurs={[{ id: "jarvis", titre: "Jarvis" }, { id: "persona", titre: "Un persona" }, { id: "expert", titre: "Un expert" }]} valeur={qui} onChange={setQui} />
        {qui === "persona" && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(190px, 100%), 1fr))", gap: 6, marginTop: 10 }}>
            {personas.map((p) => (
              <Tuile key={p.cle} choisi={persona === p.cle} raison={p.actif ? "" : "persona coupé (son interrupteur, rubrique Personas)"} onClick={() => setPersona(p.cle)}>
                <Avatar id={p.cle} nom={p.nom} avatar={!!p.avatar} taille={30} src={avatarPersona(p.cle)} />
                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{p.nom.split(",")[0]}</span>
              </Tuile>))}
          </div>)}
        {qui === "expert" && <>
          {!experts.general && <div style={{ fontSize: 12, color: C.orange, marginTop: 8 }}>Les experts sont coupés : allumez-les dans Pilotage › Experts pour en choisir un.</div>}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(190px, 100%), 1fr))", gap: 6, marginTop: 10 }}>
            {experts.liste.map((e) => (
              <Tuile key={e.id} choisi={expert === e.id} onClick={() => setExpert(e.id)}
                raison={!experts.general ? "les experts sont coupés (interrupteur général)" : e.actif ? "" : "expert coupé (son interrupteur)"}>
                <Avatar id={e.id} nom={e.nom} avatar={e.avatar} taille={30} />
                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{e.nom}</span>
              </Tuile>))}
          </div>
        </>}
      </Champ>
      <Champ titre="Consigne" aide="Ce que Jarvis doit faire, comme vous le lui diriez.">
        <textarea style={zoneTexte} value={texte} maxLength={2000} onChange={(e) => setTexte(e.target.value)} placeholder="Dis-moi le temps qu'il fera et mes rendez-vous du jour" />
      </Champ>
      <Champ titre="Résultat">
        <Choix valeurs={DESTINATIONS} valeur={destination} onChange={setDestination} />
      </Champ>
      <Champ titre="Nom (facultatif)">
        <input style={{ ...champ, width: 320, maxWidth: "100%" }} value={nom} maxLength={80} onKeyDown={pasEntree} onChange={(e) => setNom(e.target.value)} placeholder="météo du matin" />
      </Champ>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", padding: "12px 16px 14px", borderTop: `1px solid ${C.bord}` }}>
        <Bouton disabled={!pret} onClick={() => void enregistrer()}>{occupe ? "…" : pre.id ? "Enregistrer les changements" : "Enregistrer"}</Bouton>
        <Bouton discret onClick={onAnnuler}>Annuler</Bouton>
        {DISTANT && <span style={{ fontSize: 12, color: C.aide }}>{LECTURE_SEULE}</span>}
        {erreur && <span style={{ fontSize: 12.5, color: C.rouge }}>{erreur}</span>}
      </div>
    </section>
  );
}

/** « Lancer maintenant » sur la fiche d'un persona ou d'un expert : une consigne, une destination, tout de suite ; ou
 * « Programmer » qui ouvre le formulaire d'automatisation pré-rempli. `raison` : pourquoi c'est grisé. */
export function LancerMaintenant({ type, id, raison, onProgrammer }: {
  type: "persona" | "expert"; id: string; raison: string; onProgrammer?: (pre: PreRemplie) => void;
}) {
  const [consigne, setConsigne] = useState("");
  const [destination, setDestination] = useState<DestinationAuto>("voix");
  const [occupe, setOccupe] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; texte: string } | null>(null);
  const bloque = !!raison || DISTANT;
  const lancer = async () => {
    if (bloque || !consigne.trim() || occupe) return;
    setOccupe(true); setMessage(null);
    try {
      const texte = type === "persona" ? await lancerPersona(id, consigne.trim(), destination) : await lancerExpert(id, consigne.trim(), destination);
      setMessage({ ok: true, texte });
    } catch (e) {
      setMessage({ ok: false, texte: e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable" });
    } finally { setOccupe(false); }
  };
  return (
    <div style={{ padding: "10px 16px 14px" }}>
      <div style={{ fontSize: 12, color: C.aide, marginBottom: 8 }}>
        {type === "persona" ? "Jarvis incarne ce persona pour faire la consigne, tout de suite, en lecture seule." : "La mission est confiée à cet expert, tout de suite, en lecture seule."}
        {" "}Ce qui demande votre accord ou une action critique n&apos;est jamais fait d&apos;ici.
      </div>
      <textarea style={zoneTexte} value={consigne} maxLength={2000} disabled={bloque} onChange={(e) => setConsigne(e.target.value)}
        placeholder={type === "persona" ? "Fais-moi réviser les tables de 7" : "Fais le point sur les tickets ouverts"} />
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 8 }}>
        <Choix valeurs={DESTINATIONS} valeur={destination} onChange={setDestination} desactive={bloque} />
        <Bouton disabled={bloque || !consigne.trim() || occupe} onClick={() => void lancer()}>{occupe ? "…" : "Lancer maintenant"}</Bouton>
        {onProgrammer && (
          <Bouton discret disabled={bloque} onClick={() => onProgrammer({ texte: consigne.trim(), destination, ...(type === "persona" ? { persona: id } : { expert: id }) })}>
            Programmer…
          </Bouton>)}
      </div>
      {(raison || DISTANT) && <div style={{ fontSize: 12, color: C.orange, marginTop: 7 }}>{raison || LECTURE_SEULE}</div>}
      {message && <div style={{ fontSize: 12.5, marginTop: 7, color: message.ok ? C.vert : C.rouge }}>{message.texte}</div>}
    </div>
  );
}
