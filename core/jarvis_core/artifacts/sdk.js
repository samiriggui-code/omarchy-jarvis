/* window.jarvis — injecté par Jarvis en tête de chaque artefact.
 * La page tourne dans une iframe sandbox (origine opaque, sans réseau) : ce SDK
 * ne parle qu'à la page parente (le shell Jarvis), par postMessage puis par un
 * MessageChannel privé. Le shell
 * vérifie la capacité déclarée puis relaie au backend. */
(function () {
  "use strict";
  var SHELL = "__JARVIS_SHELL_ORIGIN__";
  var TIMEOUT = 150000;
  var pending = {};
  var seq = 0;

  // Poignée de main : le SDK s'annonce dès le début du chargement (avant tout script
  // de la page) ; le shell répond une seule fois avec un MessageChannel privé. Les
  // appels passent ensuite par ce canal. Si la page se navigue ailleurs, le nouveau
  // document n'a pas le canal et le shell coupe les capacités.
  var port = null;
  var queue = [];
  function onReply(ev) {
    var m = ev.data;
    if (!m || m.__jarvis !== 1 || m.kind !== "reply" || !pending[m.id]) return;
    var p = pending[m.id];
    delete pending[m.id];
    clearTimeout(p.timer);
    if (m.ok) p.resolve(m.result);
    else {
      var err = new Error(m.message || m.error || "refusé");
      err.code = m.error || "error";
      p.reject(err);
    }
  }
  var closed = false;
  function fail(p, code, message) {
    clearTimeout(p.timer);
    var err = new Error(message);
    err.code = code;
    p.reject(err);
  }
  window.addEventListener("message", function (ev) {
    if (port || closed || ev.source !== window.parent || !ev.data || ev.data.__jarvis !== 1) return;
    if (ev.data.kind === "closed") {                 // page rechargée ou naviguée : plus de capacités
      closed = true;
      queue.splice(0);
      Object.keys(pending).forEach(function (id) {
        var p = pending[id];
        delete pending[id];
        fail(p, "navigated", "la page a quitté l'artefact : rechargez la fenêtre");
      });
      return;
    }
    if (ev.data.kind !== "port") return;
    if (!ev.ports || !ev.ports[0]) return;
    port = ev.ports[0];
    port.onmessage = onReply;
    queue.splice(0).forEach(function (msg) { port.postMessage(msg); });
  });
  window.parent.postMessage({ __jarvis: 1, kind: "hello" }, SHELL);

  function call(cap, method, args) {
    return new Promise(function (resolve, reject) {
      if (closed) return fail({ reject: reject }, "navigated", "la page a quitté l'artefact : rechargez la fenêtre");
      var id = ++seq;
      pending[id] = {
        resolve: resolve,
        reject: reject,
        timer: setTimeout(function () {
          if (!pending[id]) return;
          delete pending[id];
          var err = new Error("pas de réponse de Jarvis");
          err.code = "timeout";
          reject(err);
        }, TIMEOUT)
      };
      var msg = { __jarvis: 1, kind: "call", id: id, cap: cap, method: method, args: args || {} };
      if (port) port.postMessage(msg);
      else queue.push(msg);
    });
  }

  function readFile(file) {
    return new Promise(function (resolve, reject) {
      var r = new FileReader();
      r.onload = function () { resolve(String(r.result).split(",")[1] || ""); };
      r.onerror = function () { reject(r.error); };
      r.readAsDataURL(file);
    });
  }

  var db = Object.freeze({
    get: function (collection, id) { return call("db", "get", { collection: collection, id: id }); },
    set: function (collection, id, data) { return call("db", "set", { collection: collection, id: id, data: data }); },
    update: function (collection, id, data) { return call("db", "update", { collection: collection, id: id, data: data }); },
    "delete": function (collection, id) { return call("db", "delete", { collection: collection, id: id }); },
    list: function (collection, options) { return call("db", "list", { collection: collection, options: options || {} }); },
    query: function (collection, query) { return call("db", "query", { collection: collection, query: query || {} }); }
  });

  var assets = Object.freeze({
    /* upload(File|Blob) ou upload({name, type, data: base64}) */
    upload: function (file) {
      if (typeof Blob !== "undefined" && file instanceof Blob) {
        return readFile(file).then(function (b64) {
          return call("assets", "upload", { name: file.name || "fichier", type: file.type, data: b64 });
        });
      }
      return call("assets", "upload", file || {});
    },
    list: function () { return call("assets", "list", {}); },
    url: function (id) { return call("assets", "url", { id: id }); }
  });

  Object.defineProperty(window, "jarvis", {
    value: Object.freeze({
      db: db,
      ask: function (prompt) { return call("ask", "ask", { prompt: String(prompt) }).then(function (r) { return r.text; }); },
      data: function (source, query) { return call("data", "query", { source: source, query: query }); },
      assets: assets,
      viewer: function () { return call("viewer", "get", {}); }
    }),
    writable: false,
    configurable: false
  });
})();
