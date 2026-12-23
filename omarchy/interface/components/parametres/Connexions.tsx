"use client";
/* Rubrique Connexions (sens d'Octop) : l'état de chaque connexion du Core (connexions/<id>/connexion.toml) avec « Tester »
 * quand elle a des sondes ; les serveurs MCP déclarés dans jarvis.toml ; le catalogue des serveurs MCP de référence
 * (connexions/mcp/catalogue.toml, jamais actif), avec l'offre gratuite, sa limite et comment le brancher.
 * 17/11 : les lignes que la connexion donne d'elle-même (`details().lignes` : Ollama, ses modèles et leur taille). */
import { useEffect, useState } from "react";
import { lireConnexions, lireGreffons, lireMcp, testerConnexion, type Connexion, type VueMcp } from "@/lib/api";
import { Bandeau, Bouton, C, Intertitre, Ligne, MONO, Pastille, SANTE, ilya } from "./commun";
import { COULEUR_MCP } from "./Experts";

function CarteEtatConnexions() {
  const [liste, setListe] = useState<Connexion[] | null>(null);
  const [panne, setPanne] = useState(false);
  const [occupe, setOccupe] = useState("");
  const [erreurs, setErreurs] = useState<Record<string, string>>({});
  useEffect(() => { lireConnexions().then(setListe, () => setPanne(true)); }, []);
  const tester = async (id: string) => {
    if (occupe) return;
    setOccupe(id);
    try {
      const sa = await testerConnexion(id);
      setListe((l) => l && l.map((c) => (c.connexion === id ? { ...c, sante: sa } : c)));
      setErreurs((e) => ({ ...e, [id]: "" }));
    } catch (e) {
      setErreurs((x) => ({ ...x, [id]: e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable" }));
    } finally { setOccupe(""); }
  };
  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Les connexions ne répondent pas (127.0.0.1:8772).</div>;
  if (!liste) return <div style={{ color: C.aide }}>Chargement…</div>;
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Connexions" aide="Les systèmes extérieurs que Jarvis sait joindre, un client chacun. Tester vérifie ce qu'il lui faut (clés, réglages) puis sonde le service ; rien n'est enregistré." />
      {liste.map((c) => {
        const sa = c.sante;
        const sert = c.modules.map((m) => m.nom).join(", ");
        const aide = `${c.description}${sert ? ` Sert à : ${sert}.` : ""}${sa.besoins.manquants.length ? ` Manque : ${sa.besoins.manquants.join(", ")}.` : ""}`;
        return (
          <div key={c.connexion}>
            <Ligne id={`c-${c.connexion}`} label={c.nom} aide={aide} erreur={erreurs[c.connexion] || undefined}
              etat={<Pastille couleur={SANTE[sa.etat] || C.aide}>{sa.etat}</Pastille>}>
              {sa.quand && <span style={{ fontSize: 11, color: C.aide, fontFamily: MONO }}>{ilya(sa.quand)}</span>}
              {c.sondes > 0 && <Bouton discret disabled={!!occupe} onClick={() => void tester(c.connexion)}>{occupe === c.connexion ? "…" : "Tester"}</Bouton>}
            </Ligne>
            {Array.isArray(c.details.lignes) && c.details.lignes.length > 0 && (   /* ce que la connexion dit d'elle (Ollama : modèles) */
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap", padding: "0 16px 10px", fontFamily: MONO, fontSize: 11.5, color: C.aide }}>
                {(c.details.lignes as string[]).map((x) => <span key={x} style={{ color: /ABSENT|injoignable/.test(x) ? C.rouge : C.aide }}>{x}</span>)}
              </div>)}
            {sa.sondes.length > 0 && (
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap", padding: "0 16px 10px", fontFamily: MONO, fontSize: 11.5, color: C.aide }}>
                {sa.sondes.map((x) => (
                  <span key={x.sonde}><span style={{ color: x.ok === null ? C.aide : x.ok ? C.vert : C.rouge }}>{x.ok === null ? "·" : x.ok ? "✓" : "✗"}</span> {x.sonde} {x.detail}{x.ms ? ` · ${x.ms} ms` : ""}</span>))}
              </div>)}
          </div>);
      })}
    </section>
  );
}

function CarteMcp({ allerGreffons }: { allerGreffons?: () => void }) {
  const [v, setV] = useState<VueMcp | null>(null);
  const [panne, setPanne] = useState(false);
  const [greffes, setGreffes] = useState<Set<string>>(new Set());   // les fiches qu'un greffon installe (21/12)
  useEffect(() => { lireMcp().then(setV, () => setPanne(true)); }, []);
  useEffect(() => { lireGreffons().then((x) => setGreffes(new Set(x.greffons.map((g) => g.mcp).filter(Boolean))), () => undefined); }, []);
  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Les serveurs MCP ne répondent pas (127.0.0.1:8772).</div>;
  if (!v) return null;
  const paliers = [...new Set(v.catalogue.map((f) => f.palier))];
  return (
    <>
      <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
        <Bandeau titre="Serveurs MCP déclarés" aide="Les serveurs d'ailleurs que le cerveau et les experts peuvent utiliser, écrits dans jarvis.toml ([[mcp.serveur]]). Le jeton reste dans le trousseau : seul son nom paraît ici." />
        {v.declares.length === 0 && <div style={{ padding: "10px 16px 14px", fontSize: 12.5, color: C.aide }}>Aucun serveur déclaré : rien ne change tant que vous n&apos;en écrivez pas.</div>}
        {v.declares.map((s) => (
          <Ligne key={s.nom} label={s.nom} aide={`${s.description || s.transport}${s.utilisable ? "" : ` — ${s.raison}`}. Outils permis : ${s.outils.join(", ") || "aucun"}.`}
            etat={<><Pastille couleur={s.utilisable ? C.vert : C.orange}>{s.utilisable ? "branché" : "pas prêt"}</Pastille><Pastille couleur={C.aide}>{s.transport}</Pastille></>}>
            {s.secret && <span style={{ fontFamily: MONO, fontSize: 11, color: C.aide }}>{s.secret}</span>}
          </Ligne>))}
        {v.erreurs.length > 0 && <div style={{ padding: "8px 16px 12px", fontSize: 12, color: C.orange, borderTop: `1px solid ${C.bord}` }}>{v.erreurs.join(" · ")}</div>}
      </section>
      <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
        <Bandeau titre={`Catalogue MCP de référence · ${v.catalogue.length}`} aide="Serveurs conseillés aux experts, jamais actifs d'eux-mêmes : offres gratuites seulement, limite notée. Pour en brancher un, ouvrez « Comment le brancher »." />
        {paliers.map((p) => (
          <div key={p}>
            <Intertitre>{p}</Intertitre>
            {v.catalogue.filter((f) => f.palier === p).map((f) => (
              <div key={f.nom} id={`mcp-${f.nom}`} style={{ borderTop: `1px solid ${C.bord}` }}>
                <div className="ligne-reglage" style={{ padding: "11px 16px 4px" }}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <span style={{ fontSize: 14 }}>{f.description}</span>
                    <Pastille couleur={COULEUR_MCP[f.etat]}>{f.etat}</Pastille>
                    <Pastille couleur={C.aide}>{f.transport}</Pastille>
                  </div>
                  <div style={{ fontSize: 12, color: C.aide, marginTop: 3 }}>
                    <span style={{ color: C.vert }}>Offre gratuite : </span>{f.offre}
                  </div>
                  <div style={{ fontSize: 11.5, color: C.aide, marginTop: 3, fontFamily: MONO }}>
                    {f.nom}{f.experts.length ? ` · pour ${f.experts.join(", ")}` : f.pour.length ? ` · pour ${f.pour.join(", ")}` : ""} · {f.outils.length ? `${f.outils.length} outils de lecture permis` : "aucun outil permis tant que les noms ne sont pas vérifiés"}
                  </div>
                </div>
                {allerGreffons && greffes.has(f.nom) ? (
                <div style={{ padding: "2px 16px 10px" }}>
                  <span onClick={allerGreffons} style={{ cursor: "pointer", fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.accent }}>Voir dans Greffons</span>
                </div>
                ) : (
                <details style={{ padding: "2px 16px 10px" }}>
                  <summary style={{ cursor: "pointer", fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.accent }}>Comment le brancher</summary>
                  <ol style={{ fontSize: 12.5, lineHeight: 1.6, margin: "8px 0", paddingLeft: 20, overflowWrap: "anywhere" }}>
                    {f.etapes.map((x) => <li key={x}>{x}</li>)}
                  </ol>
                  <pre style={{ fontFamily: MONO, fontSize: 11.5, color: C.texte, background: C.fond, border: `1px solid ${C.bord}`, padding: "8px 10px",
                    margin: 0, whiteSpace: "pre-wrap", overflowWrap: "anywhere", userSelect: "text" }}>{f.bloc}</pre>
                </details>
                )}
              </div>))}
          </div>))}
        {v.a_creer.length > 0 && <div style={{ padding: "10px 16px 14px", fontSize: 12.5, color: C.aide, borderTop: `1px solid ${C.bord}` }}>
          À créer (pas encore de serveur) : {v.a_creer.join(", ")}.</div>}
      </section>
    </>
  );
}

export function CarteConnexions({ allerGreffons }: { allerGreffons?: () => void }) {
  return <><CarteEtatConnexions /><CarteMcp allerGreffons={allerGreffons} /></>;
}
