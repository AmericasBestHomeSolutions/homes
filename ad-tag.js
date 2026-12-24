/* Which ad brought this visitor. An ad link ends in ?ad=nn-a; the code is kept for this browser tab only and added
   to the end of the text the visitor sends us, so we can count texts per ad. Nothing is sent anywhere by this file. */
(function () {
  var KEY = "abhs-ad", OK = /^[a-z]{2}-[a-z0-9]{1,4}$/, code = "";
  try {
    var q = (new URLSearchParams(location.search).get("ad") || "").toLowerCase();
    if (OK.test(q)) sessionStorage.setItem(KEY, q);
    code = sessionStorage.getItem(KEY) || (OK.test(q) ? q : "");
  } catch (e) { code = ""; }
  if (!OK.test(code)) return;
  var tail = encodeURIComponent(" (Ref: " + code.toUpperCase() + ")");
  document.addEventListener("click", function (ev) {
    var a = ev.target && ev.target.closest ? ev.target.closest('a[href^="sms:"]') : null;
    if (!a) return;
    var href = a.getAttribute("href");
    if (href.indexOf(tail) !== -1) return;
    a.setAttribute("href", href.replace(/([?&]body=)([^&#]*)/, function (m, p, body) { return p + body + tail; }));
  });   /* after the link's own handlers: empty-help.js writes the text on click */
})();
