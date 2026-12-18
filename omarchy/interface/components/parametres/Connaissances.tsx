"use client";
/* Rubrique Connaissances (Pilotage, 17/11) : les bases de documents rangées sur ce PC (core/jarvis_core/memoire/connaissances).
 * L'interrupteur et les modèles (section « connaissances » du schéma) ; le moteur des vecteurs (modèle pris en ce moment,
 * OCR de Mistral, passages indexés) ; chaque base (documents, passages, taille, lecteurs) et ses documents (titre, date,
 * état d'indexation) ; une recherche d'essai avec ses citations ; « Ajouter un document » (chemin du PC ou fichier
 * déposé) et « Réindexer ». Les écritures passent par le jeton de session ; depuis un appareil, rien (documents privés). */
import { useCallback, useEffect, useState } from "react";
import {
  ajouterDocument, chercherConnaissances, deposerDocument, lireConnaissances, lireDocumentsBase, reindexerBase,
  type DocumentConnaissances, type ResultatConnaissances, type Vue, type VueConnaissances,
} from "@/lib/api";
import { DISTANT } from "@/lib/api/hote";
import { Bandeau, Bouton, C, CarteSection, Intertitre, Ligne, MONO, Pastille, champ, menu, option, pasEntree } from "./commun";
import { sectionReduite } from "./Experts";

const ETATS: Record<string, { texte: string; couleur: string }> = {
  attente: { texte: "en attente", couleur: C.aide }, cours: { texte: "en cours", couleur: C.orange },
  pret: { texte: "prêt", couleur: C.vert }, refuse: { texte: "refusé", couleur: C.rouge }, echec: { texte: "échec", couleur: C.rouge },
};
const ROLES: Record<string, string> = { proprietaire: "propriétaire", adulte: "adultes", enfant: "enfants", invite: "invités" };
const RANG: Record<string, string> = { principal: "principal", secours: "secours", mistral: "dernier secours (Mistral)" };
const taille = (o: number) => (o > 2 ** 20 ? `${(o / 2 ** 20).toFixed(1)} Mo` : `${Math.max(1, Math.round(o / 1024))} Ko`).replace(".", ",");
const jour = (iso: string) => (iso ? new Date(iso).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
const erreurDe = (e: unknown) => (e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable");

function lireFichier(f: File): Promise<string> {
  return new Promise((ok, ko) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).split(",", 2)[1] || "");
    r.onerror = () => ko(new Error("fichier illisible"));
    r.readAsDataURL(f);
  });
}

function Moteur({ v }: { v: VueConnaissances }) {
  const m = v.moteur;
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Moteur des vecteurs" aide="Le modèle qui calcule les vecteurs des documents, sur ce PC d'abord ; ses secours dans l'ordre réglé ci-dessus." />
      <Ligne label="Modèle pris en ce moment" aide={m.actuel ? `Le ${RANG[m.role] || m.role}. ${v.modeles.map((x) => `${x.modele} ${x.disponible ? "✓" : "✗"}`).join(" · ")}` : "Aucun modèle joignable : les documents restent cherchables par leurs mots."}
        etat={<Pastille couleur={m.actuel ? (m.role === "principal" ? C.vert : C.orange) : C.rouge}>{m.actuel || "aucun"}</Pastille>}>{null}</Ligne>
      <Ligne label="Lecture des scans et photos (OCR)" aide={`Mistral OCR quand la clé est au trousseau (${m.ocr.cle}) ; sinon tesseract ${m.ocr_local ? "(installé)" : "(absent)"} ; sinon le document est refusé.`}
        etat={<Pastille couleur={m.ocr.pret ? C.vert : m.ocr_local ? C.orange : C.rouge}>{m.ocr.pret ? `Mistral prêt${m.ocr.verdict ? ` · ${m.ocr.verdict}` : ""}` : m.ocr_local ? "tesseract seul" : "aucun"}</Pastille>}>{null}</Ligne>
      <Ligne label="Passages indexés" aide={`Dont ${m.avec_vecteurs} avec vecteurs ; file : ${v.file.attente} en attente${v.file.en_cours ? `, en cours : ${v.file.en_cours}` : ""}.`}
        etat={<Pastille couleur={C.accent}>{String(m.passages)}</Pastille>}>{null}</Ligne>
    </section>
  );
}

function Documents({ base, version }: { base: string; version: number }) {
  const [docs, setDocs] = useState<DocumentConnaissances[] | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => { lireDocumentsBase(base).then(setDocs, () => setDocs([])); }, [base, version]);
  if (!docs) return <div style={{ padding: "8px 16px", color: C.aide, fontSize: 12 }}>Chargement…</div>;
  if (!docs.length) return <div style={{ padding: "8px 16px 12px", color: C.aide, fontSize: 12 }}>Aucun document.</div>;
  return (
    <div style={{ padding: "0 0 8px" }}>
      {message && <div style={{ padding: "4px 16px", fontSize: 12, color: C.vert }}>{message}</div>}
      {docs.map((d) => {
        const e = ETATS[d.etat] || { texte: d.etat, couleur: C.aide };
        const plus = [d.pages ? `${d.pages} p.` : "", `${d.passages} passages`, d.modele || "mots seulement", taille(d.taille), d.etiquettes.join(", ")].filter(Boolean).join(" · ");
        return (
          <Ligne key={d.id} label={d.titre} aide={`Ajouté le ${jour(d.ajoute)}${d.indexe ? `, indexé le ${jour(d.indexe)}` : ""} · ${plus}`}
            etat={<Pastille couleur={e.couleur}>{e.texte}</Pastille>} erreur={d.erreur || undefined}>
            <Bouton discret disabled={DISTANT} onClick={() => { reindexerBase(base, d.id).then(setMessage, (x) => setMessage(erreurDe(x))); }}>Réindexer</Bouton>
          </Ligne>);
      })}
    </div>
  );
}

function Essai({ bases }: { bases: string[] }) {
  const [q, setQ] = useState("");
  const [base, setBase] = useState("");
  const [res, setRes] = useState<ResultatConnaissances[] | null>(null);
  const [erreur, setErreur] = useState("");
  const [occupe, setOccupe] = useState(false);
  const chercher = async () => {
    if (!q.trim() || occupe) return;
    setOccupe(true); setErreur("");
    try { setRes(await chercherConnaissances(q.trim(), base)); } catch (e) { setErreur(erreurDe(e)); } finally { setOccupe(false); }
  };
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Recherche d'essai" aide="Ce que Jarvis trouverait : chaque passage avec sa source (document, page). Ici, toutes les bases ; à la voix, seulement celles de qui parle." />
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", padding: "10px 16px" }}>
        <input style={{ ...champ, flex: "1 1 240px" }} value={q} placeholder="ex. multiplier un décimal par 10" onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void chercher(); } }} />
        <select style={menu} value={base} onChange={(e) => setBase(e.target.value)}>
          <option style={option} value="">toutes les bases</option>
          {bases.map((b) => <option key={b} style={option} value={b}>{b}</option>)}
        </select>
        <Bouton disabled={occupe || !q.trim()} onClick={() => void chercher()}>{occupe ? "…" : "Chercher"}</Bouton>
      </div>
      {erreur && <div style={{ padding: "0 16px 10px", fontSize: 12, color: C.rouge }}>{erreur}</div>}
      {res && !res.length && <div style={{ padding: "0 16px 12px", fontSize: 12.5, color: C.aide }}>Rien trouvé.</div>}
      {res?.map((r, i) => (
        <div key={`${r.document}-${i}`} style={{ padding: "10px 16px", borderTop: `1px solid ${C.bord}` }}>
          <div style={{ fontSize: 12, fontFamily: MONO, color: C.accent }}>[{i + 1}] « {r.titre} »{r.page ? `, page ${r.page}` : ""} · base {r.base} · {r.score.toFixed(3)}</div>
          <div style={{ fontSize: 12.5, marginTop: 4, whiteSpace: "pre-wrap", userSelect: "text" }}>{r.texte.slice(0, 700)}{r.texte.length > 700 ? "…" : ""}</div>
          <div style={{ fontSize: 11, color: C.aide, marginTop: 3, fontFamily: MONO, overflowWrap: "anywhere" }}>{r.chemin}</div>
        </div>))}
    </section>
  );
}

function Ajouter({ bases, onFait }: { bases: string[]; onFait: () => void }) {
  const [base, setBase] = useState(bases[0] || "");
  const [chemin, setChemin] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; texte: string } | null>(null);
  const [occupe, setOccupe] = useState(false);
  const agir = async (f: () => Promise<string>) => {
    if (occupe) return;
    setOccupe(true); setMessage(null);
    try { setMessage({ ok: true, texte: await f() }); setChemin(""); onFait(); } catch (e) { setMessage({ ok: false, texte: erreurDe(e) }); } finally { setOccupe(false); }
  };
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Ajouter un document" aide="PDF, Word, texte, Markdown, page web, photo ou scan. Un chemin de votre dossier personnel (le fichier reste où il est), ou un fichier déposé (copié avec les bases). Lu et indexé ensuite, sans attendre." />
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", padding: "10px 16px" }}>
        <select style={menu} value={base} onChange={(e) => setBase(e.target.value)} disabled={DISTANT}>
          {bases.map((b) => <option key={b} style={option} value={b}>{b}</option>)}
        </select>
        <input style={{ ...champ, flex: "1 1 260px" }} value={chemin} placeholder="~/Documents/notice.pdf" disabled={DISTANT}
          onChange={(e) => setChemin(e.target.value)} onKeyDown={pasEntree} />
        <Bouton disabled={DISTANT || occupe || !chemin.trim() || !base} onClick={() => void agir(() => ajouterDocument(base, chemin.trim()))}>Ajouter</Bouton>
        <label style={{ fontSize: 10.5, fontFamily: MONO, letterSpacing: ".14em", textTransform: "uppercase", color: C.accent, cursor: DISTANT ? "default" : "pointer",
          border: `1px solid ${C.accent}88`, padding: "5px 12px", opacity: DISTANT || occupe ? 0.4 : 1 }}>
          Déposer un fichier
          <input type="file" hidden disabled={DISTANT || occupe} accept=".pdf,.docx,.txt,.md,.markdown,.rst,.html,.htm,.png,.jpg,.jpeg,.webp"
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void agir(async () => deposerDocument(base, f.name, await lireFichier(f))); }} />
        </label>
      </div>
      {DISTANT && <div style={{ padding: "0 16px 10px", fontSize: 12, color: C.aide }}>Depuis un appareil : rien ne s&apos;ajoute, tout se fait sur le PC.</div>}
      {message && <div style={{ padding: "0 16px 10px", fontSize: 12.5, color: message.ok ? C.vert : C.rouge }}>{message.texte}</div>}
    </section>
  );
}

export function CarteConnaissances({ vue, onSauve }: { vue: Vue; onSauve: () => void }) {
  const [v, setV] = useState<VueConnaissances | null>(null);
  const [panne, setPanne] = useState(false);
  const [ouverte, setOuverte] = useState("");
  const [version, setVersion] = useState(0);
  const [message, setMessage] = useState("");
  const charger = useCallback(() => { lireConnaissances().then((x) => { setV(x); setPanne(false); }, () => setPanne(true)); setVersion((n) => n + 1); }, []);
  useEffect(() => { charger(); }, [charger, vue]);
  useEffect(() => {   // la file avance : on relit tant qu'il reste quelque chose à indexer
    if (!v || (!v.file.attente && !v.file.en_cours)) return;
    const t = window.setTimeout(charger, 3000);
    return () => window.clearTimeout(t);
  }, [v, charger]);
  const general = sectionReduite(vue, "connaissances", ["actif", "ollama_url", "modele", "secours", "ordre"], "Connaissances",
    "Coupé, Jarvis n'a pas les outils connaissances ; la page reste utilisable pour ranger les documents. Ollama ici calcule les vecteurs ; le « Modèle local » de la section Cerveau est un autre usage (discussion).");
  return (
    <>
      {general && <CarteSection s={general} filtre="" onSauve={onSauve} />}
      {panne && <div style={{ color: C.rouge, marginBottom: 16 }}>Les connaissances ne répondent pas (127.0.0.1:8772).</div>}
      {!v && !panne && <div style={{ color: C.aide }}>Chargement…</div>}
      {v && <Moteur v={v} />}
      {v && (
        <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
          <Bandeau titre="Les bases" aide="Une base par public. Les lecteurs : qui peut la lire quand il parle à Jarvis (le propriétaire lit tout ; un invité, rien de privé)." />
          {message && <div style={{ padding: "6px 16px", fontSize: 12.5, color: C.vert }}>{message}</div>}
          {v.bases.map((b) => (
            <div key={b.nom}>
              <Ligne id={`kb-${b.nom}`} label={b.nom} aide={`${b.description} ${b.documents} documents, ${b.passages} passages, ${taille(b.taille)}. Lecteurs : ${b.lecteurs.map((r) => ROLES[r] || r).join(", ")}.`}
                etat={<>{Object.entries(b.etats).filter(([e]) => e !== "pret").map(([e, n]) => <Pastille key={e} couleur={(ETATS[e] || { couleur: C.aide }).couleur}>{n} {(ETATS[e] || { texte: e }).texte}</Pastille>)}</>}>
                <Bouton discret onClick={() => setOuverte(ouverte === b.nom ? "" : b.nom)}>{ouverte === b.nom ? "Fermer" : "Documents"}</Bouton>
                <Bouton discret disabled={DISTANT || !b.documents} onClick={() => { reindexerBase(b.nom).then((t) => { setMessage(t); charger(); }, (x) => setMessage(erreurDe(x))); }}>Réindexer</Bouton>
              </Ligne>
              {ouverte === b.nom && <><Intertitre>Documents de {b.nom}</Intertitre><Documents base={b.nom} version={version} /></>}
            </div>))}
        </section>)}
      {v && <Ajouter bases={v.bases.map((b) => b.nom)} onFait={charger} />}
      {v && <Essai bases={v.bases.map((b) => b.nom)} />}
    </>
  );
}
