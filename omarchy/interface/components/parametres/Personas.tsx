"use client";
/* Rubrique Personas : la voix et l'ambiance de Jarvis (« passe-moi le prof » : Jarvis devient Ingrid, avec sa voix, son
 * style et sa méthode, jusqu'à « reviens Jarvis »). Ce ne sont PAS les experts (rubrique Experts : des missions
 * déléguées). Une carte par persona (costume, voix lisible, mission, mode, outils et leur état dans le registre,
 * déclencheurs, relais, mesures, rituels), un interrupteur par persona (`[personas]` de jarvis.toml : coupé, il n'est
 * plus incarnable et ses déclencheurs sont ignorés), et au clic sa fiche avec son SKILL.md en lecture.
 * 17/11 : sur la fiche, « Lancer maintenant » (une consigne, Jarvis incarne le persona tout de suite) et « Programmer… »
 * (le formulaire d'automatisation pré-rempli, rubrique Automatisations). */
import { useCallback, useEffect, useState } from "react";
import { avatarPersona, basculerPersona, lirePersona, lirePersonas, type OutilPersona, type Persona, type VuePersonas } from "@/lib/api";
import { Bandeau, Bouton, C, Intertitre, MONO, Pastille } from "./commun";
import { Avatar, Interrupteur } from "./Experts";
import { LancerMaintenant, type PreRemplie } from "./FormAutomatisation";

const COULEUR_OUTIL = (o: OutilPersona) => (!o.existe ? C.rouge : o.actif ? C.vert : C.orange);
const ETAT_OUTIL = (o: OutilPersona) => (!o.existe ? "absent du registre" : o.actif ? `actif · module ${o.module}` : `module ${o.module} coupé`);
const MODE_COURT: Record<string, string> = { court: "court", seance: "séance", recit: "récit" };

function Outil({ o }: { o: OutilPersona }) {
  return <span title={ETAT_OUTIL(o)}><Pastille couleur={COULEUR_OUTIL(o)}>{o.nom}</Pastille></span>;
}

function Rubrique({ titre, children }: { titre: string; children: React.ReactNode }) {
  return (
    <div>
      <div style={{ fontSize: 9.5, fontFamily: MONO, letterSpacing: ".14em", textTransform: "uppercase", color: C.aide, marginBottom: 4 }}>{titre}</div>
      {children}
    </div>
  );
}

const Rien = () => <span style={{ fontSize: 11.5, color: C.aide }}>aucun</span>;
const Coloree = ({ c, taille = 11 }: { c: string; taille?: number }) => (
  <span aria-hidden style={{ width: taille, height: taille, borderRadius: "50%", background: c || C.aide, boxShadow: `0 0 8px ${c || "transparent"}88`, flexShrink: 0, display: "inline-block" }} />
);

function CartePersona({ p, occupe, onOuvrir, onBasculer, enScene }: {
  p: Persona; occupe: boolean; onOuvrir: () => void; onBasculer: (v: boolean) => void; enScene: boolean;
}) {
  const aVenir = p.rituels.filter((r) => r.a_venir).length;
  return (
    <div id={`p-${p.cle}`} onClick={onOuvrir} style={{ padding: "13px 14px", border: `1px solid ${C.bord}`, borderTop: `2px solid ${p.couleur || C.bord}`, background: C.fond,
      cursor: "pointer", display: "flex", flexDirection: "column", gap: 10, opacity: p.actif ? 1 : 0.55 }}>
      <div style={{ display: "flex", gap: 9, alignItems: "center", flexWrap: "wrap" }}>
        <Avatar id={p.cle} nom={p.nom} avatar={!!p.avatar} taille={54} src={avatarPersona(p.cle)} />
        <Coloree c={p.couleur} taille={13} />
        <span style={{ fontSize: 15, color: C.texte }}>{p.nom}</span>
        {enScene && <Pastille couleur={C.vert}>en scène</Pastille>}
        {!p.fiche && <Pastille couleur={C.aide}>sans fiche</Pastille>}
      </div>
      <div style={{ fontSize: 12, color: C.aide, lineHeight: 1.45, display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
        {p.mission || "Personnage créé par Jarvis : une voix et un style, sans métier défini."}
      </div>
      <div style={{ display: "flex", gap: 5, flexWrap: "wrap", alignItems: "center", fontSize: 11.5, color: C.aide }}>
        {p.mode && <Pastille couleur={C.accent}>{MODE_COURT[p.mode] || p.mode}</Pastille>}
        {p.decor && <span>décor : {p.decor}</span>}
      </div>
      <div style={{ fontSize: 11.5, color: C.aide }}>
        <span style={{ color: C.texte }}>Voix</span> · {p.voix.nom}
      </div>
      <Rubrique titre="Outils">
        <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>{p.outils.length ? p.outils.map((o) => <Outil key={o.nom} o={o} />) : <Rien />}</div>
      </Rubrique>
      <Rubrique titre="Déclencheurs">
        <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
          {p.declencheurs.length ? p.declencheurs.map((d) => <Pastille key={d} couleur={C.aide}>« {d} »</Pastille>) : <Rien />}
        </div>
      </Rubrique>
      {p.relais.length > 0 && (
        <Rubrique titre="Relais">
          <div style={{ fontSize: 12, lineHeight: 1.5 }}>
            {p.relais.map((r) => <div key={r.vers} style={{ color: r.existe ? C.texte : C.orange }}>→ {r.vers_nom} <span style={{ color: C.aide }}>pour {r.pour}</span></div>)}
          </div>
        </Rubrique>)}
      {p.mesure.length > 0 && (
        <Rubrique titre="Mesures de réussite">
          <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12, lineHeight: 1.5, color: C.texte }}>{p.mesure.map((m) => <li key={m}>{m}</li>)}</ul>
        </Rubrique>)}
      {p.rituels.length > 0 && (
        <Rubrique titre={`Rituels · ${p.rituels.length}${aVenir ? ` dont ${aVenir} à venir` : ""}`}>
          <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12, lineHeight: 1.5, color: C.texte }}>
            {p.rituels.map((r) => <li key={r.texte}>{r.texte}</li>)}
          </ul>
        </Rubrique>)}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "auto", paddingTop: 6, borderTop: `1px solid ${C.bord}` }}>
        <span style={{ fontFamily: MONO, fontSize: 11, color: C.aide }}>{p.cle}</span>
        <Interrupteur actif={p.actif} occupe={occupe} onChange={onBasculer} />
      </div>
    </div>
  );
}

function FichePersona({ cle, onRetour, onBasculer, occupe, programmer }: {
  cle: string; onRetour: () => void; onBasculer: (v: boolean) => void; occupe: boolean; programmer?: (pre: PreRemplie) => void;
}) {
  const [p, setP] = useState<Persona | null>(null);
  const [panne, setPanne] = useState(false);
  useEffect(() => { lirePersona(cle).then(setP, () => setPanne(true)); }, [cle, occupe]);
  if (panne) return <div style={{ color: C.rouge }}>La fiche ne répond pas (127.0.0.1:8772).</div>;
  if (!p) return <div style={{ color: C.aide }}>Chargement…</div>;
  const paire = (k: string, v: React.ReactNode) => v && (
    <div key={k} style={{ display: "grid", gridTemplateColumns: "130px 1fr", gap: 10, fontSize: 13, padding: "3px 0" }}>
      <span style={{ color: C.aide }}>{k}</span><span style={{ overflowWrap: "anywhere" }}>{v}</span>
    </div>);
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre={p.nom} aide="Fiche du persona, en lecture : sa mission, ses outils et sa méthode (SKILL.md) se changent dans core/data/personas." />
      <div style={{ display: "flex", justifyContent: "center", padding: "14px 0 0" }}><Avatar id={p.cle} nom={p.nom} avatar={!!p.avatar} taille={140} src={avatarPersona(p.cle)} /></div>
      <div style={{ padding: "10px 16px 0" }}><Bouton discret onClick={onRetour}>‹ Tous les personas</Bouton></div>
      <div style={{ padding: "14px 16px" }}>
        <div style={{ fontSize: 13.5, lineHeight: 1.55, marginBottom: 10 }}>{p.mission || p.style || "Personnage créé par Jarvis."}</div>
        {paire("Couleur", <span style={{ display: "inline-flex", gap: 7, alignItems: "center" }}><Coloree c={p.couleur} />{p.couleur || "—"}</span>)}
        {paire("Décor", p.decor)}
        {paire("Voix", p.voix.nom)}
        {paire("Mode", p.mode_libelle)}
        {paire("Carnet", p.carnet === "maison" ? "un seul pour le foyer" : p.carnet === "proche" ? "un par proche" : "")}
        <div style={{ marginTop: 10 }}><Interrupteur actif={p.actif} occupe={occupe} onChange={onBasculer} /></div>
      </div>
      <Intertitre>Lancer maintenant</Intertitre>
      <LancerMaintenant type="persona" id={p.cle} raison={p.actif ? "" : "Ce persona est coupé : rallumez-le d'abord (interrupteur ci-dessus)."}
        onProgrammer={programmer} />
      <Intertitre>Outils · {p.outils.length}</Intertitre>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", padding: "8px 16px 12px" }}>
        {p.outils.length ? p.outils.map((o) => (
          <span key={o.nom} style={{ display: "inline-flex", gap: 6, alignItems: "center" }}><Outil o={o} /><span style={{ fontSize: 11, color: C.aide }}>{ETAT_OUTIL(o)}</span></span>)) : <Rien />}
      </div>
      <Intertitre>Déclencheurs</Intertitre>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", padding: "8px 16px 12px" }}>
        {p.declencheurs.length ? p.declencheurs.map((d) => <Pastille key={d} couleur={C.accent}>« {d} »</Pastille>) : <Rien />}
      </div>
      {p.relais.length > 0 && <>
        <Intertitre>Relais</Intertitre>
        <div style={{ padding: "8px 16px 12px", fontSize: 13, lineHeight: 1.6 }}>
          {p.relais.map((r) => <div key={r.vers}>→ {r.vers_nom} <span style={{ color: C.aide }}>pour {r.pour}</span></div>)}
        </div>
      </>}
      {p.mesure.length > 0 && <>
        <Intertitre>Mesures de réussite</Intertitre>
        <ul style={{ margin: 0, padding: "8px 16px 12px 32px", fontSize: 13, lineHeight: 1.6 }}>{p.mesure.map((m) => <li key={m}>{m}</li>)}</ul>
      </>}
      {p.rituels.length > 0 && <>
        <Intertitre>Rituels</Intertitre>
        <ul style={{ margin: 0, padding: "8px 16px 12px 32px", fontSize: 13, lineHeight: 1.6 }}>
          {p.rituels.map((r) => (
            <li key={r.texte}>{r.texte}{r.propose && <> <Pastille couleur={C.orange}>proposé en automatisation</Pastille></>}</li>))}
        </ul>
      </>}
      <Intertitre>SKILL.md · sa méthode, en lecture</Intertitre>
      <pre style={{ whiteSpace: "pre-wrap", fontFamily: MONO, fontSize: 12, lineHeight: 1.55, color: C.texte, margin: 0, padding: "10px 16px 16px",
        maxHeight: 460, overflowY: "auto", userSelect: "text" }}>{p.skill || "Pas de compétence écrite pour ce personnage."}</pre>
    </section>
  );
}

export function CartePersonas({ ouvert, setOuvert, programmer }: { ouvert: string; setOuvert: (cle: string) => void; programmer?: (pre: PreRemplie) => void }) {
  const [d, setD] = useState<VuePersonas | null>(null);
  const [panne, setPanne] = useState(false);
  const [occupe, setOccupe] = useState("");
  const [message, setMessage] = useState("");
  const charger = useCallback(() => { lirePersonas().then((v) => { setD(v); setPanne(false); }, () => setPanne(true)); }, []);
  useEffect(() => { charger(); }, [charger]);
  const basculer = async (cle: string, actif: boolean) => {
    if (occupe) return;
    setOccupe(cle);
    try { setMessage(await basculerPersona(cle, actif)); charger(); } catch (e) {
      setMessage(e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable");
    } finally { setOccupe(""); }
  };
  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Les personas ne répondent pas (127.0.0.1:8772).</div>;
  if (!d) return <div style={{ color: C.aide }}>Chargement…</div>;
  if (ouvert && d.personas.some((p) => p.cle === ouvert)) {
    return <FichePersona cle={ouvert} onRetour={() => setOuvert("")} occupe={occupe === ouvert} onBasculer={(v) => void basculer(ouvert, v)} programmer={programmer} />;
  }
  const actifs = d.personas.filter((p) => p.actif).length;
  const exemple = d.personas.find((p) => p.actif && p.fiche) || d.personas[0];
  const premier = (exemple?.nom || "le prof").split(",")[0];
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre={`Les ${d.personas.length} personas`} aide={`${actifs} actifs sur ${d.personas.length}. Un persona est la voix et l'ambiance de Jarvis, pas un expert : il ne reçoit pas de mission, il change la façon dont Jarvis vous parle.`} />
      <div style={{ padding: "12px 16px", borderBottom: `1px solid ${C.bord}`, fontSize: 12.5, lineHeight: 1.65 }}>
        <div>
          <span style={{ color: C.accent }}>Comment un persona entre en scène</span> : dites « <b>{d.entree.phrase.replace("{nom}", premier)}</b> », ou l&apos;une des phrases
          de sa carte (ses déclencheurs, par exemple « aide aux devoirs ») ; Jarvis prend alors sa voix, son décor, son style et sa méthode, jusqu&apos;à « <b>{d.entree.retour}</b> ».
        </div>
        <div style={{ color: C.aide }}>
          Un persona coupé n&apos;est plus incarnable et ses déclencheurs sont ignorés (au prochain démarrage du cerveau pour la liste que Jarvis connaît).
          Outils : vert = disponible, orange = son module est coupé, rouge = absent du registre.
        </div>
      </div>
      {message && <div style={{ padding: "8px 16px 0", fontSize: 12.5, color: C.accent }}>{message}</div>}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(300px, 100%), 1fr))", gap: 12, padding: "14px 16px 16px" }}>
        {d.personas.map((p) => (
          <CartePersona key={p.cle} p={p} occupe={occupe === p.cle} enScene={d.en_scene === p.cle} onOuvrir={() => setOuvert(p.cle)} onBasculer={(v) => void basculer(p.cle, v)} />))}
      </div>
    </section>
  );
}
