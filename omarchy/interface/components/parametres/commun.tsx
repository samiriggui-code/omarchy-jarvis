"use client";
/* Les briques communes de la page Paramètres (palette, bandeau, pastille, bouton, ligne, carte d'une section du schéma),
 * sorties telles quelles de Parametres.tsx pour que chaque rubrique ait son fichier (Experts, Connexions,
 * Automatisations, Foyer) sans rien changer à l'apparence. */
import { createContext, useContext, useState } from "react";
import ReglagesScene from "./ReglagesScene";
import { enregistrerSection, enTexte, depuisTexte, type EtatSante, type Reglage, type Section } from "@/lib/api";
// La palette des fenêtres de l'interface (Stage, Scenes) : bleu nuit translucide, cyan, ambre, vert, rouge (3/11).
export const C = {
  fond: "rgba(2,6,14,.6)",          // champs de saisie
  carte: "rgba(6,16,30,.55)",
  bord: "rgba(89,235,255,.16)",
  texte: "#e6f3fa",
  aide: "rgba(230,243,250,.55)",
  accent: "#59ebff",
  vert: "#34d399",
  orange: "#ff941f",
  rouge: "#f2246b",
};
export const MONO = "ui-monospace, monospace";
/** Vrai dans la scène en orbite (ParametresScene) : les réglages y prennent la forme de ce qu'ils règlent. Ailleurs, les cartes d'avant. */
export const EnOrbite = createContext(false);
/** Le bandeau de titre d'une carte, comme celui des fenêtres de l'interface. */
export function Bandeau({ titre, aide }: { titre: string; aide?: string }) {
  return (
    <div className="br-bandeau" style={{ padding: "11px 16px 9px", borderBottom: `1px solid ${C.accent}22`, background: `linear-gradient(90deg, ${C.accent}12, transparent 70%)` }}>
      <div style={{ fontSize: 11.5, fontWeight: 700, letterSpacing: ".18em", textTransform: "uppercase", color: C.accent }}>{titre}</div>
      {aide && <div style={{ fontSize: 11.5, color: C.aide, marginTop: 3 }}>{aide}</div>}
    </div>
  );
}

export const plier = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
export const pasEntree = (e: React.KeyboardEvent) => {
  if (e.key === "Enter") e.preventDefault(); // Entrée ne valide rien : seulement le bouton
};

export function Pastille({ couleur, children }: { couleur: string; children: React.ReactNode }) {
  return (
    <span className="br-pastille" style={{ ["--p" as string]: couleur, fontSize: 11, padding: "1px 7px", borderRadius: 9, border: `1px solid ${couleur}`, color: couleur, whiteSpace: "nowrap" }}>
      {children}
    </span>
  );
}

export function Bouton(props: { onClick: () => void; disabled?: boolean; children: React.ReactNode; discret?: boolean }) {
  return (
    <button
      type="button"
      className="br-bouton"
      data-discret={props.discret || undefined}
      onClick={props.onClick}
      disabled={props.disabled}
      style={{
        padding: "5px 12px", borderRadius: 2, fontSize: 10.5, fontFamily: MONO, letterSpacing: ".14em", textTransform: "uppercase",
        cursor: props.disabled ? "default" : "pointer",
        border: `1px solid ${props.discret ? C.bord : C.accent + "88"}`, background: props.discret ? "transparent" : `${C.accent}18`,
        color: props.discret ? C.texte : C.accent, opacity: props.disabled ? 0.4 : 1,
      }}
    >
      {props.children}
    </button>
  );
}

export const champ: React.CSSProperties = {
  width: 220, padding: "5px 8px", borderRadius: 2, border: `1px solid ${C.bord}`, background: C.fond, color: C.texte, fontSize: 12.5,
  fontFamily: MONO, outline: "none", colorScheme: "dark",
};

// Menus déroulants : WebKitGTK dessine le <select> natif en blanc (thème GTK) et on ne lit plus les valeurs.
// On retire l'apparence native, fond opaque sombre, flèche en trait cyan ; les <option> suivent.
export const menu: React.CSSProperties = {
  ...champ, background: undefined, backgroundColor: "#06101e", appearance: "none", WebkitAppearance: "none", paddingRight: 26, cursor: "pointer",
  backgroundImage: `linear-gradient(45deg, transparent 50%, ${C.accent} 50%), linear-gradient(135deg, ${C.accent} 50%, transparent 50%)`,
  backgroundPosition: "calc(100% - 13px) 50%, calc(100% - 8px) 50%", backgroundSize: "5px 5px, 5px 5px", backgroundRepeat: "no-repeat",
};
export const option: React.CSSProperties = { background: "#06101e", color: C.texte };

export function Ligne({ label, aide, etat, children, erreur, id }: {
  label: string; aide: string; etat?: React.ReactNode; children: React.ReactNode; erreur?: string; id?: string;
}) {
  return (
    <div id={id} className="ligne-reglage" style={{ padding: "12px 16px", borderTop: `1px solid ${C.bord}` }}>
      <div style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" }}>
        <div style={{ flex: "1 1 260px", minWidth: 0 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span style={{ fontSize: 14 }}>{label}</span>
            {etat}
          </div>
          <div style={{ fontSize: 12, color: C.aide, marginTop: 3 }}>{aide}</div>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexShrink: 0 }}>{children}</div>
      </div>
      {erreur && <div style={{ fontSize: 12, color: C.rouge, marginTop: 6 }}>{erreur}</div>}
    </div>
  );
}

/** Modifié = différent du défaut du code (pas seulement « écrit dans le fichier »). */
export function modifie(r: Reglage): boolean {
  if (r.defaut === null || r.masque) return false;
  return JSON.stringify(r.valeur) !== JSON.stringify(r.defaut);
}

export function etatReglage(r: Reglage) {
  return (
    <>
      {modifie(r) && <Pastille couleur={C.accent}>modifié</Pastille>}
      {r.source === "fichier" && <Pastille couleur={C.vert}>réglé</Pastille>}
      {r.source === "environnement" && <Pastille couleur={C.orange}>pris de l&apos;environnement</Pastille>}
      {r.verrou && <Pastille couleur={C.aide}>verrouillé</Pastille>}
      {r.a_redemarrer && <Pastille couleur={C.orange}>au prochain démarrage</Pastille>}
      {r.redemarrage && !r.a_redemarrer && <Pastille couleur={C.aide}>lu au démarrage</Pastille>}
    </>
  );
}

/** Une section du schéma : en scène, chaque réglage a la forme de ce qu'il règle ; sinon, la carte d'avant. */
export function CarteSection(p: { s: Section; filtre: string; onSauve: () => void }) {
  return useContext(EnOrbite) ? <ReglagesScene {...p} /> : <CarteTableau {...p} />;
}
function CarteTableau({ s, filtre, onSauve }: { s: Section; filtre: string; onSauve: () => void }) {
  const [brouillons, setBrouillons] = useState<Record<string, string>>({});
  const [erreurs, setErreurs] = useState<Record<string, string>>({});
  const [occupe, setOccupe] = useState(false);
  const visibles = s.reglages.filter((r) => !filtre || plier(`${r.libelle} ${r.aide} ${r.cle} ${s.titre}`).includes(filtre));
  if (!visibles.length) return null;

  const sauver = async (cle: string, valeur: unknown) => {
    if (occupe) return;
    setOccupe(true);
    try {
      const res = await enregistrerSection(s.id, { [cle]: valeur as never });
      if (res.erreurs) {
        setErreurs((e) => ({ ...e, [cle]: res.erreurs![cle] || Object.values(res.erreurs!)[0] }));
      } else {
        setErreurs((e) => ({ ...e, [cle]: "" }));
        setBrouillons((b) => {
          const n = { ...b };
          delete n[cle];
          return n;
        });
        onSauve();
      }
    } catch {
      setErreurs((e) => ({ ...e, [cle]: "Core injoignable" }));
    } finally {
      setOccupe(false);
    }
  };

  return (
    <section id={s.id} style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre={s.titre} aide={s.aide} />
      {visibles.map((r) => {
        const bloque = r.verrou || r.masque || occupe;
        const aide = r.verrou ? `${r.aide} Se change dans jarvis.toml.` : r.masque ? `${r.aide} Masqué en mode tournage.` : r.aide;
        if (r.type === "bool") {
          return (
            <Ligne key={r.cle} id={`r-${s.id}-${r.cle}`} label={r.libelle} aide={aide} etat={etatReglage(r)} erreur={erreurs[r.cle]}>
              <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 13, cursor: bloque ? "default" : "pointer" }}>
                <input type="checkbox" style={{ accentColor: C.accent }} checked={Boolean(r.valeur)} disabled={bloque} onChange={(e) => void sauver(r.cle, e.target.checked)} />
                {r.valeur ? "oui" : "non"}
              </label>
              {modifie(r) && !bloque && <Bouton discret onClick={() => void sauver(r.cle, null)}>Défaut</Bouton>}
            </Ligne>
          );
        }
        const actuel = enTexte(r, r.valeur);
        const brouillon = brouillons[r.cle] ?? actuel;
        const change = brouillons[r.cle] !== undefined && brouillons[r.cle] !== actuel;
        const bornes = r.min !== null && r.max !== null ? ` (${r.min} à ${r.max})` : "";
        return (
          <Ligne key={r.cle} id={`r-${s.id}-${r.cle}`} label={r.libelle} aide={aide + bornes} etat={etatReglage(r)} erreur={erreurs[r.cle]}>
            {r.type === "choix" && r.choix.length <= 4 && r.choix.includes(brouillon) ? (
              <div style={{ display: "flex", border: `1px solid ${C.bord}` }} role="radiogroup" aria-label={r.libelle}>
                {r.choix.map((c) => (
                  <button key={c} type="button" role="radio" aria-checked={brouillon === c} disabled={bloque}
                    onClick={() => setBrouillons((b) => ({ ...b, [r.cle]: c }))}
                    style={{ padding: "5px 11px", fontSize: 12, fontFamily: MONO, cursor: bloque ? "default" : "pointer", border: "none",
                      borderRight: `1px solid ${C.bord}`, background: brouillon === c ? `${C.accent}24` : "transparent",
                      color: brouillon === c ? C.accent : C.aide }}>{c}</button>))}
              </div>
            ) : r.type === "choix" ? (
              <select style={menu} value={brouillon} disabled={bloque}
                onChange={(e) => setBrouillons((b) => ({ ...b, [r.cle]: e.target.value }))}>
                {!r.choix.includes(brouillon) && <option style={option} value={brouillon}>{brouillon || "(défaut)"}</option>}
                {r.choix.map((c) => <option style={option} key={c} value={c}>{c}</option>)}
              </select>
            ) : (r.type === "int" || r.type === "float") && r.min !== null && r.max !== null && r.max - r.min <= 1e6 && !r.masque ? (
              <>
                <input type="range" min={r.min} max={r.max} step={r.type === "int" ? 1 : (r.max - r.min) / 100}
                  value={Number.isFinite(Number(brouillon)) ? Number(brouillon) : r.min} disabled={bloque}
                  aria-label={r.libelle} style={{ width: 150, accentColor: C.accent }}
                  onChange={(e) => setBrouillons((b) => ({ ...b, [r.cle]: r.type === "int" ? e.target.value : String(Math.round(Number(e.target.value) * 1000) / 1000) }))} />
                <input style={{ ...champ, width: 72 }} value={brouillon} disabled={bloque} spellCheck={false} inputMode="decimal"
                  onKeyDown={pasEntree} onChange={(e) => setBrouillons((b) => ({ ...b, [r.cle]: e.target.value }))} />
              </>
            ) : r.type === "texte" && r.propositions && r.propositions.length > 0 ? (
              <select style={menu} value={brouillon} disabled={bloque} aria-label={r.libelle}
                onChange={(e) => setBrouillons((b) => ({ ...b, [r.cle]: e.target.value }))}>
                <option style={option} value="">(défaut du système)</option>
                {brouillon && !r.propositions.includes(brouillon) && <option style={option} value={brouillon}>{brouillon} (absent)</option>}
                {r.propositions.map((c) => <option style={option} key={c} value={c}>{c}</option>)}
              </select>
            ) : (
              <input style={champ} value={r.masque ? "•••" : brouillon} disabled={bloque} spellCheck={false}
                placeholder={r.defaut === null ? "(défaut du code)" : enTexte(r, r.defaut)}
                inputMode={r.type === "int" || r.type === "float" ? "decimal" : undefined}
                onKeyDown={pasEntree}
                onChange={(e) => setBrouillons((b) => ({ ...b, [r.cle]: e.target.value }))} />
            )}
            <Bouton disabled={bloque || !change} onClick={() => void sauver(r.cle, depuisTexte(r, brouillon))}>Enregistrer</Bouton>
            {modifie(r) && !bloque && <Bouton discret onClick={() => void sauver(r.cle, null)}>Défaut</Bouton>}
          </Ligne>
        );
      })}
    </section>
  );
}

export const SANTE: Record<EtatSante, string> = {
  ok: C.vert, "prêt": C.accent, "dégradé": C.orange, "en panne": C.rouge, "non configuré": C.orange, "coupé": C.aide, "à tester": C.aide,
};
export const ilya = (t: number) => {
  const s = Math.max(0, Math.round(Date.now() / 1000 - t));
  return s < 60 ? `il y a ${s} s` : s < 3600 ? `il y a ${Math.round(s / 60)} min` : `il y a ${Math.round(s / 3600)} h`;
};

export function Intertitre({ children }: { children: React.ReactNode }) {
  return <div className="br-inter" style={{ padding: "8px 16px", borderTop: `1px solid ${C.bord}`, fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.aide }}>{children}</div>;
}
