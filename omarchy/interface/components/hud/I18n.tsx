"use client";
/* Traduction de l'interface : quand Jarvis parle anglais (relais /lang), tout le texte affiché passe en anglais.
 * Dictionnaire exact (public/i18n-en.json, insensible à la casse) + motifs pour les textes avec chiffres.
 * Le DOM est traduit en place (nœuds de texte et attributs title / alt / placeholder / aria-label) ; les originaux
 * français sont gardés pour revenir en arrière. Les textes rédigés par Jarvis en anglais ne sont pas touchés. */
import { useEffect } from "react";
import { L } from "@/lib/locale";
import { lireRelais } from "@/lib/api";

const ATTRS = ["title", "alt", "placeholder", "aria-label"];

const PATTERNS: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^(\d+) objets? encadrés?$/i, (m) => `${m[1]} framed object${+m[1] > 1 ? "s" : ""}`],
  [/^(\d+) objets?$/i, (m) => `${m[1]} object${+m[1] > 1 ? "s" : ""}`],
  [/^(\d+) vidéos et images$/i, (m) => `${m[1]} videos and images`],
  [/^(\d+) saisons?$/i, (m) => `${m[1]} season${+m[1] > 1 ? "s" : ""}`],
  [/^· (\d+) saisons?$/i, (m) => `· ${m[1]} season${+m[1] > 1 ? "s" : ""}`],
  [/^(\d+) ouvertes?$/i, (m) => `${m[1]} open`],
  [/^· (\d+) ouvertes?$/i, (m) => `· ${m[1]} open`],
  [/^(\d+) étapes?$/i, (m) => `${m[1]} step${+m[1] > 1 ? "s" : ""}`],
  [/^(\d+) fichiers? versionnés?$/i, (m) => `${m[1]} versioned file${+m[1] > 1 ? "s" : ""}`],
  [/^(\d+) diagrammes?(.*)$/i, (m) => `${m[1]} diagram${+m[1] > 1 ? "s" : ""}${m[2].replace(" · d'autres en construction", " · more being built")}`],
  [/^(\d+) éléments?$/i, (m) => `${m[1]} item${+m[1] > 1 ? "s" : ""}`],
  [/^(\d+) fenêtres?$/i, (m) => `${m[1]} window${+m[1] > 1 ? "s" : ""}`],
  [/^(\d+) briques? · (\d+) connexions?$/i, (m) => `${m[1]} components · ${m[2]} connections`],
  [/^(\d+) briques?$/i, (m) => `${m[1]} component${+m[1] > 1 ? "s" : ""}`],
  [/^Diagramme (.+?) — architecture de production$/i, (m) => `${m[1]} diagram — production architecture`],
  [/^Diagramme (.+)$/i, (m) => `${m[1]} diagram`],
  [/^Lancement · (.+)$/i, (m) => `Launch · ${m[1]}`],
  [/^Projet (.+)$/i, (m) => `Project ${m[1]}`],
  [/^Diagramme · (.+)$/i, (m) => `Diagram · ${m[1]}`],
  [/^Architecture · (.+)$/i, (m) => `Architecture · ${m[1]}`],
  [/^Post (.+)$/i, (m) => `Post ${m[1]}`],
  [/^(\d+) h (\d+)$/i, (m) => `${m[1]} h ${m[2]}`],
  [/^il y a (\d+) (min|h|j)$/i, (m) => `${m[1]} ${m[2]} ago`],
  [/^dans (\d+) (min|h|j)$/i, (m) => `in ${m[1]} ${m[2]}`],
  [/^Aujourd'hui$/i, () => "Today"], [/^Demain$/i, () => "Tomorrow"],
];

let dict: Record<string, string> | null = null;
const norm = (s: string) => s.replace(/\s+/g, " ").trim().toLowerCase();
let lookup = new Map<string, string>();
const origText = new WeakMap<Node, string>();
const origAttr = new WeakMap<Element, Record<string, string>>();
let on = false;

function tr(src: string): string | null {
  const t = src.trim();
  if (t.length < 2) return null;
  let en = lookup.get(norm(t));
  if (en === undefined) for (const [re, f] of PATTERNS) { const m = t.match(re); if (m) { en = f(m); break; } }
  if (en === undefined) return null;
  const letters = t.replace(/[^A-Za-zÀ-ÿ]/g, "");
  if (letters.length > 2 && letters === letters.toUpperCase()) en = en.toUpperCase();   // « RÉSEAU » → « NETWORK »
  const lead = src.match(/^\s*/)![0], trail = src.match(/\s*$/)![0];
  return lead + en + trail;
}

function doNode(n: Node) {
  if (n.nodeType === Node.TEXT_NODE) {
    const cur = n.nodeValue || "", o = origText.get(n);
    const base = o !== undefined && tr(o) === cur ? o : cur;          // texte rafraîchi par React : on repart de lui
    const en = tr(base);
    if (en !== null && en !== cur) { origText.set(n, base); n.nodeValue = en; }
    return;
  }
  if (n.nodeType !== Node.ELEMENT_NODE) return;
  const el = n as Element;
  if (/^(SCRIPT|STYLE|IFRAME|CODE|PRE|CANVAS|SVG|VIDEO|AUDIO)$/i.test(el.tagName) || el.closest("[data-no-i18n]")) return;
  for (const a of ATTRS) {
    const v = el.getAttribute(a);
    if (!v) continue;
    const en = tr(v);
    if (en !== null && en !== v) { const m = origAttr.get(el) || {}; m[a] = m[a] ?? v; origAttr.set(el, m); el.setAttribute(a, en); }
  }
  el.childNodes.forEach(doNode);
}

function revert(n: Node) {
  if (n.nodeType === Node.TEXT_NODE) { const o = origText.get(n); if (o !== undefined) { n.nodeValue = o; origText.delete(n); } return; }
  if (n.nodeType !== Node.ELEMENT_NODE) return;
  const el = n as Element, m = origAttr.get(el);
  if (m) { for (const a in m) el.setAttribute(a, m[a]); origAttr.delete(el); }
  el.childNodes.forEach(revert);
}

export default function I18n() {
  useEffect(() => {
    let alive = true, obs: MutationObserver | null = null;
    const start = () => {
      if (on) return;
      on = true;
      doNode(document.body);
      obs = new MutationObserver((muts) => {
        obs?.disconnect();                                              // nos propres changements ne rebouclent pas
        for (const m of muts) {
          if (m.type === "characterData") doNode(m.target);
          else if (m.type === "attributes") doNode(m.target);
          else m.addedNodes.forEach(doNode);
        }
        obs?.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
      });
      obs.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    };
    const stop = () => { if (!on) return; on = false; obs?.disconnect(); obs = null; revert(document.body); };
    const poll = async () => {
      try {
        if (!dict) {
          dict = await (await fetch("/i18n-en.json")).json();
          lookup = new Map(Object.entries(dict!).map(([k, v]) => [norm(k), v]));
        }
        const l = (await (await lireRelais("/lang")).json()).lang;
        if (!alive) return;
        L.fr = l !== "en";
        document.documentElement.lang = l === "en" ? "en" : "fr";
        l === "en" ? start() : stop();
      } catch { /* relais indisponible : on garde l'état courant */ }
    };
    poll();
    const i = setInterval(poll, 2000);
    return () => { alive = false; clearInterval(i); obs?.disconnect(); };
  }, []);
  return null;
}
