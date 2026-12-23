"use client";
/* Rubriques Experts et Équipes (sens d'Octop) : la grille des experts de Jarvis (agents/experts) — avatar, métier, genre,
 * personnalité, applis MCP et leur état, outils —, l'interrupteur général (cerveau.experts) et celui de chaque expert
 * (`[experts]` de jarvis.toml) ; un clic ouvre sa fiche, avec son SOUL.md en lecture. Les équipes : Jarvis coordonne.
 * 17/11 : sur la fiche, « Lancer maintenant » (une mission confiée à l'expert tout de suite, refusée s'il est coupé) et
 * « Programmer… » (le formulaire d'automatisation pré-rempli). */
import { useCallback, useEffect, useState } from "react";
import {
  avatarExpert,
  avatarJarvis,
  basculerExpert,
  lireEquipes,
  lireExpert,
  lireExperts,
  type AppliMcp,
  type Equipe,
  type Expert,
  type Section,
  type Vue,
  type VueExperts,
} from "@/lib/api";
import { Bandeau, Bouton, C, CarteSection, Intertitre, Ligne, MONO, Pastille } from "./commun";
import { LancerMaintenant, type PreRemplie } from "./FormAutomatisation";

export const COULEUR_MCP: Record<AppliMcp["etat"], string> = { "branché": C.vert, "déclaré": C.orange, "non branché": C.aide };
const GENRE: Record<string, string> = { f: "elle", m: "il" };

/** Une section du schéma réduite à quelques clés (l'interrupteur général d'une rubrique), enregistrée comme les autres. */
export function sectionReduite(vue: Vue, id: string, cles: string[], titre: string, aide: string): Section | null {
  const s = vue.sections.find((x) => x.id === id);
  const reglages = s ? s.reglages.filter((r) => cles.includes(r.cle)) : [];
  return s && reglages.length ? { ...s, titre, aide, reglages } : null;
}

export function Avatar({ id, nom, avatar, taille, src }: { id: string; nom: string; avatar: boolean; taille: number; src?: string }) {
  const [panne, setPanne] = useState(false);
  const cadre: React.CSSProperties = {
    width: taille, height: taille, borderRadius: "50%", flexShrink: 0, border: `1px solid ${C.accent}66`, objectFit: "cover",
    background: C.fond, boxShadow: `0 0 ${Math.round(taille / 5)}px ${C.accent}22`,
  };
  if (!avatar || panne) {
    return <div style={{ ...cadre, display: "flex", alignItems: "center", justifyContent: "center", color: C.accent, fontFamily: MONO, fontSize: taille * 0.4 }}>{nom.slice(0, 1)}</div>;
  }
  // eslint-disable-next-line @next/next/no-img-element -- image servie par le Core local, pas par Next
  return <img src={src || avatarExpert(id)} alt={nom} width={taille} height={taille} style={cadre} onError={() => setPanne(true)} />;
}

export function Interrupteur({ actif, occupe, onChange }: { actif: boolean; occupe: boolean; onChange: (v: boolean) => void }) {
  return (
    <label onClick={(e) => e.stopPropagation()} style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 12.5, cursor: occupe ? "default" : "pointer" }}>
      <input type="checkbox" style={{ accentColor: C.accent }} checked={actif} disabled={occupe} onChange={(e) => onChange(e.target.checked)} />
      {actif ? "actif" : "coupé"}
    </label>
  );
}

function CarteExpert({ e, general, occupe, onOuvrir, onBasculer }: {
  e: Expert; general: boolean; occupe: boolean; onOuvrir: () => void; onBasculer: (v: boolean) => void;
}) {
  return (
    <div id={`x-${e.id}`} onClick={onOuvrir} style={{ padding: "12px 13px", border: `1px solid ${C.bord}`, background: C.fond, cursor: "pointer",
      display: "flex", flexDirection: "column", gap: 9, opacity: e.actif && general ? 1 : 0.6 }}>
      <div style={{ display: "flex", gap: 11, alignItems: "center" }}>
        <Avatar id={e.id} nom={e.nom} avatar={e.avatar} taille={54} />
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 14.5, color: C.texte }}>{e.nom}</div>
          <div style={{ display: "flex", gap: 5, flexWrap: "wrap", marginTop: 4 }}>
            {e.genre && <Pastille couleur={C.aide}>{GENRE[e.genre]}</Pastille>}
            {e.personnalite && <Pastille couleur={C.accent}>{e.personnalite.code} · {e.personnalite.nom}</Pastille>}
          </div>
        </div>
      </div>
      <div style={{ fontSize: 12, color: C.aide, lineHeight: 1.45, display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
        {e.description}
      </div>
      <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
        {e.mcp.length === 0 && <span style={{ fontSize: 11, color: C.aide }}>aucune appli MCP</span>}
        {e.mcp.map((m) => <span key={m.nom} title={`${m.etat}${m.raison ? ` : ${m.raison}` : ""}`}><Pastille couleur={COULEUR_MCP[m.etat]}>{m.nom}</Pastille></span>)}
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "auto", paddingTop: 4, borderTop: `1px solid ${C.bord}` }}>
        <span style={{ fontFamily: MONO, fontSize: 11, color: C.aide }}>{e.outils.length} outils{e.lecture_seule ? " · lecture seule" : ""}</span>
        <Interrupteur actif={e.actif} occupe={occupe} onChange={onBasculer} />
      </div>
    </div>
  );
}

function FicheExpert({ id, onRetour, onBasculer, occupe, general, programmer }: {
  id: string; onRetour: () => void; onBasculer: (v: boolean) => void; occupe: boolean; general: boolean; programmer?: (pre: PreRemplie) => void;
}) {
  const [e, setE] = useState<Expert | null>(null);
  const [panne, setPanne] = useState(false);
  useEffect(() => { lireExpert(id).then(setE, () => setPanne(true)); }, [id, occupe]);
  if (panne) return <div style={{ color: C.rouge }}>La fiche ne répond pas (127.0.0.1:8772).</div>;
  if (!e) return <div style={{ color: C.aide }}>Chargement…</div>;
  const p = e.personnalite;
  const paire = (k: string, v: string) => v && (
    <div key={k} style={{ display: "grid", gridTemplateColumns: "130px 1fr", gap: 10, fontSize: 13, padding: "3px 0" }}>
      <span style={{ color: C.aide }}>{k}</span><span style={{ fontFamily: MONO, overflowWrap: "anywhere" }}>{v}</span>
    </div>);
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre={e.nom} aide="Fiche de l'expert, en lecture : son rôle (SOUL.md) se change dans son dossier, agents/experts." />
      <div style={{ padding: "10px 16px 0" }}><Bouton discret onClick={onRetour}>‹ Tous les experts</Bouton></div>
      <div style={{ display: "flex", gap: 18, padding: "14px 16px", flexWrap: "wrap", alignItems: "flex-start" }}>
        <Avatar id={e.id} nom={e.nom} avatar={e.avatar} taille={128} />
        <div style={{ flex: "1 1 260px", minWidth: 0 }}>
          <div style={{ fontSize: 13.5, lineHeight: 1.55, marginBottom: 10 }}>{e.description}</div>
          {paire("Genre", e.genre ? GENRE[e.genre] : "")}
          {paire("Personnalité", p ? `${p.code} · ${p.nom}` : "")}
          {paire("Modèle", e.modele === "inherit" ? "celui de Jarvis" : e.modele)}
          {paire("Droits", e.lecture_seule ? "lecture seule" : "ses outils, jamais plus que Jarvis")}
          {paire("Équipes", e.equipes.join(", "))}
          <div style={{ marginTop: 10 }}><Interrupteur actif={e.actif} occupe={occupe} onChange={onBasculer} /></div>
        </div>
      </div>
      <Intertitre>Lancer maintenant</Intertitre>
      <LancerMaintenant type="expert" id={e.id} onProgrammer={programmer}
        raison={!general ? "Les experts sont coupés : allumez l'interrupteur général (rubrique Experts) pour lui confier une mission." : e.actif ? "" : "Cet expert est coupé : rallumez-le d'abord (interrupteur ci-dessus)."} />
      {p && <>
        <Intertitre>Personnalité · {p.code}</Intertitre>
        <div style={{ padding: "6px 16px 12px", fontSize: 13, lineHeight: 1.6 }}>
          <div>{p.traits}</div>
          {p.reponse && <div style={{ color: C.aide }}>Façon de répondre : {p.reponse}</div>}
          {p.conflit && <div style={{ color: C.aide }}>Face à un désaccord : {p.conflit}</div>}
          {p.organisation && <div style={{ color: C.aide }}>Organisation : {p.organisation}</div>}
        </div>
      </>}
      <Intertitre>Applis MCP</Intertitre>
      {e.mcp.length === 0 && <div style={{ padding: "6px 16px 12px", fontSize: 12.5, color: C.aide }}>Aucune.</div>}
      {e.mcp.map((m) => (
        <Ligne key={m.nom} label={m.nom} aide={m.etat === "branché" ? "Déclarée dans jarvis.toml, prête." : m.raison || "Fiche dans le catalogue (rubrique Connexions)."}>
          <Pastille couleur={COULEUR_MCP[m.etat]}>{m.etat}</Pastille>
        </Ligne>))}
      <Intertitre>Outils · {e.outils.length}</Intertitre>
      <div style={{ display: "flex", gap: 5, flexWrap: "wrap", padding: "8px 16px 12px" }}>
        {e.outils.map((o) => <Pastille key={o} couleur={C.accent}>{o}</Pastille>)}
      </div>
      {e.exclus.length > 0 && <>
        <Intertitre>Laissés à Jarvis (critiques ou hors lecture)</Intertitre>
        <div style={{ display: "flex", gap: 5, flexWrap: "wrap", padding: "8px 16px 12px" }}>
          {e.exclus.map((o) => <Pastille key={o} couleur={C.aide}>{o}</Pastille>)}
        </div>
      </>}
      {(e.savoir_faire || []).length > 0 && <>
        <Intertitre>Savoir-faire</Intertitre>
        {(e.savoir_faire || []).map((s) => (
          <details key={s.nom} style={{ padding: "6px 16px", borderTop: `1px solid ${C.bord}` }}>
            <summary style={{ cursor: "pointer", fontSize: 13 }}>{s.nom}</summary>
            <pre style={{ whiteSpace: "pre-wrap", fontFamily: MONO, fontSize: 11.5, color: C.aide, margin: "8px 0" }}>{s.texte}</pre>
          </details>))}
      </>}
      <Intertitre>SOUL.md · son rôle, en lecture</Intertitre>
      <pre style={{ whiteSpace: "pre-wrap", fontFamily: MONO, fontSize: 12, lineHeight: 1.55, color: C.texte, margin: 0, padding: "10px 16px 16px",
        maxHeight: 460, overflowY: "auto", userSelect: "text" }}>{e.soul}</pre>
    </section>
  );
}

export function CarteExperts({ vue, onSauve, ouvert, setOuvert, programmer }: {
  vue: Vue; onSauve: () => void; ouvert: string; setOuvert: (id: string) => void; programmer?: (pre: PreRemplie) => void;
}) {
  const [donnees, setDonnees] = useState<VueExperts | null>(null);
  const [panne, setPanne] = useState(false);
  const [occupe, setOccupe] = useState("");
  const [message, setMessage] = useState("");
  const charger = useCallback(() => { lireExperts().then((d) => { setDonnees(d); setPanne(false); }, () => setPanne(true)); }, []);
  useEffect(() => { charger(); }, [charger, vue]);
  const basculer = async (id: string, actif: boolean) => {
    if (occupe) return;
    setOccupe(id);
    try { setMessage(await basculerExpert(id, actif)); charger(); } catch (e) {
      setMessage(e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable");
    } finally { setOccupe(""); }
  };
  const general = sectionReduite(vue, "cerveau", ["experts"], "Experts",
    "Jarvis reste le chef : il confie une tâche à l'expert qui convient, et l'expert n'a jamais plus de droits que lui. Coupé, Jarvis fait tout seul, comme avant.");
  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Les experts ne répondent pas (127.0.0.1:8772).</div>;
  if (!donnees) return <div style={{ color: C.aide }}>Chargement…</div>;
  if (ouvert && donnees.experts.some((e) => e.id === ouvert)) {
    return <FicheExpert id={ouvert} onRetour={() => setOuvert("")} occupe={occupe === ouvert} onBasculer={(v) => void basculer(ouvert, v)}
      general={donnees.general} programmer={programmer} />;
  }
  const actifs = donnees.experts.filter((e) => e.actif).length;
  return (
    <>
      {general && <CarteSection s={general} filtre="" onSauve={onSauve} />}
      <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
        <Bandeau titre={`Les ${donnees.experts.length} experts`} aide={`${actifs} actifs sur ${donnees.experts.length}. Un expert coupé n'est plus proposé à Jarvis au prochain démarrage du cerveau${donnees.general ? "" : " (et aucun ne l'est tant que les experts sont coupés)"}. Applis MCP : vert = branchée, orange = déclarée mais pas prête, gris = pas branchée.`} />
        {message && <div style={{ padding: "8px 16px 0", fontSize: 12.5, color: C.accent }}>{message}</div>}
        {donnees.erreurs.length > 0 && <div style={{ padding: "8px 16px 0", fontSize: 12, color: C.orange }}>{donnees.erreurs.join(" · ")}</div>}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(240px, 100%), 1fr))", gap: 12, padding: "14px 16px 16px" }}>
          {donnees.experts.map((e) => (
            <CarteExpert key={e.id} e={e} general={donnees.general} occupe={occupe === e.id} onOuvrir={() => setOuvert(e.id)} onBasculer={(v) => void basculer(e.id, v)} />))}
        </div>
      </section>
    </>
  );
}

export function CarteEquipes({ ouvrirExpert }: { ouvrirExpert: (id: string) => void }) {
  const [equipes, setEquipes] = useState<Equipe[] | null>(null);
  const [panne, setPanne] = useState(false);
  useEffect(() => { lireEquipes().then((d) => setEquipes(d.equipes), () => setPanne(true)); }, []);
  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Les équipes ne répondent pas (127.0.0.1:8772).</div>;
  if (!equipes) return <div style={{ color: C.aide }}>Chargement…</div>;
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Équipes" aide="Des experts, ou des personnages, réunis sous Jarvis : il coordonne, choisit qui travaille et garde la parole. Un clic sur un membre ouvre sa fiche." />
      {equipes.map((q) => (
        <div key={q.id} style={{ padding: "14px 16px", borderTop: `1px solid ${C.bord}` }}>
          <div style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
            <span style={{ fontSize: 15 }}>{q.nom}</span>
            <span style={{ fontFamily: MONO, fontSize: 11, color: C.aide }}>{q.membres.length} membres</span>
          </div>
          <div style={{ fontSize: 12, color: C.aide, marginTop: 3 }}>{q.description}</div>
          <div style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap", marginTop: 12 }}>
            <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 4, minWidth: 64 }} title="Coordinateur">
              <Avatar id="jarvis" nom="Jarvis" avatar taille={56} src={avatarJarvis()} />
              <span style={{ fontSize: 11, color: C.accent }}>Jarvis</span>
              <span style={{ fontSize: 9.5, color: C.aide, fontFamily: MONO, letterSpacing: ".1em", textTransform: "uppercase" }}>coordinateur</span>
            </div>
            <span style={{ color: `${C.accent}66`, fontSize: 18 }}>›</span>
            {q.membres.map((m) => (
              <div key={m.id} onClick={m.persona ? undefined : () => ouvrirExpert(m.id)} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 4, cursor: m.persona ? "default" : "pointer", minWidth: 64, alignSelf: m.persona ? "flex-start" : undefined }}>
                <Avatar id={m.id} nom={m.nom} avatar={m.avatar} taille={m.pilote ? 52 : 40} {...(m.persona ? { src: `/personas/${m.id}.png` } : {})} />
                <span style={{ fontSize: 11, color: m.pilote ? C.accent : C.texte, textAlign: "center", maxWidth: 110 }}>{m.nom}{m.pilote ? ", mène l'équipe" : ""}</span>
                {!!m.part?.length && <span style={{ fontSize: 11, color: C.aide, textAlign: "center", maxWidth: 110 }}>{m.part.join(", ")}</span>}
              </div>))}
          </div>
        </div>))}
    </section>
  );
}
