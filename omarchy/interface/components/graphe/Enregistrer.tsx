"use client";

/** « Enregistrer la disposition » : la place actuelle des applis devient un espace. Le même nom le remplace. */
import { useState } from "react";
import { post, type Espace } from "./espaces";

export function Enregistrer({ espaces, style }: { espaces: Espace[]; style: React.CSSProperties }) {
  const [nom, setNom] = useState<string | null>(null);
  const propre = (nom || "").trim().replace(/\s+/g, " "), existe = espaces.some((e) => e.nom.toLowerCase() === propre.toLowerCase());
  if (nom === null) return <button data-enregistrer="" style={style} onClick={() => setNom("")}>ENREGISTRER LA DISPOSITION</button>;
  return (
    <form className="gr-nommer" onSubmit={(e) => { e.preventDefault(); if (!propre) return; post(`espace:enregistrer:${propre}`); setNom(null); }}>
      <input data-nom-espace="" autoFocus value={nom} maxLength={32} placeholder="Nom de l'espace" aria-label="Nom de l'espace" onChange={(e) => setNom(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setNom(null); } }} />
      <button type="submit" disabled={!propre} style={{ ...style, opacity: propre ? 1 : 0.45 }}>{existe ? "REMPLACER" : "ENREGISTRER"}</button>
      <button type="button" aria-label="Annuler" style={style} onClick={() => setNom(null)}>✕</button>
    </form>
  );
}
