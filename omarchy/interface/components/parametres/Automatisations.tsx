"use client";
/* Rubriques Automatisations et Foyer (sens d'Octop).
 * Automatisations : tout ce que Jarvis fait seul, dans une liste (automatisations, routines, rappels, minuteurs) avec
 * le déclencheur, la prochaine échéance, la destination et la source ; l'interrupteur général (veilleur.automatisations).
 * La source « persona » : les rituels « à venir » des fiches de personas, PROPOSÉS (désactivés, rien d'installé) :
 * « Activer » ouvre le formulaire pré-rempli (il reste à choisir l'horaire).
 * 17/11 : depuis le PC, « Nouvelle automatisation » (FormAutomatisation.tsx), et sur chaque automatisation « Lancer
 * maintenant », « Pause / Reprendre », « Modifier », « Supprimer » (confirmé dans la page) ; une routine se lance
 * seulement ; un rappel ou un minuteur se lit. Tout passe par la garde du Core (jamais critique, jamais d'accord d'un clic).
 * Foyer : les rôles que Jarvis reconnaît, en lecture ; aucune personne nommée, aucune donnée de voix ni de visage. */
import { useCallback, useEffect, useState } from "react";
import {
  lancerAutomatisation, lireAutomatisations, lireFoyer, modifierAutomatisation, supprimerAutomatisation,
  type DestinationAuto, type Planifie, type RoleFoyer, type Vue, type VueAutomatisations,
} from "@/lib/api";
import { DISTANT } from "@/lib/api/hote";
import { Bandeau, Bouton, C, CarteSection, Ligne, MONO, Pastille, ilya } from "./commun";
import { sectionReduite } from "./Experts";
import { FormulaireAutomatisation, LECTURE_SEULE, type PreRemplie } from "./FormAutomatisation";

const SOURCES: { id: Planifie["source"] | ""; titre: string }[] = [
  { id: "", titre: "Tout" }, { id: "automatisations", titre: "Automatisations" }, { id: "routines", titre: "Routines" },
  { id: "rappels", titre: "Rappels" }, { id: "minuteurs", titre: "Minuteurs" }, { id: "persona", titre: "Persona (proposées)" },
];
const DESTINATION: Record<string, string> = { voix: "à voix haute", notification: "notification", ecran: "à l'écran", aucune: "historique seul" };
const echeance = (iso: string | null) => (iso ? new Date(iso).toLocaleString("fr-FR", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");

/** L'automatisation reprise dans le formulaire : pour la modifier (id), ou un rituel proposé à activer (sans horaire). */
const versFormulaire = (a: Planifie): PreRemplie => ({
  ...(a.proposee ? {} : { id: a.id, declencheur: a.declencheur }),
  nom: a.proposee ? a.nom : a.nom_brut, texte: a.texte, persona: a.persona || undefined, expert: a.expert_id || undefined,
  destination: a.destination as DestinationAuto,
});

export function CarteAutomatisations({ vue, onSauve, pre, onPreLu }: {
  vue: Vue; onSauve: () => void; pre?: PreRemplie | null; onPreLu?: () => void;
}) {
  const [d, setD] = useState<VueAutomatisations | null>(null);
  const [panne, setPanne] = useState(false);
  const [source, setSource] = useState<Planifie["source"] | "">("");
  const [formulaire, setFormulaire] = useState<PreRemplie | null>(null);
  const [occupe, setOccupe] = useState("");
  const [aSupprimer, setASupprimer] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; texte: string } | null>(null);
  const charger = useCallback(() => { lireAutomatisations().then((v) => { setD(v); setPanne(false); }, () => setPanne(true)); }, []);
  useEffect(() => { charger(); }, [charger, vue]);
  useEffect(() => { if (pre) { setFormulaire(pre); onPreLu?.(); } }, [pre, onPreLu]);
  const general = sectionReduite(vue, "veilleur", ["automatisations"], "Automatisations",
    "Le planificateur du Core et l'outil « automatisations ». Les routines, rappels et minuteurs ont leur propre mécanisme et marchent même coupé.");
  const liste = (d?.liste || []).filter((a) => !source || a.source === source);
  const agir = async (id: string, f: () => Promise<string>) => {
    if (occupe) return;
    setOccupe(id); setMessage(null);
    try { setMessage({ ok: true, texte: await f() }); charger(); } catch (e) {
      setMessage({ ok: false, texte: e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable" });
    } finally { setOccupe(""); setASupprimer(""); }
  };
  const fini = (texte: string) => { setFormulaire(null); setMessage({ ok: true, texte }); charger(); };
  return (
    <>
      {general && <CarteSection s={general} filtre="" onSauve={onSauve} />}
      {panne && <div style={{ color: C.rouge, marginBottom: 16 }}>Les automatisations ne répondent pas (127.0.0.1:8772).</div>}
      {!d && !panne && <div style={{ color: C.aide }}>Chargement…</div>}
      {d && formulaire && (
        <FormulaireAutomatisation key={formulaire.id || JSON.stringify(formulaire)} pre={formulaire} general={d.general} enMarche={d.en_marche}
          onFini={fini} onAnnuler={() => setFormulaire(null)} onInterrupteur={() => { onSauve(); charger(); }} />)}
      {d && (
        <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
          <Bandeau titre="Tout ce qui est planifié" aide={`Ce que Jarvis fait seul, de la plus proche échéance à la plus lointaine. Une automatisation ${d.pause}.`} />
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", padding: "10px 16px", borderTop: `1px solid ${C.bord}` }}>
            <Bouton disabled={DISTANT || !!formulaire} onClick={() => setFormulaire({})}>Nouvelle automatisation</Bouton>
            {DISTANT && <span style={{ fontSize: 12, color: C.aide }}>{LECTURE_SEULE}</span>}
            {!d.general && <span style={{ fontSize: 12, color: C.orange }}>Planificateur coupé : les automatisations enregistrées ne partent pas (interrupteur ci-dessus).</span>}
            {d.general && !d.en_marche && <span style={{ fontSize: 12, color: C.orange }}>Planificateur allumé, pas encore démarré : au prochain démarrage de Jarvis.</span>}
          </div>
          {message && <div style={{ padding: "0 16px 10px", fontSize: 12.5, color: message.ok ? C.vert : C.rouge }}>{message.texte}</div>}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", padding: "10px 16px", borderTop: `1px solid ${C.bord}` }}>
            {SOURCES.map((s) => {
              const n = s.id ? d.liste.filter((a) => a.source === s.id).length : d.liste.length;
              const choisi = source === s.id;
              return (
                <button key={s.id || "tout"} type="button" onClick={() => setSource(s.id)}
                  style={{ padding: "4px 10px", fontSize: 11.5, fontFamily: MONO, cursor: "pointer", border: `1px solid ${choisi ? C.accent : C.bord}`,
                    background: choisi ? `${C.accent}22` : "transparent", color: choisi ? C.accent : C.aide }}>{s.titre} · {n}</button>);
            })}
          </div>
          {d.liste.some((x) => x.proposee) && (
            <div style={{ padding: "0 16px 10px", fontSize: 11.5, color: C.aide, lineHeight: 1.5 }}>
              Source « persona » : des exemples tirés des rituels « à venir » des fiches de personas (Jarvis les ferait en incarnant le persona, à voix haute).
              Désactivés, rien n&apos;est installé ni planifié : « Activer » ouvre le formulaire, il reste à choisir l&apos;horaire.
            </div>)}
          {liste.length === 0 && <div style={{ padding: "10px 16px 14px", fontSize: 12.5, color: C.aide, borderTop: `1px solid ${C.bord}` }}>Rien de planifié ici pour l&apos;instant.</div>}
          {liste.map((a) => {
            const bloque = DISTANT || !!occupe;
            const actions = !a.proposee && (a.lancable || a.modifiable);
            return (
              <div key={`${a.source}-${a.id}`}>
                <Ligne label={a.nom}
                  aide={`${a.quand} · ${a.action}${a.expert ? ` · confiée à ${a.expert}` : ""}${a.persona ? ` · Jarvis incarne ${a.persona}` : ""}${a.derniere_issue ? ` · dernière fois : ${a.derniere_issue}${a.derniere ? ` ${ilya(a.derniere)}` : ""}` : ""}`}
                  etat={<>
                    <Pastille couleur={C.accent}>{a.source}</Pastille>
                    {a.proposee
                      ? <Pastille couleur={C.orange}>proposée · désactivée · rien d&apos;installé</Pastille>
                      : <Pastille couleur={a.actif ? C.vert : C.orange}>{a.actif ? "active" : "en pause"}</Pastille>}
                    {a.source === "automatisations" && a.actif && !d.general && <Pastille couleur={C.orange}>planificateur coupé</Pastille>}
                    <Pastille couleur={C.aide}>{DESTINATION[a.destination] || a.destination}</Pastille>
                  </>}>
                  <div style={{ textAlign: "right" }}>
                    <div style={{ fontSize: 10, fontFamily: MONO, letterSpacing: ".14em", textTransform: "uppercase", color: C.aide }}>prochaine</div>
                    <div style={{ fontFamily: MONO, fontSize: 12.5, color: a.prochaine ? C.accent : C.aide }}>{echeance(a.prochaine)}</div>
                  </div>
                </Ligne>
                {(actions || a.proposee) && (
                  <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", padding: "0 16px 11px" }}>
                    {a.proposee && <Bouton disabled={bloque || !!formulaire} onClick={() => setFormulaire(versFormulaire(a))}>Activer…</Bouton>}
                    {a.lancable && !a.proposee && <Bouton disabled={bloque} onClick={() => void agir(a.id, () => lancerAutomatisation(a.id))}>{occupe === a.id ? "…" : "Lancer maintenant"}</Bouton>}
                    {a.modifiable && <>
                      <Bouton discret disabled={bloque} onClick={() => void agir(a.id, () => modifierAutomatisation(a.id, { actif: !a.actif }))}>{a.actif ? "Pause" : "Reprendre"}</Bouton>
                      <Bouton discret disabled={bloque || !!formulaire || d.masque} onClick={() => setFormulaire(versFormulaire(a))}>Modifier</Bouton>
                      {aSupprimer === a.id ? <>
                        <span style={{ fontSize: 12, color: C.rouge }}>Supprimer « {a.nom} » ?</span>
                        <Bouton disabled={bloque} onClick={() => void agir(a.id, () => supprimerAutomatisation(a.id))}>Oui, supprimer</Bouton>
                        <Bouton discret onClick={() => setASupprimer("")}>Annuler</Bouton>
                      </> : <Bouton discret disabled={bloque} onClick={() => setASupprimer(a.id)}>Supprimer</Bouton>}
                    </>}
                    {a.source === "routines" && <span style={{ fontSize: 11.5, color: C.aide }}>routine : son horaire se change en le demandant à Jarvis</span>}
                  </div>)}
              </div>);
          })}
        </section>
      )}
    </>
  );
}

export function CarteFoyer() {
  const [d, setD] = useState<{ roles: RoleFoyer[]; a_venir: string[] } | null>(null);
  const [panne, setPanne] = useState(false);
  useEffect(() => { lireFoyer().then(setD, () => setPanne(true)); }, []);
  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Le foyer ne répond pas (127.0.0.1:8772).</div>;
  if (!d) return <div style={{ color: C.aide }}>Chargement…</div>;
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Foyer" aide="Les rôles que Jarvis reconnaît, du plus au moins de droits. Lecture seule : personne n'est nommé ici, et rien de la voix ni du visage n'est affiché." />
      {d.roles.map((r) => (
        <div key={r.id}>
          <Ligne label={r.libelle} aide={`${r.reconnu} ${r.droits}`}
            etat={r.compte ? <Pastille couleur={C.aide}>compte {r.compte}</Pastille> : <Pastille couleur={C.aide}>sans compte</Pastille>}>
            <span />
          </Ligne>
          {r.permissions.length > 0 && (
            <div style={{ display: "flex", gap: 5, flexWrap: "wrap", padding: "0 16px 12px" }}>
              {r.permissions.map((p) => <Pastille key={p} couleur={C.accent}>{p}</Pastille>)}
            </div>)}
        </div>))}
      <div style={{ padding: "10px 16px 14px", borderTop: `1px solid ${C.bord}`, fontSize: 12.5, color: C.aide, lineHeight: 1.6 }}>
        À venir : {d.a_venir.join(" ; ")}.
      </div>
    </section>
  );
}
