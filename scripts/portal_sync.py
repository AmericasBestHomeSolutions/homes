#!/usr/bin/env python3
"""Keep the site in step with the seller portal ('Portal Backup' tab), every day.

Joe's rule: the site matches Portal Backup. This pass runs after the Mac's
"Refresh listings from master" (GitHub Actions, .github/workflows/portal-sync.yml)
and on its own each morning after the 7 AM portal backup. For one site checkout it:

* adds a home (homes.js entry, <id>.html page, sitemap line) for every Available
  portal home the site does not have yet,
* updates price, down payment, monthly payment, beds, baths and square feet when
  the portal changed them (and the dollar amounts in that home's copy and page tags),
* keeps a home the portal marks Pending on the site and sets its status to
  Pending (the page stays up; new tours are turned off). Price, down payment,
  and monthly payment are left as they are.
* retires a home the portal marks Sold (sold card + redirect, via
  scripts/sold_policy.py) or Not in portal (redirect, no sold card).
  A retired home's row in data/home-facts.json is dropped in the same pass.

When several Portal Backup rows share one home, the row that is still live wins:
Available or Pending beats a leftover Not in portal or blank status. Two live rows
that disagree (status or terms) keep the newer Last checked, or Date listed when
Last checked is empty, and that choice is named in the summary. A Sold row still
retires the home. The CRM's Sold / Pending / Deposit still beats portal Available.

Direct listings (homes a seller gave us directly, entered by staff on the CRM's /direct page) come from the CRM's
public feed, GET https://owner.getownerfinancedhomes.com/api/public/direct-homes (DIRECT_FEED_URL to override,
--direct-json offline). They go through the same add / update / photo steps as portal homes. Only staff retire one
(the feed says sold or withdrawn). A pending direct home stays listed and its status is set to Pending. A direct home missing from the feed, or a feed that can't be read, is
left exactly as it is. The feed carries public facts only (no seller, no lockbox).

The CRM also publishes one effective status per home, GET https://owner.getownerfinancedhomes.com/api/public/home-status (STATUS_FEED_URL to override, --status-json offline).
It is the CRM's only input to this pass: it closes a live site home that it marks Pending or Sold and holds back a new
portal home it marks closed. It never adds, relists or reopens a home by itself. A feed it cannot read, cannot trust,
or that is more than 36 hours old is ignored, and then no home is added or reopened.

The CRM's Sold / Pending beats the portal's Available (Joe's rule, 2026-11-13; before that the portal won).
Since 2026-12-12 the CRM status feed is the only CRM read (CRM_Properties is no longer read). A portal home (not a
direct listing) that the feed marks Sold or Pending is NOT added, and is retired if the site already shows it. The
summary lists those homes under "Held by the CRM" so a wrong CRM status can be fixed there. When the feed cannot be
read or trusted, the run fails closed: it adds no new home and reopens none (updates and retirements still run).
A sold card is taken down when its home is relisted (only when no other closed home shares its
street and city). It never adds a home with no price or monthly payment; those are listed under "check by hand".

New homes reach Portal Backup only every few days, so a home that is only in the Mac's daily 'Portal Mirror' list is
taken from there until Portal Backup has it (see mirror_rows).

Columns: besides Portal Mirror A:T (no code or seller columns), only Portal Backup A:M (Portal PROP id .. Date listed), its 'Photos link' column (found by
header name; Grok Bot's daily portal backup copies the portal's per-home photos link there), its
'Last checked' column when that header exists (a date, used only to pick between two live rows),
the photo links in R, and WhatsApp Intel B:D (address) plus the
album links in J (Photos) are requested from Google, so lockbox, seller and phone columns are
never downloaded, let alone written.

Photos: a home with no seller photos gets them from, in order, the portal's 'Photos link', a link
in the portal note (R), or a WhatsApp Intel album link for the same address. The first source that
yields photos wins. Readable without any login: public Google Drive folders, Dropbox, bit.ly to
any of these, public Google Photos albums, iCloud shared albums and iCloud photo links (share.icloud.com), public OneDrive folders,
viewthehomeonline.com listing pages, and a Google Doc that is only photos (no text).
A link that yields nothing (album no longer shared, a map pin, a CRM dashboard) is listed in the summary for a
browser pass or a new link. At most MAX_PHOTO_HOMES albums (and PHOTO_BUDGET_S seconds) per run; the
rest are picked up on later runs. Real photos replace the Street View fallback image.

Credentials: env GOOGLE_SERVICE_ACCOUNT_JSON (the key JSON, a GitHub Actions secret).
Offline: --portal-json / --crm-json (lists of row dicts; --crm-json rows are Unique ID + Property Status) instead of the
Sheets API and the status feed.

    python3 scripts/portal_sync.py --dry-run            # print the change summary, write nothing
    python3 scripts/portal_sync.py --summary-out /tmp/s # apply, write the commit message
    python3 <homes>/scripts/portal_sync.py --site . --lang es   # the Spanish site (casas)

Afterwards run the site's own post-pass (scripts/refresh_listings.py or
scripts/build_casas.py) so pages are rebuilt from home.html and dates are stamped.
This pass also writes card thumbnails and the photo manifest (scripts/card_photos.py)
after Street View, then rebuilds city-page order so seller photos stay ahead of
Street View-only homes. refresh_listings.py does that same photo pass again; the
cache skips photos that have not changed.
apply() then rebuilds titles, visible terms, city pages, hreflang and the sitemap
through scripts/seo_pages.py (the Spanish site passes lang="es"). The casas layout
pass must call seo_pages.rebuild(root, "es") after it rewrites pages, or it will
paint over that work.

Homes listed in data/excluded-homes.json (junk or duplicate ids) are taken off the site on
every run and never added back; see scripts/excluded_homes.py.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import excluded_homes  # noqa: E402  data/excluded-homes.json: ids never put on either site

SHEET_ID = "1QDLFUiBFDrKdTnhnRUHUr_pErOpNsDhnZD9AA7vRBQs"
PORTAL_RANGE = "'Portal Backup'!A:M"     # stops before Lockbox code (N)
HEADER_RANGE = "'Portal Backup'!1:1"     # header names only, to find the 'Photos link' column
MIRROR_RANGE = "'Portal Mirror'!A:T"   # the Mac's daily list of the portal: no code, seller or phone columns
MIRROR_ADDED = "data/mirror-homes.json"   # site homes that came from the daily list
MIRROR_MAX_AGE_DAYS = 3                 # a row last seen longer ago could offer a home that has since sold
MIRROR_CITY_AREAS = ({"eaststlouis", "cahokia", "cahokiaheights", "centreville", "alorton"},)   # one area, named differently by the CRM and Talo
PHOTOS_HEADER = "photos link"             # Grok Bot's portal backup writes the portal's photos link here
NOTE_RANGE = "'Portal Backup'!R:R"       # Listing note: only photo links are taken from it, the text is never published
WA_ADDR_RANGE = "'WhatsApp Intel'!B:D"    # Address, City, ST
WA_PHOTO_RANGE = "'WhatsApp Intel'!J:J"   # Photos: album links posted in the group (only links are kept)
MAX_PHOTO_HOMES = 100  # homes whose albums are downloaded per run; the rest wait for the next run
PHOTO_BUDGET_S = 600   # stop starting new album downloads after 10 minutes (workflow timeout is 20)
PORTAL_COLUMNS = ("Portal PROP id", "Address", "City", "State", "Zip", "Status", "Beds", "Baths", "Sqft",
                  "Price", "Down payment", "Monthly payment", "Date listed", "Portal photos", "Photo links")
CLOSED = re.compile(r"(?i)\b(sold|pending|not listed|deposit)\b")
CRM_WINS = re.compile(r"(?i)\b(sold|pending|deposit)\b")   # CRM status that beats the portal's Available
DIRS = {"n", "s", "e", "w", "ne", "nw", "se", "sw", "north", "south", "east", "west"}
MAX_RETIRE = 25        # a bad read must not empty the site
MIN_PORTAL_ROWS = 100
DIRECT_FEED = "https://owner.getownerfinancedhomes.com/api/public/direct-homes"
STATUS_FEED = "https://owner.getownerfinancedhomes.com/api/public/home-status"
STATUS_VALUES = {"available": "Available", "pending": "Pending", "sold": "Sold"}
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
STATUS_MAX_AGE_H = 36  # an older feed is not trusted
MAX_FEED_CLOSE = 15    # a bad status feed must not empty the site
MANUAL_HOMES = "data/manual-homes.json"
DIRECT_STATUS = {"available": "Available", "pending": "Pending", "sold": "Sold", "withdrawn": "Not in portal"}

SITES = {
    "en": {"domain": "https://getownerfinancedhomes.com",
           "terms": "30-year owner financing (contract for deed)"},
    "es": {"domain": "https://casasconfinanciamiento.com",
           "terms": "Financiamiento del dueño a 30 años (contrato de compraventa)"},
}


# ---------- ids ----------
def city_slug(city: str) -> str:
    city = (city or "").lower().replace("saint ", "st").replace("st. ", "st")
    return re.sub(r"[^a-z0-9]", "", city)


def address_key(address: str) -> tuple[str, str]:
    tokens = re.findall(r"[a-z0-9]+", (address or "").split(",")[0].lower())
    number, i = "", 0
    while i < len(tokens) and re.fullmatch(r"\d+[a-z]?", tokens[i]):
        number += tokens[i]
        i += 1
    while i < len(tokens) - 1 and tokens[i] in DIRS:
        i += 1
    return number, (tokens[i] if i < len(tokens) else "")


def home_id(address: str, city: str, state: str) -> str:
    number, street = address_key(address)
    if not number or not street or not state:
        return ""
    return f"{city_slug(city)}-{state.strip().lower()}-{number}-{street}"


def num(value):
    text = str(value if value is not None else "").replace(",", "").replace("$", "").strip()
    if not text:
        return None
    try:
        f = float(text)
    except ValueError:
        return None
    return int(f) if f == int(f) else f


def money(n) -> str:
    return f"${n:,}"


# ---------- sources ----------
def _rows(values) -> list[dict]:
    if not values:
        return []
    head = [str(h).strip() for h in values[0]]
    return [{h: str(r[i]).strip() if i < len(r) else "" for i, h in enumerate(head) if h} for r in values[1:]
            if any(str(c).strip() for c in r)]


def read_sheets() -> tuple[list[dict], list[dict], list[dict]]:
    info = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not info:
        raise SystemExit("GOOGLE_SERVICE_ACCOUNT_JSON is not set (GitHub secret). Use --portal-json for offline runs.")
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
    creds = service_account.Credentials.from_service_account_info(
        json.loads(info), scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    creds.refresh(Request())

    def batch(ranges):
        query = urllib.parse.urlencode([("ranges", r) for r in ranges] + [("majorDimension", "ROWS")])
        req = urllib.request.Request(f"https://sheets.googleapis.com/v4/spreadsheets/{SHEET_ID}/values:batchGet?{query}",
                                     headers={"Authorization": f"Bearer {creds.token}"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return [r.get("values") or [] for r in json.load(resp)["valueRanges"]]

    # Find 'Photos link' and 'Last checked' by header name, then request those columns
    # (never the lockbox/seller ones). Last checked is a date, used only when two live rows share a home.
    header = (batch([HEADER_RANGE])[0] or [[]])[0]
    photos_range = photos_column_range(header)
    checked_range = named_column_range(header, "last checked")
    ranges = [PORTAL_RANGE, NOTE_RANGE, WA_ADDR_RANGE, WA_PHOTO_RANGE]
    if photos_range:
        ranges.append(photos_range)
    if checked_range:
        ranges.append(checked_range)
    got = batch(ranges)
    portal_v, note_v, wa_addr_v, wa_photo_v = got[:4]
    extra = got[4:]
    photo_v = extra.pop(0) if photos_range else []
    checked_v = extra.pop(0) if checked_range else []
    portal = _rows(portal_v)
    # Same row order as A:M (all ranges start at row 1); keep only the links from each cell.
    notes = [(row[0] if row else "") for row in note_v[1:]]
    plinks = [(row[0] if row else "") for row in photo_v[1:]]
    checked = [(row[0] if row else "") for row in checked_v[1:]]
    by_row = {}
    for i, v in enumerate(portal_v[1:]):
        if any(str(c).strip() for c in v):
            by_row[len(by_row)] = (" ".join(album_links(plinks[i] if i < len(plinks) else "")),
                                   " ".join(photo_links(notes[i] if i < len(notes) else "")),
                                   str(checked[i]).strip() if i < len(checked) else "")
    for i, row in enumerate(portal):
        photos, links, seen = by_row.get(i, ("", "", ""))
        row["Portal photos"], row["Photo links"] = photos, links
        if seen:
            row["Last checked"] = seen
    try:   # its own request: a renamed or broken list must not stop retirements and price updates
        mirror_v = batch([MIRROR_RANGE])[0]
    except Exception as exc:
        print(f"Portal Mirror: could not be read ({type(exc).__name__}); not used")
        mirror_v = []
    return portal, wa_rows(wa_addr_v, wa_photo_v), _rows(mirror_v)


def mirror_area(city: str) -> str:
    slug = city_slug(city)
    return next((min(group) for group in MIRROR_CITY_AREAS if slug in group), slug)


def area_key(hid: str) -> tuple:
    """A home id ("city-state-number-street") with the city folded into its area."""
    city, _, rest = hid.partition("-")
    return mirror_area(city), rest


def mirror_added(root: Path) -> set[str]:
    """Ids of site homes first added from the daily list: the CRM feed may close them even without a row today."""
    try:
        return set(json.loads((root / MIRROR_ADDED).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def mirror_rows(rows: list[dict], known_rows: list[dict], today: date) -> list[dict]:
    """Portal Backup-shaped rows for homes only the Mac's daily list ('Portal Mirror') knows.

    Portal Backup now gets new homes only every few days, so the newest ones were missing from the sites. A home with a
    Portal Backup or direct row (same Portal ID, or same house number, street, city area and state) keeps that row.
    Sold stays Sold and 'Gone since' is "Not in portal" at any age; any other row counts only when the list saw it in the
    last MIRROR_MAX_AGE_DAYS."""
    def place(address, city, state):
        number, street = address_key(address)
        return (number, street, mirror_area(city), state.strip().lower()) if number and street else None

    def status_of(r):
        if r.get("Status", "").strip().lower() == "sold":
            return "Sold"
        if r.get("Gone since"):
            return "Not in portal"
        try:
            age = (today - date.fromisoformat(r.get("Last seen", ""))).days
        except ValueError:
            return ""
        return r.get("Status", "") if -1 <= age <= MIRROR_MAX_AGE_DAYS else ""

    ids = {r["Portal PROP id"] for r in known_rows} - {"", "DIRECT"}
    places = {place(r["Address"], r["City"], r["State"]) for r in known_rows   # a leftover row hides nothing
              if r["Status"].strip().lower() not in ("", "not in portal")}
    out = []
    for r in rows:
        pid, address, state = r.get("Portal ID", ""), r.get("Street Address", ""), r.get("State", "")
        status = status_of(r)
        if not status or not pid or pid in ids or place(address, r.get("City", ""), state) in places | {None}:
            continue
        beds, _, baths = r.get("Beds/Baths", "").partition("/")
        out.append({"Portal PROP id": pid, "Address": address, "City": r.get("City", ""), "State": state,
                    "Status": status, "Beds": beds.strip(), "Baths": baths.strip(), "Mirror": "1",
                    "Sqft": r.get("Sq ft", ""), "Price": r.get("Total", ""), "Down payment": r.get("Down", ""),
                    "Monthly payment": r.get("Monthly", ""), "Date listed": r.get("Listed", "")})
    if rows and not any(status_of(r) == "Available" for r in rows):
        print("Portal Mirror: no home seen lately on the daily list; it adds nothing")
    return out


def col_letter(i: int) -> str:
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def named_column_range(header: list, name: str) -> str | None:
    """'Portal Backup'!V:V for a header past column M, or None when that header is absent.

    Column M is Date listed. Anything in A:M is already in PORTAL_RANGE, and a match
    inside A:M is refused so a reused name can never pull Lockbox or seller columns.
    """
    want = name.strip().lower()
    for i, h in enumerate(header):
        if str(h).strip().lower() == want and i > 12:
            return f"'Portal Backup'!{col_letter(i)}:{col_letter(i)}"
    return None


def photos_column_range(header: list) -> str | None:
    """'Portal Backup'!V:V (or wherever the 'Photos link' header is), or None before the column exists."""
    return named_column_range(header, PHOTOS_HEADER)


def wa_rows(addr_v, photo_v) -> list[dict]:
    """WhatsApp Intel rows that carry a usable album link: address, city, state and the links only."""
    out = []
    for i, row in enumerate(addr_v[1:], 1):
        cell = photo_v[i][0] if i < len(photo_v) and photo_v[i] else ""
        links = photo_links(cell)
        if links and row and str(row[0]).strip():
            out.append({"Address": str(row[0]).strip(), "City": str(row[1]).strip() if len(row) > 1 else "",
                        "State": str(row[2]).strip() if len(row) > 2 else "", "links": links})
    return out


def load_json(path: str | None) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else []


def read_direct(url: str | None = None, fetch=None) -> list[dict] | None:
    """The CRM's direct-listings feed, or None when it can't be read (then no direct home is touched)."""
    url = url or os.environ.get("DIRECT_FEED_URL", "").strip() or DIRECT_FEED
    if not url.startswith("https://"):
        return None
    try:
        if fetch is None:
            req = urllib.request.Request(url, headers={**UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:   # noqa: S310 (https only)
                data = json.loads(resp.read(2_000_000).decode("utf-8"))
        else:
            data = fetch(url)
        homes = data.get("homes")
        return homes if isinstance(homes, list) else None
    except Exception:   # noqa: BLE001 - a down CRM must never change the site
        return None


def read_status_feed(url: str | None = None, fetch=None, data=None, now=None) -> dict[str, str] | None:
    """The CRM's status feed as {home id: Available|Pending|Sold}, or None when unreadable or untrustworthy.

    An empty list, a bad shape, an HTTP error or a bad JSON body all mean None (the feed then changes nothing).
    `data` is an already-parsed body (offline use)."""
    try:
        if data is None:
            url = url or os.environ.get("STATUS_FEED_URL", "").strip() or STATUS_FEED
            if not url.startswith("https://"):
                return None
            if fetch is None:
                req = urllib.request.Request(url, headers={**UA, "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=15) as resp:   # noqa: S310 (https only)
                    data = json.loads(resp.read(2_000_000).decode("utf-8"))
            else:
                data = fetch(url)
        if not isinstance(data, dict) or not isinstance(data.get("homes"), list) or not data["homes"]:
            return None
        if data.get("as_of") is not None:
            try:
                at = datetime.fromisoformat(str(data["as_of"]).strip().replace("Z", "+00:00"))
                if at.tzinfo is None:
                    at = at.replace(tzinfo=timezone.utc)
            except ValueError:
                print("Status feed: as_of is not a date; feed ignored")
                return None
            if (now or datetime.now(timezone.utc)) - at > timedelta(hours=STATUS_MAX_AGE_H):
                print(f"Status feed: as_of {data['as_of']} is older than {STATUS_MAX_AGE_H} hours; feed ignored")
                return None
        out, bad = {}, set()
        for h in data["homes"]:
            if not isinstance(h, dict):
                continue
            hid, st = h.get("id"), STATUS_VALUES.get(str(h.get("status") or "").strip().lower())
            if isinstance(hid, str) and SLUG_RE.match(hid.strip().lower()) and st:
                hid = hid.strip().lower()
                if out.get(hid, st) != st:
                    bad.add(hid)
                out[hid] = st
        for hid in bad:
            del out[hid]
        if bad:
            print("Status feed: conflicting statuses ignored for " + ", ".join(sorted(bad)))
        return out or None
    except Exception:   # noqa: BLE001 - a down CRM must never change the site
        return None


def direct_rows(feed: list[dict] | None) -> list[dict]:
    """Feed homes -> portal-shaped rows (same columns as Portal Backup A:M plus photos and the buyer notes)."""
    out = []
    for h in feed or []:
        if not isinstance(h, dict):
            continue
        g = lambda k: str(h.get(k) or "").strip()   # noqa: E731
        status = DIRECT_STATUS.get(g("status").lower())
        if not status or not g("address") or not g("state"):
            continue
        photos = [u for u in (h.get("photos") or []) if isinstance(u, str) and u.startswith("https://")]
        row = {"Portal PROP id": "DIRECT", "Address": g("address"), "City": g("city"), "State": g("state"),
               "Zip": g("zip"), "Status": status, "Beds": g("beds"), "Baths": g("baths"), "Sqft": g("sqft"),
               "Price": g("price"), "Down payment": g("down"), "Monthly payment": g("monthly"),
               "Date listed": g("listed"), "Portal photos": " ".join(album_links(" ".join(photos))),
               "Photo links": "", "Direct note": g("note")[:400], "Direct note es": g("note_es")[:400]}
        cond = condition_of(h)
        if cond:
            row["Condition"] = cond
        out.append(row)
    return out


DUPLEX_NOTE = {True: ("This is a duplex with two units. The price and payment are for the whole property.",
                      "Es un dúplex con dos unidades. El precio y el pago son por la propiedad completa.")}


def manual_rows(root: Path, known_rows: list[dict]) -> list[dict]:
    """data/manual-homes.json: homes staff gave us that no feed lists yet, as portal-shaped rows.

    A portal, daily-list or direct row for the same house number, street, city and state takes over."""
    try:
        homes = json.loads((Path(root) / MANUAL_HOMES).read_text(encoding="utf-8"))["homes"]
    except FileNotFoundError:
        return []
    known = {home_id(r["Address"], r["City"], r["State"]) for r in known_rows}
    out = []
    for h in homes:
        if home_id(h["address"], h["city"], h["state"]) in known:
            continue
        note = DUPLEX_NOTE.get(bool(h.get("duplex")), ("", ""))
        out.append({"Portal PROP id": "MANUAL", "Address": h["address"], "City": h["city"], "State": h["state"],
                    "Zip": h.get("zip", ""), "Status": h.get("status", "Available"), "Beds": str(h.get("beds", "")),
                    "Baths": str(h.get("baths", "")), "Sqft": str(h.get("sqft", "")), "Price": str(h.get("price", "")),
                    "Down payment": str(h.get("down", "")), "Monthly payment": str(h.get("monthly", "")),
                    "Date listed": h.get("listed", ""), "Portal photos": h.get("photos_link", ""),
                    "Photo links": "", "Direct note": note[0], "Direct note es": note[1]})
    return out


def whitelist(rows: list[dict]) -> list[dict]:
    out = [{k: str(r.get(k) or "").strip() for k in PORTAL_COLUMNS} for r in rows]
    for r, src in zip(out, rows):   # offline JSON may carry the raw note / link cell; keep only links
        if not r["Photo links"] and src.get("Listing note"):
            r["Photo links"] = " ".join(photo_links(src["Listing note"]))
        if not r["Portal photos"] and src.get("Photos link"):
            r["Portal photos"] = " ".join(album_links(src["Photos link"]))
        cond = condition_of(src)
        if cond:
            r["Condition"] = cond
        if src.get("Mirror"):
            r["Mirror"] = "1"
        checked = str(src.get("Last checked") or "").strip()
        if checked:
            r["Last checked"] = checked
    return out


# ---------- photos ----------
# Sellers put a photo link in the portal's Listing note: a public Google Drive folder, a Dropbox
# file or zip (dl=1), or a direct image URL. iCloud shared albums are not supported (no plain URL).
SHORT_HOSTS = {"bit.ly", "www.bit.ly"}   # resolved at download time; used only if it lands on Drive/Dropbox
LINK_RE = re.compile(r"https?://[^\s\"'<>]+")
MAX_PHOTOS = 15
MAX_SIDE = 1080        # keeps the published site under GitHub Pages' 1 GB limit
UA = {"User-Agent": "Mozilla/5.0 (portal-sync; +https://getownerfinancedhomes.com)"}


def photo_links(note: str) -> list[str]:
    """Album links we can read without a login, in the order they appear."""
    links = []
    for url in LINK_RE.findall(note or ""):
        url = url.rstrip(".,);>")
        host = urllib.parse.urlparse(url).netloc.lower()
        if ("drive.google.com" in host and "/folders/" in url) or "dropbox.com" in host or host in SHORT_HOSTS \
                or _is_gphotos(url) or _is_icloud(url) or _is_onedrive(url) or _is_tour(url) or _is_gdoc(url) \
                or host.startswith("talodeals-uploads-") or re.search(r"\.(jpe?g|png|webp)(\?|$)", url, re.I):
            if url not in links:
                links.append(url)
    return links


def album_links(cell: str) -> list[str]:
    """The portal's 'Photos link' cell: readable links as above, plus any other link (OneDrive, a doc,
    a tour site) so it can be listed for a browser pass instead of silently dropped."""
    links = photo_links(cell)
    for url in LINK_RE.findall(cell or ""):
        url = url.rstrip(".,);>")
        if url not in links:
            links.append(url)
    return links


def _is_gphotos(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return host == "photos.app.goo.gl" or (host == "photos.google.com" and "/share/" in url)


def _is_icloud(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return host == "share.icloud.com" or (host.endswith("icloud.com")
                                          and any(k in url for k in ("sharedalbum", "icloudlinks", "/shared/album/")))


def _is_onedrive(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return host == "1drv.ms" or host.endswith("onedrive.live.com")


def _is_tour(url: str) -> bool:
    """viewthehomeonline.com listing page (the seller's own tour site)."""
    return urllib.parse.urlparse(url).netloc.lower().endswith("viewthehomeonline.com") and bool(re.search(r"/(\d{5,})", url))


def _is_gdoc(url: str) -> bool:
    return "docs.google.com" in urllib.parse.urlparse(url).netloc.lower() and "/document/d/" in url


def readable(url: str) -> bool:
    return bool(photo_links(url))


def _get(url: str, timeout=60) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as resp:
        return resp.read()


def _drive_folder(url: str, depth: int = 0) -> list[bytes]:
    folder = re.search(r"/folders/([A-Za-z0-9_-]+)", url).group(1)
    page = _get(f"https://drive.google.com/drive/folders/{folder}").decode("utf-8", "replace")
    ids, subfolders = [], []
    for m in re.finditer(r'data-id="([A-Za-z0-9_-]{25,})"', page):
        nxt = page.find('data-id="', m.end())
        chunk = page[m.end():nxt if nxt > 0 else m.end() + 4000]
        label = re.search(r'aria-label="([^"]*)"', chunk)
        label = label.group(1) if label else ""
        if m.group(1) in ids or m.group(1) in (f for f, _ in subfolders):
            continue
        if re.search(r"\.(?:jpe?g|png|webp|heic)\b", label, re.I):
            ids.append(m.group(1))
        elif label.endswith("folder") and m.group(1) != folder:
            subfolders.append((m.group(1), label))
    if not ids and subfolders and depth == 0:
        # e.g. "New Pictures" / "Old Pictures+Video": newest first
        subfolders.sort(key=lambda f: (0 if re.search(r"(?i)\bnew\b", f[1]) else 1))
        for sub, _label in subfolders:
            got = _drive_folder(f"https://drive.google.com/drive/folders/{sub}", depth + 1)
            if got:
                return got
        return []
    return [_get(f"https://drive.usercontent.google.com/download?id={i}&export=download") for i in ids[:MAX_PHOTOS]]


def _dropbox(url: str) -> list[bytes]:
    import io
    import zipfile
    parts = urllib.parse.urlparse(url)
    q = dict(urllib.parse.parse_qsl(parts.query))
    q["dl"] = "1"
    data = _get(urllib.parse.urlunparse(parts._replace(query=urllib.parse.urlencode(q))), timeout=180)
    if data.startswith(b"[InternetShortcut]"):   # a .url file pointing at the real album
        m = re.search(rb"URL=(\S+)", data)
        inner = m.group(1).decode("utf-8", "replace") if m else ""
        return download_photos([inner]) if inner and "dropbox.com" not in inner and readable(inner) else []
    if data[:2] != b"PK":
        return [data]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(n for n in z.namelist() if re.search(r"\.(jpe?g|png|webp)$", n, re.I) and "__MACOSX" not in n)
        return [z.read(n) for n in names[:MAX_PHOTOS]]


# Google Photos: a public shared album is a plain web page that lists every photo as
# lh3.googleusercontent.com/pw/<id>; "=w2048" returns that photo as a JPEG. The photos.app.goo.gl
# short link only redirects for a mobile browser, so it is resolved with an iPhone user agent.
# Private, deleted or invite-only albums simply yield nothing. (Same method as the Mac's google_photos.py.)
MOBILE_UA = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                           "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"}
DESKTOP_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"}
GPHOTO_RE = re.compile(r"https://lh3\.googleusercontent\.com/pw/[A-Za-z0-9_-]+")


def _google_photos(url: str) -> list[bytes]:
    if "photos.app.goo.gl" in url:
        with urllib.request.urlopen(urllib.request.Request(url, headers=MOBILE_UA), timeout=60) as resp:
            url = resp.geturl()
        if "photos.google.com" not in url:
            return []
    with urllib.request.urlopen(urllib.request.Request(url, headers=DESKTOP_UA), timeout=60) as resp:
        page = resp.read().decode("utf-8", "replace")
    seen = []
    for u in GPHOTO_RE.findall(page):
        if u not in seen:
            seen.append(u)
    out = []
    for u in seen[:MAX_PHOTOS + 5]:   # a few spare for videos / broken files
        try:
            out.append(_get(f"{u}=w2048"))
        except Exception:
            continue
    return out


def _post_json(url: str, body: dict, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "text/plain", "Origin": "https://www.icloud.com", **DESKTOP_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, dict(resp.headers), json.load(resp)


# iCloud, two kinds of public link, both read the way icloud.com's own viewer reads them (no Apple ID):
#  * share.icloud.com/photos/<id> ("iCloud link"): CloudKit resolves the id to an anonymous access token,
#    then one records query lists the photos with a ready-made JPEG download URL each.
#    photos.icloud.com/shared/album/<id> (newer shared album) resolves and lists the same way.
#  * www.icloud.com/sharedalbum/#<token> (Shared Album): the sharedstreams "webstream" lists the photos,
#    "webasseturls" gives their download URLs. The first host answers 330 with the album's real host.
CK = "https://ckdatabasews.icloud.com/database/1/com.apple.photos.cloud/production"


def _icloud_link(short_id: str) -> list[bytes]:
    _s, _h, res = _post_json(f"{CK}/public/records/resolve", {"shortGUIDs": [{"value": short_id}]})
    r = (res.get("results") or [{}])[0]
    access = r.get("anonymousPublicAccess") or {}
    if not access.get("token") or not r.get("zoneID"):
        return []   # "Share not found": the seller stopped sharing it
    zone = {k: r["zoneID"][k] for k in ("zoneName", "ownerRecordName")}
    url = (access.get("databasePartition") or "https://ckdatabasews.icloud.com").rstrip("/") + \
        "/database/1/com.apple.photos.cloud/production/shared/records/query?" + \
        urllib.parse.urlencode({"publicAccessAuthToken": access["token"]})
    _s, _h, q = _post_json(url, {"query": {"recordType": "CPLAssetAndMasterByAssetDateWithoutHiddenOrDeleted"},
                                 "zoneID": zone, "resultsLimit": 200})
    out = []
    for rec in q.get("records", []):
        f = rec.get("fields", {})
        if rec.get("recordType") != "CPLMaster" or "movie" in str(f.get("itemType", {}).get("value", "")).lower():
            continue
        res_ = (f.get("resJPEGFullRes") or f.get("resJPEGMedRes") or {}).get("value") or {}
        if res_.get("downloadURL"):
            try:
                out.append(_get(res_["downloadURL"].replace("${f}", "photo.jpg")))
            except Exception:
                continue
        if len(out) >= MAX_PHOTOS:
            break
    return out


def _icloud_album(token: str) -> list[bytes]:
    b62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    n = b62.index(token[1]) * 62 + b62.index(token[2]) if token[0] == "B" else b62.index(token[1])
    host = f"p{n:02d}-sharedstreams.icloud.com"
    for _ in range(2):
        try:
            _s, _h, data = _post_json(f"https://{host}/{token}/sharedstreams/webstream", {"streamCtag": None})
        except urllib.error.HTTPError as e:
            if e.code == 330:
                host = json.loads(e.read() or b"{}").get("X-Apple-MMe-Host") or e.headers.get("X-Apple-MMe-Host")
                if host:
                    continue
            raise
        if "X-Apple-MMe-Host" in data and not data.get("photos"):
            host = data["X-Apple-MMe-Host"]
            continue
        break
    else:
        return []
    photos = [p for p in data.get("photos", []) if p.get("mediaAssetType") != "video"][:MAX_PHOTOS]
    if not photos:
        return []
    best = {}
    for p in photos:
        ders = sorted((p.get("derivatives") or {}).values(), key=lambda d: int(d.get("width") or 0))
        fit = [d for d in ders if int(d.get("width") or 0) <= 2048] or ders
        if fit:
            best[p["photoGuid"]] = fit[-1]["checksum"]
    _s, _h, urls = _post_json(f"https://{host}/{token}/sharedstreams/webasseturls", {"photoGuids": list(best)})
    items = urls.get("items", {})
    out = []
    for guid in best:
        it = items.get(best[guid])
        if it:
            try:
                out.append(_get(f"https://{it['url_location']}{it['url_path']}"))
            except Exception:
                continue
    return out


def _icloud(url: str) -> list[bytes]:
    m = re.search(r"sharedalbum/#([A-Za-z0-9_-]+)", url)
    if m:
        return _icloud_album(m.group(1))
    m = re.search(r"(?:share\.icloud\.com/photos/|icloudlinks/|photos\.icloud\.com/shared/album/)([A-Za-z0-9_-]+)", url)
    return _icloud_link(m.group(1)) if m else []


# OneDrive: a public "anyone with the link" folder is read through OneDrive's own anonymous web
# token (the same one onedrive.live.com uses for a signed-out visitor); no account is involved.
# JPEG/PNG are taken first; HEIC copies only when a folder has nothing else. Videos are skipped.
OD_TOKEN = "https://api-badgerp.svc.ms/v1.0/token"
OD_APP = "5cbed6ac-a083-4e14-b191-b4ba07653de2"
OD_API = "https://my.microsoftpersonalcontent.com/_api/v2.0/shares/{}/driveItem?$expand=children"


def _onedrive(url: str) -> list[bytes]:
    import base64
    treq = urllib.request.Request(OD_TOKEN, data=json.dumps({"appId": OD_APP}).encode(), method="POST",
                                  headers={"Content-Type": "application/json", **DESKTOP_UA})
    with urllib.request.urlopen(treq, timeout=60) as resp:
        tok = json.load(resp)
    enc = "u!" + base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
    req = urllib.request.Request(OD_API.format(enc), headers={**DESKTOP_UA, "Authorization": "Badger " + tok["token"],
                                                             "Prefer": "autoredeem"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        item = json.loads(resp.read())
    kids = item.get("children") or ([item] if item.get("file") else [])
    def kind(c):
        name, mime = c.get("name", "").lower(), (c.get("file") or {}).get("mimeType", "")
        if re.search(r"\.(jpe?g|png|webp)$", name) or mime in ("image/jpeg", "image/png", "image/webp"):
            return 0
        if re.search(r"\.(heic|heif)$", name) or "heic" in mime or "heif" in mime:
            return 1
        return None
    files = [c for c in sorted(kids, key=lambda c: c.get("name", "")) if kind(c) is not None]
    jpgs = [c for c in files if kind(c) == 0]
    out = []
    for c in (jpgs or files)[:MAX_PHOTOS]:
        dl = c.get("@content.downloadUrl") or c.get("@content.downloadUrlNoAuth")
        if dl:
            try:
                out.append(_get(dl, timeout=120))
            except Exception:
                continue
    return out


# viewthehomeonline.com: the listing's /p2/photos/<id> page lists every photo as a public S3 JPEG.
def _tour(url: str) -> list[bytes]:
    pid = re.search(r"/(\d{5,})", url).group(1)
    page = urllib.request.urlopen(urllib.request.Request(f"https://www.viewthehomeonline.com/p2/photos/{pid}",
                                                         headers=DESKTOP_UA), timeout=60).read().decode("utf-8", "replace")
    urls = list(dict.fromkeys(re.findall(rf"https://s3\.amazonaws\.com/property-documents/\d+/{pid}/[0-9a-f]+\.jpe?g", page)))
    return [_get(u) for u in urls[:MAX_PHOTOS]]


# A Google Doc shared as "anyone with the link" that is just a page of photos: its HTML export carries
# the images inline. A doc with real text (a contract, a disclosure) is never mined for images.
GDOC_MAX_TEXT = 300


def _gdoc(url: str) -> list[bytes]:
    import base64
    did = re.search(r"/document/d/([A-Za-z0-9_-]+)", url).group(1)
    page = _get(f"https://docs.google.com/document/d/{did}/export?format=html", timeout=120).decode("utf-8", "replace")
    text = re.sub(r"\s+", "", html.unescape(re.sub(r"<style.*?</style>|<[^>]+>", " ", page, flags=re.S)))
    if len(text) > GDOC_MAX_TEXT:
        return []
    out, seen = [], set()
    for src in re.findall(r'<img[^>]+src="([^"]+)"', page):
        try:
            blob = base64.b64decode(src.split(",", 1)[1]) if src.startswith("data:") else _get(html.unescape(src))
        except Exception:
            continue
        if blob not in seen:
            seen.add(blob)
            out.append(blob)
    return out[:MAX_PHOTOS]


def download_photos(links: list[str]) -> list[bytes]:
    blobs: list[bytes] = []
    for url in links:
        try:
            if urllib.parse.urlparse(url).netloc.lower() in SHORT_HOSTS:
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as resp:
                    url = resp.geturl()
                if not (("drive.google.com" in url and "/folders/" in url) or "dropbox.com" in url
                        or _is_gphotos(url) or _is_icloud(url) or _is_onedrive(url)):
                    continue
            if not readable(url):
                continue   # OneDrive, a doc, a tour site: left for a browser pass
            if _is_gphotos(url):
                blobs += _google_photos(url)
            elif _is_icloud(url):
                blobs += _icloud(url)
            elif _is_onedrive(url):
                blobs += _onedrive(url)
            elif _is_tour(url):
                blobs += _tour(url)
            elif _is_gdoc(url):
                blobs += _gdoc(url)
            elif "drive.google.com" in url:
                blobs += _drive_folder(url)
            elif "dropbox.com" in url:
                blobs += _dropbox(url)
            else:
                blobs.append(_get(url))
        except Exception as exc:  # one bad link must not stop the run
            print(f"photo link failed: {urllib.parse.urlparse(url).netloc}: {exc.__class__.__name__}")
    return blobs[:MAX_PHOTOS]


def save_photos(root: Path, hid: str, blobs: list[bytes]) -> list[str]:
    """images/<id>.jpg (hero) + images/<id>-1..N.jpg (gallery), resized like the existing files."""
    import io
    from PIL import Image, ImageOps
    try:
        import pillow_heif   # iPhone HEIC photos
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    saved = []
    for blob in blobs:
        try:
            with Image.open(io.BytesIO(blob)) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((MAX_SIDE, MAX_SIDE))
                n = len(saved) + 1
                im.save(root / "images" / f"{hid}-{n}.jpg", "JPEG", quality=72, optimize=True, progressive=True)
                if n == 1 and not (root / "images" / f"{hid}.jpg").is_file():
                    im.save(root / "images" / f"{hid}.jpg", "JPEG", quality=76, optimize=True, progressive=True)
                saved.append(f"images/{hid}-{n}.jpg")
        except Exception:
            continue   # HEIC, video or a broken file
    return saved


def gallery_on_disk(root: Path, hid: str) -> list[str]:
    files, n = [], 1
    while (root / "images" / f"{hid}-{n}.jpg").is_file():
        files.append(f"images/{hid}-{n}.jpg")
        n += 1
    return files


# ---------- Street View fallback ----------
# A home with no seller cover (images/<id>.jpg) shows images/sv/<id>.jpg instead: index.html and
# home.html already fall back to it, with the "Street view · © Google" badge. The Mac's
# fetch_streetview.py does the same with its own key; this lets the GitHub sync do it too, for
# homes the Mac never sees. Key: env GOOGLE_MAPS_API_KEY (a GitHub secret; never in git). No key,
# no fetch. The free metadata call is checked first; no imagery -> the page keeps its fallback.
SV_META = "https://maps.googleapis.com/maps/api/streetview/metadata"
SV_IMG = "https://maps.googleapis.com/maps/api/streetview"
MAX_SV = 40   # Street View fetches per run


def streetview_into(root: Path, key: str | None = None, get=None) -> dict:
    """Fetch images/sv/<id>.jpg for live homes with no cover; drop it once a real cover exists."""
    key = key if key is not None else os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    text = (root / "homes.js").read_text(encoding="utf-8")
    sv_dir = root / "images" / "sv"
    res = {"fetched": [], "none": [], "pruned": [], "skipped": 0}
    for hid, m in blocks(text).items():
        block = m.group(0)
        hero = (field(block, "heroPhoto") or "").strip()
        has_cover = (root / "images" / f"{hid}.jpg").is_file() or (hero and (root / hero).is_file())
        sv = sv_dir / f"{hid}.jpg"
        if has_cover:
            if sv.is_file():
                sv.unlink()
                res["pruned"].append(hid)
            continue
        if sv.is_file():
            continue
        address = (field(block, "address") or "").split(",")[0].strip()
        if not key or not re.match(r"\d", address) or len(res["fetched"]) + len(res["none"]) >= MAX_SV:
            res["skipped"] += 1
            continue
        loc = f"{address}, {field(block, 'city') or ''}, {field(block, 'state') or ''} {field(block, 'zip') or ''}".strip()
        try:
            q = urllib.parse.urlencode({"location": loc, "key": key})
            meta = json.loads((get or _get)(f"{SV_META}?{q}", 20))
            if meta.get("status") != "OK":
                res["none"].append(f"{hid} ({meta.get('status')})")
                continue
            q = urllib.parse.urlencode({"size": "640x640", "location": loc, "source": "outdoor",
                                        "return_error_code": "true", "key": key})
            data = (get or _get)(f"{SV_IMG}?{q}", 30)
            if data[:2] == b"\xff\xd8":
                sv_dir.mkdir(parents=True, exist_ok=True)
                sv.write_bytes(data)
                res["fetched"].append(hid)
        except Exception as exc:   # never log the URL (it carries the key)
            res["none"].append(f"{hid} ({exc.__class__.__name__})")
    return res


# ---------- homes.js ----------
BLOCK_RE = re.compile(r"\n  \{\n    id: \"([^\"]+)\",[\s\S]*?\n  \},")


def blocks(text: str) -> dict[str, re.Match]:
    return {m.group(1): m for m in BLOCK_RE.finditer(text)}


def field(block: str, key: str):
    m = re.search(rf"\n    {key}:\s*(\"(?:\\.|[^\"\\])*\"|[^,\n]*),", block)
    if not m:
        return None
    raw = m.group(1).strip()
    return json.loads(raw) if raw.startswith('"') else raw


def set_field(block: str, key: str, value) -> str:
    rendered = json.dumps(value) if isinstance(value, str) else str(value)
    return re.sub(rf"(\n    {key}:\s*)(\"(?:\\.|[^\"\\])*\"|[^,\n]*)(,)",
                  lambda m: m.group(1) + rendered + m.group(3), block, count=1)


def ensure_field(block: str, key: str, value) -> str:
    """Set key, or insert it when the home block does not have that line yet."""
    if re.search(rf"\n    {key}:", block):
        return set_field(block, key, value)
    rendered = json.dumps(value) if isinstance(value, str) else str(value)
    needle = "\n  },"
    index = block.rfind(needle)
    if index < 0:
        return block
    return block[:index] + f"\n    {key}: {rendered}," + block[index:]


def condition_of(row: dict) -> str:
    """A condition string only when the feed actually has that field. Descriptions are not mined."""
    for key in ("Condition", "condition", "Home condition", "Property condition"):
        val = row.get(key)
        if val is None:
            continue
        text = str(val).strip()
        if text:
            return text
    return ""


def reprice_text(text: str, swaps: dict[int, int]) -> str:
    """Swap old dollar amounts for new ones in one pass, so $2,000->$3,000 and $3,000->$1,000 don't collide."""
    if not swaps:
        return text
    pattern = re.compile(r"\$(" + "|".join(re.escape(f"{o:,}") for o in swaps) + r")(?![\d,]*\d)")
    lookup = {f"{o:,}": n for o, n in swaps.items()}
    return pattern.sub(lambda m: money(lookup[m.group(1)]), text)


_LIVE = {"available", "pending"}
_LEFTOVER = {"", "not in portal"}
_DATE_FORMATS = (
    "%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S",
    "%m/%d/%Y", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %I:%M %p", "%m/%d/%Y %I:%M:%S %p",
    "%m/%d/%y", "%m/%d/%y %H:%M", "%m-%d-%Y",
    "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y",
)


def _status(row: dict) -> str:
    return str(row.get("Status") or "").strip().lower()


def _is_live(row: dict) -> bool:
    return _status(row) in _LIVE


def _is_leftover(row: dict) -> bool:
    return _status(row) in _LEFTOVER


def _is_direct(row: dict) -> bool:
    return str(row.get("Portal PROP id") or "").strip() == "DIRECT"


def parse_when(value) -> datetime | None:
    """A backup date, or None. Sheet cells arrive as text (11/29/2026, 2026-11-29, with or without a time)."""
    text = str(value or "").strip()
    if not text:
        return None
    iso = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(iso)
        return dt.replace(tzinfo=None)
    except ValueError:
        pass
    candidates = [text]
    head = text.split()[0]
    if head != text:
        candidates.append(head)
    for candidate in candidates:
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt)
            except ValueError:
                continue
    return None


def _row_when(row: dict) -> tuple[datetime | None, str]:
    """Freshness of one backup row: Last checked when it is set, otherwise Date listed."""
    for key, kind in (("Last checked", "checked"), ("Date listed", "listed")):
        found = parse_when(row.get(key))
        if found:
            return found, kind
    return None, ""


def _live_conflict(a: dict, b: dict) -> bool:
    """Two live rows disagree on status or on a term the site would publish."""
    if _status(a) != _status(b):
        return True
    for key in ("Price", "Down payment", "Monthly payment", "Beds", "Baths", "Sqft"):
        if num(a.get(key)) != num(b.get(key)):
            return True
    return False


def _live_rank(row: dict, index: int) -> tuple:
    """Newer Last checked / Date listed first; then Available; then the earlier row. Missing dates sort last."""
    when, _kind = _row_when(row)
    return (1 if when else 0, when.timestamp() if when else 0.0, 1 if _status(row) == "available" else 0, -index)


def _row_label(row: dict) -> str:
    prop = str(row.get("Portal PROP id") or "").strip() or "no id"
    when, kind = _row_when(row)
    stamp = f"{kind} {when.date().isoformat()}" if when else "no date"
    status = _status(row).title() or "blank"
    return f"{status} ({prop}, {stamp})"


def index_portal_rows(rows: list[dict]) -> tuple[dict[str, dict], list[str]]:
    """One backup row per home, plus a summary line for each live-row disagreement.

    Available or Pending beats a leftover Not in portal or blank row, in either order.
    Two live rows from the same source (both portal, or both direct) that disagree keep
    the newer one. Portal versus direct is unchanged: the portal row stays unless the
    direct row is Available and the portal row is not. Sold still retires; it is not
    treated as a leftover and it is not treated as live.
    """
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for row in rows:
        hid = home_id(row["Address"], row["City"], row["State"])
        if not hid:
            continue
        if hid not in groups:
            order.append(hid)
            groups[hid] = []
        groups[hid].append(row)
    out: dict[str, dict] = {}
    notes: list[str] = []
    for hid in order:
        chosen, note = _choose_portal_row(hid, groups[hid])
        out[hid] = chosen
        if note:
            notes.append(note)
    return out, notes


def _choose_portal_row(hid: str, rows: list[dict]) -> tuple[dict, str | None]:
    if len(rows) == 1:
        return rows[0], None
    # A leftover must not sit in front of a live row and hide it. Sold and any other
    # real status stay in their original order so the old first-row / Available rule
    # still decides Sold versus Pending.
    if any(_is_live(row) for row in rows):
        pool = [row for row in rows if not _is_leftover(row)]
    else:
        pool = list(rows)
    skip: set[int] = set()
    notes: list[str] = []
    # Dates apply only when Sold (or another non-live status) is not in the pool.
    if pool and all(_is_live(row) or _is_leftover(row) for row in pool):
        for want_direct in (False, True):
            live = [(i, row) for i, row in enumerate(pool) if _is_direct(row) == want_direct and _is_live(row)]
            bodies = [row for _i, row in live]
            if len(live) < 2 or not _rows_conflict(bodies):
                continue
            best_i, best = max(live, key=lambda item: _live_rank(item[1], item[0]))
            losers = [row for i, row in live if i != best_i and _live_conflict(row, best)]
            for i, _row in live:
                if i != best_i:
                    skip.add(i)
            if losers:
                over = "; ".join(_row_label(row) for row in losers)
                notes.append(f"{hid}  kept {_row_label(best)} over {over}")
    chosen = None
    for i, row in enumerate(pool):
        if i in skip:
            continue
        chosen = row if chosen is None else _prefer_portal_row(chosen, row)
    if chosen is None:
        chosen = pool[0]
    return chosen, " | ".join(notes) if notes else None


def _rows_conflict(rows: list[dict]) -> bool:
    return any(_live_conflict(rows[i], rows[j]) for i in range(len(rows)) for j in range(i + 1, len(rows)))


def _prefer_portal_row(kept: dict, new: dict) -> dict:
    """The pre-existing rule, plus live-over-leftover. Live-versus-live dates are already collapsed."""
    if _is_live(new) and _is_leftover(kept):
        return new
    if _is_live(kept) and _is_leftover(new):
        return kept
    if _status(new) == "available" and _status(kept) != "available":
        return new
    return kept


def portal_index(rows: list[dict]) -> dict[str, dict]:
    """One row per home id. See index_portal_rows for which duplicate wins."""
    chosen, _notes = index_portal_rows(rows)
    return chosen


def match_site_id(hid: str, row: dict, site_keys: dict) -> str:
    """The site's id for a portal row: exact id, else same house number + street + state (city typos)."""
    if hid in site_keys["ids"]:
        return hid
    number, street = address_key(row["Address"])
    return site_keys["by_addr"].get((number, street, row["State"].strip().lower()), hid)


# ---------- new home text ----------
def baths_word(b) -> str:
    return f"{b:g}" if isinstance(b, float) else str(b)


def _with_note(text: str, note: str) -> str:
    note = (note or "").strip()
    return f"{text} {note if note.endswith(('.', '!', '?')) else note + '.'}" if note else text


def copy_en(r: dict) -> str:
    return _with_note(_copy_en(r), r.get("note", ""))


def copy_es(r: dict) -> str:
    return _with_note(_copy_es(r), r.get("note_es", ""))


def _copy_en(r: dict) -> str:
    sq = f" with about {r['sqft']:,} square feet" if r["sqft"] else ""
    size = (f"{r['beds']}-bedroom, {baths_word(r['baths'])}-bath " if r["beds"] and r["baths"]
            else f"{r['beds']}-bedroom " if r["beds"] else "")
    return (f"{money(r['monthly'])} a month and {money(r['down'])} to move in. This {size}"
            f"home in {r['city']}, {r['state']}{sq} gives you room to spread out and a "
            f"place that's truly yours, with no landlord deciding whether you stay. The purchase price is "
            f"{money(r['price'])}, fixed in writing when you sign, with owner financing and no bank in the middle. "
            f"It's sold as-is, so come walk through every room and judge it with your own eyes. Homes at this payment "
            f"don't sit long, so book a Tour and claim a showing time.")


def _copy_es(r: dict) -> str:
    sq = f" con unos {r['sqft']:,} pies cuadrados" if r["sqft"] else ""
    rec = "recámara" if r["beds"] == 1 else "recámaras"
    ban = "baño" if r["baths"] == 1 else "baños"
    size = (f" de {r['beds']} {rec} y {baths_word(r['baths'])} {ban}" if r["beds"] and r["baths"]
            else f" de {r['beds']} {rec}" if r["beds"] else "")
    return (f"{money(r['monthly'])} al mes y {money(r['down'])} para mudarse. Esta casa{size}"
            f" en {r['city']}, {r['state']}{sq} le da espacio de sobra y un lugar que "
            f"de verdad es suyo, sin un casero que decida si se queda. El precio de compra es {money(r['price'])}, "
            f"fijado por escrito cuando firma, con financiamiento del dueño y ningún banco en el medio. Se vende tal "
            f"como está, así que venga a recorrer cada cuarto y júzguela con sus propios ojos. Casas a este pago no se "
            f"quedan mucho tiempo, así que agende una visita y reserve su horario.")


def geocode(address: str, city: str, state: str, zipc: str):
    """Free US Census geocoder (no key). Returns (lat, lng) or None; the map skips homes without a pin."""
    q = urllib.parse.urlencode({"address": f"{address}, {city}, {state} {zipc}".strip(),
                                "benchmark": "Public_AR_Current", "format": "json"})
    try:
        with urllib.request.urlopen(f"https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?{q}",
                                    timeout=20) as resp:
            matches = json.load(resp)["result"]["addressMatches"]
        if matches:
            c = matches[0]["coordinates"]
            return round(c["y"], 6), round(c["x"], 6)
    except Exception:
        pass
    return None


def new_block(r: dict, lang: str, coords) -> str:
    lines = ["", "  {", f"    id: {json.dumps(r['id'])},", f"    address:     {json.dumps(r['address'])},"]
    if r["zip"]:
        lines.append(f"    zip:         {json.dumps(r['zip'])},")
    if lang == "es":
        lines += [f"    description: {json.dumps(copy_es(r), ensure_ascii=False)},", '    descriptionLang: "es",']
    else:
        lines.append(f"    copy:        {json.dumps(copy_en(r))},")
    if r.get("condition"):
        lines.append(f"    condition:   {json.dumps(r['condition'])},")
    lines += [f"    city:  {json.dumps(r['city'])},", f"    state: {json.dumps(r['state'])},",
              f"    beds:  {r['beds']},", f"    baths: {r['baths']},",
              f"    sqft:  {json.dumps(str(r['sqft']) if r['sqft'] else '')},"]
    if coords:
        lines += [f"    lat:   {coords[0]},", f"    lng:   {coords[1]},", '    geo:   "exact",']
    lines += ['    status: "Available",', "", f"    monthlyPayment: {r['monthly']},", f"    moveIn:         {r['down']},",
              f"    lockedPrice:    {r['price']},", f"    termText:       {json.dumps(SITES[lang]['terms'], ensure_ascii=False)},",
              "", '    heroPhoto: "",', "    photos:    [],", "  },"]
    return "\n".join(lines)


def head_block(r: dict, lang: str) -> str:
    """Canonical, Open Graph, hreflang and JSON-LD. Wording lives in scripts/seo_pages.py."""
    import seo_pages
    return seo_pages.head_tags(seo_pages.normalize(r, lang), lang, Path("."))


def write_page(root: Path, r: dict, lang: str) -> None:
    import seo_pages
    if not (root / "home.html").is_file():
        return
    home = seo_pages.normalize(r, lang)
    (root / f"{home['id']}.html").write_text(seo_pages.write_listing(root, home, lang), encoding="utf-8")


GONE_HTML = """<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta name="robots" content="noindex, nofollow"/>
<title>{title} | Americas Best Home Solutions</title>
<link rel="canonical" href="{domain}/"/>
<meta http-equiv="refresh" content="0;url=/"/>
<script>location.replace("/");</script>
</head>
<body>
<p>{title}. <a href="/">{link}</a>.</p>
</body>
</html>
"""


# ---------- the pass ----------
def _street_city(address: str, city: str, state: str) -> tuple[str, str, str]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import sold_policy
    return (sold_policy.street_name(address).lower(), city_slug(city), (state or "").strip().lower())


def closed_streets(portal_rows: list[dict], crm_rows: list[dict]) -> dict[tuple, set]:
    """(street, city, state) -> ids of homes that are really closed (portal Pending/Sold, or CRM
    closed with no Available portal row). A sold card on that street stays up while one exists."""
    available = {home_id(r.get("Address", ""), r.get("City", ""), r.get("State", ""))
                 for r in portal_rows if str(r.get("Status", "")).strip().lower() == "available"}
    out: dict[tuple, set] = {}
    for r in portal_rows:
        if str(r.get("Status", "")).strip().lower() in ("pending", "sold"):
            hid = home_id(r.get("Address", ""), r.get("City", ""), r.get("State", ""))
            out.setdefault(_street_city(r.get("Address", ""), r.get("City", ""), r.get("State", "")), set()).add(hid)
    for r in crm_rows:
        hid = str(r.get("Unique ID") or "").strip().lower()
        if CLOSED.search(str(r.get("Property Status") or "")) and hid not in available:
            key = _street_city(r.get("Street Address", ""), r.get("City", ""), r.get("State", ""))
            out.setdefault(key, set()).add(hid)
    return out


def drop_sold_cards(text: str, adds: list[dict], closed: dict) -> tuple[str, list[str]]:
    """Take down the sold card of a home that is being relisted (street + city + state match)."""
    keys = {_street_city(r["address"], r["city"], r["state"]): r["id"] for r in adds}
    m = re.search(r"const SOLD_CARDS = \[\n(.*?)\n\];", text, re.S)
    if not m or not keys:
        return text, []
    kept, dropped = [], []
    for line in m.group(1).split("\n"):
        try:
            card = json.loads(line.strip().rstrip(","))
        except ValueError:
            kept.append(line)
            continue
        key = (str(card.get("street", "")).lower(), city_slug(card.get("city", "")), str(card.get("state", "")).lower())
        hid = keys.get(key)
        if hid and not (closed.get(key, set()) - {hid}):
            dropped.append(f"{card.get('street')}, {card.get('city')}")
            continue
        kept.append(line)
    return text[:m.start(1)] + "\n".join(kept) + text[m.end(1):], dropped


def crm_rows_from_feed(status_feed: dict[str, str] | None, portal_rows: list[dict]) -> list[dict]:
    """The CRM's closed homes from its status feed, in the row shape plan() reads (Unique ID, Property Status and
    the address from the portal row with the same home id, for the sold-card street check). Available homes are left
    out: only a CRM Sold / Pending changes what the portal says. No feed -> no rows (main() then adds nothing)."""
    if not status_feed:
        return []
    where = {}
    for r in portal_rows:
        hid = home_id(r.get("Address", ""), r.get("City", ""), r.get("State", ""))
        if hid and hid not in where:
            where[hid] = r
    out = []
    for hid, st in sorted(status_feed.items()):
        if st not in ("Pending", "Sold"):
            continue
        r = where.get(hid, {})
        out.append({"Unique ID": hid, "Property Status": st, "Street Address": r.get("Address", ""),
                    "City": r.get("City", ""), "State": r.get("State", "")})
    return out


def hold_new_homes(p: dict, why: str) -> None:
    """Fail closed when the CRM's status is unknown: add no home and reopen none this run (a CRM Sold could be
    among them). Updates and retirements still run. Each held add is listed under "check by hand"."""
    held = {r["id"] for r in p["add"]}
    for r in p["add"]:
        p["hand"].append(f"{r['address']}, {r['city']} ({r['id']}): not added, {why}")
    for r in p["reopen"]:
        p["hand"].append(f"{r['address']} ({r['id']}): not reopened, {why}")
    p["add"], p["reopen"] = [], []
    p["photos"] = [x for x in p["photos"] if x["id"] not in held]


def plan(root: Path, portal_rows: list[dict], crm_rows: list[dict], wa: list[dict] | None = None,
         status_feed: dict[str, str] | None = None) -> dict:
    text = (root / "homes.js").read_text(encoding="utf-8")
    site = blocks(text)
    site_keys = {"ids": set(site), "by_addr": {}}
    for sid, m in site.items():
        number, street = address_key(field(m.group(0), "address") or "")
        st = (field(m.group(0), "state") or "").lower()
        site_keys["by_addr"].setdefault((number, street, st), sid)
    crm_closed = {str(r.get("Unique ID") or "").strip().lower(): r.get("Property Status", "")
                  for r in crm_rows if CLOSED.search(str(r.get("Property Status") or ""))}
    crm_wins = {k: v for k, v in crm_closed.items() if CRM_WINS.search(str(v))}
    portal, duplicates = index_portal_rows(portal_rows)
    excluded = excluded_homes.load(root, Path(__file__).resolve().parents[1])
    out = {"add": [], "update": [], "retire": [], "pending": [], "reopen": [], "hand": [], "photos": [], "relist": [], "held": [],
           "duplicates": duplicates,
           "closed_streets": closed_streets(portal_rows, crm_rows),
           "status_feed": {"read": None if status_feed is None else len(status_feed), "closed": 0, "refused": False}}
    portal_sids, pending_sids = mirror_added(root) & set(site), set()
    closed_areas = {area_key(k) for k in crm_wins} | {area_key(k) for k, v in (status_feed or {}).items()
                                                      if v in ("Pending", "Sold")}
    # the CRM may name a site home's town differently (Cahokia / Cahokia Heights): it still closes that home
    by_area: dict = {}
    for sid in set(site) - set(status_feed or {}):   # a home the feed lists itself has its own status
        by_area.setdefault(area_key(sid), []).append(sid)
    for key, value in list(crm_wins.items()):
        for sid in by_area.get(area_key(key), []):
            crm_wins.setdefault(sid, value)
    for key, value in list((status_feed or {}).items()):
        if value in ("Pending", "Sold"):
            for sid in by_area.get(area_key(key), []):
                if status_feed.get(sid) != "Sold":
                    status_feed = {**status_feed, sid: value}
    for hid, row in portal.items():
        sid = match_site_id(hid, row, site_keys)
        if row.get("Mirror") and area_key(sid) != area_key(hid):   # same number and street, another town
            out["hand"].append(f"{row['Address']}, {row['City']} ({hid}): the daily list and the site name different towns "
                               f"({sid}); left alone")
            continue
        feed_hold = ""
        if row.get("Portal PROP id") != "DIRECT":
            portal_sids.add(sid)
            if (status_feed or {}).get(sid) in ("Pending", "Sold"):
                feed_hold = status_feed[sid]
            if row["Status"].strip().lower() == "pending":
                pending_sids.add(sid)
        status = row["Status"].strip()
        price, down, monthly = num(row["Price"]), num(row["Down payment"]), num(row["Monthly payment"])
        crm_status = "" if row.get("Portal PROP id") == "DIRECT" else crm_wins.get(sid) or crm_wins.get(hid)
        if sid in site:
            if sid in excluded or hid in excluded:
                out["hand"].append(f"{row['Address']}, {row['City']} ({sid}): in data/excluded-homes.json; left off the site")
                continue
            block = site[sid].group(0)
            if status.lower() == "available" and crm_status:   # the CRM's Sold / Pending beats the portal's Available
                why = "pending" if re.search(r"(?i)pending", str(crm_status)) and not re.search(r"(?i)sold|deposit", str(crm_status)) else "sold"
                if why == "pending" and (field(block, "photos") or "[]").strip() == "[]":   # listed, so it needs photos
                    out["photos"].append(photo_item(sid, row))
                if why == "pending" and (field(block, "status") or "").strip().lower() == "pending":
                    continue
                out["retire"].append({"id": sid, "why": why, "address": row["Address"]})
                out["held"].append(f"{sid}  portal Available, the CRM says {crm_status}; "
                                   + ("shown as Pending" if why == "pending" else "taken off the site"))
                continue
            if status.lower() in ("available", "pending") and (field(block, "photos") or "[]").strip() == "[]":
                out["photos"].append(photo_item(sid, row))
            if status.lower() == "pending":
                if (field(block, "status") or "").strip().lower() != "pending":
                    out["pending"].append({"id": sid, "address": row["Address"]})
            elif status.lower() == "sold":
                out["retire"].append({"id": sid, "why": "sold", "address": row["Address"]})
            elif status.lower() == "not in portal":
                out["retire"].append({"id": sid, "why": "gone", "address": row["Address"]})
            elif status.lower() == "available":
                # A home the site shows Pending that the portal AND the CRM now both call Available is back on the
                # market (a deposit fell through). Nothing ever flipped it back, so the English site kept it Pending
                # while the Spanish site (rebuilt later) showed it Available. The CRM-hold and status-feed checks
                # above and below still win: a CRM Sold/Pending never reaches this line.
                if (field(block, "status") or "").strip().lower() == "pending" and not feed_hold:
                    out["reopen"].append({"id": sid, "address": row["Address"]})
                diffs = {}
                for key, value in (("lockedPrice", price), ("moveIn", down), ("monthlyPayment", monthly),
                                   ("beds", num(row["Beds"])), ("baths", num(row["Baths"])), ("sqft", num(row["Sqft"]))):
                    if value in (None, 0):
                        continue
                    old = field(block, key)
                    if num(old) != value:
                        diffs[key] = (num(old), value)
                item = {"id": sid, "address": row["Address"], "diffs": diffs}
                if row.get("Portal PROP id") == "DIRECT":
                    text = direct_copy(block, row)
                    if text:
                        item["copy"] = text
                cond = condition_of(row)
                if cond and (field(block, "condition") or "") != cond:
                    item["condition"] = cond
                if diffs or "copy" in item or "condition" in item:
                    out["update"].append(item)
            continue
        if status.lower() != "available":
            continue
        if row.get("Mirror") and area_key(hid) in closed_areas:   # the CRM may name the town differently
            out["held"].append(f"{hid}  portal Available, the CRM closed it under its town area; not added")
            continue
        if hid in excluded or sid in excluded:
            out["hand"].append(f"{row['Address']}, {row['City']} ({hid}): portal Available but in data/excluded-homes.json; not added")
            continue
        if not price or not monthly:
            out["hand"].append(f"{row['Address']}, {row['City']} ({row['Portal PROP id']}): no price or monthly payment; skipped")
            continue
        if crm_status:
            out["held"].append(f"{hid}  portal Available, the CRM says {crm_status}; not added")
            continue
        if feed_hold:   # the feed closed it on an earlier run; never put it back
            out["held"].append(f"{hid}  portal Available, the CRM status feed says {feed_hold}; not added")
            continue
        if hid in crm_closed:
            out["relist"].append(f"{hid}  portal Available, the CRM says {crm_closed[hid]}")
        added = {"id": hid, "pid": row["Portal PROP id"], "address": row["Address"], "city": row["City"],
                 "state": row["State"].strip().upper(), "zip": row["Zip"], "beds": num(row["Beds"]) or 0,
                 "baths": num(row["Baths"]) or 0, "sqft": num(row["Sqft"]), "price": price,
                 "down": down or 0, "monthly": monthly,
                 "note": row.get("Direct note", ""), "note_es": row.get("Direct note es", ""), "mirror": bool(row.get("Mirror"))}
        cond = condition_of(row)
        if cond:
            added["condition"] = cond
        out["add"].append(added)
        out["photos"].append(photo_item(hid, row))
    out["add"].sort(key=lambda r: r["id"])
    feed_closes(out, site, status_feed, portal_sids, pending_sids)
    wa_photos(out, site, wa or [], {r["id"]: r for r in out["add"]})
    return out


def feed_closes(out: dict, site: dict, status_feed: dict[str, str] | None, portal_sids: set, pending_sids: set) -> None:
    """Close live site homes the CRM status feed marks Pending or Sold. Close only; staff retire direct homes."""
    if not status_feed:
        return
    already = {r["id"] for r in out["retire"]}
    todo = [(sid, st) for sid, st in sorted(status_feed.items())
            if sid in site and st in ("Pending", "Sold") and sid not in already
            and sid in portal_sids   # only homes the portal lists this run; direct and unlisted homes are staff's
            and not (st == "Pending" and (sid in pending_sids   # the portal already handles its own Pending
                                          or (field(site[sid].group(0), "status") or "").strip().lower() == "pending"))]
    if len(todo) > MAX_FEED_CLOSE or len(out["retire"]) + len(todo) > MAX_RETIRE:
        out["status_feed"]["refused"] = True
        out["hand"].append(f"STATUS FEED REFUSED: it would close {len(todo)} live homes (feed limit {MAX_FEED_CLOSE}, "
                           f"total limit {MAX_RETIRE} with {len(out['retire'])} already retiring); "
                           "the feed part was not applied. Check the CRM feed.")
        return
    for sid, st in todo:
        out["retire"].append({"id": sid, "why": st.lower(), "address": field(site[sid].group(0), "address") or sid})
        out["held"].append(f"{sid}  the CRM status feed says {st}; "
                           + ("shown as Pending" if st == "Pending" else "taken off the site"))
    out["status_feed"]["closed"] = len(todo)


def direct_copy(block: str, row: dict) -> str | None:
    """New listing text for a direct home whose buyer note changed in the CRM, or None.

    Only the note at the end is refreshed: the text must still start with our own generated wording for the
    current terms, so hand-edited copy is never overwritten (a terms change is repriced first, the note next run)."""
    key = "description" if field(block, "description") is not None else "copy"
    current = field(block, key)
    price, monthly = num(row["Price"]), num(row["Monthly payment"])
    if current is None or not price or not monthly:
        return None
    r = {"city": row["City"], "state": row["State"].strip().upper(), "beds": num(row["Beds"]) or 0,
         "baths": num(row["Baths"]) or 0, "sqft": num(row["Sqft"]), "price": price,
         "down": num(row["Down payment"]) or 0, "monthly": monthly,
         "note": row.get("Direct note", ""), "note_es": row.get("Direct note es", "")}
    base, full = (_copy_es(r), copy_es(r)) if key == "description" else (_copy_en(r), copy_en(r))
    if current == full or not current.startswith(base):
        return None
    return full

def photo_item(hid: str, row: dict) -> dict:
    """Photo sources for one home, best first: the portal's Photos link, then links in its note."""
    tiers = [t for t in (row.get("Portal photos", "").split(), row.get("Photo links", "").split()) if t]
    return {"id": hid, "tiers": tiers, "links": [u for t in tiers for u in t]}


def wa_photos(out: dict, site: dict, wa: list[dict], added: dict) -> None:
    """Add WhatsApp Intel album links for site homes that still have no seller photos.

    A group post matches a home by house number + street word, and by city when the post names
    one; a post with no city is used only if exactly one site home has that number + street."""
    homes = {}   # id -> (number, street, city slug)
    for sid, m in site.items():
        if (field(m.group(0), "photos") or "[]").strip() == "[]":
            number, street = address_key(field(m.group(0), "address") or "")
            homes[sid] = (number, street, city_slug(field(m.group(0), "city") or ""))
    for hid, r in added.items():
        number, street = address_key(r["address"])
        homes[hid] = (number, street, city_slug(r["city"]))
    by_ns: dict[tuple, list[str]] = {}
    for hid, (number, street, _c) in homes.items():
        if number and street:
            by_ns.setdefault((number, street), []).append(hid)
    found: dict[str, list[str]] = {}
    for row in wa:
        number, street = address_key(row["Address"])
        ids = by_ns.get((number, street), [])
        city = city_slug(row.get("City", ""))
        ids = [h for h in ids if homes[h][2] == city] if city else (ids if len(ids) == 1 else [])
        for h in ids:
            found.setdefault(h, [])
            found[h] += [u for u in row["links"] if u not in found[h]]
    items = {x["id"]: x for x in out["photos"]}
    for hid, links in sorted(found.items()):
        item = items.get(hid)
        if item is None:
            item = items[hid] = {"id": hid, "tiers": [], "links": []}
            out["photos"].append(item)
        extra = [u for u in links if u not in item["links"]]
        if extra:
            item.setdefault("tiers", []).append(extra)   # WhatsApp is the last resort
            item["links"] += extra


def apply(root: Path, p: dict, lang: str, geocoder=geocode) -> None:
    js = root / "homes.js"
    text = js.read_text(encoding="utf-8")
    site = blocks(text)
    for u in p["update"]:
        m = site[u["id"]]
        block = m.group(0)
        swaps = {o: n for k, (o, n) in u["diffs"].items() if k in ("lockedPrice", "moveIn", "monthlyPayment") and o}
        for key, (_old, new) in u["diffs"].items():
            block = set_field(block, key, str(new) if key == "sqft" else new)
        block = re.sub(r'(\n    (?:copy|description):\s*)("(?:\\.|[^"\\])*")',
                       lambda mm: mm.group(1) + json.dumps(reprice_text(json.loads(mm.group(2)), swaps), ensure_ascii=False),
                       block)
        if u.get("copy"):
            block = re.sub(r'(\n    (?:copy|description):\s*)("(?:\\.|[^"\\])*")',
                           lambda mm: mm.group(1) + json.dumps(u["copy"], ensure_ascii=False), block, count=1)
        if u.get("condition"):
            block = ensure_field(block, "condition", u["condition"])
        text = text.replace(m.group(0), block, 1)
        page = root / f"{u['id']}.html"
        if page.is_file() and swaps:
            raw = page.read_text(encoding="utf-8")
            page.write_text(re.sub(r'(<meta (?:property|name)="(?:og|twitter):(?:title|description)" content=")([^"]*)',
                                   lambda mm: mm.group(1) + reprice_text(mm.group(2), swaps), raw), encoding="utf-8")
    if p["add"]:
        start = text.index("const HOMES = [")
        end = text.index("\n];", start)
        added = "".join(new_block(r, lang, geocoder(r["address"], r["city"], r["state"], r["zip"])) for r in p["add"])
        if not text[:end].rstrip().endswith(","):
            added = "," + added
        text = text[:end] + added + text[end:]
        for r in p["add"]:
            write_page(root, r, lang)
        listed = {r["id"] for r in p["add"] if r.get("mirror")}
        if listed:
            (root / MIRROR_ADDED).parent.mkdir(exist_ok=True)
            (root / MIRROR_ADDED).write_text(json.dumps(sorted(mirror_added(root) | listed), indent=1) + "\n", encoding="utf-8")
        sm = root / "sitemap.xml"
        if sm.is_file():
            d = SITES[lang]["domain"]
            lines = "".join(f"  <url><loc>{d}/{r['id']}.html</loc><lastmod>{date.today().isoformat()}</lastmod>"
                            f"<priority>0.6</priority></url>\n" for r in p["add"]
                            if f"/{r['id']}.html<" not in sm.read_text(encoding="utf-8"))
            sm.write_text(sm.read_text(encoding="utf-8").replace("</urlset>", lines + "</urlset>", 1), encoding="utf-8")
    text, p["cards_dropped"] = drop_sold_cards(text, p["add"], p.get("closed_streets", {}))
    for item in p.get("reopen") or []:
        fresh = blocks(text)
        m = fresh.get(item["id"])
        if m:
            text = text.replace(m.group(0), set_field(m.group(0), "status", "Available"), 1)
    # A CRM Pending keeps the home listed with the badge; only Sold comes down (sold_policy below skips pending).
    for item in (p.get("pending") or []) + [r for r in p["retire"] if r["why"] == "pending"]:
        fresh = blocks(text)
        m = fresh.get(item["id"])
        if not m:
            continue
        text = text.replace(m.group(0), set_field(m.group(0), "status", "Pending"), 1)
    js.write_text(text, encoding="utf-8")
    # Retire: pending/sold through the sold policy (sold card, redirect, sitemap); gone = redirect only.
    sold = {r["id"]: r["why"] for r in p["retire"] if r["why"] in ("pending", "sold")}
    gone = [r["id"] for r in p["retire"] if r["why"] == "gone"]
    if sold:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import sold_policy
        tmp = root / "data" / ".portal-sold-overrides.json"
        tmp.parent.mkdir(exist_ok=True)
        tmp.write_text(json.dumps({k: {"state": v, "sold_on": date.today().isoformat()} for k, v in sold.items()}))
        try:
            sold_policy.apply_site(root, tmp, lang=lang)
        finally:
            tmp.unlink()
    if gone:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import sold_policy
        text = sold_policy.excise_homes(js.read_text(encoding="utf-8"), set(gone))
        js.write_text(text, encoding="utf-8")
        es = lang == "es"
        for hid in gone:
            page = root / f"{hid}.html"
            if page.is_file():
                page.write_text(GONE_HTML.format(lang=lang, domain=SITES[lang]["domain"],
                                                 title="Esta casa ya no está disponible" if es else "This home is no longer available",
                                                 link="Vea las casas disponibles" if es else "See the homes available now"),
                                encoding="utf-8")
        sm = root / "sitemap.xml"
        if sm.is_file():
            kept = [l for l in sm.read_text(encoding="utf-8").splitlines(keepends=True)
                    if not any(f"/{h}.html<" in l for h in gone)]
            sm.write_text("".join(kept), encoding="utf-8")
    photos_into(root, p)
    text = js.read_text(encoding="utf-8")
    count = len(re.findall(r'\n    id: "', text.split("const SOLD_CARDS")[0]))
    text = re.sub(r"\((\d+) live,", f"({count} live,", text, count=1)
    text = re.sub(r"\((\d+), generadas", f"({count}, generadas", text, count=1)
    js.write_text(text, encoding="utf-8")
    import listing_facts
    p["facts_dropped"] = listing_facts.prune_unlisted(root)
    import seo_pages
    seo_pages.rebuild(root, lang)


def photos_into(root: Path, p: dict, fetch=download_photos, clock=None) -> None:
    """Fill the photos array of homes that have none: files already in images/ first, else the
    portal's Photos link, else the note link, else WhatsApp (first source with photos wins)."""
    import time
    clock = clock or time.monotonic
    start = clock()
    js = root / "homes.js"
    text = js.read_text(encoding="utf-8")
    site = blocks(text)
    p.setdefault("photo_result", {})
    p.setdefault("photo_failed", {})
    p.setdefault("photo_waiting", [])
    fetched = 0
    for item in p.get("photos", []):
        hid = item["id"]
        if hid not in site:
            continue
        files = gallery_on_disk(root, hid)
        tiers = item.get("tiers") or ([item["links"]] if item.get("links") else [])
        if not files and tiers:
            if fetched >= MAX_PHOTO_HOMES or clock() - start > PHOTO_BUDGET_S:
                p["photo_waiting"].append(hid)
                continue
            fetched += 1
            for tier in tiers:
                files = save_photos(root, hid, fetch(tier))
                if files:
                    break
            if not files:
                p["photo_failed"][hid] = item.get("links") or [u for t in tiers for u in t]
        if not files:
            continue
        block = site[hid].group(0)
        new = re.sub(r"\n    photos:\s*\[\s*\],", "\n    photos:    " + json.dumps(files) + ",", block, count=1)
        if new != block:
            text = text.replace(block, new, 1)
            p["photo_result"][hid] = len(files)
    js.write_text(text, encoding="utf-8")


def refresh_generated_checksums(site: Path) -> list[str]:
    """Re-stamp the digests of GENERATED data files (data/*.json) in SHARED_SHA256SUMS.txt.

    The sync rewrites data/buyer-index.json and data/home-facts.json whenever a home changes, but nothing
    updated their digests, so "Site checks" went red after most syncs. Code files (scripts/, *.js) are NOT
    touched: those digests still catch a hand edit that was not copied to the sister site.
    """
    import hashlib
    path = site / "SHARED_SHA256SUMS.txt"
    if not path.exists():
        return []
    changed, out = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and not line.lstrip().startswith("#") and parts[1].startswith("data/") and parts[1].endswith(".json"):
            target = site / parts[1]
            if target.exists():
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                if digest != parts[0]:
                    changed.append(parts[1])
                    line = f"{digest}  {parts[1]}"
        out.append(line)
    if changed:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return changed


def summary(p: dict) -> str:
    n = lambda k: len(p[k])
    sv = p.get("streetview") or {}
    ph = len(p.get("photo_result", {}))
    lines = [f"Portal sync: {n('add')} new, {n('update')} terms changed, "
             + f"{sum(r['why'] != 'pending' for r in p['retire'])} retired"
             + (f", {n('reopen')} back on the market" if p.get("reopen") else "")
             + (f", photos for {ph}" if ph else ""), ""]
    for r in p["add"]:
        lines.append(f"+ {r['id']}  {r['address']}, {r['city']} {r['state']}  {money(r['price'])} / "
                     f"{money(r['down'])} down / {money(r['monthly'])}/mo  ({r['pid']})")
    for u in p["update"]:
        lines.append(f"~ {u['id']}  " + ", ".join([f"{k} {o}→{nv}" for k, (o, nv) in u["diffs"].items()]
                                                  + (["buyer note updated"] if u.get("copy") else [])))
    for r in p["retire"]:
        mark = "~" if r["why"] == "pending" else "-"   # a Pending home stays on the site
        lines.append(f"{mark} {r['id']}  {r['why']}")
    if p.get("facts_dropped"):
        lines.append("Home facts dropped (no longer listed): " + ", ".join(p["facts_dropped"]))
    for hid, n in p.get("photo_result", {}).items():
        lines.append(f"* {hid}  {n} photos")
    if p.get("photo_failed"):
        lines += ["", "Photo links that gave no photos (browser pass or ask for a new link):"]
        for hid, links in p["photo_failed"].items():
            lines.append(f"  {hid}  " + " ".join(link_label(u) for u in links))
    if p.get("photo_waiting"):
        lines += ["", f"Albums waiting for the next run ({len(p['photo_waiting'])}): " + ", ".join(p["photo_waiting"])]
    if sv.get("fetched") or sv.get("pruned"):
        lines += ["", f"Street View: {len(sv.get('fetched', []))} fetched, {len(sv.get('pruned', []))} replaced by seller photos"]
    if sv.get("none"):
        lines += ["", "No Street View imagery (page keeps its fallback): " + ", ".join(sv["none"])]
    sf = p.get("status_feed")
    if sf:
        lines += ["", "Status feed: not read; no new homes added and none reopened" if sf["read"] is None else
                  f"Status feed: {sf['read']} homes read, {sf['closed']} closed on the site"
                  + (" (REFUSED: too many at once)" if sf["refused"] else "")]
    if p.get("reopen"):
        lines += ["", "Back on the market (portal and CRM say Available; site showed Pending):"] + [f"  {x['id']}" for x in p["reopen"]]
    if p.get("relist"):
        lines += ["", "Relisted (the CRM said closed, portal says Available; fix whichever is wrong):"] + [f"  {h}" for h in p["relist"]]
    if p.get("duplicates"):
        lines += ["", "Duplicate backup rows (two live rows disagreed; kept the newer one):"] + [f"  {h}" for h in p["duplicates"]]
    if p.get("held"):
        lines += ["", "Held by the CRM (CRM Sold / Pending beats the portal's Available; fix the home in the CRM if it is wrong):"] + [f"  {h}" for h in p["held"]]
    if p.get("cards_dropped"):
        lines += ["", "Sold cards taken down: " + "; ".join(p["cards_dropped"])]
    cards = p.get("cards") or {}
    if cards:
        lines += ["", f"Card photos: {cards.get('encoded', 0)} encoded, {cards.get('cached', 0)} unchanged, "
                  f"{cards.get('real', 0)} with seller photos, {cards.get('street', 0)} street view only"]
    if p["hand"]:
        lines += ["", "Check by hand:"] + [f"  {h}" for h in p["hand"]]
    return "\n".join(lines) + "\n"


def link_label(url: str) -> str:
    """Host plus a short tail: enough to find the album, without pasting a full share token into git."""
    parts = urllib.parse.urlparse(url)
    kind = ("Google Photos" if _is_gphotos(url) else "iCloud" if _is_icloud(url) else
            "Drive" if "drive.google.com" in parts.netloc else "Dropbox" if "dropbox.com" in parts.netloc else parts.netloc)
    return f"[{kind} …{(parts.path + parts.fragment).rstrip('/')[-6:]}]"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--site", type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument("--lang", choices=("en", "es"), default="en")
    ap.add_argument("--portal-json")
    ap.add_argument("--crm-json")
    ap.add_argument("--wa-json", help="offline WhatsApp Intel rows: [{Address, City, State, Photos}]")
    ap.add_argument("--direct-json", help="offline CRM direct-listings feed: {\"homes\": [...]}")
    ap.add_argument("--mirror-json", help="offline Portal Mirror rows, keyed by the tab's headers")
    ap.add_argument("--status-json", help="offline CRM status feed: {\"homes\": [{id, status}]}")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--summary-out", type=Path)
    ap.add_argument("--force", action="store_true", help="allow more than MAX_RETIRE retirements")
    a = ap.parse_args(argv)
    # data/excluded-homes.json first: needs no Google key, so it holds even if the sheet read fails
    homes_repo = Path(__file__).resolve().parents[1]
    if a.dry_run:
        ex = sorted(i for i in excluded_homes.load(a.site, homes_repo) if f'id: "{i}"' in (a.site / "homes.js").read_text(encoding="utf-8"))
    else:
        ex = excluded_homes.apply(a.site, a.lang, extra=(homes_repo,))
    if ex:
        print("Excluded (data/excluded-homes.json), taken off the site: " + ", ".join(ex))
    if a.portal_json:
        portal = load_json(a.portal_json)
        wa = [{"Address": r.get("Address", ""), "City": r.get("City", ""), "State": r.get("State", ""),
               "links": photo_links(r.get("Photos", ""))} for r in load_json(a.wa_json)]
        wa = [r for r in wa if r["links"]]
        mirror = [{k: str(v or "").strip() for k, v in r.items()} for r in load_json(a.mirror_json)]
    else:
        portal, wa, mirror = read_sheets()
    portal = whitelist(portal)
    if len(portal) < MIN_PORTAL_ROWS:
        raise SystemExit(f"Portal Backup returned {len(portal)} rows (< {MIN_PORTAL_ROWS}); refusing to sync.")
    if a.direct_json:
        feed = (json.loads(Path(a.direct_json).read_text(encoding="utf-8")) or {}).get("homes")
    else:
        feed = read_direct()
    direct = direct_rows(feed)
    # without the direct feed a list row could not tell a staff-entered home apart, so the list waits
    extra = whitelist(mirror_rows(mirror, portal + direct, date.today())) if feed is not None else []
    if extra:
        print(f"Portal Mirror: {len(extra)} homes not yet in Portal Backup")
    portal = portal + extra
    print(f"Direct listings: {len(direct)} from the CRM feed" if feed is not None
          else "Direct listings: feed not read; direct homes left as they are")
    # After the portal rows, so a home on both keeps the portal's row unless the direct row is
    # Available and the portal row is not. Two live portal rows are picked by date inside index_portal_rows.
    portal = portal + direct
    portal = portal + manual_rows(a.site, portal)
    if a.status_json:
        status = read_status_feed(data=json.loads(Path(a.status_json).read_text(encoding="utf-8")))
    else:
        status = read_status_feed()
    # The CRM decides Sold / Pending (2026-12-12): its status feed is the only CRM read. CRM_Properties is no longer
    # read. --crm-json (offline) still feeds plan() directly, for tests and dry runs.
    crm = load_json(a.crm_json) if a.crm_json else crm_rows_from_feed(status, portal)
    if status is None:
        print("Status feed: not read; no new homes added and none reopened this run")
    p = plan(a.site, portal, crm, wa, status)
    if status is None and not a.crm_json:
        hold_new_homes(p, "the CRM status feed could not be read")
    if len(p["retire"]) > MAX_RETIRE and not a.force:
        raise SystemExit(f"{len(p['retire'])} homes would be retired (> {MAX_RETIRE}); refusing without --force.")
    pending = [x for x in p["photos"] if x["links"] or gallery_on_disk(a.site, x["id"])]
    if not a.dry_run and (p["add"] or p["update"] or p["retire"] or p["reopen"] or p["pending"] or pending):
        apply(a.site, p, a.lang)
    if not a.dry_run:
        p["streetview"] = streetview_into(a.site)
        import card_photos
        p["cards"] = card_photos.sync(a.site)
        import seo_pages
        seo_pages.rebuild(a.site, a.lang)
        card_photos.stamp_first_screen(a.site)
        refresh_generated_checksums(a.site)   # last: after every generated data file is final
    elif a.dry_run:
        for x in pending:
            print(f"* {x['id']}  photos from {len(x['links'])} link(s)")
    text = summary(p)
    print(text)
    if a.summary_out:
        a.summary_out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
