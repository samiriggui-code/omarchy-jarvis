"use client";
/* Rubrique Greffons (21/12, docs/superpowers/specs/2026-12-21-greffons-design.md §5.4) : les compétences et serveurs MCP
 * choisis dans le catalogue épinglé (core/jarvis_core/greffons/catalogue.toml). Installer, voir le texte, allumer,
 * couper, tester, désinstaller. Allumer une compétence attend le « oui » de samir à Jarvis : la carte affiche la question
 * et redemande l'allumage toutes les 2 s, 120 s au plus. Faite des briques de commun.tsx, sans style nouveau. */
import { useCallback, useEffect, useRef, useState } from "react";
import { agirGreffon, basculerGreffon, lireGreffon, lireGreffons, type DetailGreffon, type Greffon } from "@/lib/api";
import { Bandeau, Bouton, C, MONO, Pastille } from "./commun";

const COULEUR: Record<string, string> = {
  "non installé": C.aide, "coupé": C.aide, "allumé": C.vert, "à connecter": C.orange, "en panne": C.rouge, "mise à jour": C.orange,
};
const ATTENTE_MS = 120_000;
const PAS_MS = 2_000;

function Texte({ d }: { d: DetailGreffon }) {
  const lignes = (d.texte || "").split("\n");
  const fin = lignes.findIndex((l, i) => i > 0 && l.trim() === "---");   // la fin de l'en-tête du SKILL.md
  return (
    <div style={{ padding: "4px 16px 10px" }}>
      {d.modifie && <div style={{ fontSize: 12, color: C.orange, marginBottom: 4 }}>modifié : permissions automatiques retirées</div>}
      <pre style={{ fontFamily: MONO, fontSize: 11.5, color: C.texte, background: C.fond, border: `1px solid ${C.bord}`, padding: "8px 10px",
        margin: 0, whiteSpace: "pre-wrap", overflowWrap: "anywhere", userSelect: "text", maxHeight: 360, overflowY: "auto" }}>
        {d.retire && fin > 0 ? <>{lignes.slice(0, fin).join("\n")}{"\n"}<s style={{ color: C.rouge }}>{d.retire}</s>{"\n"}{lignes.slice(fin).join("\n")}</> : d.texte}
      </pre>
      {d.fichiers && d.fichiers.length > 0 && <div style={{ fontSize: 11.5, color: C.aide, marginTop: 4, fontFamily: MONO }}>{d.fichiers.join(" · ")}</div>}
      {d.outils && d.outils.length > 0 && <div style={{ fontSize: 11.5, color: C.aide, marginTop: 4, fontFamily: MONO }}>Outils permis : {d.outils.join(", ")}</div>}
    </div>
  );
}

function FicheGreffon({ g, recharger }: { g: Greffon; recharger: () => void }) {
  const [occupe, setOccupe] = useState(false);
  const [message, setMessage] = useState("");
  const [question, setQuestion] = useState("");
  const [detail, setDetail] = useState<DetailGreffon | null>(null);
  const minuterie = useRef<number | null>(null);
  const arreter = () => { if (minuterie.current !== null) window.clearInterval(minuterie.current); minuterie.current = null; };
  useEffect(() => arreter, []);

  const agir = async (f: () => Promise<{ ok: boolean; message: string }>) => {
    setOccupe(true); setMessage("");
    try { setMessage((await f()).message); } catch { setMessage("Le Core ne répond pas."); }
    setOccupe(false); setDetail(null); recharger();
  };
  const allumer = async () => {
    setOccupe(true); setMessage("");
    const r = await basculerGreffon(g.nom, true).catch(() => ({ ok: false, message: "Le Core ne répond pas.", question: undefined }));
    if (!r.question) { setMessage(r.message); setOccupe(false); recharger(); return; }
    setQuestion(r.question);
    const debut = Date.now();
    arreter();
    minuterie.current = window.setInterval(async () => {
      if (Date.now() - debut > ATTENTE_MS) { arreter(); setQuestion(""); setMessage("Pas de réponse : réessayez"); setOccupe(false); return; }
      const s = await basculerGreffon(g.nom, true).catch(() => null);
      if (s && !s.question) { arreter(); setQuestion(""); setMessage(s.message); setOccupe(false); recharger(); }
    }, PAS_MS);
  };
  const voir = async () => {
    if (detail) { setDetail(null); return; }
    setDetail(await lireGreffon(g.nom).catch(() => null));
  };

  const installe = g.etat !== "non installé";
  return (
    <div id={`g-${g.nom}`} style={{ borderTop: `1px solid ${C.bord}` }}>
      <div className="ligne-reglage" style={{ padding: "11px 16px 4px" }}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <span style={{ fontSize: 14 }}>{g.titre}</span>
          <Pastille couleur={C.aide}>{g.sorte === "competence" ? "compétence" : "MCP"}</Pastille>
          <Pastille couleur={COULEUR[g.etat] || C.aide}>{installe && g.etat !== "allumé" && g.etat !== "coupé" ? g.etat : installe ? `installé · ${g.etat}` : g.etat}</Pastille>
        </div>
        <div style={{ fontSize: 12.5, color: C.aide, marginTop: 3 }}>{g.description}</div>
        {g.depot && <div style={{ fontSize: 11.5, color: C.aide, marginTop: 3, fontFamily: MONO }}>
          {g.depot.replace(/^https:\/\/github\.com\//, "")} @ {g.commit}{g.licence ? ` · ${g.licence}` : ""}</div>}
        {g.demande && <div style={{ fontSize: 12, color: C.orange, marginTop: 3 }}>Demande : {g.demande}</div>}
      </div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", padding: "6px 16px 10px" }}>
        {(!installe || g.etat === "mise à jour") && <Bouton disabled={occupe} onClick={() => agir(() => agirGreffon(g.nom, "installer"))}>{installe ? "Réinstaller" : "Installer"}</Bouton>}
        {installe && <Bouton discret disabled={occupe && !detail} onClick={voir}>{detail ? "Masquer" : g.sorte === "competence" ? "Voir le texte" : "Voir les outils"}</Bouton>}
        {g.etat === "à connecter" && <Bouton disabled={occupe} onClick={() => agir(() => agirGreffon(g.nom, "connecter"))}>Connecter</Bouton>}
        {installe && g.etat !== "allumé" && g.etat !== "à connecter" && <Bouton disabled={occupe} onClick={allumer}>Allumer</Bouton>}
        {g.etat === "allumé" && <Bouton disabled={occupe} onClick={() => agir(() => basculerGreffon(g.nom, false))}>Couper</Bouton>}
        {installe && <Bouton discret disabled={occupe} onClick={() => agir(() => agirGreffon(g.nom, "tester"))}>Tester</Bouton>}
        {installe && <Bouton discret disabled={occupe} onClick={() => agir(() => agirGreffon(g.nom, "desinstaller"))}>Désinstaller</Bouton>}
      </div>
      {question && <div style={{ padding: "0 16px 10px", fontSize: 12.5, color: C.accent }}>{question}</div>}
      {message && <div style={{ padding: "0 16px 10px", fontSize: 12.5, color: C.aide }}>{message}</div>}
      {detail && <Texte d={detail} />}
    </div>
  );
}

export function CarteGreffons() {
  const [v, setV] = useState<{ greffons: Greffon[]; erreurs: string[] } | null>(null);
  const [panne, setPanne] = useState(false);
  const recharger = useCallback(() => { lireGreffons().then((x) => { setV(x); setPanne(false); }, () => setPanne(true)); }, []);
  useEffect(recharger, [recharger]);
  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Les greffons ne répondent pas (127.0.0.1:8772).</div>;
  if (!v) return null;
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre={`Greffons · ${v.greffons.length}`} aide="Des compétences et des serveurs MCP choisis, épinglés à une version relue. Rien ne s'allume seul : une compétence attend votre « oui » à Jarvis." />
      {v.greffons.map((g) => <FicheGreffon key={g.nom} g={g} recharger={recharger} />)}
      {v.erreurs.length > 0 && <div style={{ padding: "8px 16px 12px", fontSize: 12, color: C.orange, borderTop: `1px solid ${C.bord}` }}>{v.erreurs.join(" · ")}</div>}
    </section>
  );
}
