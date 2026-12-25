/* Which ad brought this visitor. An ad link ends in ?ad=nn-a; the code is kept for this browser tab only and added
   to the end of the text the visitor sends us and to booking links, so we can count texts and tours per ad. Nothing else is sent. */
(function () {
  var KEY = "abhs-ad", OK = /^[a-z]{2}-[a-z0-9]{1,4}$/, code = "";
  try {
    var q = (new URLSearchParams(location.search).get("ad") || "").toLowerCase();
    if (OK.test(q)) sessionStorage.setItem(KEY, q);
    code = sessionStorage.getItem(KEY) || (OK.test(q) ? q : "");
  } catch (e) { code = ""; }
  if (!OK.test(code)) return;
  var tail = encodeURIComponent(" (Ref: " + code.toUpperCase() + ")");
  /* A text link gets the code in its message; a booking link gets ?ad=, which the booking app saves with the tour. */
  var BOOK = /^(https:\/\/owner\.getownerfinancedhomes\.com)?\/(book|agendar)([\/?]|$)/;
  function tag(ev) {
    var a = ev.target && ev.target.closest ? ev.target.closest("a[href]") : null;
    if (!a) return;
    var href = a.getAttribute("href");
    if (href.indexOf("sms:") === 0) {
      if (href.indexOf(tail) === -1) a.setAttribute("href", href.replace(/([?&]body=)([^&#]*)/, function (m, p, body) { return p + body + tail; }));
    } else if (BOOK.test(href) && !/[?&]ad=/.test(href)) {
      var at = href.indexOf("#"), base = at < 0 ? href : href.slice(0, at), hash = at < 0 ? "" : href.slice(at);
      a.setAttribute("href", base + (base.indexOf("?") < 0 ? "?" : "&") + "ad=" + code + hash);
    }
  }
  /* after the link's own handlers (empty-help.js writes the text on click); the others cover long-press and open-in-new-tab */
  ["pointerdown", "click", "auxclick", "contextmenu"].forEach(function (type) { document.addEventListener(type, tag); });
})();
