"""Short booking links: getownerfinancedhomes.com/book/<slug> and casasconfinanciamiento.com/agendar/<slug>.

Buyer texts used to carry the booking app's own address (owner.getownerfinancedhomes.com/book?home=<id>&lang=en).
The site is static (GitHub Pages), so each live home gets a tiny redirect page that sends the buyer to that same
booking page. Any query string the link carries (lang, utm_*, ...) and the #fragment are kept; home= is always the
page's own home.

    /book/905-olive/          short slug: the home id without its "<city>-<state>-" prefix
    /book/decatur-il-905-olive/   the full home id always works too

The Spanish site writes /agendar/... with lang=es (a ?lang=en on the link still wins). GitHub Pages answers
/book/905-olive with a 301 to /book/905-olive/ and keeps the query string, so the link in a text has no slash.

Short slugs are kept in data/book-links.json ("slugs"; "live" lists what a text should carry for each live home,
and the CRM reads it from the published site) so a slug, once given, always means the same home: a later home whose
short slug is taken uses its full id instead. Two new homes that want the same free slug both use their full ids
and the slug stays unissued. When a home leaves the site (sold, retired, excluded) its pages stay as a redirect to
the home page, so old texts still land somewhere. The page shows only the street address, city and state; never
anything from the seller or lockbox columns.

Called by scripts/refresh_listings.py (homes) and scripts/build_casas.py (casas) after homes.js is written, so the
daily portal sync and the Mac refresh both keep the pages current. Same file in both repos; keep it that way.

    python3 scripts/book_links.py [--site DIR] [--lang en|es]
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
from pathlib import Path

BOOKING = "https://owner.getownerfinancedhomes.com/book"
FEEDBACK = "https://owner.getownerfinancedhomes.com/feedback/"
ACCOUNT = "https://owner.getownerfinancedhomes.com/account"
# Buyer account on the public site: getownerfinancedhomes.com/account/ forwards here with a small whitelist
# (lang, home for sign-in deep links). Never forward ``next`` or other open-redirect params.
ACCOUNT_KEEP = ("lang", "home")
ACCOUNT_SITES = {
    "en": {"dir": "account", "title": "My account", "go": "Open my account", "wait": "Opening your account…"},
    "es": {"dir": "cuenta", "title": "Mi cuenta", "go": "Abrir mi cuenta", "wait": "Abriendo su cuenta…"},
}
# After-tour feedback links (Joe, 2026-11-01): getownerfinancedhomes.com/feedback/<slug> and
# casasconfinanciamiento.com/opinion/<slug> open the CRM's feedback form for that home (photo + address on top, tap to
# pick likes and what held them back). Unlike booking, a feedback link keeps working after a home leaves the site,
# because buyers answer after the tour.
# Since 2026-11-01 (CRM Auditor, Filling-CRM #132) a text carries ONE signed token, ?t=, minted by the CRM (staff route
# GET /api/tours/<tour id>/feedback-link, or feedback_link() below with a token from it). Never a phone or name: the
# redirect forwards only FEEDBACK_KEEP and drops anything else (old links' name=/phone=/tour= stay on this page).
# This repo never holds the signing secret.
FEEDBACK_KEEP = ("t", "prop", "lang")
FEEDBACK_SITES = {
    "en": {"dir": "feedback", "title": "How was your tour? {addr}", "go": "Open the feedback form",
           "wait": "Opening the feedback form…"},
    "es": {"dir": "opinion", "title": "¿Qué tal su visita? {addr}", "go": "Abrir el formulario",
           "wait": "Abriendo el formulario…"},
}
SITES = {
    "en": {"domain": "https://getownerfinancedhomes.com", "dir": "book",
           "title": "Book a tour: {addr}", "gone": "This home is no longer available",
           "go": "Open the booking page", "all": "See the homes available now", "wait": "Opening the booking page…"},
    "es": {"domain": "https://casasconfinanciamiento.com", "dir": "agendar",
           "title": "Agende una visita: {addr}", "gone": "Esta casa ya no está disponible",
           "go": "Abrir la página para agendar", "all": "Vea las casas disponibles", "wait": "Abriendo la página para agendar…"},
}
STATE = Path("data") / "book-links.json"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,120}$")
_PREFIX = re.compile(r"^[a-z]+-[a-z]{2}-(?=[a-z0-9])")
MARK = "<!-- book-link:"   # every generated page carries this, so we only ever rewrite our own files


def short_slug(home_id: str) -> str:
    """decatur-il-905-olive -> 905-olive. "" when the id has no <city>-<state>- prefix."""
    m = _PREFIX.match(home_id)
    return home_id[m.end():] if m else ""


def _catalog(root: Path) -> dict[str, dict]:
    """id -> {address, city, state, status} for every home in HOMES (not SOLD_CARDS)."""
    text = (Path(root) / "homes.js").read_text(encoding="utf-8")
    text = text.split("const SOLD_CARDS")[0]
    out: dict[str, dict] = {}
    for block in re.split(r"\n  \{\n", text)[1:]:
        m = re.search(r'^\s*id:\s*"([^"]+)"', block, re.M)
        if not m:
            continue
        hid = m.group(1).strip().lower()
        status = re.search(r'^\s*status:\s*"([^"]*)"', block, re.M)
        rec = {"status": status.group(1).strip().lower() if status else ""}
        for key in ("address", "city", "state"):
            v = re.search(r"^\s*" + key + r':\s*"((?:\\.|[^"\\])*)"', block, re.M)
            rec[key] = json.loads('"' + v.group(1) + '"') if v else ""
        if ID_RE.match(hid):
            out[hid] = rec
    return out


def read_homes(root: Path) -> dict[str, dict]:
    """id -> {address, city, state} for homes that can still be booked."""
    return {hid: {k: rec[k] for k in ("address", "city", "state")}
            for hid, rec in _catalog(root).items() if rec["status"] in ("", "available")}


def pending_homes(root: Path) -> dict[str, dict]:
    """id -> {address, city, state} for homes that stay listed but cannot be booked."""
    return {hid: {k: rec[k] for k in ("address", "city", "state")}
            for hid, rec in _catalog(root).items() if rec["status"] == "pending"}


def load_state(root: Path) -> dict:
    f = Path(root) / STATE
    if f.is_file():
        data = json.loads(f.read_text(encoding="utf-8"))
        return {"slugs": dict(data.get("slugs", {})), "held": sorted(set(data.get("held", [])))}
    return {"slugs": {}, "held": []}


def assign(state: dict, ids: list[str], extra: tuple[dict, ...] = ()) -> dict:
    """Give each live id a short slug if it can have one. Mutates and returns state.

    state["slugs"]: short slug -> home id, never reassigned. state["held"]: short slugs two homes wanted at once."""
    slugs, held = state["slugs"], set(state["held"])
    # Slugs the other site already gave out win, so both sites agree on what /book/905-olive means.
    for other in extra:
        for s, hid in other.get("slugs", {}).items():
            if s not in slugs and s not in held:
                slugs[s] = hid
        held |= set(other.get("held", [])) - set(slugs)
    full = set(ids)
    has = set(slugs.values())
    want: dict[str, list[str]] = {}
    for hid in sorted(ids):
        if hid in has:
            continue
        s = short_slug(hid)
        if not s or s in slugs or s in held or s in full or not ID_RE.match(s):
            continue
        want.setdefault(s, []).append(hid)
    for s, who in want.items():
        if len(who) == 1:
            slugs[s] = who[0]
        else:
            held.add(s)
    state["slugs"] = dict(sorted(slugs.items()))
    state["held"] = sorted(held)
    return state


def booking_url(home_id: str, lang: str) -> str:
    return f"{BOOKING}?home={home_id}&lang={lang}"


def account_url(lang: str) -> str:
    return f"{ACCOUNT}?lang={lang}"


def redirect_target_from_page(html_text: str) -> str:
    """CRM URL embedded in a generated redirect page's inline script (for tests)."""
    m = re.search(r"new URL\((\"(?:\\.|[^\"\\])*\")\)", html_text)
    if not m:
        raise ValueError("no redirect URL in page")
    return json.loads(m.group(1))


def meta_property(html_text: str, prop: str) -> str | None:
    m = re.search(rf'<meta property="{re.escape(prop)}" content="([^"]*)"', html_text)
    return m.group(1) if m else None


def _addr(rec: dict) -> str:
    parts = [p.strip() for p in (rec.get("address", ""), rec.get("city", "")) if p and p.strip()]
    line = ", ".join(parts)
    if rec.get("state"):
        line = f"{line}, {rec['state'].strip()}" if line else rec["state"].strip()
    return " ".join(line.split())[:120]


TEXT_TOUR = {
    "en": ("Tour {addr}", "Text us and we will set your tour time.", "Text us to book", "Call us",
           "Hi, I would like to tour {addr}.", "Back to the home"),
    "es": ("Visite {addr}", "Envíenos un texto y le damos la hora de su visita.", "Textear para agendar", "Llamarnos",
           "Hola, quiero visitar {addr}.", "Volver a la casa"),
}
TEXT_NUMBER = "+15515509906"   # the public business number (CONTACT.phone in homes.js)


def text_tour_keys(root: Path) -> set[tuple]:
    """(address, city, state) of hand-entered homes the booking app does not know yet (data/manual-homes.json)."""
    try:
        homes = json.loads((Path(root) / "data" / "manual-homes.json").read_text(encoding="utf-8"))["homes"]
    except FileNotFoundError:
        return set()
    return {(h["address"].lower(), h["city"].lower(), h["state"].lower()) for h in homes if h.get("text_to_tour")}


def text_tour_page(lang: str, home_id: str, rec: dict) -> str:
    title, line, text_us, call, message, back = TEXT_TOUR[lang]
    addr = _addr(rec) or home_id
    e = lambda s: html.escape(s, quote=True)  # noqa: E731
    sms = f"sms:{TEXT_NUMBER}?&body={urllib.parse.quote(message.format(addr=addr))}"
    button = "display:block;margin:12px 0;padding:14px;border-radius:12px;text-align:center;text-decoration:none;font-weight:700;"
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8"/>
{MARK}{home_id} text -->
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{e(title.format(addr=addr))} | Americas Best Home Solutions</title>
<link rel="preconnect" href="https://fonts.googleapis.com"/>
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@700&amp;family=DM+Sans:wght@400;700&amp;display=swap" rel="stylesheet"/>
</head>
<body style="margin:0;background:#f4f7fc;color:#15315e;font-family:'DM Sans',system-ui,sans-serif">
<main style="max-width:26rem;margin:0 auto;padding:32px 20px">
<img src="/images/brand/logo-mark-480.png" alt="Americas Best Home Solutions" width="72" height="72"/>
<h1 style="font-family:'Bricolage Grotesque',system-ui,sans-serif">{e(title.format(addr=addr))}</h1>
<p>{e(line)}</p>
<a style="{button}background:#e23b3b;color:#fff" href="{e(sms)}">{e(text_us)}</a>
<a style="{button}border:2px solid #15315e;color:#15315e" href="tel:{TEXT_NUMBER}">{e(call)}</a>
<p><a style="color:#15315e" href="/{e(home_id)}.html">{e(back)}</a></p>
</main>
<script src="/ad-tag.js"></script>
</body>
</html>
"""


def page_for(root: Path, home_id: str, rec: dict, lang: str, path: str) -> str:
    if (rec.get("address", "").lower(), rec.get("city", "").lower(), rec.get("state", "").lower()) in text_tour_keys(root):
        return text_tour_page(lang, home_id, rec)
    t = SITES[lang]
    target = booking_url(home_id, lang)
    addr = _addr(rec) or home_id
    title = t["title"].format(addr=addr)
    img = ""
    if (Path(root) / "images" / f"{home_id}.jpg").is_file():
        img = f'<meta property="og:image" content="{t["domain"]}/images/{home_id}.jpg"/>\n'
    e = lambda s: html.escape(s, quote=True)  # noqa: E731
    # JS keeps the link's own query (lang, utm_*, ...) and #fragment; home= is always this page's home.
    js = ("(function(){var u=new URL(%s),q=new URLSearchParams(location.search);"
          "q.forEach(function(v,k){if(k!=='home')u.searchParams.set(k,v)});"
          "u.hash=location.hash;location.replace(u.toString())})();") % json.dumps(target)
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8"/>
{MARK}{home_id} -->
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{e(title)} | Americas Best Home Solutions</title>
<link rel="canonical" href="{e(target)}"/>
<meta property="og:title" content="{e(title)}"/>
<meta property="og:url" content="{t["domain"]}/{t["dir"]}/{e(path)}"/>
{img}<script>{js}</script>
<noscript><meta http-equiv="refresh" content="0;url={e(target)}"/></noscript>
</head>
<body>
<p>{e(t["wait"])} <a href="{e(target)}">{e(t["go"])}</a></p>
</body>
</html>
"""


def feedback_url(home_id: str, lang: str) -> str:
    return f"{FEEDBACK}{home_id}?lang={lang}"


_TOKEN_RE = re.compile(r"[A-Za-z0-9_.-]{20,400}")


def feedback_link(slug: str, token: str, lang: str = "en") -> str:
    """The short public link to text a buyer: <site>/feedback/<slug>?t=<token>. ``token`` comes from the CRM (staff
    route GET /api/tours/<tour id>/feedback-link); a phone, name or tour id is never put in the link."""
    if not _TOKEN_RE.fullmatch(str(token or "")):
        raise ValueError("feedback token must come from the CRM")
    return f"{SITES[lang]['domain']}/{FEEDBACK_SITES[lang]['dir']}/{slug}?t={token}"


def feedback_page_for(root: Path, home_id: str, rec: dict, lang: str, path: str) -> str:
    t, f = SITES[lang], FEEDBACK_SITES[lang]
    target = feedback_url(home_id, lang)
    addr = _addr(rec or {}) or home_id
    title = f["title"].format(addr=addr)
    e = lambda s: html.escape(s, quote=True)  # noqa: E731
    js = ("(function(){var u=new URL(%s),q=new URLSearchParams(location.search),keep=%s;"
          "keep.forEach(function(k){if(q.has(k))u.searchParams.set(k,q.get(k))});"
          "location.replace(u.toString())})();") % (json.dumps(target), json.dumps(list(FEEDBACK_KEEP)))
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8"/>
{MARK}{home_id} feedback -->
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{e(title)} | Americas Best Home Solutions</title>
<link rel="canonical" href="{e(target)}"/>
<meta property="og:title" content="{e(title)}"/>
<meta property="og:url" content="{t["domain"]}/{f["dir"]}/{e(path)}"/>
<script>{js}</script>
<noscript><meta http-equiv="refresh" content="0;url={e(target)}"/></noscript>
</head>
<body>
<p>{e(f["wait"])} <a href="{e(target)}">{e(f["go"])}</a></p>
</body>
</html>
"""


def account_page_for(root: Path, lang: str) -> str:
    a, t = ACCOUNT_SITES[lang], SITES[lang]
    target = account_url(lang)
    e = lambda s: html.escape(s, quote=True)  # noqa: E731
    img = ""
    if (Path(root) / "images" / "_share-default.jpg").is_file():
        img = f'<meta property="og:image" content="{t["domain"]}/images/_share-default.jpg"/>\n'
    js = ("(function(){var u=new URL(%s),q=new URLSearchParams(location.search),keep=%s;"
          "keep.forEach(function(k){if(q.has(k))u.searchParams.set(k,q.get(k))});"
          "location.replace(u.toString())})();") % (json.dumps(target), json.dumps(list(ACCOUNT_KEEP)))
    public = f"{t['domain']}/{a['dir']}/"
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8"/>
{MARK}account -->
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{e(a["title"])} | Americas Best Home Solutions</title>
<link rel="canonical" href="{e(target)}"/>
<meta property="og:title" content="{e(a["title"])}"/>
<meta property="og:url" content="{e(public)}"/>
{img}<script>{js}</script>
<noscript><meta http-equiv="refresh" content="0;url={e(target)}"/></noscript>
</head>
<body>
<p>{e(a["wait"])} <a href="{e(target)}">{e(a["go"])}</a></p>
</body>
</html>
"""


PENDING_NOTE = {
    "en": ("This home is pending",
           "A deposit has been placed, so new tours are not open.",
           "See this home", "See the homes available now"),
    "es": ("Esta casa está pendiente",
           "Ya hay un depósito, así que no se agendan visitas nuevas.",
           "Ver esta casa", "Vea las casas disponibles"),
}


def pending_page(lang: str, home_id: str) -> str:
    """Old /book/<slug> links for a pending home. No CRM booking URL."""
    t = SITES[lang]
    title, detail, see, all_homes = PENDING_NOTE[lang]
    listing = f"/{home_id}.html"
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8"/>
{MARK}{home_id} pending -->
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{title} | Americas Best Home Solutions</title>
<link rel="canonical" href="{t["domain"]}{listing}"/>
</head>
<body>
<p><strong>{title}.</strong> {detail}</p>
<p><a href="{listing}">{see}</a> · <a href="/">{all_homes}</a>.</p>
</body>
</html>
"""


def gone_page(lang: str, key: str) -> str:
    t = SITES[lang]
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8"/>
{MARK}{key} gone -->
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{t["gone"]} | Americas Best Home Solutions</title>
<link rel="canonical" href="{t["domain"]}/"/>
<meta http-equiv="refresh" content="0;url=/"/>
<script>location.replace("/");</script>
</head>
<body>
<p>{t["gone"]}. <a href="/">{t["all"]}</a>.</p>
</body>
</html>
"""


def _write(f: Path, text: str) -> bool:
    if f.is_file() and f.read_text(encoding="utf-8") == text:
        return False
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return True


def write_book_links_js(root: Path, lang: str, live: dict[str, str], closed: list[str] | None = None) -> bool:
    """Map home id → /book/<slug> for listing CTAs; unknown ids fall back to the CRM booking URL.

    Pending ids are listed in BOOK_CLOSED and bookHref returns the listing page, never the CRM form.
    """
    t = SITES[lang]
    mapping = {hid: f"/{t['dir']}/{slug}" for hid, slug in sorted(live.items())}
    closed_ids = sorted(set(closed or []))
    body = (
        "/* Generated by scripts/book_links.py — do not hand-edit. */\n"
        "const BOOK_HREF = " + json.dumps(mapping, indent=2) + ";\n"
        "const BOOK_CLOSED = " + json.dumps(closed_ids) + ";\n"
        "const BOOK_CRM = " + json.dumps(BOOKING) + ";\n"
        f"function bookHref(homeId){{\n"
        f"  if(BOOK_CLOSED.indexOf(homeId) !== -1) return encodeURIComponent(homeId) + '.html';\n"
        f"  if(BOOK_HREF[homeId]) return BOOK_HREF[homeId];\n"
        f"  return BOOK_CRM + '?home=' + encodeURIComponent(homeId) + '&lang={lang}';\n"
        f"}}\n"
    )
    return _write(root / "book-links.js", body)


def build(root: Path, lang: str | None = None, extra: tuple[Path, ...] = ()) -> dict:
    """Write <dir>/<slug>/index.html for every live home. Returns counts for the log line."""
    root = Path(root)
    lang = lang or ("es" if (root / "como-funciona.html").is_file() else "en")
    t = SITES[lang]
    homes = read_homes(root)
    pending = pending_homes(root)
    ids = sorted(homes)
    others = tuple(load_state(Path(p)) for p in extra if (Path(p) / STATE).is_file())
    state = assign(load_state(root), ids, others)
    (root / STATE).parent.mkdir(parents=True, exist_ok=True)
    by_id = {hid: s for s, hid in state["slugs"].items()}
    # "live": what a text should carry for each home on the site right now (the CRM reads this file from the site).
    published = {**state, "live": {hid: by_id.get(hid, hid) for hid in ids}}
    _write(root / STATE, json.dumps(published, indent=2) + "\n")
    write_book_links_js(root, lang, published["live"], sorted(pending))

    out = root / t["dir"]
    pages: dict[str, str] = {}
    for hid in ids:
        pages[hid] = page_for(root, hid, homes[hid], lang, hid)
    for hid in pending:
        pages[hid] = pending_page(lang, hid)
    for s, hid in state["slugs"].items():
        if hid in homes:
            pages[s] = page_for(root, hid, homes[hid], lang, s)
        elif hid in pending:
            pages[s] = pending_page(lang, hid)
        else:
            pages[s] = gone_page(lang, s)
    # A home that left the site: its old pages stay, as a redirect to the home page.
    if out.is_dir():
        for d in out.iterdir():
            if d.is_dir() and d.name not in pages and (d / "index.html").is_file():
                if MARK in (d / "index.html").read_text(encoding="utf-8"):
                    pages[d.name] = gone_page(lang, d.name)
    changed = sum(_write(out / key / "index.html", text) for key, text in pages.items())
    _write(out / "index.html", gone_page(lang, "index").replace(t["gone"], t["all"]))

    # Feedback links: every live id, every short slug ever issued (live or not), and any full id that already has a
    # booking or feedback page, so a text sent before a home went pending still opens the form.
    # Pending homes are not bookable, but the feedback page still names the house the buyer toured.
    fdir = root / FEEDBACK_SITES[lang]["dir"]
    labeled = {**homes, **pending}
    targets: dict[str, str] = {hid: hid for hid in ids}
    targets.update({s: hid for s, hid in state["slugs"].items()})
    for d in (out, fdir):
        if d.is_dir():
            for sub in d.iterdir():
                if sub.is_dir() and sub.name not in targets and short_slug(sub.name) and ID_RE.match(sub.name):
                    targets[sub.name] = sub.name
    changed += sum(_write(fdir / key / "index.html", feedback_page_for(root, hid, labeled.get(hid, {}), lang, key))
                   for key, hid in targets.items())
    _write(fdir / "index.html", gone_page(lang, "index").replace(t["gone"], t["all"]))

    adir = root / ACCOUNT_SITES[lang]["dir"]
    changed += int(_write(adir / "index.html", account_page_for(root, lang)))

    live_short = sum(1 for hid in state["slugs"].values() if hid in homes)
    return {"homes": len(ids), "short": live_short, "gone": sum(1 for p in pages.values() if " gone -->" in p),
            "feedback": len(targets), "changed": changed}


def links(root: Path) -> dict[str, str]:
    """home id -> short slug (or the full id) for live homes. What a text should carry."""
    root = Path(root)
    homes = read_homes(root)
    by_id = {hid: s for s, hid in load_state(root)["slugs"].items()}
    return {hid: by_id.get(hid, hid) for hid in sorted(homes)}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--site", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--lang", choices=("en", "es"))
    a = ap.parse_args()
    r = build(Path(a.site), a.lang)
    print(f"booking links: {r['homes']} homes, {r['short']} short slugs, {r['gone']} retired, "
          f"{r['feedback']} feedback links, {r['changed']} pages written")
