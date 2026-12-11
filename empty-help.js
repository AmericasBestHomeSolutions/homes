/* When a search finds no homes, the empty box used to point at a "Text me new homes like this"
   button that is not on the page. This gives a way forward that works today:
   clear the filters, or text us what you are looking for (the buyer sends the text; nothing is
   sent to them). If new-home alerts are ever turned on (HomesCart.alertsOn), the alert button
   appears too. Same file on the English and Spanish sites. */
(function () {
  var es = /^es/i.test(document.documentElement.lang || "en");
  var T = es ? {
    p: "Pruebe un rango más amplio o una ciudad cercana. O díganos qué busca y le avisamos cuando llegue una casa.",
    clear: "Borrar filtros", text: "Envíenos un texto con lo que busca", alert: "Avíseme de casas nuevas",
    body: function (q) { return "Hola, busco una casa" + (q ? " cerca de " + q : "") + ". ¿Me avisan cuando llegue una?"; }
  } : {
    p: "Try a wider range or a nearby city. Or tell us what you are looking for and we will let you know when a home comes in.",
    clear: "Clear filters", text: "Text us what you're looking for", alert: "Text me new homes like this",
    body: function (q) { return "Hi, I'm looking for a home" + (q ? " near " + q : "") + ". Can you let me know when one comes in?"; }
  };
  function tel() { return ((window.CONTACT && CONTACT.phone) || "5515509906").replace(/\D/g, ""); }
  function query() { var el = document.getElementById("fQ"); return el && el.value ? el.value.trim() : ""; }
  function build() {
    var box = document.getElementById("empty");
    if (!box || box.getAttribute("data-help")) return;
    box.setAttribute("data-help", "1");
    var p = box.querySelector("p"); if (p) p.textContent = T.p;
    var row = document.createElement("div"); row.className = "empty-actions";
    var clear = document.createElement("button"); clear.type = "button"; clear.className = "btn btn-ghost"; clear.textContent = T.clear;
    clear.addEventListener("click", function () {
      var b = document.getElementById("clearBuyer") || document.getElementById("clearFilters") || document.getElementById("sheetClear");
      if (b) b.click(); else location.href = location.pathname;
      var q = document.getElementById("fQ"); if (q) { q.value = ""; q.dispatchEvent(new Event("input", { bubbles: true })); }
    });
    var text = document.createElement("a"); text.className = "btn btn-primary"; text.textContent = T.text; text.href = "sms:" + tel();
    text.addEventListener("click", function () { text.href = "sms:" + tel() + "?&body=" + encodeURIComponent(T.body(query())); });
    row.appendChild(text); row.appendChild(clear);
    if (window.HomesCart && HomesCart.alertsOn && typeof HomesCart.alert === "function") {
      var al = document.createElement("button"); al.type = "button"; al.className = "btn btn-ghost"; al.textContent = T.alert;
      al.addEventListener("click", function () { HomesCart.alert(); });
      row.insertBefore(al, text);
    }
    box.appendChild(row);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build); else build();
})();
