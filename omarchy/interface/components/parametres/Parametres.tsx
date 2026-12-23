"use client";
/* Page Paramètres de Jarvis (passation du 2/11, §1.1 et §1.2), rangée comme celle de Cindy (jarvisSettingsLayout.ts,
 * JarvisListenCard.tsx, JarvisVoiceCard.tsx) : des groupes à gauche, une recherche, une carte par section ; chaque
 * réglage avec son libellé, son aide d'une ligne et son état.
 *
 * Page À PART (/parametres/), ouverte dans une fenêtre d'application (outil `parametres`, « ouvre les paramètres ») :
 * la surcouche ne prend jamais le clavier, et aucun composant de l'interface n'est touché.
 *
 * Règles : un champ ne s'enregistre que par son bouton (Entrée ne valide rien) ; un interrupteur s'enregistre au clic,
 * comme chez Cindy. Un réglage verrouillé se change dans jarvis.toml. Une clé : son état, un champ de saisie, « Tester »
 * — jamais sa valeur. Les modules (3/11) : un interrupteur par module, son niveau de risque, les essentiels grisés avec
 * leur raison ; un module coupé disparaît des outils de Jarvis au tour suivant.
 *
 * 17/11, dans le sens d'Octop : une première rubrique « Pilotage » (Général, Experts, Équipes, Connexions,
 * Automatisations, Connaissances, Modules, Foyer, Clés) ; chaque nouvelle rubrique a son fichier (Experts.tsx, Connexions.tsx,
 * Automatisations.tsx), les briques communes sont dans commun.tsx. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  basculerModule,
  decouvrirModule,
  effacerSecret,
  enregistrerSection,
  enregistrerSecret,
  enTexte,
  lireExperts,
  lirePersonas,
  lireInfos,
  lireModules,
  lireUsage,
  lireVue,
  lireAppareils,
  reglerAppareil,
  testerModule,
  testerSecret,
  testerTousModules,
  diagnostiquer,
  type Appareil,
  type VueAppareils,
  type Destination,
  type DomaineDiag,
  type EtatSante,
  type Proposition,
  type EtatSecret,
  type Expert,
  type Persona,
  type Infos,
  type Niveau,
  type Reglage,
  type Section,
  type Usage,
  type Vue,
  type ReponsePlayground,
  lancerPlayground,
  remettreCreditApi,
  useTelephone,
  avatarJarvis,
} from "@/lib/api";
import { Bandeau, Bouton, C, CarteSection, Intertitre, Ligne, MONO, Pastille, SANTE, champ, ilya, menu, modifie, option, pasEntree, plier } from "./commun";
import { CarteEquipes, CarteExperts, sectionReduite } from "./Experts";
import { CartePersonas } from "./Personas";
import { CarteConnexions } from "./Connexions";
import { CarteGreffons } from "./Greffons";
import { CarteAutomatisations, CarteFoyer } from "./Automatisations";
import { CarteConnaissances } from "./Connaissances";
import type { PreRemplie } from "./FormAutomatisation";
import ParametresScene from "./ParametresScene";

const CLES = "cles";
const GENERAL = "general";
const PERSONAS = "personas";
const EXPERTS = "experts";
const EQUIPES = "equipes";
const CONNEXIONS = "connexions";
const AUTOMATISATIONS = "automatisations";
const CONNAISSANCES = "connaissances-pilotage";
const FOYER = "foyer";
const INFOS = "infos";
const MODULES = "modules";
const GREFFONS = "greffons";
const ACCUEIL = "accueil";
const MODIFIES = "modifies";
const DIAGNOSTIC = "diagnostic";
const APPAREILS = "appareils";

const COULEUR_ETAT: Record<string, string> = { "présente": C.vert, absente: C.aide, "refusée": C.rouge, "à vérifier": C.orange };
const VERDICT: Record<string, string> = {
  ok: "acceptée par le service", "refusée": "refusée par le service", injoignable: "service injoignable",
  "non testable": "non testable", absente: "absente", vide: "vide",
};

function CarteCles({ secrets, filtre, onSauve }: { secrets: EtatSecret[]; filtre: string; onSauve: () => void }) {
  const [saisies, setSaisies] = useState<Record<string, string>>({});
  const [messages, setMessages] = useState<Record<string, string>>({});
  const [occupe, setOccupe] = useState("");
  const visibles = secrets.filter((s) => !filtre || plier(`${s.libelle} ${s.aide} ${s.nom} clé secret jeton`).includes(filtre));
  if (!visibles.length) return null;

  const agir = async (nom: string, travail: () => Promise<{ ok?: boolean; verdict?: string; raison?: string; erreur?: string; ms?: number | null }>) => {
    if (occupe) return;
    setOccupe(nom);
    try {
      const r = await travail();
      const v = r.verdict ? (VERDICT[r.verdict] || r.verdict) + (r.ms ? ` · ${r.ms} ms` : "") : "";
      setMessages((m) => ({ ...m, [nom]: r.erreur || r.raison || v || (r.ok ? "fait" : "refusé") }));
      if (r.ok) setSaisies((s) => ({ ...s, [nom]: "" }));
      onSauve();
    } catch {
      setMessages((m) => ({ ...m, [nom]: "Core injoignable" }));
    } finally {
      setOccupe("");
    }
  };

  return (
    <section id={CLES} style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Clés et jetons" aide={"Rangés dans le trousseau du système. Vérifiés auprès du service avant d’être enregistrés quand c’est possible ; jamais réaffichés."} />
      {visibles.map((s) => {
        const saisie = saisies[s.nom] ?? "";
        const present = s.etat !== "absente";
        return (
          <Ligne key={s.nom} id={`k-${s.nom}`} label={s.libelle} aide={s.aide}
            etat={<><Pastille couleur={COULEUR_ETAT[s.etat] || C.aide}>{s.etat}</Pastille>
              {s.ou === "environnement" && <Pastille couleur={C.orange}>encore dans .env</Pastille>}</>}
            erreur={messages[s.nom] && !/^(acceptée par le service|fait|non testable)/.test(messages[s.nom]) ? messages[s.nom] : undefined}>
            {messages[s.nom] && /^(acceptée par le service|fait|non testable)/.test(messages[s.nom]) &&
              <span style={{ fontSize: 12, color: C.vert }}>{messages[s.nom]}</span>}
            {!messages[s.nom] && s.verdict && s.quand &&
              <span style={{ fontSize: 11.5, color: s.verdict === "ok" ? C.vert : C.orange, fontFamily: MONO }}>
                {s.verdict === "ok" ? "✓" : "✗"}{s.ms ? ` ${s.ms} ms` : ""} · {ilya(s.quand)}</span>}
            <input style={champ} type="password" autoComplete="off" spellCheck={false} value={saisie}
              placeholder={present ? "nouvelle valeur" : "coller la clé"} disabled={occupe === s.nom}
              onKeyDown={pasEntree} onChange={(e) => setSaisies((x) => ({ ...x, [s.nom]: e.target.value }))} />
            <Bouton disabled={!saisie.trim() || occupe === s.nom} onClick={() => void agir(s.nom, () => enregistrerSecret(s.nom, saisie))}>
              Enregistrer
            </Bouton>
            {s.testable && present && (
              <Bouton discret disabled={occupe === s.nom} onClick={() => void agir(s.nom, () => testerSecret(s.nom))}>Tester</Bouton>
            )}
            {present && s.ou !== "environnement" && (
              <Bouton discret disabled={occupe === s.nom} onClick={() => void agir(s.nom, () => effacerSecret(s.nom))}>Effacer</Bouton>
            )}
          </Ligne>
        );
      })}
    </section>
  );
}

const NIVEAU: Record<Niveau, { texte: string; couleur: string }> = {
  lecture: { texte: "lecture", couleur: C.vert },
  action: { texte: "action", couleur: C.accent },
  owner_gate: { texte: "accord vocal", couleur: C.orange },
  critique: { texte: "critique", couleur: C.rouge },
};

const GENRE: Record<string, string> = { secret: "clé", reglage: "réglage", commande: "logiciel", module: "module" };
const SONDE: Record<string, string> = {
  secret: "clé acceptée", http: "le service répond", local: "service local", tcp: "hôte joignable", unite: "service système",
  socket: "prise", chemin: "dossier",
};

/** La santé d'un module : besoins qui manquent, sondes (✓ ✗, latence), découverte proposée. */
function SanteDetail({ m, propositions, onUtiliser }: {
  m: Destination["modules"][number]; propositions?: Proposition[]; onUtiliser: (p: Proposition) => void;
}) {
  const sa = m.sante;
  if (!sa) return null;
  const manquent = sa.besoins.liste.filter((b) => !b.ok);
  if (!manquent.length && !sa.sondes.length && !propositions) return null;
  return (
    <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 5, fontFamily: MONO, fontSize: 11.5 }}>
      {manquent.length > 0 && (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <span style={{ color: C.aide }}>manque</span>
          {manquent.map((b) => (
            <Pastille key={b.genre + b.nom} couleur={b.requis ? C.orange : C.aide}>
              {GENRE[b.genre]} · {b.libelle}{b.requis ? "" : " (facultatif)"}
            </Pastille>
          ))}
        </div>
      )}
      {sa.sondes.length > 0 && (
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", color: C.aide }}>
          {sa.sondes.map((x) => (
            <span key={x.sonde} title={x.sonde}>
              <span style={{ color: x.ok === null ? C.aide : x.ok ? C.vert : C.rouge }}>{x.ok === null ? "·" : x.ok ? "✓" : "✗"}</span>{" "}
              {SONDE[x.sonde.split(":")[0]] || x.sonde} <span style={{ opacity: 0.7 }}>{x.detail}{x.ms ? ` · ${x.ms} ms` : ""}</span>
            </span>
          ))}
          {sa.quand && <span style={{ opacity: 0.6 }}>{ilya(sa.quand)}</span>}
        </div>
      )}
      {propositions && (propositions.length === 0 ? (
        <div style={{ color: C.aide }}>rien d&apos;annoncé sur le réseau local</div>
      ) : propositions.map((p, k) => (
        <div key={k} style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <span style={{ color: C.accent }}>◎</span>
          <span>{p.libelle}</span>
          <span style={{ color: C.aide }}>{p.valeur}</span>
          {p.actuelle ? <Pastille couleur={C.vert}>déjà réglé</Pastille>
            : p.reglage && p.valeur !== "•••" && <Bouton discret onClick={() => onUtiliser(p)}>Utiliser</Bouton>}
        </div>
      )))}
    </div>
  );
}

function CarteModules({ filtre }: { filtre: string }) {
  const [destinations, setDestinations] = useState<Destination[] | null>(null);
  const [messages, setMessages] = useState<Record<string, string>>({});
  const [occupe, setOccupe] = useState("");
  const [panne, setPanne] = useState(false);
  const [propositions, setPropositions] = useState<Record<string, Proposition[]>>({});

  useEffect(() => {
    lireModules().then((d) => { setDestinations(d); setPanne(false); }, () => setPanne(true));
  }, []);

  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Les modules ne répondent pas (127.0.0.1:8772).</div>;
  if (!destinations) return filtre ? null : <div style={{ color: C.aide }}>Chargement…</div>;
  const visibles = destinations
    .map((d) => ({ ...d, modules: d.modules.filter((m) => !filtre || plier(`${m.nom} ${m.mission} ${m.module} ${d.titre} module`).includes(filtre)) }))
    .filter((d) => d.modules.length);
  if (!visibles.length) return null;

  const agir = async (cle: string, travail: () => Promise<void>) => {
    if (occupe) return;
    setOccupe(cle);
    try {
      await travail();
      setMessages((m) => ({ ...m, [cle]: "" }));
    } catch (e) {
      setMessages((m) => ({ ...m, [cle]: e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable" }));
    } finally {
      setOccupe("");
    }
  };
  const basculer = (module: string, actif: boolean) => agir(module, async () => {
    const r = await basculerModule(module, actif);
    if (r.destinations) setDestinations(r.destinations);
    if (r.erreur) throw new Error(r.erreur);
  });
  const tester = (module: string) => agir(module, async () => {
    const sa = await testerModule(module);
    setDestinations((ds) => ds && ds.map((d) => ({ ...d, modules: d.modules.map((m) => (m.module === module ? { ...m, sante: sa } : m)) })));
  });
  const decouvrir = (module: string) => agir(module, async () => {
    const p = await decouvrirModule(module);
    setPropositions((x) => ({ ...x, [module]: p }));
  });
  const utiliser = (module: string, p: Proposition) => agir(module, async () => {
    const [section, cle] = p.reglage.split(".");
    const r = await enregistrerSection(section, { [cle]: p.valeur });
    if (r.erreurs) throw new Error(Object.values(r.erreurs)[0]);
    const sa = await testerModule(module);       // pas `tester` : `agir` est déjà occupé par ce module
    setDestinations((ds) => ds && ds.map((d) => ({ ...d, modules: d.modules.map((m) => (m.module === module ? { ...m, sante: sa } : m)) })));
    setPropositions((x) => ({ ...x, [module]: (x[module] || []).map((q) => (q === p ? { ...q, actuelle: true } : q)) }));
  });

  const tous = destinations.flatMap((d) => d.modules);
  const compte: Partial<Record<EtatSante, number>> = {};
  for (const m of tous) if (m.sante) compte[m.sante.etat] = (compte[m.sante.etat] || 0) + 1;

  return (
    <section id={MODULES} style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Modules" aide={"Un module coupé disparaît des outils de Jarvis au tour suivant (conversation, missions, accès MCP). Les essentiels ne se coupent pas. Les garde-fous de chaque outil restent les mêmes. Tester vérifie ce qu’il lui faut (clés, réglages, logiciels) puis sonde ses services ; Découvrir cherche sur le réseau local, sans rien enregistrer."} />
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", padding: "10px 16px", borderTop: `1px solid ${C.bord}` }}>
        <Bouton disabled={!!occupe} onClick={() => void agir("*", async () => setDestinations(await testerTousModules()))}>
          {occupe === "*" ? "Test en cours…" : "Tout tester"}
        </Bouton>
        {(Object.keys(compte) as EtatSante[]).map((e) => <Pastille key={e} couleur={SANTE[e]}>{compte[e]} {e}</Pastille>)}
        {messages["*"] && <span style={{ color: C.rouge, fontSize: 12 }}>{messages["*"]}</span>}
      </div>
      {visibles.map((d) => (
        <div key={d.destination}>
          <div style={{ padding: "8px 16px", borderTop: `1px solid ${C.bord}`, fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.aide }}>
            {d.titre}
          </div>
          {d.modules.map((m) => {
            const n = NIVEAU[m.niveau] || NIVEAU.action;
            const bloque = m.essentiel || occupe === m.module;
            const aide = m.essentiel ? `${m.mission} Essentiel : ${m.raison}.` : `${m.mission} ${m.outils.length} outils : ${m.outils.map((o) => o.nom).join(", ")}.`;
            const sa = m.sante;
            return (
              <div key={m.module}>
                <Ligne id={`m-${m.module}`} label={m.nom} aide={aide} erreur={messages[m.module] || undefined}
                  etat={<>{sa && <Pastille couleur={SANTE[sa.etat]}>{sa.etat}</Pastille>}
                    <Pastille couleur={n.couleur}>{n.texte}</Pastille>
                    {m.essentiel && <Pastille couleur={C.aide}>essentiel</Pastille>}</>}>
                  {m.decouverte && <Bouton discret disabled={!!occupe} onClick={() => void decouvrir(m.module)}>Découvrir</Bouton>}
                  <Bouton discret disabled={!!occupe || !m.actif} onClick={() => void tester(m.module)}>
                    {occupe === m.module ? "…" : "Tester"}
                  </Bouton>
                  <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 13, cursor: bloque ? "default" : "pointer", opacity: m.essentiel ? 0.5 : 1 }}>
                    <input type="checkbox" style={{ accentColor: C.accent }} checked={m.actif} disabled={bloque} onChange={(e) => void basculer(m.module, e.target.checked)} />
                    {m.actif ? "actif" : "coupé"}
                  </label>
                </Ligne>
                <div style={{ padding: "0 16px", marginTop: -6, marginBottom: 6 }}>
                  <SanteDetail m={m} propositions={propositions[m.module]} onUtiliser={(p) => void utiliser(m.module, p)} />
                </div>
              </div>
            );
          })}
        </div>
      ))}
    </section>
  );
}

/* Ce que j'ai changé : chaque réglage différent de son défaut, sa valeur, le défaut, « Défaut » pour y revenir, et un
 * lien vers sa section. (Avant le 4/11 : une fiche technique — chemin du fichier, compteurs — qui n'apprenait rien.) */
function CarteModifies({ vue, onSauve, aller }: { vue: Vue; onSauve: () => void; aller: (id: string) => void }) {
  const [occupe, setOccupe] = useState("");
  const [erreurs, setErreurs] = useState<Record<string, string>>({});
  const liste = vue.sections.flatMap((sec) => sec.reglages.filter(modifie).map((r) => ({ r, sec })));
  const lu = (r: Reglage, v: Reglage["valeur"]) => (r.type === "bool" ? (v ? "oui" : "non") : enTexte(r, v) || "vide");
  const retablir = async (sec: Section, r: Reglage) => {
    const k = `${sec.id}.${r.cle}`;
    setOccupe(k);
    try {
      const res = await enregistrerSection(sec.id, { [r.cle]: null });
      setErreurs((e) => ({ ...e, [k]: res.erreurs ? Object.values(res.erreurs)[0] : "" }));
      if (!res.erreurs) onSauve();
    } catch {
      setErreurs((e) => ({ ...e, [k]: "Core injoignable" }));
    } finally {
      setOccupe("");
    }
  };
  return (
    <section id={MODIFIES} style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Réglages modifiés" aide={liste.length
        ? `${liste.length} réglage${liste.length > 1 ? "s" : ""} différent${liste.length > 1 ? "s" : ""} de la valeur d'origine. « Défaut » y revient ; le nom de la section y mène.`
        : "Tout est à la valeur d'origine."} />
      {liste.map(({ r, sec }) => {
        const k = `${sec.id}.${r.cle}`;
        return (
          <Ligne key={k} label={r.libelle} aide={`${sec.titre} · ${r.aide}`} erreur={erreurs[k] || undefined}
            etat={<>{r.a_redemarrer && <Pastille couleur={C.orange}>au prochain démarrage</Pastille>}</>}>
            <span style={{ fontFamily: MONO, fontSize: 12.5, color: C.accent }}>{lu(r, r.valeur)}</span>
            <span style={{ fontSize: 12, color: C.aide }}>au lieu de</span>
            <span style={{ fontFamily: MONO, fontSize: 12.5, color: C.aide }}>{lu(r, r.defaut)}</span>
            <Bouton discret onClick={() => aller(sec.id)}>{sec.titre}</Bouton>
            {!r.verrou && <Bouton discret disabled={!!occupe} onClick={() => void retablir(sec, r)}>{occupe === k ? "…" : "Défaut"}</Bouton>}
          </Ligne>
        );
      })}
    </section>
  );
}

/* « À propos » (comme help/about chez Cindy) : qui est Jarvis, sa version, ce sur quoi il tourne ; puis le fichier. */
const duree = (s: number) => (s < 3600 ? `${Math.round(s / 60)} min` : s < 86400 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.floor(s / 86400)} j`);
function CarteInfos({ vue }: { vue: Vue }) {
  const [i, setI] = useState<Infos | null>(null);
  const [panne, setPanne] = useState(false);
  useEffect(() => { lireInfos().then(setI, () => setPanne(true)); }, []);
  const n = vue.sections.reduce((a, s) => a + s.reglages.length, 0);
  const regles = vue.sections.reduce((a, s) => a + s.reglages.filter((r) => r.source === "fichier").length, 0);
  const env = vue.sections.reduce((a, s) => a + s.reglages.filter((r) => r.source === "environnement").length, 0);
  const bloc = (titre: string, lignes: [string, string][]) => (
    <div style={{ borderTop: `1px solid ${C.bord}` }}>
      <div style={{ padding: "8px 16px 2px", fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.aide }}>{titre}</div>
      {lignes.filter(([, v]) => v).map(([k, v]) => (
        <div key={k} style={{ display: "grid", gridTemplateColumns: "180px 1fr", gap: 12, padding: "5px 16px", fontSize: 13 }}>
          <span style={{ color: C.aide }}>{k}</span><span style={{ fontFamily: MONO }}>{v}</span>
        </div>))}
    </div>
  );
  return (
    <section id={INFOS} style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Infos" />
      <div style={{ display: "flex", justifyContent: "center", padding: "18px 16px 0" }}>
        {/* eslint-disable-next-line @next/next/no-img-element -- l'avatar de Jarvis, servi par le Core local */}
        <img src={avatarJarvis()} alt="Jarvis" style={{ maxHeight: 260, maxWidth: "100%", objectFit: "contain", filter: `drop-shadow(0 0 18px ${C.accent}44)` }}
          onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }} />
      </div>
      {panne && <div style={{ color: C.rouge, padding: "10px 16px" }}>Le Core ne répond pas.</div>}
      {i && <>
        <div style={{ padding: "16px 16px 12px", display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
          <span style={{ fontSize: 24, letterSpacing: ".3em", color: C.accent, fontWeight: 700 }}>{i.nom}</span>
          <span style={{ fontFamily: MONO, fontSize: 13, color: C.texte }}>{i.edition}</span>
          {i.revision && <span style={{ fontFamily: MONO, fontSize: 12, color: C.aide }}>révision {i.revision} · {i.date}</span>}
        </div>
        {bloc("Jarvis", [["Édition", i.edition], ["Dernière étape", i.etape.replace(/^(\d+)-/, "tirage $1 · ").replace(/-/g, " ")],
          ["Branche", i.branche], ["Démarré depuis", duree(i.depuis_s)],
          ["Modules", `${i.modules} modules · ${i.outils} outils`], ["Satellites connus", i.satellites ? String(i.satellites) : ""]])}
        {bloc("Cerveau et voix", [["Cerveau", i.cerveau], ["Claude Agent SDK", i.sdk], ["Voix ElevenLabs", i.voix]])}
        {bloc("Interface", [["Interface Jarvis", i.interface], ["Next.js", i.next.replace(/^[\^~]/, "")]])}
        {bloc("Machine", [["Ordinateur", i.machine], ["Omarchy", i.omarchy], ["Hyprland", i.hyprland], ["Noyau Linux", i.noyau], ["Python", i.python]])}
      </>}
      <div style={{ borderTop: `1px solid ${C.bord}`, fontSize: 12.5, color: C.aide, padding: "10px 16px 14px", lineHeight: 1.6 }}>
        Réglages rangés dans {vue.fichier}{vue.existe ? "" : " (pas encore créé)"} · {n} réglages, {regles} écrits dans le fichier
        {env ? `, ${env} encore pris de l'environnement` : ""}. Un réglage « lu au démarrage » attend le prochain démarrage de Jarvis.
      </div>
    </section>
  );
}

/* ── Le tableau de bord (accueil, repris de Cindy) : l'état de chaque service d'un coup d'œil, « Tout tester », ce
 * qui demande attention en premier ; un clic mène à la carte qui le règle. ── */
const ATTENTION: EtatSante[] = ["en panne", "dégradé", "non configuré"];
/** Diagnostic : le cerveau, la voix et l'écoute vérifiés d'un coup (POST /diagnostic), sans rien dépenser. */
function CarteDiagnostic() {
  const [res, setRes] = useState<{ domaines: DomaineDiag[]; quand: number } | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [panne, setPanne] = useState("");
  const lancer = async () => {
    setOccupe(true);
    try { setRes(await diagnostiquer()); setPanne(""); } catch { setPanne("Diagnostic impossible : Core injoignable."); } finally { setOccupe(false); }
  };
  useEffect(() => { void lancer(); }, []);
  const couleur = (ok: boolean | null) => (ok === null ? C.aide : ok ? C.vert : C.rouge);
  return (
    <section id={DIAGNOSTIC} style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Diagnostic" aide="Le cerveau, la voix et l'écoute vérifiés d'un coup : rien n'est dépensé (aucun tour du modèle, aucune synthèse)." />
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", padding: "12px 16px", borderTop: `1px solid ${C.bord}` }}>
        <Bouton disabled={occupe} onClick={() => void lancer()}>{occupe ? "Diagnostic en cours…" : "Relancer"}</Bouton>
        {res && <span style={{ fontSize: 12, color: C.aide }}>dernier diagnostic {ilya(res.quand)}</span>}
        {panne && <span style={{ color: C.rouge, fontSize: 12 }}>{panne}</span>}
      </div>
      {(res?.domaines || []).map((d) => (
        <div key={d.id}>
          <div style={{ padding: "8px 16px", borderTop: `1px solid ${C.bord}`, display: "flex", gap: 10, alignItems: "center" }}>
            <span style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.aide }}>{d.titre}</span>
            <Pastille couleur={SANTE[d.etat] || C.aide}>{d.etat}</Pastille>
            <span style={{ fontSize: 11, color: C.aide, fontFamily: MONO }}>{d.ms} ms</span>
          </div>
          {d.controles.map((c) => (
            <Ligne key={c.nom} label={c.nom} aide={c.detail}>
              <Pastille couleur={couleur(c.ok)}>{c.ok === null ? "sans objet" : c.ok ? "ok" : "à revoir"}</Pastille>
            </Ligne>))}
        </div>))}
    </section>
  );
}

/* ── Les appareils (6/11) : une tuile par appareil connu du Core, puis SA fiche : son état, ce qu'il annonce, ce que Jarvis
 * peut en faire en ce moment (et pourquoi pas, sinon), ses réglages, sa fiche technique. ── */
function Paires({ lignes }: { lignes: [string, string][] }) {
  return <>{lignes.filter(([, v]) => v).map(([k, v]) => (
    <div key={k} style={{ display: "grid", gridTemplateColumns: "180px 1fr", gap: 12, padding: "5px 16px", fontSize: 13 }}>
      <span style={{ color: C.aide }}>{k}</span><span style={{ fontFamily: MONO }}>{v}</span>
    </div>))}</>;
}
function ChampAppareil({ id, cle, libelle, aide, valeur, onSauve }: { id: string; cle: "nom" | "piece"; libelle: string; aide: string; valeur: string; onSauve: () => void }) {
  const [brouillon, setBrouillon] = useState(valeur);
  const [erreur, setErreur] = useState("");
  useEffect(() => setBrouillon(valeur), [valeur]);
  const sauver = () => reglerAppareil(id, { [cle]: brouillon }).then(() => { setErreur(""); onSauve(); },
    (e: unknown) => setErreur(e instanceof Error && e.message !== "Failed to fetch" ? e.message : "Core injoignable"));
  return (
    <Ligne label={libelle} aide={aide} erreur={erreur || undefined}>
      <input style={champ} value={brouillon} spellCheck={false} onKeyDown={pasEntree} onChange={(e) => setBrouillon(e.target.value)} />
      <Bouton disabled={brouillon === valeur} onClick={() => void sauver()}>Enregistrer</Bouton>
    </Ligne>
  );
}
function FicheAppareil({ a, section, onSauve, onSauveAppareil }: { a: Appareil; section?: Section; onSauve: () => void; onSauveAppareil: () => void }) {
  const f = a.fiche;
  const groupes = [...new Set(a.pouvoirs.map((p) => p.groupe))];
  const possibles = a.pouvoirs.filter((p) => p.disponible).length;
  const vus = a.en_ligne ? "en ligne" : a.vu_il_y_a_s === null ? "jamais vu" : `hors ligne · vu ${ilya(Date.now() / 1000 - a.vu_il_y_a_s)}`;
  const reglages = section ? section.reglages.filter((r) => a.reglages.includes(r.cle)) : [];
  const carac = Object.entries(f?.caracteristiques || {});
  return (
    <section id={`a-${a.id}`} style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre={a.nom} aide={f?.resume || a.famille} />
      <Intertitre>État</Intertitre>
      <div style={{ padding: "2px 0 8px" }}>
        <Paires lignes={[["Liaison", vus], ["Genre", a.famille], ["Pièce", a.piece], ["Modèle", a.modele], ["Système", a.systeme], ["Écran", a.ecran],
          ["Batterie", a.batterie], ["Micro", a.micro], ["Application Jarvis", a.version_appli],
          ["Applications", a.applications ? String(a.applications) : ""]]} />
      </div>
      <Intertitre>Ce qu&apos;il annonce savoir faire</Intertitre>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", padding: "6px 16px 12px" }}>
        {a.capacites.length ? a.capacites.map((c) => <Pastille key={c.id} couleur={C.accent}>{c.libelle}</Pastille>)
          : <span style={{ fontSize: 12.5, color: C.aide }}>Rien d&apos;annoncé pour l&apos;instant : il le dira à sa prochaine connexion.</span>}
      </div>
      <Intertitre>Ce que Jarvis peut faire ou piloter · {possibles} sur {a.pouvoirs.length} en ce moment</Intertitre>
      {a.pouvoirs.length === 0 && <div style={{ padding: "8px 16px 12px", fontSize: 12.5, color: C.aide }}>Ce genre d&apos;appareil n&apos;est pas encore décrit.</div>}
      {groupes.map((g) => (
        <div key={g}>
          <div style={{ padding: "8px 16px 0", fontSize: 10.5, fontFamily: MONO, letterSpacing: ".14em", textTransform: "uppercase", color: `${C.accent}99` }}>{g}</div>
          {a.pouvoirs.filter((p) => p.groupe === g).map((p) => {
            const n = NIVEAU[p.niveau] || NIVEAU.action;
            return (
              <Ligne key={p.libelle} label={p.libelle} aide={p.raison || p.detail} etat={<Pastille couleur={n.couleur}>{n.texte}</Pastille>}>
                <Pastille couleur={p.disponible ? C.vert : C.aide}>{p.disponible ? "possible" : "pas maintenant"}</Pastille>
              </Ligne>);
          })}
        </div>))}
      {a.limites.length > 0 && <div style={{ padding: "10px 16px 12px", borderTop: `1px solid ${C.bord}`, fontSize: 12.5, color: C.aide, lineHeight: 1.6 }}>
        {a.limites.map((l) => <div key={l}>{l}</div>)}</div>}
      {a.modifiable && <>
        <Intertitre>Réglages de cet appareil</Intertitre>
        <ChampAppareil id={a.id} cle="nom" libelle="Nom" aide="Le nom que Jarvis lui donne." valeur={a.nom} onSauve={onSauveAppareil} />
        <ChampAppareil id={a.id} cle="piece" libelle="Pièce" aide="Où il se trouve : Jarvis route le son et les demandes par pièce." valeur={a.piece} onSauve={onSauveAppareil} />
      </>}
      {section && reglages.length > 0 && <div style={{ padding: "12px 12px 0" }}>
        <CarteSection s={{ ...section, titre: a.reglages_aide ? "Réglages communs" : "Réglages", aide: a.reglages_aide, reglages }} filtre="" onSauve={onSauve} />
      </div>}
      {f && <>
        <Intertitre>Pilotage selon la fiche « {f.nom} »</Intertitre>
        <div style={{ padding: "6px 16px 12px", fontSize: 13, lineHeight: 1.55 }}>
          {f.note}
          {f.voies?.length > 0 && <div style={{ fontFamily: MONO, fontSize: 11.5, color: C.aide, marginTop: 6 }}>Par : {f.voies.join(" · ")}</div>}
          {f.raccorder && <div style={{ fontSize: 12.5, color: C.orange, marginTop: 6 }}>{f.raccorder}</div>}
        </div>
        {f.parametres?.length > 0 && <>
          <Intertitre>Réglages à faire sur l&apos;appareil</Intertitre>
          {f.parametres.map((p) => <Ligne key={p.libelle} label={p.libelle} aide={p.description || ""}><span style={{ fontFamily: MONO, fontSize: 10, letterSpacing: ".14em", color: C.aide }}>SUR L&apos;APPAREIL</span></Ligne>)}
        </>}
        {carac.length > 0 && <>
          <Intertitre>Fiche technique</Intertitre>
          <div style={{ padding: "2px 0 8px" }}><Paires lignes={carac.map(([k, v]) => [k, String(v)] as [string, string])} /></div>
        </>}
        <div style={{ padding: "8px 16px 12px", borderTop: `1px solid ${C.bord}`, fontSize: 12, color: C.aide }}>
          {f.generique || f.certitude === "famille" ? `Fiche de famille : le modèle exact n'est pas identifié.` : `Reconnu par ${(f.preuves || []).join(", ") || "le registre"}.`}
        </div>
      </>}
    </section>
  );
}
function CarteAppareils({ vue, onSauve, vise }: { vue: Vue; onSauve: () => void; vise: { ancre: string } | null }) {
  const [donnees, setDonnees] = useState<VueAppareils | null>(null);
  const [panne, setPanne] = useState(false);
  const [choisi, setChoisi] = useState("");
  const charger = useCallback(() => { lireAppareils().then((d) => { setDonnees(d); setPanne(false); }, () => setPanne(true)); }, []);
  useEffect(() => { charger(); }, [charger]);
  // La recherche vise un réglage ou un appareil : on ouvre la fiche qui le contient.
  useEffect(() => {
    if (!donnees || !vise) return;
    const cle = vise.ancre.replace(`r-${APPAREILS}-`, "");
    const a = donnees.appareils.find((x) => `a-${x.id}` === vise.ancre) || donnees.appareils.find((x) => x.reglages.includes(cle));
    if (a) setChoisi(a.id);
  }, [donnees, vise]);
  const section = vue.sections.find((s) => s.id === APPAREILS);
  if (panne) return <div style={{ color: C.rouge, marginBottom: 16 }}>Les appareils ne répondent pas (127.0.0.1:8772).</div>;
  if (!donnees) return <div style={{ color: C.aide }}>Chargement…</div>;
  const actuel = donnees.appareils.find((a) => a.id === choisi) || donnees.appareils[0];
  const orphelins = section ? section.reglages.filter((r) => donnees.sans_appareil.includes(r.cle)) : [];
  return (
    <>
      <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
        <Bandeau titre="Appareils" aide="Chaque appareil connu de Jarvis, avec sa fiche : ce qu'il annonce, ce que Jarvis peut en faire en ce moment, ses réglages." />
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", padding: "12px 16px 14px" }}>
          {donnees.appareils.map((a) => (
            <Tuile key={a.id} titre={a.famille} valeur={a.nom} actif={actuel?.id === a.id} onClick={() => setChoisi(a.id)} couleur={a.en_ligne ? C.vert : C.aide}
              detail={`${a.en_ligne ? "en ligne" : "hors ligne"} · ${a.piece} · ${a.pouvoirs.filter((p) => p.disponible).length} sur ${a.pouvoirs.length} possibles`} />))}
          {donnees.appareils.length === 0 && <span style={{ fontSize: 13, color: C.aide }}>Aucun appareil connu pour l&apos;instant.</span>}
        </div>
      </section>
      {actuel && <FicheAppareil key={actuel.id} a={actuel} section={section} onSauve={onSauve} onSauveAppareil={charger} />}
      {section && orphelins.length > 0 && <CarteSection s={{ ...section, titre: "Sans appareil connecté", aide: "L'appareil qu'ils concernent ne s'est pas encore fait connaître.", reglages: orphelins }} filtre="" onSauve={onSauve} />}
    </>
  );
}

function Tuile({ titre, valeur, detail, couleur, onClick, actif }: { titre: string; valeur: string; detail: string; couleur: string; onClick?: () => void; actif?: boolean }) {
  return (
    <div className="br-tuile" data-clic={onClick ? "" : undefined} onClick={onClick} style={{ ["--p" as string]: couleur, flex: "1 1 190px", padding: "12px 14px", border: `1px solid ${actif ? C.accent : C.bord}`, background: C.fond, cursor: onClick ? "pointer" : "default" }}>
      <div style={{ fontSize: 10, fontFamily: MONO, letterSpacing: ".2em", textTransform: "uppercase", color: C.aide }}>{titre}</div>
      <div style={{ fontSize: 22, fontFamily: MONO, color: couleur, marginTop: 4 }}>{valeur}</div>
      <div style={{ fontSize: 12, color: C.aide, marginTop: 2 }}>{detail}</div>
    </div>
  );
}
/** Une jauge de consommation : « — » quand la source ne dit rien (jamais un faux zéro, comme Cindy). */
const enEuros = (usd: number, taux: number | null) =>
  taux ? (usd * taux).toLocaleString("fr-FR", { style: "currency", currency: "EUR" }) : `${usd.toFixed(2)} $`;

const MODELES_API = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-1"];

/* Essayer un prompt directement, à la clé d'API (le playground de la Console demande un compte connecté). */
function Playground() {
  const [modele, setModele] = useState(MODELES_API[0]);
  const [effort, setEffort] = useState("medium");
  const [systeme, setSysteme] = useState("");
  const [message, setMessage] = useState("");
  const [cache, setCache] = useState(false);
  const [conseiller, setConseiller] = useState("");
  const [enCours, setEnCours] = useState(false);
  const [rep, setRep] = useState<ReponsePlayground | null>(null);
  const zone: React.CSSProperties = { ...champ, width: "100%", boxSizing: "border-box", resize: "vertical" };
  const lancer = () => {
    setEnCours(true);
    lancerPlayground({ modele, message, systeme, effort, cache, conseiller })
      .then(setRep, () => setRep({ erreur: "le Core ne répond pas" })).finally(() => setEnCours(false));
  };
  const u = rep?.usage;
  return (
    <details style={{ borderTop: `1px solid ${C.bord}`, padding: "8px 16px 12px" }}>
      <summary style={{ cursor: "pointer", fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.aide }}>Playground Claude (payé sur le crédit API)</summary>
      <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 10 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", fontSize: 12.5 }}>
          <select value={modele} onChange={(e) => setModele(e.target.value)} style={menu} aria-label="Modèle">{MODELES_API.map((m) => <option style={option} key={m}>{m}</option>)}</select>
          <select value={effort} onChange={(e) => setEffort(e.target.value)} style={{ ...menu, width: 110 }} aria-label="Effort">{["low", "medium", "high", "xhigh", "max"].map((m) => <option style={option} key={m}>{m}</option>)}</select>
          <select value={conseiller} onChange={(e) => setConseiller(e.target.value)} style={{ ...menu, width: 260 }} aria-label="Conseiller">
            <option style={option} value="">sans conseiller</option>{MODELES_API.map((m) => <option style={option} key={m} value={m}>conseiller : {m}</option>)}
          </select>
          <label style={{ display: "flex", gap: 6, alignItems: "center", cursor: "pointer" }}><input type="checkbox" style={{ accentColor: C.accent, colorScheme: "dark" }} checked={cache} onChange={(e) => setCache(e.target.checked)} /> cache des prompts</label>
          <a href="https://platform.claude.com/workspaces/default/playground" target="_blank" rel="noreferrer" style={{ color: C.accent }}>Console Anthropic</a>
        </div>
        <textarea value={systeme} onChange={(e) => setSysteme(e.target.value)} rows={2} placeholder="Consigne système (facultative)" style={zone} />
        <textarea value={message} onChange={(e) => setMessage(e.target.value)} rows={4} placeholder="Message" style={zone} />
        <div><Bouton onClick={lancer} disabled={enCours || !message.trim()}>{enCours ? "En cours…" : "Envoyer"}</Bouton></div>
        {rep?.erreur && <div style={{ color: C.rouge, fontSize: 13 }}>{rep.erreur}</div>}
        {rep?.texte !== undefined && <div style={{ whiteSpace: "pre-wrap", fontSize: 13.5, userSelect: "text" }}>{rep.texte}</div>}
        {u && <div style={{ fontFamily: MONO, fontSize: 11.5, color: C.aide }}>
          {rep?.cout_usd?.toFixed(4)} $ · {rep?.ms} ms · {u.input_tokens} entrée · {u.output_tokens} sortie · cache lu {u.cache_read_input_tokens || 0} · cache écrit {u.cache_creation_input_tokens || 0} · {rep?.stop_reason}
        </div>}
      </div>
    </details>
  );
}

function Jauge({ titre, pct, detail }: { titre: string; pct: number | null; detail: string }) {
  const couleur = pct === null ? C.aide : pct >= 90 ? C.rouge : pct >= 70 ? C.orange : C.vert;
  return (
    <div className="br-jauge" style={{ ["--p" as string]: couleur, flex: "1 1 280px", padding: "10px 14px", border: `1px solid ${C.bord}`, background: C.fond }}>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
        <span>{titre}</span><span style={{ fontFamily: MONO, color: couleur }}>{pct === null ? "—" : `${pct} %`}</span>
      </div>
      <div style={{ height: 4, background: `${C.accent}14`, marginTop: 7 }}>
        <div style={{ width: `${Math.min(100, pct || 0)}%`, height: "100%", background: couleur, transition: "width .4s" }} />
      </div>
      <div style={{ fontSize: 11.5, color: C.aide, marginTop: 6 }}>{detail}</div>
    </div>
  );
}

/* Général : la langue, la voix (classique ou Pipecat) et le modèle, pris dans le schéma ; chacun s'enregistre dans sa
 * section, comme partout ailleurs. */
function CarteGeneral({ vue, onSauve }: { vue: Vue; onSauve: () => void }) {
  const cartes = [
    sectionReduite(vue, "voix", ["langue", "moteur", "voix_anglaise"], "Langue et voix",
      "La langue de Jarvis et sa boucle vocale : classique (celle d'origine) ou Pipecat (la voix dans un service à part)."),
    sectionReduite(vue, "ecoute", ["transcription_langue"], "Écoute", "La langue dans laquelle Jarvis vous écoute."),
    sectionReduite(vue, "cerveau", ["moteur", "modele", "modele_rapide", "effort"], "Cerveau et modèle",
      "Le moteur principal et les modèles de Claude ; le reste est dans la section Cerveau."),
  ];
  return <>{cartes.map((s) => s && <CarteSection key={s.id} s={s} filtre="" onSauve={onSauve} />)}</>;
}

function Accueil({ vue, aller }: { vue: Vue; aller: (id: string) => void }) {
  const [destinations, setDestinations] = useState<Destination[] | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [panne, setPanne] = useState("");
  useEffect(() => { lireModules().then(setDestinations, () => setPanne("Les modules ne répondent pas (127.0.0.1:8772).")); }, []);
  const toutTester = async () => {
    setOccupe(true);
    try { setDestinations(await testerTousModules()); setPanne(""); } catch { setPanne("Test impossible : Core injoignable."); } finally { setOccupe(false); }
  };
  const mods = (destinations || []).flatMap((d) => d.modules.map((m) => ({ ...m, dest: d.titre })));
  const compte = (e: EtatSante) => mods.filter((m) => m.sante?.etat === e).length;
  const testes = mods.filter((m) => m.sante?.quand);
  const dernier = testes.length ? Math.max(...testes.map((m) => m.sante!.quand!)) : 0;
  const sondes = mods.flatMap((m) => (m.sante?.sondes || []).filter((x) => x.ms).map((x) => ({ m, x })));
  const lentes = sondes.sort((a, b) => (b.x.ms || 0) - (a.x.ms || 0)).slice(0, 5);
  const reglages = vue.sections.flatMap((sec) => sec.reglages.map((r) => ({ r, sec })));
  const modifies = reglages.filter(({ r }) => modifie(r));
  const env = reglages.filter(({ r }) => r.source === "environnement").length;
  const cles = vue.secrets;
  const clesOk = cles.filter((k) => k.etat === "présente").length;
  const clesKo = cles.filter((k) => k.etat === "refusée").length;
  const attention = mods.filter((m) => m.sante && ATTENTION.includes(m.sante.etat) && m.actif);
  const actifs = mods.filter((m) => m.actif).length;
  const [usage, setUsage] = useState<Usage | null>(null);
  useEffect(() => { lireUsage().then(setUsage, () => setUsage({ claude: null, credit_api: null, elevenlabs: null })); }, []);
  const c = usage?.credit_api;
  const el = usage?.elevenlabs;
  const elPct = el?.character_limit ? Math.round((100 * (el.character_count || 0)) / el.character_limit) : null;
  return (
    <section style={{ background: C.carte, border: `1px solid ${C.bord}`, marginBottom: 18 }}>
      <Bandeau titre="Tableau de bord" aide="L'état de Jarvis d'un coup d'œil. Tout tester sonde chaque module allumé (clés, réglages, logiciels, services) ; un clic mène à ce qu'il faut régler." />
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", padding: "12px 16px", borderTop: `1px solid ${C.bord}` }}>
        <Bouton disabled={occupe || !destinations} onClick={() => void toutTester()}>{occupe ? "Test en cours…" : "Tout tester"}</Bouton>
        <span style={{ fontSize: 12, color: C.aide }}>{dernier ? `dernier essai ${ilya(dernier)}` : "aucun essai depuis le démarrage"}</span>
        {panne && <span style={{ color: C.rouge, fontSize: 12 }}>{panne}</span>}
      </div>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", padding: "0 16px 14px" }}>
        <Tuile titre="Modules" valeur={destinations ? `${compte("ok") + compte("prêt")} / ${actifs}` : "…"} onClick={() => aller(MODULES)}
          detail={destinations ? `en bon état · ${compte("en panne")} en panne · ${compte("dégradé")} dégradés · ${compte("non configuré")} à configurer` : "lecture…"}
          couleur={compte("en panne") ? C.rouge : compte("dégradé") || compte("non configuré") ? C.orange : C.vert} />
        <Tuile titre="Clés et jetons" valeur={`${clesOk} / ${cles.length}`} onClick={() => aller(CLES)}
          detail={`présentes${clesKo ? ` · ${clesKo} refusées` : ""}`} couleur={clesKo ? C.rouge : C.vert} />
        <Tuile titre="Réglages" valeur={String(modifies.length)} onClick={() => aller(MODIFIES)}
          detail={`modifiés sur ${reglages.length}${env ? ` · ${env} pris de l'environnement` : ""}`} couleur={C.accent} />
      </div>
      <div style={{ padding: "8px 16px", borderTop: `1px solid ${C.bord}`, fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.aide }}>Consommation</div>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", padding: "4px 16px 14px" }}>
        <Jauge titre="Crédit API offert par Anthropic" pct={c ? c.pct : null}
          detail={c ? `${enEuros(c.depense, c.taux)} consommés depuis la remise à zéro${c.restant != null && c.credit != null ? ` · environ ${enEuros(c.restant, c.taux)} restants sur ${enEuros(c.credit, c.taux)}` : ""} · ${enEuros(c.jour, c.taux)} aujourd'hui · ${c.appels} appels (estimation : la console Anthropic fait foi)` : "—"} />
        <Jauge titre="Claude aujourd'hui" pct={usage?.claude ? usage.claude.pct : null}
          detail={usage?.claude ? `${(usage.claude.used / 1e6).toFixed(1)} M jetons sur ${(usage.claude.budget / 1e6).toFixed(0)} M (budget du jour)` : "—"} />
        <Jauge titre={`ElevenLabs${el?.tier ? ` · ${el.tier}` : ""}`} pct={elPct}
          detail={el?.character_limit ? `${(el.character_count || 0).toLocaleString("fr-FR")} caractères sur ${el.character_limit.toLocaleString("fr-FR")}${
            el.next_character_count_reset_unix ? ` · remise à zéro le ${new Date(el.next_character_count_reset_unix * 1000).toLocaleDateString("fr-FR")}` : ""}${
            el.status && el.status !== "active" ? ` · ${el.status}` : ""}` : el && !el.configured ? "clé absente" : "—"} />
      </div>
      <div style={{ padding: "0 16px 12px" }}>
        <Bouton discret onClick={() => { remettreCreditApi().then((credit_api) => setUsage((u) => (u ? { ...u, credit_api } : u)), () => undefined); }}>Remettre le compteur du crédit à zéro</Bouton>
      </div>
      <Playground />
      {attention.length > 0 && <>
        <div style={{ padding: "8px 16px", borderTop: `1px solid ${C.bord}`, fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.orange }}>À regarder</div>
        {attention.map((m) => (
          <div key={m.module} onClick={() => aller(MODULES)} style={{ padding: "9px 16px", borderTop: `1px solid ${C.bord}`, cursor: "pointer", display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <Pastille couleur={SANTE[m.sante!.etat]}>{m.sante!.etat}</Pastille>
            <span style={{ fontSize: 14 }}>{m.nom}</span>
            <span style={{ fontSize: 12, color: C.aide }}>{m.dest}</span>
            <span style={{ fontSize: 12, color: C.aide, fontFamily: MONO }}>
              {[...m.sante!.besoins.manquants, ...m.sante!.sondes.filter((x) => x.ok === false).map((x) => `${SONDE[x.sonde.split(":")[0]] || x.sonde} : ${x.detail}`)].join(" · ")}
            </span>
          </div>))}
      </>}
      {lentes.length > 0 && <>
        <div style={{ padding: "8px 16px", borderTop: `1px solid ${C.bord}`, fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.aide }}>Services les plus lents</div>
        {lentes.map(({ m, x }) => (
          <div key={m.module + x.sonde} style={{ padding: "7px 16px", borderTop: `1px solid ${C.bord}`, display: "flex", gap: 10, alignItems: "center", fontSize: 12.5 }}>
            <span style={{ fontFamily: MONO, color: (x.ms || 0) > 1500 ? C.orange : C.vert, minWidth: 70 }}>{x.ms} ms</span>
            <span>{m.nom}</span>
            <span style={{ color: C.aide }}>{SONDE[x.sonde.split(":")[0]] || x.sonde}</span>
          </div>))}
      </>}
      {modifies.length > 0 && <>
        <div style={{ padding: "8px 16px", borderTop: `1px solid ${C.bord}`, fontSize: 11, textTransform: "uppercase", letterSpacing: 1, color: C.aide }}>Réglages modifiés</div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", padding: "8px 16px 14px" }}>
          {modifies.map(({ r, sec }) => (
            <span key={sec.id + r.cle} onClick={() => aller(sec.id)} style={{ cursor: "pointer" }}><Pastille couleur={C.accent}>{sec.titre} · {r.libelle}</Pastille></span>))}
        </div>
      </>}
    </section>
  );
}

// `integre` : affichée DANS l'interface (panneau du bouton PARAMÈTRES) — elle remplit son cadre, ses colonnes défilent,
// et l'adresse de l'interface n'est pas touchée. Sans lui : la page autonome /parametres/.
export default function Parametres({ integre = false, scene }: { integre?: boolean; scene?: { orbe: React.ReactNode; fermer: () => void } } = {}) {
  const [vue, setVue] = useState<Vue | null>(null);
  const [panne, setPanne] = useState(false);
  const [recherche, setRecherche] = useState("");
  const [choisie, setChoisieBrut] = useState<string>(ACCUEIL);
  // En orbite (`scene`) : la roue des rubriques, tant qu'aucune n'est choisie. Choisir, d'où que ça vienne (doigt, recherche, Jarvis), c'est y entrer.
  const [enRoue, setEnRoue] = useState(true);
  const setChoisie = useCallback((id: string) => { setChoisieBrut(id); setEnRoue(false); }, []);
  // Téléphone : deux écrans au lieu de deux colonnes — le menu, puis la page choisie (bouton « ‹ MENU » pour revenir).
  const tel = useTelephone();
  const [menu, setMenu] = useState(true);

  const charger = useCallback(() => {
    lireVue().then((v) => { setVue(v); setPanne(false); }, () => setPanne(true));
  }, []);

  const zone = useRef<HTMLElement | null>(null);
  const annoncer = useCallback(() => {
    const z = zone.current;
    const reste = z ? z.scrollHeight - z.clientHeight : 0;
    window.dispatchEvent(new CustomEvent("jarvis-parametres-etat", { detail: { ouvert: true, section: choisieRef.current,
      pct: reste > 0 && z ? Math.round((100 * z.scrollTop) / reste) : 100, en_bas: !z || reste - z.scrollTop < 4 } }));
  }, []);
  const choisieRef = useRef(choisie);
  useEffect(() => { choisieRef.current = choisie; if (integre) annoncer(); }, [choisie, integre, annoncer]);

  // Jarvis parcourt le panneau (outil « parametres ») : aller à une section, faire défiler, relire après un réglage.
  useEffect(() => {
    if (!integre) return;
    const f = (e: Event) => {
      const m = (e as CustomEvent).detail, z = zone.current;
      if (m.op === "section") { setChoisie(String(m.section)); setMenu(false); z?.scrollTo({ top: 0 }); setTimeout(annoncer, 300); }
      else if (m.op === "recharger") charger();
      else if (m.op === "appareil") { setChoisie(APPAREILS); setMenu(false); setVise({ ancre: `a-${String(m.id)}` }); setTimeout(annoncer, 300); }
      else if (m.op === "defiler" && z) {
        const s = String(m.sens || "bas"), page = z.clientHeight * 0.9, cran = Math.max(120, z.clientHeight / 3);
        if (s === "debut") z.scrollTo({ top: 0, behavior: "smooth" });
        else if (s === "fin") z.scrollTo({ top: z.scrollHeight, behavior: "smooth" });
        else z.scrollBy({ top: (s.startsWith("page") ? page : cran) * (s.endsWith("haut") ? -1 : 1) * Math.max(1, Number(m.fois) || 1), behavior: "smooth" });
        setTimeout(annoncer, 800);   // la position de fin du défilement doux, sans attendre l'évènement scroll
      }
    };
    window.addEventListener("jarvis-parametres-cmd", f);
    return () => window.removeEventListener("jarvis-parametres-cmd", f);
  }, [integre, charger, annoncer, setChoisie]);

  useEffect(() => {
    charger();
    const ancre = integre ? "" : window.location.hash.replace("#", "");
    if (ancre) setChoisie(ancre);
  }, [charger, integre, setChoisie]);

  const filtre = plier(recherche.trim());
  // En orbite, c'est la colonne du sujet qui défile : Jarvis la parcourt et la lit comme la page.
  const enScene = !!scene;
  useEffect(() => {
    if (!enScene) return; const z = document.querySelector<HTMLElement>(".or-colonne"); zone.current = z; annoncer();
    z?.addEventListener("scroll", annoncer, { passive: true }); return () => z?.removeEventListener("scroll", annoncer);
  }, [enScene, enRoue, choisie, filtre, annoncer]);
  const [modsIndex, setModsIndex] = useState<Destination[]>([]);
  useEffect(() => { lireModules().then(setModsIndex, () => setModsIndex([])); }, []);
  const [appareilsIndex, setAppareilsIndex] = useState<Appareil[]>([]);
  useEffect(() => { lireAppareils().then((d) => setAppareilsIndex(d.appareils), () => setAppareilsIndex([])); }, []);
  const [expertsIndex, setExpertsIndex] = useState<Expert[]>([]);
  useEffect(() => { lireExperts().then((d) => setExpertsIndex(d.experts), () => setExpertsIndex([])); }, []);
  const [expertOuvert, setExpertOuvert] = useState("");
  const [personasIndex, setPersonasIndex] = useState<Persona[]>([]);
  useEffect(() => { lirePersonas().then((d) => setPersonasIndex(d.personas), () => setPersonasIndex([])); }, []);
  const [personaOuvert, setPersonaOuvert] = useState("");
  // « Programmer… » sur la fiche d'un persona ou d'un expert : la rubrique Automatisations s'ouvre, formulaire pré-rempli.
  const [preAuto, setPreAuto] = useState<PreRemplie | null>(null);
  const programmer = useCallback((pre: PreRemplie) => {
    setPreAuto(pre); setChoisie(AUTOMATISATIONS); setExpertOuvert(""); setPersonaOuvert("");
    if (!integre) window.location.hash = AUTOMATISATIONS;
    zone.current?.scrollTo({ top: 0 });
  }, [integre, setChoisie]);
  const preLu = useCallback(() => setPreAuto(null), []);
  const [vise, setVise] = useState<{ ancre: string } | null>(null);
  const [curseur, setCurseur] = useState(0);
  /* La recherche qui SAUTE au réglage (repris de Cindy, settingsSearchCatalog) : réglages (libellé, aide, clé, variable),
   * clés et modules ; classement titre exact > début > contient > le reste. */
  const resultats = useMemo(() => {
    if (!vue || !filtre) return [];
    const tout: { titre: string; ou: string; section: string; ancre: string; texte: string }[] = [
      ...vue.sections.flatMap((sec) => sec.reglages.map((r) => ({ titre: r.libelle, ou: sec.titre, section: sec.id, ancre: `r-${sec.id}-${r.cle}`,
        texte: plier(`${r.aide} ${r.cle} ${r.variable || ""}`) }))),
      ...vue.secrets.map((k) => ({ titre: k.libelle, ou: "Clés et jetons", section: CLES, ancre: `k-${k.nom}`, texte: plier(`${k.aide} ${k.nom} clé jeton`) })),
      ...modsIndex.flatMap((d) => d.modules.map((m) => ({ titre: m.nom, ou: `Modules · ${d.titre}`, section: MODULES, ancre: `m-${m.module}`,
        texte: plier(`${m.mission} ${m.module} ${m.outils.map((o) => o.nom).join(" ")} module`) }))),
      ...appareilsIndex.map((a) => ({ titre: a.nom, ou: `Appareils · ${a.famille}`, section: APPAREILS, ancre: `a-${a.id}`,
        texte: plier(`${a.modele} ${a.piece} ${a.famille} ${a.capacites.map((c) => c.libelle).join(" ")}`) })),
      ...personasIndex.map((p) => ({ titre: p.nom, ou: "Personas", section: PERSONAS, ancre: `p-${p.cle}`,
        texte: plier(`${p.mission} ${p.cle} ${p.decor} ${p.declencheurs.join(" ")} ${p.outils.map((o) => o.nom).join(" ")} persona voix personnage`) })),
      ...expertsIndex.map((e) => ({ titre: e.nom, ou: "Experts", section: EXPERTS, ancre: `x-${e.id}`,
        texte: plier(`${e.description} ${e.id} ${e.personnalite?.code || ""} ${e.mcp.map((m) => m.nom).join(" ")} expert agent`) })),
    ];
    const note = (e: (typeof tout)[number]) => {
      const t = plier(e.titre);
      return t === filtre ? 1000 : t.startsWith(filtre) ? 700 : t.includes(filtre) ? 500 : plier(e.ou).includes(filtre) ? 300 : e.texte.includes(filtre) ? 100 : 0;
    };
    return tout.map((e) => ({ e, n: note(e) })).filter((x) => x.n > 0).sort((a, b) => b.n - a.n).slice(0, 8).map((x) => x.e);
  }, [vue, filtre, modsIndex, appareilsIndex, expertsIndex, personasIndex]);
  useEffect(() => setCurseur(0), [filtre]);
  const sauter = (section: string, ancre: string) => {
    setChoisie(section);
    setExpertOuvert("");
    setPersonaOuvert("");
    setMenu(false);
    setRecherche("");
    if (!integre) window.location.hash = section;
    setVise({ ancre });
    // La fiche d'un appareil arrive après sa lecture au Core : on laisse à la page le temps de l'afficher.
    const viser = (essais: number) => {
      const el = document.getElementById(ancre) || (essais <= 0 ? document.getElementById(section) : null);
      if (!el) { window.setTimeout(() => viser(essais - 1), 100); return; }
      const doux = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      el.scrollIntoView({ block: "center", behavior: doux ? "smooth" : "auto" });
      el.style.transition = "background-color .3s";
      el.style.backgroundColor = `${C.accent}22`;
      window.setTimeout(() => { el.style.backgroundColor = ""; }, 1600);
    };
    window.setTimeout(() => viser(section === APPAREILS ? 15 : 0), 60);
  };
  const groupes = useMemo(() => {
    if (!vue) return [];
    // La rubrique du sens d'Octop d'abord ; Modules et Clés y montent (leurs cartes ne changent pas).
    const pilotage = { id: "pilotage", titre: "Pilotage", entrees: [
      { id: GENERAL, titre: "Général" }, { id: PERSONAS, titre: "Personas" }, { id: EXPERTS, titre: "Experts" }, { id: EQUIPES, titre: "Équipes" },
      { id: CONNEXIONS, titre: "Connexions" }, { id: AUTOMATISATIONS, titre: "Automatisations" }, { id: CONNAISSANCES, titre: "Connaissances" }, { id: MODULES, titre: "Modules" },
      { id: GREFFONS, titre: "Greffons" },
      { id: FOYER, titre: "Foyer" }, { id: CLES, titre: "Clés et jetons" },
    ] };
    return [pilotage, ...vue.groupes.map((g) => ({
      ...g,
      entrees: [
        ...vue.sections.filter((s) => s.groupe === g.id).map((s) => ({ id: s.id, titre: s.titre, note: `${s.reglages.length} réglage${s.reglages.length > 1 ? "s" : ""}` })),
        ...(g.id === "avance" ? [{ id: MODIFIES, titre: "Réglages modifiés" }, { id: DIAGNOSTIC, titre: "Diagnostic" }, { id: INFOS, titre: "Infos" }] : []),
      ],
    }))];
  }, [vue]);

  const champRecherche = (
          <div style={{ position: "relative" }}>
            <input style={{ ...champ, width: "100%" }} placeholder="Rechercher" value={recherche} aria-label="Rechercher un réglage"
              onKeyDown={(e) => {
                if (e.key === "Escape" && recherche) { e.preventDefault(); e.stopPropagation(); setRecherche(""); return; } // Échap vide d'abord
                if (e.key === "ArrowDown") { e.preventDefault(); setCurseur((c) => Math.min(c + 1, resultats.length - 1)); return; }
                if (e.key === "ArrowUp") { e.preventDefault(); setCurseur((c) => Math.max(c - 1, 0)); return; }
                if (e.key === "Enter") { e.preventDefault(); const r = resultats[curseur]; if (r) sauter(r.section, r.ancre); }
              }}
              onChange={(e) => setRecherche(e.target.value)} />
            {resultats.length > 0 && (
              <div role="listbox" style={{ position: "absolute", left: 0, right: 0, top: "100%", zIndex: 5, marginTop: 4, background: "#06101e",
                border: `1px solid ${C.accent}55`, boxShadow: "0 8px 24px rgba(0,0,0,.5)" }}>
                {resultats.map((r, i) => (
                  <div key={r.ancre} role="option" aria-selected={i === curseur} onMouseEnter={() => setCurseur(i)}
                    onMouseDown={(e) => { e.preventDefault(); sauter(r.section, r.ancre); }}
                    style={{ padding: "6px 10px", cursor: "pointer", background: i === curseur ? `${C.accent}1c` : "transparent" }}>
                    <div style={{ fontSize: 13, color: i === curseur ? C.accent : C.texte }}>{r.titre}</div>
                    <div style={{ fontSize: 10.5, color: C.aide, fontFamily: MONO }}>{r.ou}</div>
                  </div>))}
              </div>)}
          </div>
  );
  const contenu = <>
          {panne && <div style={{ color: C.rouge, marginBottom: 16 }}>Le Core ne répond pas (127.0.0.1:8772) : Jarvis est-il démarré ?</div>}
          {!vue && !panne && <div style={{ color: C.aide }}>Chargement…</div>}
          {vue && (filtre ? (
            <>
              {vue.sections.map((s) => <CarteSection key={s.id} s={s} filtre={filtre} onSauve={charger} />)}
              <CarteModules filtre={filtre} />
              <CarteCles secrets={vue.secrets} filtre={filtre} onSauve={charger} />
            </>
          ) : choisie === ACCUEIL ? (
            <Accueil vue={vue} aller={(id) => { setChoisie(id); if (!integre) window.location.hash = id; }} />
          ) : choisie === GENERAL ? (
            <CarteGeneral vue={vue} onSauve={charger} />
          ) : choisie === PERSONAS ? (
            <CartePersonas ouvert={personaOuvert} setOuvert={setPersonaOuvert} programmer={programmer} />
          ) : choisie === EXPERTS ? (
            <CarteExperts vue={vue} onSauve={charger} ouvert={expertOuvert} setOuvert={setExpertOuvert} programmer={programmer} />
          ) : choisie === EQUIPES ? (
            <CarteEquipes ouvrirExpert={(id) => { setChoisie(EXPERTS); setExpertOuvert(id); if (!integre) window.location.hash = EXPERTS; }} />
          ) : choisie === CONNEXIONS ? (
            <CarteConnexions allerGreffons={() => { setChoisie(GREFFONS); if (!integre) window.location.hash = GREFFONS; }} />
          ) : choisie === AUTOMATISATIONS ? (
            <CarteAutomatisations vue={vue} onSauve={charger} pre={preAuto} onPreLu={preLu} />
          ) : choisie === CONNAISSANCES ? (
            <CarteConnaissances vue={vue} onSauve={charger} />
          ) : choisie === FOYER ? (
            <CarteFoyer />
          ) : choisie === MODULES ? (
            <CarteModules filtre="" />
          ) : choisie === GREFFONS ? (
            <CarteGreffons />
          ) : choisie === CLES ? (
            <CarteCles secrets={vue.secrets} filtre="" onSauve={charger} />
          ) : choisie === DIAGNOSTIC ? (
            <CarteDiagnostic />
          ) : choisie === INFOS ? (
            <CarteInfos vue={vue} />
          ) : choisie === APPAREILS ? (
            <CarteAppareils vue={vue} onSauve={charger} vise={vise} />
          ) : choisie === MODIFIES ? (
            <CarteModifies vue={vue} onSauve={charger} aller={(id) => { setChoisie(id); if (!integre) window.location.hash = id; }} />
          ) : (
            vue.sections.filter((s) => s.id === (choisie || vue.sections[0]?.id)).map((s) => (
              <CarteSection key={s.id} s={s} filtre="" onSauve={charger} />
            ))
          ))}
  </>;
  if (scene) return (
    <ParametresScene groupes={groupes} choisie={choisie} enRoue={enRoue && !filtre} titre={filtre ? "Recherche" : "Tableau de bord"} versRoue={() => { setEnRoue(true); setExpertOuvert(""); setPersonaOuvert(""); setRecherche(""); }}
      choisir={(id) => { setChoisie(id); setExpertOuvert(""); setPersonaOuvert(""); setRecherche(""); }} recherche={champRecherche} orbe={scene.orbe} fermer={scene.fermer}>{contenu}</ParametresScene>);

  const page = (
    <div className={tel ? "param-tel" : undefined}
      style={{ ...(integre ? { height: "100%" } : { minHeight: "100vh" }), background: integre ? "transparent" : "#03060d", color: C.texte, fontFamily: "system-ui, sans-serif" }}>
      {/* Téléphone : dans chaque ligne, les commandes passent sous le libellé et prennent la largeur ; rien ne dépasse. */}
      {tel && <style>{`
        .param-tel .ligne-reglage > div > div:last-child { flex: 1 1 100%; flex-shrink: 1; flex-wrap: wrap; min-width: 0; }
        .param-tel .ligne-reglage input:not([type]), .param-tel .ligne-reglage input[type=text],
        .param-tel .ligne-reglage input[type=password], .param-tel .ligne-reglage select { flex: 1 1 150px; width: auto !important; min-width: 0; }
        .param-tel .ligne-reglage input[type=range] { flex: 1 1 120px; width: auto !important; min-width: 0; }
        .param-tel section { overflow-wrap: anywhere; }
      `}</style>}
      <div style={{ display: "flex", maxWidth: 1180, margin: "0 auto", ...(integre ? { height: "100%" } : {}) }}>
        <nav style={{ width: tel ? "100%" : 230, flexShrink: 0, padding: "18px 16px", borderRight: tel ? "none" : `1px solid ${C.accent}1f`,
          display: tel && !menu ? "none" : undefined,
          ...(integre ? { overflowY: "auto" as const } : { position: "sticky" as const, top: 0, alignSelf: "flex-start" }) }}>
          {!integre && <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: ".22em", color: C.accent, marginBottom: 14 }}>PARAMÈTRES</div>}
          {champRecherche}
          <div onClick={() => { setChoisie(ACCUEIL); setRecherche(""); setMenu(false); if (!integre) window.location.hash = ACCUEIL; }}
            style={{ marginTop: 14, padding: "6px 10px", fontSize: 13.5, cursor: "pointer",
              borderLeft: `2px solid ${choisie === ACCUEIL && !filtre ? C.accent : "transparent"}`,
              background: choisie === ACCUEIL && !filtre ? `linear-gradient(90deg, ${C.accent}18, transparent)` : "transparent",
              color: choisie === ACCUEIL && !filtre ? C.accent : C.aide }}>Tableau de bord</div>
          {groupes.map((g) => (
            <div key={g.id} style={{ marginTop: 18 }}>
              <div style={{ fontSize: 10, fontFamily: MONO, textTransform: "uppercase", letterSpacing: ".2em", color: `${C.accent}99`, marginBottom: 6 }}>{g.titre}</div>
              {g.entrees.map((e) => (
                <div key={e.id} onClick={() => { setChoisie(e.id); setExpertOuvert(""); setPersonaOuvert(""); setRecherche(""); setMenu(false); if (!integre) window.location.hash = e.id; }}
                  style={{ padding: "5px 10px", fontSize: 13.5, cursor: "pointer",
                    borderLeft: `2px solid ${choisie === e.id && !filtre ? C.accent : "transparent"}`,
                    background: choisie === e.id && !filtre ? `linear-gradient(90deg, ${C.accent}18, transparent)` : "transparent",
                    color: choisie === e.id && !filtre ? C.accent : C.aide }}>
                  {e.titre}
                </div>
              ))}
            </div>
          ))}
        </nav>
        <main ref={zone} onScroll={integre ? annoncer : undefined} style={{ flex: 1, minWidth: 0, padding: tel ? "12px 10px" : "18px 18px", display: tel && menu ? "none" : undefined,
          ...(integre ? { overflowY: "auto" as const } : {}) }}>
          {tel && <div style={{ marginBottom: 12 }}><Bouton discret onClick={() => setMenu(true)}>‹ Menu</Bouton></div>}
          {contenu}
        </main>
      </div>
    </div>
  );
  return page;
}
