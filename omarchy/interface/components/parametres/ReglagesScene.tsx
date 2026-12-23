"use client";

/**
 * Les réglages d'une section, dans la scène en orbite (22/12) : rangés par ce qu'on en fait (activer, choisir, doser, écrire), et chacun a la
 * forme de ce qu'il règle : un interrupteur, des choix, une course lumineuse, un champ. « Enregistrer » n'apparaît que s'il y a quelque
 * chose à enregistrer. Mêmes règles que la carte d'avant : Entrée ne valide rien, un réglage verrouillé se change dans jarvis.toml.
 */
import { useState, type CSSProperties, type ReactNode } from "react";
import { depuisTexte, enTexte, enregistrerSection, type Reglage, type Section } from "@/lib/api";
import { modifie, pasEntree, plier } from "./commun";

type Genre = "activer" | "choisir" | "doser" | "ecrire";
const TITRES: [Genre, string][] = [["activer", "À activer"], ["choisir", "À choisir"], ["doser", "À doser"], ["ecrire", "À écrire"]];
const chiffre = (r: Reglage) => r.type === "int" || r.type === "float";
const course = (r: Reglage) => chiffre(r) && r.min !== null && r.max !== null && r.max - r.min <= 1e6;
const genre = (r: Reglage): Genre => (r.type === "bool" ? "activer" : r.type === "choix" || (r.type === "texte" && !!r.propositions?.length) ? "choisir" : course(r) ? "doser" : "ecrire");
const virgule = (x: string) => x.replace(".", ",");

/** Ce qu'il faut savoir d'un réglage, dit en mots, sans étiquettes. */
function etatEnMots(r: Reglage): string {
  return [r.a_redemarrer ? "changé, actif au prochain démarrage" : r.redemarrage ? "lu au démarrage" : "", r.source === "environnement" ? "pris de l'environnement" : "", r.verrou ? "se change dans jarvis.toml" : "", r.masque ? "masqué en mode tournage" : ""].filter(Boolean).join(" · ");
}

export default function ReglagesScene({ s, filtre, onSauve }: { s: Section; filtre: string; onSauve: () => void }) {
  const [brouillons, setBrouillons] = useState<Record<string, string>>({}), [erreurs, setErreurs] = useState<Record<string, string>>({}), [occupe, setOccupe] = useState(false), [faits, setFaits] = useState<Record<string, boolean>>({});
  const visibles = s.reglages.filter((r) => !filtre || plier(`${r.libelle} ${r.aide} ${r.cle} ${s.titre}`).includes(filtre));
  if (!visibles.length) return null;
  const oublier = (cle: string) => setBrouillons((b) => { const n = { ...b }; delete n[cle]; return n; });
  const sauver = async (cle: string, valeur: unknown) => {
    if (occupe) return; setOccupe(true);
    try {
      const res = await enregistrerSection(s.id, { [cle]: valeur as never });
      if (res.erreurs) setErreurs((e) => ({ ...e, [cle]: res.erreurs![cle] || Object.values(res.erreurs!)[0] }));
      else { setErreurs((e) => ({ ...e, [cle]: "" })); oublier(cle); onSauve(); setFaits((f) => ({ ...f, [cle]: true })); setTimeout(() => setFaits((f) => ({ ...f, [cle]: false })), 1800); }
    } catch { setErreurs((e) => ({ ...e, [cle]: "Jarvis ne répond pas : rien n'est enregistré" })); } finally { setOccupe(false); }
  };

  const un = (r: Reglage) => {
    const bloque = r.verrou || r.masque || occupe, actuel = enTexte(r, r.valeur), v = brouillons[r.cle] ?? actuel, change = v !== actuel, mots = etatEnMots(r), poser = (x: string) => setBrouillons((b) => ({ ...b, [r.cle]: x }));
    const pied = <div className="rg-pied">
      {erreurs[r.cle] ? <span className="rg-erreur" role="alert">{erreurs[r.cle]}</span> : faits[r.cle] ? <span className="rg-fait" role="status">Enregistré</span> : mots && <span>{mots}</span>}
      {modifie(r) && !bloque && !change && <button className="rg-lien" onClick={() => void sauver(r.cle, null)}>Remettre d&apos;origine</button>}
      {change && !bloque && <><button className="or-b calme" onClick={() => oublier(r.cle)}>Annuler</button><button className="or-b" data-on="" onClick={() => void sauver(r.cle, depuisTexte(r, v))}>Enregistrer</button></>}</div>;
    const cadre = (dedans: ReactNode, cote?: ReactNode) => <div key={r.cle} id={`r-${s.id}-${r.cle}`} className="rg" data-modifie={modifie(r) || undefined} data-bloque={r.verrou || r.masque || undefined}><div className="rg-tete"><div><b>{r.libelle}</b><p>{r.aide}</p></div>{cote}</div>{dedans}{pied}</div>;
    if (r.type === "bool") return cadre(null, <button className="rg-inter" role="switch" aria-checked={Boolean(r.valeur)} aria-label={r.libelle} disabled={bloque} onClick={() => void sauver(r.cle, !r.valeur)}><i /></button>);
    if (r.type === "choix" || r.propositions?.length) { const liste = r.type === "choix" ? r.choix : ["", ...r.propositions!], tous = liste.includes(v) ? liste : [v, ...liste], nom = (c: string) => c || "par défaut";
      return cadre(tous.length <= 6 && tous.every((c) => c.length < 26) ? <div className="rg-choix" role="radiogroup" aria-label={r.libelle}>{tous.map((c) => <button key={c} role="radio" aria-checked={v === c} disabled={bloque} onClick={() => poser(c)}>{nom(c)}</button>)}</div>
        : <select className="rg-champ" value={v} disabled={bloque} aria-label={r.libelle} onChange={(e) => poser(e.target.value)}>{tous.map((c) => <option key={c} value={c}>{nom(c)}</option>)}</select>); }
    if (course(r)) { const x = Number.isFinite(Number(v)) && v !== "" ? Number(v) : r.min!, part = ((x - r.min!) / Math.max(1e-9, r.max! - r.min!)) * 100;
      return cadre(<div className="rg-course" style={{ ["--part" as string]: `${Math.max(0, Math.min(100, part))}%` } as CSSProperties}><input type="range" min={r.min!} max={r.max!} step={r.type === "int" ? 1 : (r.max! - r.min!) / 200} value={x} disabled={bloque} aria-label={r.libelle} onChange={(e) => poser(r.type === "int" ? e.target.value : String(Math.round(Number(e.target.value) * 1000) / 1000))} /><small>{virgule(String(r.min))}</small><small>{virgule(String(r.max))}</small></div>,
        <input className="rg-valeur" value={r.masque ? "•••" : v} disabled={bloque} inputMode="decimal" aria-label={`${r.libelle}, valeur exacte`} onKeyDown={pasEntree} onChange={(e) => poser(e.target.value.replace(",", "."))} />); }
    return cadre(<input className="rg-champ" value={r.masque ? "•••" : v} disabled={bloque} spellCheck={false} aria-label={r.libelle} placeholder={r.defaut === null || r.defaut === "" ? "rien de réglé" : enTexte(r, r.defaut)} inputMode={chiffre(r) ? "decimal" : undefined} onKeyDown={pasEntree} onChange={(e) => poser(e.target.value)} />);
  };
  return (
    <div id={s.id} data-section={s.id}>
      {filtre ? <h3 className="rg-titre">{s.titre}</h3> : s.aide && <p className="rg-aide">{s.aide}</p>}
      {TITRES.map(([g, titre]) => { const l = visibles.filter((r) => genre(r) === g); return l.length > 0 && <section key={g} className="or-bloc rg-bloc" data-genre={g}><h4>{titre}</h4><div className="rg-liste">{l.map(un)}</div></section>; })}
    </div>);
}
