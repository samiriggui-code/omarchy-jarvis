"""Jarvis sur le téléphone du propriétaire, par le réseau privé Headscale (14/10, cahier des charges §5.2).

Le téléphone joint le Core sur son adresse Tailscale, port de l'ingest (8766) :

  GET  /v1/telephone              → la page de conversation (une page HTML, sans dépendance)
  POST /v1/telephone/dire {texte} → un tour de parole ; la réponse revient en TEXTE, rien n'est dit à la maison
  GET  /v1/telephone/maison.json, /camera/<id>.jpg, /affiche/<n>.jpg → l'onglet « Maison », en lecture
       (`telephone_maison.py`) ; refusés si `Sec-Fetch-Site` dit qu'une autre page les demande

Qui peut entrer : seulement un appareil du réseau privé dont le nom figure dans `JARVIS_TELEPHONE_APPAREILS`
(« iphone-samir » par défaut). L'appareil est identifié par Tailscale lui-même (`tailscale whois` sur l'adresse de la
connexion, authentifiée par WireGuard) : pas de mot de passe à taper, rien à retenir sur le téléphone. Une connexion
du réseau local ou d'Internet n'a pas d'adresse Tailscale et reste refusée ; Tailscale jette de lui-même un paquet en
100.64.0.0/10 qui n'arrive pas par son interface.

Ce qu'un tour du téléphone peut faire : tout ce que permet une phrase TAPÉE par le propriétaire, accord compris (un
« oui » tapé sur le téléphone vaut l'accord d'`owner_gate` pour l'action demandée juste avant). Ce qu'il ne peut PAS
faire : une action critique (§5.3). Chaque tour est signalé à `critique.signaler_distant`, donc « impossible à
distance » jusqu'à la prochaine phrase dite sur place.

Boutons ntfy : `lien_page(dire="oui")` donne l'adresse de la page qui envoie aussitôt « oui » (bouton « Oui » d'une
notification) ; `lien_page()` l'ouvre simplement (toucher une notification ouvre Jarvis). `?dire=` n'accepte que
« oui » ou « non », avec un jeton à usage unique émis avec la notification (24 h, perdu au redémarrage du Core) : un
lien recopié, rejoué ou fabriqué n'envoie rien. Un bouton peut être lié à UNE demande de la file d'accords
(`lien_page("oui", demande="acc-…")`, `brain/accords.py`) : la réponse tranche cette demande-là, avant même le tour de
parole ; si un autre canal l'a déjà tranchée, rien n'est envoyé et la page le dit.

Requêtes d'un autre site : `POST /v1/telephone/dire` exige `Content-Type: application/json` et refuse une requête dont
l'en-tête `Origin` n'est pas la page elle-même ou dont `Sec-Fetch-Site` n'est pas `same-origin` (une page web ouverte
sur le téléphone ne peut pas parler à Jarvis à sa place).

Réglages (core/.env) :
  JARVIS_TELEPHONE=0             coupe l'accès (ouvert par défaut aux seuls appareils autorisés)
  JARVIS_TELEPHONE_APPAREILS     noms Tailscale autorisés, séparés par des virgules (défaut : iphone-samir)
  JARVIS_TELEPHONE_URL           adresse de la page vue du téléphone (défaut : http://<IP Tailscale>:8766/v1/telephone)
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import subprocess
import time
from typing import Any, Awaitable, Callable, Mapping
from urllib.parse import parse_qs, quote

logger = logging.getLogger("jarvis.telephone")

MAX_TEXTE = 2000
ATTENTE_S = 110.0                       # au-delà, la réponse partira par ntfy
_whois: dict[str, tuple[float, str | None]] = {}
REPONSES_BOUTON = ("oui", "non")
JETON_TTL_S = 24 * 3600
_jetons: dict[str, tuple[str, float]] = {}   # jeton → (réponse « oui »/« non », expiration) ; usage unique
_jeton_demande: dict[str, str] = {}          # jeton → identifiant de la demande d'accord qu'il tranche (accords.py)

# (texte) → réponse ; branché par desktop_core sur le DesktopAgent
Tour = Callable[[str], Awaitable[str]]


def actif() -> bool:
    return os.environ.get("JARVIS_TELEPHONE", "1").strip() != "0"


def appareils() -> set[str]:
    brut = os.environ.get("JARVIS_TELEPHONE_APPAREILS", "iphone-samir")
    return {a.strip().lower() for a in brut.split(",") if a.strip()}


def _tailscale(*args: str) -> str:
    try:
        r = subprocess.run(["tailscale", *args], capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def appareil(ip: str) -> str | None:
    """Nom Tailscale de l'appareil derrière cette adresse s'il est autorisé, sinon None (mis en cache 60 s)."""
    ip = (ip or "").removeprefix("::ffff:")
    if not ip.startswith("100.") and not ip.startswith("fd7a:115c:a1e0:"):
        return None
    vu = _whois.get(ip)
    if vu and time.monotonic() - vu[0] < 60:
        return vu[1]
    nom = None
    try:
        info = json.loads(_tailscale("whois", "--json", ip) or "{}")
        brut = str((info.get("Node") or {}).get("ComputedName") or (info.get("Node") or {}).get("Name") or "")
        candidat = brut.split(".")[0].lower()
        nom = candidat if candidat in appareils() else None
    except ValueError:
        nom = None
    _whois[ip] = (time.monotonic(), nom)
    return nom


def url_page() -> str:
    if url := os.environ.get("JARVIS_TELEPHONE_URL", "").strip():
        return url.rstrip("/")
    ip = (_tailscale("ip", "-4").split() or [""])[0]
    if not ip:
        return ""
    port = os.environ.get("JARVIS_SALON_INGEST_PORT", "8766")
    return f"http://{ip}:{port}/v1/telephone"


def lien_page(dire: str = "", demande: str = "") -> str:
    """Adresse de la page sur le téléphone ; `dire` (« oui » ou « non » seulement) : la réponse envoyée dès l'ouverture
    (bouton d'une notification), avec un jeton à usage unique émis ici. `demande` : la demande d'accord qu'il tranche."""
    base = url_page()
    if not base or not actif():
        return ""
    if not dire:
        return base
    if dire not in REPONSES_BOUTON:
        raise ValueError("un bouton ne peut répondre que « oui » ou « non »")
    maintenant = time.time()
    for j in [j for j, (_, fin) in _jetons.items() if fin < maintenant]:
        _jetons.pop(j, None)
        _jeton_demande.pop(j, None)
    while len(_jetons) >= 200:                       # garde-fou : les plus anciens partent
        _jeton_demande.pop(j := next(iter(_jetons)), None)
        _jetons.pop(j)
    jeton = secrets.token_urlsafe(18)
    _jetons[jeton] = (dire, maintenant + JETON_TTL_S)
    if demande:
        _jeton_demande[jeton] = demande
    return f"{base}?dire={quote(dire)}&j={quote(jeton)}"


def _jeton_valide(dire: str, jeton: str, *, consommer: bool) -> bool:
    vu = _jetons.get(jeton or "")
    if vu is None or vu[0] != dire or dire not in REPONSES_BOUTON or vu[1] < time.time():
        return False
    if consommer:
        _jetons.pop(jeton, None)
    return True


def _meme_site(entetes: Mapping[str, str]) -> str | None:
    """None si la requête vient bien de la page ; sinon la raison du refus."""
    site = (entetes.get("Sec-Fetch-Site") or "").strip().lower()
    if site and site != "same-origin":
        return f"requête d'un autre site refusée (Sec-Fetch-Site: {site})"
    origine = (entetes.get("Origin") or "").strip()
    hote = (entetes.get("Host") or "").strip()
    if origine and origine not in (f"http://{hote}", f"https://{hote}"):
        return "requête d'un autre site refusée (Origin)"
    return None


async def traiter(methode: str, chemin: str, ip: str, data: dict[str, Any], tour: Tour | None, *,
                  requete: str = "", entetes: Mapping[str, str] | None = None) -> tuple[int, str, bytes]:
    """→ (code HTTP, type de contenu, corps). `requete` : la chaîne après « ? » ; `entetes` : ceux de la requête."""
    entetes = entetes or {}
    def js(code: int, d: dict[str, Any]) -> tuple[int, str, bytes]:
        return code, "application/json", json.dumps(d, ensure_ascii=False).encode()

    if not actif():
        return js(403, {"ok": False, "error": "accès du téléphone coupé (JARVIS_TELEPHONE=0)"})
    nom = appareil(ip)
    if nom is None:
        logger.info("téléphone · refusé · %s", ip)
        return js(403, {"ok": False, "error": "appareil non autorisé"})
    chemin = chemin.rstrip("/")
    if chemin == "/v1/telephone" and methode == "GET":
        q = parse_qs(requete)
        auto: dict[str, str] | None = None
        if "dire" in q or "j" in q:
            dire, jeton = (q.get("dire") or [""])[0], (q.get("j") or [""])[0]
            auto = ({"texte": dire, "jeton": jeton} if _jeton_valide(dire, jeton, consommer=False)
                    else {"erreur": "Ce bouton a expiré ou a déjà servi : rien n'a été envoyé. Écris ta réponse ici."})
        brut = json.dumps(auto, ensure_ascii=False).replace("<", "\\u003c")
        return 200, "text/html; charset=utf-8", PAGE.replace("/*AUTO*/null", brut).encode()
    if chemin.startswith(("/v1/telephone/maison", "/v1/telephone/camera/", "/v1/telephone/affiche/")):
        if methode != "GET":
            return js(405, {"ok": False, "error": "GET requis"})
        site = (entetes.get("Sec-Fetch-Site") or "").strip().lower()
        if site and site not in ("same-origin", "none"):
            return js(403, {"ok": False, "error": f"requête d'un autre site refusée (Sec-Fetch-Site: {site})"})
        from jarvis_core.modules.satellites.android import telephone_maison as M

        if chemin == "/v1/telephone/maison.json":
            return js(200, {"ok": True, **await M.etat()})
        ident = chemin.rsplit("/", 1)[1].removesuffix(".jpg")
        img = await (M.camera(ident) if "/camera/" in chemin else M.affiche(ident))
        if not img:
            return js(404, {"ok": False, "error": "image indisponible"})
        return 200, "image/jpeg", img
    if chemin == "/v1/telephone/dire" and methode == "POST":
        ctype = (entetes.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return js(415, {"ok": False, "error": "Content-Type: application/json requis"})
        if refus := _meme_site(entetes):
            logger.info("téléphone · %s · %s", nom, refus)
            return js(403, {"ok": False, "error": refus})
        texte = " ".join(str(data.get("texte") or "").split())
        if not texte or len(texte) > MAX_TEXTE:
            return js(422, {"ok": False, "error": f"texte requis (1 à {MAX_TEXTE} caractères)"})
        jeton = str(data.get("jeton") or "")
        if "jeton" in data and not _jeton_valide(texte, jeton, consommer=True):
            return js(403, {"ok": False, "error": "bouton expiré ou déjà utilisé : rien n'a été envoyé"})
        if "jeton" in data and (ident := _jeton_demande.pop(jeton, "")):
            from jarvis_core.brain import accords

            tranche, explication = accords.trancher(ident, texte == "oui", "ntfy")
            logger.info("téléphone · %s · bouton « %s » · %s", nom, texte, explication[:80])
            if not tranche:                          # déjà tranchée ailleurs, expirée, ou critique : aucun tour de parole
                return js(200, {"ok": True, "reponse": explication[:1].upper() + explication[1:] + "."})
        if tour is None:
            return js(503, {"ok": False, "error": "Jarvis démarre, réessaie dans un instant"})
        logger.info("téléphone · %s · « %s »", nom, texte[:80])
        # Chaîne unique des canaux (étape 8c). L'origine est fixée par le tour du téléphone lui-même (entree=False),
        # après son contrôle « je suis occupé » : un refus pour cause d'occupation ne touche pas au tour de la maison.
        from jarvis_core import canaux

        reponse = (await canaux.recevoir(canaux.adaptateurs.telephone(texte, nom), tour, entree=False)).texte
        return js(200, {"ok": True, "reponse": reponse})
    return js(404, {"ok": False, "error": "not found"})


PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Jarvis">
<title>Jarvis</title>
<style>
:root{--bg:#0b1016;--panneau:#121a23;--texte:#e6edf3;--doux:#8b98a5;--jarvis:#16324a;--moi:#1f6feb;--bord:#22303d}
@media (prefers-color-scheme: light){:root{--bg:#f4f6f8;--panneau:#fff;--texte:#1b232c;--doux:#5b6875;--jarvis:#e3edf7;--moi:#1f6feb;--bord:#d5dde5}}
*{box-sizing:border-box}html,body{margin:0;height:100%;background:var(--bg);color:var(--texte);
font:16px/1.4 -apple-system,system-ui,sans-serif}
body{display:flex;flex-direction:column;height:100dvh}
header{padding:calc(env(safe-area-inset-top) + 10px) 16px 10px;border-bottom:1px solid var(--bord);display:flex;gap:8px;align-items:center}
header b{font-size:18px}header span{color:var(--doux);font-size:13px}
@media (max-width:600px){header span{display:none}}
#fil{flex:1;overflow-y:auto;padding:12px 16px;display:flex;flex-direction:column;gap:8px}
.m{max-width:85%;padding:9px 12px;border-radius:14px;white-space:pre-wrap;word-wrap:break-word}
.j{background:var(--jarvis);align-self:flex-start;border-bottom-left-radius:4px}
.u{background:var(--moi);color:#fff;align-self:flex-end;border-bottom-right-radius:4px}
.e{color:var(--doux);font-size:13px;align-self:center}
form{display:flex;gap:8px;padding:8px 12px calc(env(safe-area-inset-bottom) + 8px);border-top:1px solid var(--bord);background:var(--panneau)}
textarea{flex:1;resize:none;border:1px solid var(--bord);border-radius:18px;padding:9px 14px;font:inherit;
background:var(--bg);color:var(--texte);max-height:120px}
button{border:0;border-radius:18px;padding:0 16px;font:inherit;font-weight:600;background:var(--moi);color:#fff}
button:disabled{opacity:.5}
.r{display:flex;gap:8px;padding:0 12px 6px}.r button{flex:1;padding:8px;background:var(--jarvis);color:var(--texte)}
nav{display:flex;margin-left:auto;gap:4px}nav button{padding:6px 12px;background:transparent;color:var(--doux);border:1px solid var(--bord)}
nav button.on{background:var(--moi);color:#fff;border-color:var(--moi)}
#maison{flex:1;overflow-y:auto;padding:12px 16px;display:none}
.carte{background:var(--panneau);border:1px solid var(--bord);border-radius:14px;padding:12px;margin-bottom:12px}
.carte h3{margin:0 0 8px;font-size:15px}.l{display:flex;justify-content:space-between;gap:8px;padding:3px 0;font-size:14px}
.l span:last-child{color:var(--doux);text-align:right}.ok:before{content:"● ";color:#2ea043}.ko:before{content:"● ";color:#f85149}
.cams{display:grid;grid-template-columns:1fr 1fr;gap:8px}.cams figure{margin:0}.cams img{width:100%;border-radius:10px;background:#000;aspect-ratio:16/9;object-fit:cover}
.cams figcaption{font-size:12px;color:var(--doux)}.cams img.grand{grid-column:1/-1}
.plex{display:flex;gap:10px;align-items:center;padding:4px 0}.plex img{width:48px;border-radius:6px}
h2.v{font-size:15px;margin:16px 2px 8px;color:var(--doux);font-weight:600}h2.v:first-child{margin-top:4px}
.b{height:6px;background:var(--bord);border-radius:3px;margin:2px 0 8px;overflow:hidden}.b i{display:block;height:100%;background:#2ea043}
html,body{max-width:100%;overflow-x:hidden}.l span{min-width:0;overflow-wrap:anywhere}
body.vm #fil,body.vm .r,body.vm form{display:none}body.vm #maison{display:block}
</style></head><body>
<header><b>Jarvis</b><span id="etat">par le réseau privé</span>
<nav><button type="button" id="o1" class="on">Parler</button><button type="button" id="o2">Maison</button></nav></header>
<div id="maison"><div class="m e">Chargement…</div></div>
<div id="fil"><div class="m e">Ce que tu écris ici reste entre toi et Jarvis : il répond par écrit, sans parler à la maison.
Les actions critiques (portes, alarme, réseau…) restent impossibles à distance.</div></div>
<div class="r"><button type="button" data-dire="oui">Oui</button><button type="button" data-dire="non">Non</button></div>
<form id="f"><textarea id="t" rows="1" placeholder="Écris à Jarvis…" enterkeyhint="send"></textarea><button id="b">Envoyer</button></form>
<script>
const fil=document.getElementById('fil'),t=document.getElementById('t'),b=document.getElementById('b'),etat=document.getElementById('etat');
function bulle(c,x){const d=document.createElement('div');d.className='m '+c;d.textContent=x;fil.appendChild(d);fil.scrollTop=fil.scrollHeight;return d}
try{(JSON.parse(localStorage.getItem('fil')||'[]')).slice(-30).forEach(([c,x])=>bulle(c,x))}catch(e){}
function garder(c,x){try{const l=JSON.parse(localStorage.getItem('fil')||'[]');l.push([c,x]);localStorage.setItem('fil',JSON.stringify(l.slice(-30)))}catch(e){}}
let occupe=false;
async function envoyer(x,jeton){x=(x||'').trim();if(!x||occupe)return;occupe=true;b.disabled=true;
 bulle('u',x);garder('u',x);t.value='';etat.textContent='Jarvis réfléchit…';
 try{const r=await fetch('/v1/telephone/dire',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(jeton?{texte:x,jeton:jeton}:{texte:x})});
  const d=await r.json();const rep=d.ok?d.reponse:('Erreur : '+(d.error||r.status));bulle(d.ok?'j':'e',rep);if(d.ok)garder('j',rep)}
 catch(e){bulle('e','Jarvis ne répond pas. Tailscale est-il connecté ?')}
 occupe=false;b.disabled=false;etat.textContent='par le réseau privé'}
document.getElementById('f').addEventListener('submit',e=>{e.preventDefault();envoyer(t.value)});
t.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();envoyer(t.value)}});
document.querySelectorAll('[data-dire]').forEach(x=>x.addEventListener('click',()=>envoyer(x.dataset.dire)));
// ── onglet Maison : lecture seule, rafraîchi toutes les 30 s (caméras toutes les 10 s) tant qu'il est ouvert ──
const M=document.getElementById('maison');let minuterie=null,mcam=null;
function esc(x){return String(x??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function ligne(a,b,ok){return `<div class="l"><span class="${ok===undefined?'':(ok?'ok':'ko')}">${esc(a)}</span><span>${esc(b)}</span></div>`}
function carte(t,h){return `<div class="carte"><h3>${esc(t)}</h3>${h}</div>`}
const APPS={'com.netflix.ninja':'Netflix','com.google.android.youtube.tv':'YouTube','com.disney.disneyplus':'Disney+',
 'com.amazon.amazonvideo.livingroom':'Prime Video','com.plexapp.android':'Plex','com.canal.android.canal':'Canal+','fr.freebox.tv':'Free TV'};
function tele(v){if(!v.allumee)return 'éteinte';if(v.titre)return v.titre;if(v.app)return APPS[v.app]||v.app;
 return (v.etat==='off'||v.etat==='standby')?'allumée, en veille':(v.etat&&v.etat!=='on'?v.etat:'allumée')}
function ko(x){const n=parseFloat(x);return isNaN(n)?'?':(n>=1000?(n/1000).toFixed(1)+' Mo/s':Math.round(n)+' ko/s')}
function erreur(x){return x&&x.erreur?ligne('Source',x.erreur,false):''}
function evts(l){return (l||[]).map(e=>ligne(e.heure+' · '+e.texte,'',e.alerte?false:undefined)).join('')}
function barre(lab,v,max){const p=Math.min(100,Math.round(100*v/Math.max(1,max)));return `<div class="l"><span>${esc(lab)}</span><span>${Math.floor(v/60)} h ${String(v%60).padStart(2,'0')}</span></div><div class="b"><i style="width:${p}%;background:${p>=100?'#f85149':'#1f6feb'}"></i></div>`}
function volet(t,h){return `<h2 class="v">${t}</h2>${h}`}
async function maison(){try{const d=await (await fetch('/v1/telephone/maison.json')).json();if(!d.ok)throw 0;let h='';const V=d.volets||{},m=d.maison||{};
 // 🚨 Alertes : le ProDesk et ce qui a sonné aujourd'hui
 let a='';const pd=d.prodesk||{};if(!pd.erreur){a+=ligne('ProDesk',`${pd.temperature??'?'} °C · mémoire libre ${pd.memoire_libre??'?'} %`,(pd.temperature??0)<90);
  Object.entries(pd.disques||{}).forEach(([k,v])=>a+=ligne('Disque '+k,v+' %',v<90));
  const arr=Object.entries(pd.services||{}).filter(([k,v])=>!v).map(([k])=>k);a+=ligne('Services',arr.length?'arrêtés : '+arr.join(', '):'tous actifs',!arr.length)}else a+=erreur(pd);
 a+=(V.alertes&&V.alertes.length)?evts(V.alertes):ligne("Aujourd'hui",'rien à signaler');
 h+=volet('🚨 Alertes',carte('ProDesk et alertes du jour',a));
 // 👧 Famille : les iPads face à la limite
 let f='';const ip=d.ipads&&!d.ipads.erreur?d.ipads:{};Object.entries(ip).forEach(([n,v])=>f+=barre(n,v,d.ipad_limite||300));
 if(!f)f=ligne('iPads',d.ipads&&d.ipads.erreur?d.ipads.erreur:'aucun');f+=evts(V.famille);
 h+=volet('👧 Famille',carte(`Temps d'écran aujourd'hui (limite ${Math.floor((d.ipad_limite||300)/60)} h)`,f));
 // 🏠 Maison : caméras, télé, Freebox, appareils
 let mh='';
 if(d.cameras_masquees)mh+=carte('Caméras',ligne('Masquées','mode tournage ou caméra coupée'));
 else if(d.cameras.length)mh+=carte('Caméras','<div class="cams">'+d.cameras.map(c=>`<figure><img data-cam="${esc(c.id)}" alt=""><figcaption>${esc(c.nom)}</figcaption></figure>`).join('')+'</div>');
 const p=Array.isArray(d.plex)?d.plex:[];let t=p.map(s=>`<div class="plex">${s.affiche?`<img src="/v1/telephone/affiche/${esc(s.affiche)}.jpg" alt="">`:''}<div><b>${esc(s.titre)}</b><br><small>${esc(s.lecteur)}${s.qui?' · '+esc(s.qui):''} · ${esc(s.etat)}${s.progression!=null?' · '+s.progression+' %':''}</small></div></div>`).join('');
 (m.tvs||[]).forEach(v=>{t+=ligne(v.nom,tele(v),!!v.allumee)});mh+=carte('Télé',(t||ligne('Rien ne joue',''))+erreur(d.plex)+erreur(m));
 const fb=m.freebox;if(fb)mh+=carte('Freebox et Internet',ligne('Internet',fb.internet?'connecté':'COUPÉ',!!fb.internet)+ligne('Trafic en ce moment',`↓ ${ko(fb.debit_down)} · ↑ ${ko(fb.debit_up)}`)+(fb.appels_manques&&fb.appels_manques!=='0'?ligne('Appels manqués',fb.appels_manques):''));
 let ap='';const pi=d.pi||{};ap+=pi.erreur?ligne('Pi du salon',pi.erreur,false):ligne('Pi du salon',pi.en_ligne?`en ligne · caméra ${esc(pi.camera??'?')}`:'hors ligne',!!pi.en_ligne);
 (m.appareils||[]).forEach(x=>ap+=ligne(x.nom,x.en_ligne?'en ligne':'hors ligne',!!x.en_ligne));ap+=evts(V.maison);mh+=carte('Appareils',ap);
 h+=volet('🏠 Maison',mh);
 // 🛠 Projets : avancement, production, sites
 let pr='';(Array.isArray(d.projets)?d.projets:[]).forEach(x=>{pr+=`<div class="l"><span>${esc(x.projet)}${x.agents?' · '+x.agents+' agent(s)':''}</span><span>${x.integres}/${x.total} lots</span></div><div class="b"><i style="width:${Math.round(100*x.integres/Math.max(1,x.total))}%"></i></div>`});
 const v=d.vps||{};pr+=v.erreur?ligne('VPS',v.erreur,false):ligne('VPS (ntfy, Headscale)',`${v.ntfy?'ok':'KO'} · ${v.headscale?'ok':'KO'}`,v.ntfy&&v.headscale);
 (Array.isArray(d.sites)?d.sites:[]).forEach(x=>pr+=ligne(x.nom,x.en_ligne?'en ligne':'injoignable',!!x.en_ligne));pr+=evts(V.projets);
 h+=volet('🛠 Projets',carte('Projets, production, sites',pr));
 h+=`<div class="m e">Mis à jour à ${esc(d.heure)}. Lecture seule : pour agir, demande à Jarvis.</div>`;M.innerHTML=h;images();
 M.querySelectorAll('[data-cam]').forEach(i=>i.addEventListener('click',()=>i.classList.toggle('grand')))}
 catch(e){M.innerHTML='<div class="m e">Maison injoignable. Tailscale est-il connecté ?</div>'}}
function images(){M.querySelectorAll('[data-cam]').forEach(i=>{i.onerror=()=>{i.alt='image indisponible'};i.src='/v1/telephone/camera/'+encodeURIComponent(i.dataset.cam)+'.jpg?t='+Date.now()})}
function onglet(x){document.body.classList.toggle('vm',x);document.getElementById('o1').classList.toggle('on',!x);document.getElementById('o2').classList.toggle('on',x);
 clearInterval(minuterie);clearInterval(mcam);if(x){maison();minuterie=setInterval(maison,30000);mcam=setInterval(images,10000)}}
document.getElementById('o1').addEventListener('click',()=>onglet(false));document.getElementById('o2').addEventListener('click',()=>onglet(true));
const AUTO=/*AUTO*/null;
if(location.search)history.replaceState(null,'',location.pathname);
if(AUTO&&AUTO.erreur)bulle('e',AUTO.erreur);else if(AUTO)envoyer(AUTO.texte,AUTO.jeton);
</script></body></html>
"""

__all__ = ["actif", "appareil", "lien_page", "traiter", "url_page"]
