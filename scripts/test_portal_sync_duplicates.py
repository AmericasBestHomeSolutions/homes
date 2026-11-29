"""Offline tests: a stale Portal Backup row must not hide the live one. Synthetic rows only."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portal_sync as ps  # noqa: E402
from test_portal_sync_crm_wins import prow  # noqa: E402

HID = "decatur-il-100-example"
ADDR, CITY, STATE = "100 Example Ave", "Decatur", "IL"
SITE = (
    'const HOMES = [\n  {\n    id: "decatur-il-100-example",\n    address:     "100 Example Ave",\n'
    '    city:  "Decatur",\n    state: "IL",\n    status: "Available",\n'
    '    beds:  3,\n    baths: 1,\n    sqft:  "1200",\n'
    '    monthlyPayment: 700,\n    moveIn:         3000,\n    lockedPrice:    60000,\n'
    '    photos:    ["a.jpg"],\n  },\n];\nconst SOLD_CARDS = [];\n'
)


def row(status, prop, listed="", checked="", price="60000", address=ADDR, city=CITY, state=STATE):
    data = prow(address, city, state, status=status, prop=prop)
    data["Price"] = price
    data["Date listed"] = listed
    if checked:
        data["Last checked"] = checked
    return data


def plan(portal, crm=(), site=SITE, feed=None):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "homes.js").write_text(site, encoding="utf-8")
        return ps.plan(root, list(portal), list(crm), [], feed)


class DuplicateRows(unittest.TestCase):
    def test_pending_beats_stale_not_in_portal(self):
        live = row("Pending", "PROP-NEW", "2026-11-20")
        for stale in (row("Not in portal", "PROP-OLD", "2020-01-01"), row("NOT IN PORTAL", "PROP-OLD"),
                      row("", "PROP-OLD"), row("  ", "PROP-BLANK")):
            for rows in ([stale, live], [live, stale]):
                p = plan(rows)
                self.assertEqual(p["retire"], [], rows)
                self.assertEqual([item["id"] for item in p["pending"]], [HID], rows)
                self.assertEqual(p["duplicates"], [], rows)

    def test_available_beats_stale_not_in_portal(self):
        live = row("Available", "PROP-NEW", "2026-11-20")
        for stale in (row("Not in portal", "PROP-OLD", "2019-05-01"), row("", "PROP-OLD")):
            for rows in ([stale, live], [live, stale]):
                p = plan(rows)
                self.assertEqual((p["retire"], p["pending"], p["update"]), ([], [], []), rows)
                self.assertEqual(p["duplicates"], [], rows)

    def test_sold_still_retires(self):
        sold, stale, pending = row("Sold", "PROP-S", "2026-11-01"), row("Not in portal", "PROP-OLD"), row("Pending", "PROP-P")
        self.assertEqual([(r["id"], r["why"]) for r in plan([sold])["retire"]], [(HID, "sold")])
        # A leftover after Sold does not put the home back.
        self.assertEqual(plan([sold, stale])["retire"][0]["why"], "sold")
        # A leftover first still takes the home off the site. Sold ahead of Pending does too.
        self.assertEqual(len(plan([stale, sold])["retire"]), 1)
        self.assertEqual(plan([sold, pending])["retire"][0]["why"], "sold")
        self.assertEqual(plan([stale, sold, pending])["retire"][0]["why"], "sold")
        self.assertEqual(plan([stale, sold, pending])["pending"], [])
        # An earlier Pending still beats a later Sold, leftover or not. That is the old order rule.
        self.assertEqual(plan([pending, sold])["retire"], [])
        self.assertEqual([item["id"] for item in plan([stale, pending, sold])["pending"]], [HID])

    def test_two_live_rows_keep_the_newer_and_log_it(self):
        older = row("Available", "PROP-1", "2024-01-01")
        newer = row("Pending", "PROP-2", "2026-11-20")
        for rows in ([older, newer], [newer, older]):
            p = plan(rows)
            self.assertEqual(p["retire"], [])
            self.assertEqual([item["id"] for item in p["pending"]], [HID])
            text = ps.summary(p)
            self.assertIn("Duplicate backup rows (two live rows disagreed; kept the newer one):", text)
            self.assertIn(f"{HID}  kept Pending (PROP-2, listed 2026-11-20) over Available (PROP-1, listed 2024-01-01)", text)

        flipped = plan([row("Pending", "PROP-2", "2024-01-01"), row("Available", "PROP-1", "2026-11-20")])
        self.assertEqual(flipped["pending"], [])
        self.assertEqual(flipped["retire"], [])
        self.assertIn("kept Available (PROP-1, listed 2026-11-20)", ps.summary(flipped))

        # Same date: Available, then the earlier row. Still logged, still deterministic.
        tied = plan([row("Pending", "PROP-2", "2026-11-20"), row("Available", "PROP-1", "2026-11-20")])
        self.assertEqual(tied["pending"], [])
        self.assertIn("kept Available (PROP-1, listed 2026-11-20) over Pending (PROP-2, listed 2026-11-20)", ps.summary(tied))

    def test_last_checked_beats_date_listed(self):
        old_check = row("Available", "PROP-1", listed="2026-11-28", checked="2020-01-01")
        new_check = row("Pending", "PROP-2", listed="2020-06-01", checked="2026-11-29")
        p = plan([old_check, new_check])
        self.assertEqual([item["id"] for item in p["pending"]], [HID])
        self.assertIn("kept Pending (PROP-2, checked 2026-11-29)", ps.summary(p))

    def test_newer_available_price_wins_when_both_are_live(self):
        older = row("Available", "PROP-1", "2024-01-01", price="60000")
        newer = row("Available", "PROP-2", "2026-11-20", price="62000")
        for rows in ([older, newer], [newer, older]):
            p = plan(rows)
            self.assertEqual(p["update"][0]["diffs"]["lockedPrice"], (60000, 62000))
            self.assertIn("kept Available (PROP-2, listed 2026-11-20)", ps.summary(p))

    def test_agreeing_live_rows_are_not_logged(self):
        p = plan([row("Available", "PROP-1", "2024-01-01"), row("Available", "PROP-2", "2026-11-20")])
        self.assertEqual((p["retire"], p["pending"], p["update"], p["duplicates"]), ([], [], [], []))

    def test_crm_sold_still_beats_the_live_available_row(self):
        p = plan([row("Not in portal", "PROP-OLD"), row("Available", "PROP-NEW")],
                 crm=[{"Unique ID": HID, "Property Status": "Sold"}])
        self.assertEqual([(r["id"], r["why"]) for r in p["retire"]], [(HID, "sold")])
        self.assertEqual(len(p["held"]), 1)
        self.assertIn("Held by the CRM", ps.summary(p))

    def test_direct_available_still_replaces_portal_pending(self):
        # The direct row is older on purpose: dates must not overturn this rule.
        portal_pending = row("Pending", "PROP-P", "2026-11-20")
        direct = row("Available", "DIRECT", "2020-01-01", price="61000")
        p = plan([portal_pending, direct])
        self.assertEqual((p["retire"], p["pending"]), ([], []))
        self.assertEqual(p["update"][0]["diffs"]["lockedPrice"], (60000, 61000))
        self.assertEqual(p["duplicates"], [])

    def test_portal_pending_beats_direct_withdrawn(self):
        p = plan([row("Not in portal", "DIRECT"), row("Pending", "PROP-P", "2026-11-20")])
        self.assertEqual(p["retire"], [])
        self.assertEqual([item["id"] for item in p["pending"]], [HID])

    def test_feed_sold_still_closes_and_feed_pending_does_not_double(self):
        stale, live = row("Not in portal", "PROP-OLD"), row("Pending", "PROP-NEW")
        p = plan([stale, live], feed={HID: "Pending"})
        self.assertEqual(p["retire"], [])
        self.assertEqual([item["id"] for item in p["pending"]], [HID])
        p = plan([stale, live], feed={HID: "Sold"})
        self.assertEqual([(r["id"], r["why"]) for r in p["retire"]], [(HID, "sold")])

    def test_one_sold_home_retires_once(self):
        p = plan([row("Sold", "PROP-S"), row("Not in portal", "PROP-OLD"), row("Sold", "PROP-S2")])
        self.assertEqual(len(p["retire"]), 1)

    def test_pending_is_written_in_both_languages(self):
        rows = [row("Not in portal", "PROP-OLD"), row("Pending", "PROP-NEW")]
        for lang in ("en", "es"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "homes.js").write_text(SITE, encoding="utf-8")
                p = ps.plan(root, rows, [], [])
                ps.apply(root, p, lang, geocoder=lambda *a: None)
                text = (root / "homes.js").read_text(encoding="utf-8")
                self.assertIn('status: "Pending"', text)
                self.assertIn(HID, text)
                self.assertIn("lockedPrice:    60000", text)

    def test_spanish_dry_run_keeps_pending_and_logs_the_live_conflict(self):
        conflict = "decatur-il-200-sample"
        site = SITE.replace(
            "];\nconst SOLD_CARDS = [];",
            '  {\n    id: "decatur-il-200-sample",\n    address:     "200 Sample St",\n'
            '    city:  "Decatur",\n    state: "IL",\n    status: "Available",\n'
            '    photos:    ["a.jpg"],\n  },\n];\nconst SOLD_CARDS = [];',
        )
        portal = [
            row("Not in portal", "PROP-OLD"),
            row("Pending", "PROP-NEW", "2026-11-20"),
            row("Available", "PROP-1", "2024-01-01", address="200 Sample St"),
            row("Pending", "PROP-2", "2026-11-20", address="200 Sample St"),
        ]
        portal += [prow(f"{n} Z St", "Zed", "IL", prop=f"F-{n}") for n in range(120)]
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "homes.js").write_text(site, encoding="utf-8")
            (t / "portal.json").write_text(json.dumps(portal))
            (t / "crm.json").write_text("[]")
            (t / "status.json").write_text(json.dumps({"homes": [{"id": "zed-il-0-z", "status": "Available"}]}))
            (t / "direct.json").write_text(json.dumps({"homes": []}))
            out = t / "summary.txt"
            with redirect_stdout(io.StringIO()):
                rc = ps.main(["--site", str(t), "--lang", "es", "--dry-run",
                              "--portal-json", str(t / "portal.json"), "--crm-json", str(t / "crm.json"),
                              "--status-json", str(t / "status.json"), "--direct-json", str(t / "direct.json"),
                              "--summary-out", str(out)])
            self.assertEqual(rc, 0)
            text = out.read_text(encoding="utf-8")
            self.assertNotIn(f"- {HID}  ", text)
            self.assertNotIn(f"- {conflict}  ", text)
            self.assertIn(f"{conflict}  kept Pending (PROP-2, listed 2026-11-20)", text)
            self.assertEqual((t / "homes.js").read_text(encoding="utf-8"), site)


class DatesAndColumns(unittest.TestCase):
    def test_parse_when(self):
        self.assertEqual(ps.parse_when("2026-11-20").date().isoformat(), "2026-11-20")
        self.assertEqual(ps.parse_when("11/29/2026").date().isoformat(), "2026-11-29")
        self.assertEqual(ps.parse_when("11/29/2026 7:35 AM").hour, 7)
        self.assertEqual(ps.parse_when("2026-11-29T15:04:00Z").hour, 15)
        self.assertIsNone(ps.parse_when(""))
        self.assertIsNone(ps.parse_when("not a date"))

    def test_last_checked_column_is_outside_a_to_m(self):
        head = ["Portal PROP id"] + [f"c{i}" for i in range(1, 21)] + ["Last checked"]
        self.assertEqual(ps.named_column_range(head, "last checked"), "'Portal Backup'!V:V")
        self.assertIsNone(ps.named_column_range(["Last checked", "Address"], "Last checked"))
        self.assertIsNone(ps.named_column_range(["Portal PROP id", "Address"], "last checked"))

    def test_whitelist_keeps_last_checked_and_drops_private_columns(self):
        kept = ps.whitelist([{"Portal PROP id": "PROP-1", "Status": "Pending", "Last checked": " 2026-11-29 ",
                              "Lockbox code": "1234", "Seller phone": "555"}])[0]
        self.assertEqual(kept["Last checked"], "2026-11-29")
        self.assertNotIn("Lockbox code", kept)
        self.assertNotIn("Seller phone", kept)


if __name__ == "__main__":
    unittest.main()
