/* "Share this home" button on every home page. Same file on the English and Spanish sites.
   Phones open their own share sheet; computers copy the link. Loaded by site-chrome.js, so the
   generated home pages need no edit. The link carries no tracking and no buyer information. */
(function () {
  if (window.__shareHomeLoaded) return;
  window.__shareHomeLoaded = true;
  var es = (document.documentElement.lang || "en").toLowerCase().indexOf("es") === 0;
  var T = es
    ? { btn: "Compartir esta casa", copied: "Enlace copiado", lead: "Mire esta casa: ", fail: "Copie el enlace de la barra de direcciones." }
    : { btn: "Share this home", copied: "Link copied", lead: "Take a look at this home: ", fail: "Copy the link from the address bar." };

  function ready(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn); else fn();
  }
  function homeId() {
    var id = window.__HOME_ID__ || new URLSearchParams(location.search).get("home");
    if (id) return id;
    var m = location.pathname.match(/\/([a-z0-9]+-[a-z]{2}-[a-z0-9-]+)(?:\.html)?$/);
    return m ? m[1] : "";
  }
  function meta(prop) {
    var m = document.querySelector('meta[property="' + prop + '"]');
    return m ? m.getAttribute("content") : "";
  }
  function shareUrl() {
    var id = homeId();
    return id ? location.origin + "/" + id + ".html" : location.origin + location.pathname;
  }
  /* A plain count of taps (which home, language, how). Nothing about the visitor. Never allowed to break sharing. */
  function count(how) {
    try {
      var body = JSON.stringify({ home: homeId(), lang: es ? "es" : "en", how: how });
      navigator.sendBeacon("https://owner.getownerfinancedhomes.com/api/public/share-tap", new Blob([body], { type: "text/plain" }));
    } catch (e) { /* ignore */ }
  }
  function copy(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    return new Promise(function (ok, no) {
      var ta = document.createElement("textarea");
      ta.value = text; ta.setAttribute("readonly", ""); ta.style.cssText = "position:fixed;top:0;opacity:0";
      document.body.appendChild(ta); ta.select();
      var done = false;
      try { done = document.execCommand("copy"); } catch (e) { done = false; }
      ta.remove();
      done ? ok() : no(new Error("copy"));
    });
  }

  ready(function () {
    var group = document.querySelector(".cta-group");
    if (!group || !homeId() || document.getElementById("shareHome")) return;

    var css = document.createElement("style");
    css.textContent =
      ".share-row{margin:4px 0 10px}" +
      ".share-btn{display:inline-flex;align-items:center;gap:8px;min-height:44px;padding:0 14px;background:none;border:0;" +
      "color:var(--pine,#15315e);font:700 15px 'DM Sans',sans-serif;cursor:pointer;border-radius:12px}" +
      ".share-btn:hover{background:#eef3fb}.share-btn:focus-visible{outline:2px solid var(--pine,#15315e);outline-offset:2px}" +
      ".share-note{font:600 14px 'DM Sans',sans-serif;color:var(--pine,#15315e);margin-left:4px}";
    document.head.appendChild(css);

    var row = document.createElement("div");
    row.className = "share-row";
    var btn = document.createElement("button");
    btn.type = "button"; btn.id = "shareHome"; btn.className = "share-btn";
    btn.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12v7a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-7"/>' +
      '<path d="M16 6l-4-4-4 4"/><path d="M12 2v13"/></svg>';
    btn.appendChild(document.createTextNode(T.btn));
    var note = document.createElement("span");
    note.className = "share-note"; note.setAttribute("role", "status"); note.setAttribute("aria-live", "polite");
    row.append(btn, note);
    group.after(row);

    btn.addEventListener("click", function () {
      var url = shareUrl();
      var title = meta("og:title") || document.title;
      var say = function (msg) { note.textContent = msg; setTimeout(function () { note.textContent = ""; }, 3500); };
      if (navigator.share) {
        /* One piece of text with the link inside. A separate url makes some texting apps (Quo) attach a stray file. */
        navigator.share({ text: T.lead + title + "\n" + url }).then(function () { count("share"); }, function (e) {
          if (e && e.name === "AbortError") return;
          copy(url).then(function () { say(T.copied); count("copy"); }, function () { say(T.fail); });
        });
        return;
      }
      copy(url).then(function () { say(T.copied); count("copy"); }, function () { say(T.fail); });
    });
  });
})();
