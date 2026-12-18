/* Le satellite de la tablette murale (4/11), injecté par le Core en tête de chaque page de l'interface de Jarvis
 * quand elle est servie à une tablette (core/jarvis_core/tablette.py). L'interface est EXACTEMENT celle du bureau ;
 * ce script n'ajoute que ce qui manque hors du PC :
 *   - window.webkit.messageHandlers.jarvis : ce que l'interface confie au PC (say:, ask:, orb…) part au Core ;
 *   - l'appairage (code à quatre chiffres affiché sur le PC), puis le jeton dans un cookie pour les relais ;
 *   - le micro (natif dans l'application Android, sinon le navigateur), envoyé au Core en PCM 16 kHz ;
 *   - la voix de Jarvis, jouée ici quand c'est la tablette qui a parlé, et son niveau pour l'orbe.
 * Tout le traitement (réveil, transcription, cerveau, voix) est sur le Core. */
(function () {
  "use strict";
  if (window.__jarvisSatellite) return;
  window.__jarvisSatellite = true;
  var MEM = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} },
    del: function (k) { try { localStorage.removeItem(k); } catch (e) {} },
  };
  var APP = window.JarvisApp || null;
  // Le même satellite sert la tablette murale et le téléphone (4/11) : seul le nom affiché change.
  var NOM = Math.min(window.innerWidth, window.innerHeight) < 600 ? "téléphone" : "tablette";
  var CE = NOM === "téléphone" ? "Ce téléphone" : "Cette tablette";
  var jeton = MEM.get("jarvis_jeton");
  function cookie(j) {
    document.cookie = "jarvis_jeton=" + (j || "") + "; path=/; secure; samesite=strict; max-age=" + (j ? 31536000 : 0);
  }
  if (jeton) cookie(jeton);                        // AVANT les premières requêtes de l'interface (relais, pont)

  // ── Ce que l'interface confie au PC ──
  var file = [], ws = null, ouvert = false;
  // La fiche de l'appareil (4/11) : Jarvis sait sur quoi tourne chacune de ses interfaces. Le modèle et la version
  // d'Android viennent de l'identité du navigateur (« Android 13; SM-N981B »).
  function fiche() {
    var ua = navigator.userAgent || "", m = ua.match(/Android ([\d.]+);\s*([^;)]+?)(?:\s+Build\/|\)|;)/);
    return { genre: NOM, modele: m ? m[2] : "", systeme: m ? "Android " + m[1] : (navigator.platform || ""),
             ecran: Math.round(screen.width) + "×" + Math.round(screen.height), ratio: window.devicePixelRatio || 1,
             langue: navigator.language || "" };
  }
  // La batterie : envoyée à la connexion et à chaque changement (niveau, en charge).
  function suivreBatterie() {
    if (!navigator.getBattery) return;
    navigator.getBattery().then(function (b) {
      var dire = function () { envoyer({ t: "batterie", niveau: Math.round(b.level * 100), en_charge: !!b.charging }); };
      b.addEventListener("levelchange", dire); b.addEventListener("chargingchange", dire); dire();
    }).catch(function () {});
  }
  // Ce que cet appareil a vraiment, annoncé à Jarvis à chaque connexion (Paramètres › Appareils). Micro et caméra : la
  // liste du système ; vide ou illisible, on ne dit rien plutôt que de les déclarer absents.
  function annoncerCapacites() {
    var caps = { ecran: true, son: !!(window.AudioContext || window.webkitAudioContext), batterie: !!navigator.getBattery,
                 applis: !!(APP && APP.applis) };
    var finir = function () { envoyer({ t: "capacites", caps: caps }); };
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return finir();
    navigator.mediaDevices.enumerateDevices().then(function (liste) {
      if (liste.length) {
        caps.micro = liste.some(function (d) { return d.kind === "audioinput"; });
        caps.camera = liste.some(function (d) { return d.kind === "videoinput"; });
      }
      finir();
    }).catch(finir);
  }
  function envoyer(o) { if (ouvert) ws.send(JSON.stringify(o)); else file.push(o); }
  window.webkit = window.webkit || {};
  window.webkit.messageHandlers = window.webkit.messageHandlers || {};
  window.webkit.messageHandlers.jarvis = { postMessage: function (m) { envoyer({ t: "page", m: String(m) }); } };

  // ── Le voile (appairage, réveil du son) aux couleurs de Jarvis ──
  var voile = null;
  function style() {
    var s = document.createElement("style");
    s.textContent =
      "#jv-voile{position:fixed;top:0;left:0;right:0;bottom:0;z-index:2147483000;display:flex;flex-direction:column;align-items:center;justify-content:center;" +
      "background:radial-gradient(ellipse at 50% 40%,#0d1830,#03060d 62%);color:#e6f3fa;font-family:system-ui,sans-serif;text-align:center;padding:40px}" +
      "#jv-voile h1{margin:0 0 18px;font:400 15px ui-monospace,monospace;letter-spacing:.45em;color:#59ebff}" +
      "#jv-voile p{margin:0 0 26px;max-width:560px;color:rgba(230,243,250,.62);font-size:17px;line-height:1.6}" +
      "#jv-voile button{background:rgba(89,235,255,.1);border:1px solid rgba(89,235,255,.6);color:#59ebff;font:12px ui-monospace,monospace;letter-spacing:.22em;" +
      "text-transform:uppercase;padding:16px 30px;border-radius:2px}" +
      "#jv-code{display:flex;margin-bottom:26px}#jv-code input{width:70px;height:84px;margin:0 7px;text-align:center;font:38px ui-monospace,monospace;" +
      "background:rgba(2,6,14,.85);border:1px solid rgba(89,235,255,.3);color:#e6f3fa;outline:none}" +
      "#jv-voile .jv-coin{position:absolute;width:22px;height:22px;border-color:#59ebff;border-style:solid;opacity:.7}";
    document.head.appendChild(s);
  }
  function montrer(html) {
    if (!voile) {
      style();
      voile = document.createElement("div");
      voile.id = "jv-voile";
      document.body.appendChild(voile);
    }
    voile.innerHTML = '<span class="jv-coin" style="top:16px;left:16px;border-width:2px 0 0 2px"></span>' +
      '<span class="jv-coin" style="top:16px;right:16px;border-width:2px 2px 0 0"></span>' +
      '<span class="jv-coin" style="bottom:16px;left:16px;border-width:0 0 2px 2px"></span>' +
      '<span class="jv-coin" style="bottom:16px;right:16px;border-width:0 2px 2px 0"></span>' + html;
    voile.style.display = "flex";
  }
  function cacher() { if (voile) voile.style.display = "none"; }
  function appairer() {
    montrer('<h1>J.A.R.V.I.S · APPAIRAGE</h1><p>' + CE + ' n’est pas encore connu' + (NOM === "tablette" ? "e" : "") + ' de Jarvis. Un code à quatre chiffres va s’afficher sur l’écran du PC.</p>' +
      '<button id="jv-demander">Demander un code</button>');
    document.getElementById("jv-demander").onclick = function () { envoyer({ t: "appairage", nom: NOM === "téléphone" ? "Téléphone" : "Tablette", genre: NOM }); };
  }
  function saisirCode() {
    montrer('<h1>J.A.R.V.I.S · APPAIRAGE</h1><p>Tapez le code affiché sur l’écran du PC (deux minutes).</p>' +
      '<div id="jv-code"><input inputmode="numeric" maxlength="1"><input inputmode="numeric" maxlength="1"><input inputmode="numeric" maxlength="1"><input inputmode="numeric" maxlength="1"></div>');
    var cases = voile.querySelectorAll("input");
    cases.forEach(function (c, k) {
      c.oninput = function () {
        c.value = c.value.replace(/\D/g, "").slice(0, 1);
        if (c.value && k < 3) cases[k + 1].focus();
        var code = Array.prototype.map.call(cases, function (x) { return x.value; }).join("");
        if (code.length === 4) envoyer({ t: "code", code: code });
      };
    });
    cases[0].focus();
  }

  // ── Le son : micro vers le Core, voix de Jarvis ici ──
  var ctx = null, enLecture = false;
  function contexteAudio() {
    if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume();
    return ctx;
  }
  window.__micro = function (b64) {               // l'application Android remet ici chaque morceau de 80 ms
    if (!ouvert || enLecture) return;
    var s = atob(b64), o = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) o[i] = s.charCodeAt(i);
    ws.send(o.buffer);
  };
  var ATELIER = "class Micro extends AudioWorkletProcessor{constructor(){super();this.r=sampleRate/16000;this.a=0;this.b=new Int16Array(1280);this.n=0}" +
    "process(e){const x=e[0][0];if(!x)return true;for(let i=0;i<x.length;i++){this.a+=1;if(this.a>=this.r){this.a-=this.r;let v=Math.max(-1,Math.min(1,x[i]));" +
    "this.b[this.n++]=v<0?v*32768:v*32767;if(this.n===1280){this.port.postMessage(this.b.buffer,[this.b.buffer]);this.b=new Int16Array(1280);this.n=0}}}return true}}" +
    "registerProcessor('micro',Micro);";
  var microOuvert = false;
  function ouvrirMicro() {
    if (microOuvert) return;
    microOuvert = true;
    if (APP) { APP.micro(true); return; }
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
      .then(function (flux) {
        var c = contexteAudio();
        return c.audioWorklet.addModule(URL.createObjectURL(new Blob([ATELIER], { type: "application/javascript" })))
          .then(function () {
            var n = new AudioWorkletNode(c, "micro");
            n.port.onmessage = function (e) { if (ouvert && !enLecture) ws.send(e.data); };
            c.createMediaStreamSource(flux).connect(n);
          });
      })
      .catch(function () { microOuvert = false; });
  }
  var fileVoix = Promise.resolve();
  function jouer(m) { fileVoix = fileVoix.then(function () { return new Promise(function (fin) { jouerUne(m, fin); }); }); }
  function replique(ev) { envoyer({ t: "replique", event: ev }); }
  function jouerUne(m, termine) {
    enLecture = true;
    var c = contexteAudio();
    var s = atob(m.audio_b64), o = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) o[i] = s.charCodeAt(i);
    var fini = function () {
      setTimeout(function () { enLecture = false; envoyer({ t: "lecture_finie" }); termine(); }, 300);
    };
    c.decodeAudioData(o.buffer).then(function (tampon) {
      var src = c.createBufferSource(), an = c.createAnalyser();
      an.fftSize = 512;
      src.buffer = tampon;
      src.connect(an);
      an.connect(c.destination);
      var d = new Uint8Array(an.fftSize), fin = false, t0 = 0;
      (function niveau(ms) {                        // le niveau de la voix anime l'orbe (comme au bureau)
        if (fin) return;
        if (!t0 || ms - t0 > 60) {
          t0 = ms;
          an.getByteTimeDomainData(d);
          var x = 0;
          for (var k = 0; k < d.length; k++) x = Math.max(x, Math.abs(d[k] - 128));
          envoyer({ t: "niveau", v: Math.min(1, x / 96) });
        }
        requestAnimationFrame(niveau);
      })(0);
      src.onended = function () { fin = true; envoyer({ t: "niveau", v: 0 }); fini(); };
      src.start();
    }).catch(fini);
  }

  // ── Les séquences de la tablette, sur l'écran de démarrage de Jarvis (SystemeScreen, comme au bureau) ──
  var SEQ = null, pret = false, tRetour = null;
  function diffuser(fin) {
    if (!SEQ) return;
    var d = { t: "systeme", mode: SEQ.mode, titre: SEQ.titre, etapes: SEQ.etapes, fin: !!fin };
    window.dispatchEvent(new CustomEvent("jarvis-systeme", { detail: JSON.parse(JSON.stringify(d)) }));
  }
  function sequence(mode, titre, noms) {
    SEQ = { mode: mode, titre: titre, etapes: noms.map(function (n) { return { nom: n, etat: "attente" }; }) };
    diffuser(false);
  }
  function etape(i, etat, detail) {
    if (!SEQ || !SEQ.etapes[i]) return;
    SEQ.etapes[i].etat = etat;
    if (detail) SEQ.etapes[i].detail = detail;
    diffuser(false);
  }
  function finir() {
    if (SEQ) { diffuser(true); SEQ = null; }
    setTimeout(retirerCouverture, 300);           // l'écran de démarrage, opaque, s'efface lui-même ensuite
  }
  // Un fond plein dès la première image : rien de l'interface ne se voit avant ni sous la séquence de démarrage.
  var couverture = null;
  function couvrir() {
    if (couverture || !document.body) return;
    couverture = document.createElement("div");
    couverture.style.cssText = "position:fixed;top:0;left:0;right:0;bottom:0;z-index:999;background:#020409";
    document.body.appendChild(couverture);
  }
  function retirerCouverture() { if (couverture) { couverture.remove(); couverture = null; } }
  function quandEcranPret(fn) {                   // l'écran système écoute : sinon la séquence serait perdue
    if (window.__jarvisSystemePret) { fn(); return; }
    var fait = false, go = function () { if (!fait) { fait = true; fn(); } };
    window.addEventListener("jarvis-systeme-pret", go);
    setTimeout(go, 4000);
  }
  function sequenceDemarrage() {
    sequence("demarrage", "Démarrage de Jarvis · " + NOM,
      ["Liaison avec le Core", "Appairage " + (NOM === "téléphone" ? "du téléphone" : "de la tablette"),
       "Micro " + (NOM === "téléphone" ? "du téléphone" : "de la tablette"), "Haut-parleur",
       "Applications " + (NOM === "téléphone" ? "du téléphone" : "de la tablette")]);
    etape(0, "en_cours");
  }

  // ── La liaison avec le Core ──
  // La liaison peut mourir sans que la page le voie (le Core coupe une tablette muette, le Wi-Fi s'endort) : la page
  // croyait rester connectée et ne réessayait plus, parfois pendant une demi-heure. Un battement toutes les 10 s, que
  // le Core renvoie ; 30 s sans rien recevoir du Core, la page rouvre elle-même une connexion neuve (4/11).
  // UNE seule liaison à la fois et UNE seule reconnexion prévue : deux liaisons de la même page s'éjectaient l'une
  // l'autre auprès du Core toutes les 3 s (la tablette « redémarrait » sans fin, 5/11).
  var dernierRecu = Date.now();
  var tReco = null;
  function planifier(ms) {
    if (tReco) return;
    tReco = setTimeout(function () { tReco = null; connecter(); }, ms);
  }
  function relancer() {
    var vieux = ws;
    ws = null;
    ouvert = false;
    if (vieux) { try { vieux.onopen = null; vieux.onclose = null; vieux.onmessage = null; vieux.close(); } catch (e) {} }
    connecter();
  }
  setInterval(function () {
    if (!ws) return;
    if (ouvert) envoyer({ t: "battement" });
    if (Date.now() - dernierRecu > 30000 && ws.readyState !== 0) relancer();
  }, 10000);
  document.addEventListener("visibilitychange", function () {   // l'appli revient au premier plan : tout de suite
    if (document.visibilityState === "visible" && ws && (!ouvert || Date.now() - dernierRecu > 15000)) relancer();
  });
  function connecter() {
    if (tReco) { clearTimeout(tReco); tReco = null; }
    if (ws && (ws.readyState === 0 || ws.readyState === 1)) return;   // une liaison est déjà là (ou s'ouvre)
    dernierRecu = Date.now();
    var s = new WebSocket("wss://" + location.host + "/ws");
    ws = s;
    s.binaryType = "arraybuffer";
    s.onopen = function () {
      if (s !== ws) { try { s.close(); } catch (e) {} return; }
      ouvert = true;
      etape(0, "ok", location.hostname);
      etape(1, "en_cours");
      if (jeton) ws.send(JSON.stringify({ t: "bonjour", jeton: jeton, piece: MEM.get("jarvis_piece") || "salon",
                                           version: APP && APP.version ? String(APP.version()) : "navigateur",
                                           appareil: fiche(), sat: window.__JV_SAT || "" }));
      else appairer();
      while (file.length) ws.send(JSON.stringify(file.shift()));
    };
    s.onclose = function (ev) {
      if (s !== ws) return;                          // une ancienne liaison : sans effet
      ouvert = false;
      planifier(ev && ev.code === 4000 ? 30000 : 3000);   // 4000 : remplacée par une autre page, on ne se bat pas
      if (pret && !SEQ && !tRetour) {              // le Core s'en va (redémarrage) : la séquence de retour, comme au bureau
        tRetour = setTimeout(function () {
          tRetour = null;
          if (ouvert) return;
          sequence("retour", "Jarvis redémarre", ["Le Core redémarre", "Liaison avec le Core", "Micro " + (NOM === "téléphone" ? "du téléphone" : "de la tablette")]);
          etape(0, "en_cours");
        }, 1500);
      }
    };
    s.onmessage = function (ev) {
      if (s !== ws) return;
      dernierRecu = Date.now();
      if (typeof ev.data !== "string") return;
      var m;
      try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m.t === "bienvenue") {
        cacher();
        suivreBatterie();
        annoncerCapacites();
        if (tRetour) { clearTimeout(tRetour); tRetour = null; }
        var retour = SEQ && SEQ.mode === "retour";
        if (retour) { etape(0, "ok"); etape(1, "ok", m.id); etape(2, "en_cours"); }
        else { etape(1, "ok", m.id); replique("boot_hermes"); }         // « Noyau cognitif en ligne. »
        ouvrirMicro();
        etape(2, "ok", APP ? "micro natif · 16 kHz" : "navigateur · 16 kHz");
        if (!retour) replique("boot_voice");                            // « Liaison vocale établie. »
        // ses applications, à CHAQUE connexion : après un redémarrage du Core, sa mémoire est vide (avant le 4/11, la
        // liste n'était envoyée qu'au premier démarrage, et Jarvis ne pouvait plus rien ouvrir sur la tablette)
        var listeApplis = [];
        if (APP && APP.applis) { try { listeApplis = JSON.parse(APP.applis()); envoyer({ t: "applis", liste: listeApplis }); } catch (e) {} }
        if (!retour) {
          etape(3, "en_cours");
          try { contexteAudio(); etape(3, "ok", "voix de Jarvis"); } catch (e) { etape(3, "echec"); }
          etape(4, "en_cours");
          var n = listeApplis.length;               // ses applications : Jarvis pourra les ouvrir à la demande
          etape(4, n ? "ok" : "echec", n ? n + " applications" : "navigateur : aucune");
        }
        pret = true;
        replique(retour ? "device_restarted" : "boot_complete");     // « Tous les systèmes sont opérationnels. »
        setTimeout(finir, 700);
      }
      else if (m.t === "ouvrir" && APP && APP.ouvrir) APP.ouvrir(String(m.paquet || ""));
      else if (m.t === "recharger") location.reload();                 // l'outil tablette, action recharger
      else if (m.t === "ouvrir_url" && /^https:\/\//.test(String(m.url || ""))) {
        if (APP && APP.ouvrirUrl) APP.ouvrirUrl(String(m.url), String(m.paquet || ""));
        else window.open(String(m.url), "_blank");
      }
      else if (m.t === "inconnue") { MEM.del("jarvis_jeton"); jeton = null; cookie(""); etape(1, "en_cours", "code à taper"); appairer(); }
      else if (m.t === "code_demande") saisirCode();
      else if (m.t === "code_faux") appairer();
      else if (m.t === "jeton") { MEM.set("jarvis_jeton", m.jeton); cookie(m.jeton); location.reload(); }
      else if (m.t === "voix") jouer(m);
    };
  }
  function demarrer() {
    // La séquence d'abord (l'écran de démarrage écoute une fois l'interface montée), puis la liaison.
    couvrir();
    if (APP) { quandEcranPret(function () { sequenceDemarrage(); connecter(); }); return; }
    // Navigateur : le son et le micro ne s'ouvrent qu'après un geste.
    montrer('<h1>J.A.R.V.I.S</h1><p>Touchez pour ouvrir le micro et le haut-parleur ' + (NOM === "téléphone" ? "du téléphone" : "de la tablette") + '.</p><button id="jv-go">Démarrer</button>');
    document.getElementById("jv-go").onclick = function () {
      contexteAudio(); cacher(); quandEcranPret(function () { sequenceDemarrage(); connecter(); });
    };
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", demarrer);
  else demarrer();
})();
