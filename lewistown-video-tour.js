/* Lewistown video tour (Joe approved Dec 21, 2026). Adds a "Take the video tour" player to ONE
   home page, 714 S Adams St, Lewistown, right below the price/terms strip. Loaded by site-chrome.js, so the
   daily page refresh (which rebuilds listing pages from home.html) cannot remove it. Does nothing on any
   other page. Controls shown, never autoplays. Phones get the vertical cut, wider screens the widescreen cut. */
(function () {
  var HOME = "lewistown-il-714-adams";
  if (window.__lewistownVideoTour) return;
  window.__lewistownVideoTour = true;
  var id = window.__HOME_ID__ || "";
  var file = (location.pathname.split("/").pop() || "").toLowerCase();
  if (id !== HOME && file !== HOME + ".html" && file !== HOME) return;
  if ((document.documentElement.lang || "en").toLowerCase().indexOf("es") === 0) return;

  function add() {
    if (document.getElementById("videoTour")) return;
    var strip = document.querySelector(".hero .deal-strip");
    if (!strip) return;
    var es = (document.documentElement.lang || "en").toLowerCase().indexOf("es") === 0;
    var mobile = window.matchMedia && window.matchMedia("(max-width: 700px)").matches;
    var base = "/videos/lewistown-714-adams-walkthrough-";
    var cut = mobile ? "9x16" : "16x9";

    var sec = document.createElement("section");
    sec.id = "videoTour";
    sec.className = "video-tour";
    sec.setAttribute("aria-labelledby", "videoTourTitle");
    sec.style.cssText = "margin:18px 0 6px;padding:16px;border:1px solid var(--line,#dfe5ee);border-radius:var(--radius,18px);background:#fff";
    var h = document.createElement("h2");
    h.id = "videoTourTitle";
    h.textContent = es ? "Vea el recorrido en video" : "Take the video tour";
    h.style.cssText = "margin:0 0 10px;font-size:20px;line-height:1.3;color:var(--brand-primary,#15315e)";
    var v = document.createElement("video");
    v.id = "videoTourPlayer";
    v.controls = true;
    v.preload = "metadata";
    v.playsInline = true;
    v.setAttribute("playsinline", "");
    v.setAttribute("controlsList", "nodownload");
    v.poster = base + cut + "-poster.jpg";
    v.setAttribute("aria-label", es ? "Recorrido en video de 714 S Adams St, Lewistown, IL" : "Video tour of 714 S Adams St, Lewistown, IL");
    v.style.cssText = mobile
      ? "display:block;width:100%;max-width:380px;height:auto;aspect-ratio:9/16;margin:0 auto;border-radius:12px;background:#000"
      : "display:block;width:100%;height:auto;aspect-ratio:16/9;border-radius:12px;background:#000";
    var s = document.createElement("source");
    s.src = base + cut + ".mp4";
    s.type = "video/mp4";
    v.appendChild(s);
    var note = document.createElement("p");
    note.style.cssText = "margin:10px 0 0;font-size:14px;color:#5b6577";
    note.textContent = es ? "Vendido tal como está. Véala en persona antes de decidir." : "Sold as-is. See it in person before you decide.";
    sec.appendChild(h); sec.appendChild(v); sec.appendChild(note);
    strip.insertAdjacentElement("afterend", sec);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", add); else add();
})();
