/* Header pieces shared by the English and Spanish sites: domain, EN/ES, account link,
   and the Menu button. Safe to load on any page that has the existing top bar. */
(function () {
  /* Ad code on texts: see ad-tag.js. */
  if (!window.__adTagLoaded) {
    window.__adTagLoaded = true;
    var at = document.createElement("script"); at.src = "/ad-tag.js"; at.async = true; document.head.appendChild(at);
  }
  const es = (document.documentElement.lang || "en").toLowerCase().startsWith("es");

  /* Pieces that must survive the Mac's page refresh, so they live here and not in index.html:
     the no-results help box, and Spanish review dates written as words (9 de octubre de 2026). */
  (function () {
    function ready(fn) { if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn); else fn(); }
    if (document.querySelector(".cta-group") && !window.__shareHomeLoaded) {
      var sh = document.createElement("script"); sh.src = "/share-home.js"; sh.async = true; document.head.appendChild(sh);
    }
    if ((window.__HOME_ID__ || "") === "lewistown-il-714-adams" && !window.__lewistownVideoTour) {
      var vt = document.createElement("script"); vt.src = "/lewistown-video-tour.js"; vt.async = true; document.head.appendChild(vt);
    }
    if (document.getElementById("empty") && !window.__emptyHelpLoaded) {
      window.__emptyHelpLoaded = true;
      var s = document.createElement("script"); s.src = "/empty-help.js"; s.async = true; document.head.appendChild(s);
    }
    if (es) ready(function () {
      var months = ["enero","febrero","marzo","abril","mayo","junio","julio","agosto","septiembre","octubre","noviembre","diciembre"];
      document.querySelectorAll("#stories footer").forEach(function (f) {
        f.textContent = f.textContent.replace(/\b(\d{1,2})\/(\d{1,2})\/(\d{4})\b/g, function (m, mo, d, y) {
          return months[+mo - 1] ? (+d) + " de " + months[+mo - 1] + " de " + y : m;
        });
      });
    });
  })();
  const EN = "https://getownerfinancedhomes.com";
  const ES = "https://casasconfinanciamiento.com";
  const small = document.querySelector(".brand .bn small, .brand .name small");
  if (small) small.textContent = es ? "casasconfinanciamiento.com" : "getownerfinancedhomes.com";

  const nav = document.querySelector(".topnav, .util");
  if (!nav) return;
  nav.querySelectorAll("a.call, #navCall").forEach(function (a) { a.remove(); });

  const id = window.__HOME_ID__ || new URLSearchParams(location.search).get("home");
  const file = (location.pathname.split("/").pop() || "index.html").toLowerCase();
  const mapToEN = {
    "como-funciona.html": "/how-it-works.html",
    "como-funciona": "/how-it-works.html",
    "preguntas.html": "/faq.html",
    "preguntas": "/faq.html",
    "nosotros.html": "/about",
    "nosotros": "/about",
    "contacto.html": "/contact",
    "contacto": "/contact",
    "politica-de-privacidad.html": "/privacy-policy",
    "politica-de-privacidad": "/privacy-policy",
    "terminos-de-mensajes.html": "/messaging-terms",
    "terminos-de-mensajes": "/messaging-terms",
    "account.html": "/",
    "account": "/"
  };
  const mapToES = {
    "how-it-works.html": "/como-funciona.html",
    "how-it-works": "/como-funciona.html",
    "faq.html": "/preguntas.html",
    "faq": "/preguntas.html",
    "about.html": "/nosotros",
    "about": "/nosotros",
    "contact.html": "/contacto",
    "contact": "/contacto",
    "privacy-policy.html": "/politica-de-privacidad",
    "privacy-policy": "/politica-de-privacidad",
    "messaging-terms.html": "/terminos-de-mensajes",
    "messaging-terms": "/terminos-de-mensajes",
    "account.html": "/",
    "account": "/"
  };
  let path = "/";
  if (id && file !== "index.html" && file !== "home.html" && file !== "account.html") path = "/" + id + ".html";
  else if (file === "home.html" && id) path = "/" + id + ".html";
  else if (es && mapToEN[file]) path = mapToEN[file];
  else if (!es && mapToES[file]) path = mapToES[file];
  else if (file && file !== "index.html" && file.endsWith(".html") && !id) path = "/" + file;

  const here = es ? ES : EN;
  const there = es ? EN : ES;

  let menu = nav.querySelector(".site-menu");
  if (!menu) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "nav-toggle";
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", "siteMenu");
    btn.innerHTML = '<span class="nav-bars" aria-hidden="true"></span><span class="nav-word">' + (es ? "Menú" : "Menu") + "</span>";
    menu = document.createElement("div");
    menu.className = "site-menu";
    menu.id = "siteMenu";
    const links = es ? [
      ["/#listings", "Casas"],
      ["/como-funciona.html", "Cómo funciona"],
      ["/#por-que", "Comprar o rentar"],
      ["/nosotros", "Nosotros"],
      ["/preguntas.html", "Preguntas"]
    ] : [
      ["/#listings", "Homes"],
      ["/how-it-works", "How it works"],
      ["/#why-buy", "Why buy vs rent"],
      ["/about", "About us"],
      ["/faq.html", "FAQ"]
    ];
    menu.innerHTML = links.map(function (pair) {
      return '<a href="' + pair[0] + '">' + pair[1] + "</a>";
    }).join("") + '<a class="nav-es" href="#"></a>';
    nav.append(btn, menu);
  }

  const toggle = nav.querySelector(".nav-toggle");
  if (toggle && !toggle.dataset.wired) {
    toggle.dataset.wired = "1";
    toggle.addEventListener("click", function () {
      const open = nav.classList.toggle("menu-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", function (e) {
      if (!nav.contains(e.target)) {
        nav.classList.remove("menu-open");
        toggle.setAttribute("aria-expanded", "false");
      }
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        nav.classList.remove("menu-open");
        toggle.setAttribute("aria-expanded", "false");
      }
    });
  }

  const esLink = nav.querySelector(".nav-es");
  if (esLink) {
    const tail = id ? "/" + id + ".html" : ((file === "index.html" || file === "") ? "/" : path);
    esLink.href = there + tail;
    esLink.textContent = es ? "English" : "Español";
    esLink.hreflang = es ? "en" : "es";
  }

  if (!nav.querySelector(".lang") && !nav.querySelector(".nav-lang, a.nav-es")) {
    const lang = document.createElement("div");
    lang.className = "lang";
    lang.setAttribute("role", "group");
    lang.setAttribute("aria-label", es ? "Idioma" : "Language");
    const aHere = document.createElement("a");
    aHere.href = here + (id ? "/" + id + ".html" : ((file === "index.html" || file === "") ? "/" : path));
    aHere.textContent = es ? "ES" : "EN";
    aHere.hreflang = es ? "es" : "en";
    aHere.setAttribute("aria-current", "page");
    const aThere = document.createElement("a");
    aThere.href = there + (id ? "/" + id + ".html" : ((file === "index.html" || file === "") ? "/" : path));
    aThere.textContent = es ? "EN" : "ES";
    aThere.hreflang = es ? "en" : "es";
    lang.append(aHere, aThere);
    menu.append(lang);
  }

  if (!nav.querySelector("a.saved")) {
    let savedCount = 0;
    try { savedCount = JSON.parse(localStorage.getItem("savedHomes") || "[]").length; } catch (e) {}
    const saved = document.createElement("a");
    saved.className = "saved";
    saved.href = "/saved.html";
    saved.addEventListener("click", function (e) {
      if (window.HomesCart && file !== "saved.html") { e.preventDefault(); window.HomesCart.open("saved"); }
    });
    saved.innerHTML = (es ? "Guardados" : "Saved") + (savedCount ? '<span class="count">' + savedCount + "</span>" : "");
    menu.append(saved);
  }
  if (!nav.querySelector("a.my-account, a.nav-account")) {
    // Buyer account (sign in with an email code; see and change tours) lives on the CRM.
    const acct = document.createElement("a");
    acct.className = "my-account";
    acct.href = es ? "https://owner.getownerfinancedhomes.com/account?lang=es" : "/account/?lang=en";
    acct.rel = "noopener";
    acct.textContent = es ? "Mi cuenta" : "My account";
    menu.append(acct);
  }
})();

/* Quiet "talk to us" line + bigger footer tap targets. Booking a tour is the main path;
   call/text stays small on purpose (Joe, Dec 5). Number comes from CONTACT in homes.js. */
(function footerHelp() {
  var tries = 0;
  function run() {
  var foot = document.querySelector("footer.foot");
  if (!foot || foot.querySelector(".fhelp")) return;
  var es = (document.documentElement.lang || "en").slice(0, 2) === "es";
  var st = document.createElement("style");
  st.textContent = "footer.foot .flinks a,footer.foot .fcontact a{display:inline-block;padding:10px 4px;min-height:24px}footer.foot .fhelp{font-size:13px;opacity:.85;margin-top:10px}";
  document.head.appendChild(st);
  var c = (typeof CONTACT !== "undefined" && CONTACT) || window.CONTACT || {};
  var d = String(c.phone || "").replace(/\D/g, "");
  if (d.length !== 10) { if (++tries < 20) setTimeout(run, 250); return; }
  var shown = "(" + d.slice(0, 3) + ") " + d.slice(3, 6) + "-" + d.slice(6);
  var p = document.createElement("p");
  p.className = "fcontact fhelp";
  p.innerHTML = (es ? "¿Prefiere hablar? Reservar una visita es lo más rápido. Si no, llame o escriba al " : "Prefer to talk? Booking a tour is fastest. Otherwise call or text ") + '<a href="tel:+1' + d + '">' + shown + "</a>.";
  var legal = foot.querySelector(".legal");
  foot.insertBefore(p, legal || null);
  var soc = document.createElement("p");
  soc.className = "fcontact fsocial";
  soc.innerHTML = (es ? "Síganos: " : "Follow us: ") +
    '<a href="https://www.instagram.com/getownerfinancedhomes/" rel="noopener" target="_blank">Instagram</a> · ' +
    '<a href="https://www.tiktok.com/@getownerfinancedhomes" rel="noopener" target="_blank">TikTok</a>';
  foot.insertBefore(soc, legal || null);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run); else run();
})();
