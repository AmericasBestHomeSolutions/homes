"""Offline tests: homes only the Mac's daily list ('Portal Mirror') has still reach the site. Synthetic rows only."""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portal_sync as ps  # noqa: E402
from test_portal_sync_crm_wins import HOMES_JS, prow  # noqa: E402

TODAY = date.today()


def mrow(address, pid, *, status="Available", days_old=0, state="IL", city="Peoria", gone=""):
    return {"Portal ID": pid, "Our ID": "", "Status": status, "Street Address": address, "City": city,
            "State": state, "Beds/Baths": "3/1", "Sq ft": "900", "Total": "60000", "Down": "2000", "Monthly": "700",
            "Listed": (TODAY - timedelta(days=days_old + 5)).isoformat(), "Days on market": "5", "Sold date": "",
            "Last seen": (TODAY - timedelta(days=days_old)).isoformat(), "Gone since": gone}


def pick(mirror, portal=()):
    return ps.mirror_rows(mirror, ps.whitelist(list(portal)), TODAY)


class Mirror(unittest.TestCase):
    def test_a_home_only_on_the_list_is_taken(self):
        row = pick([mrow("55 New St", "PROP-9")])[0]
        self.assertEqual((row["Beds"], row["Baths"], row["Price"], row["Monthly payment"]), ("3", "1", "60000", "700"))

    def test_portal_backup_wins_by_id_or_by_street(self):
        by_id = prow("1 Other Rd", "Peoria", "IL", prop="PROP-9")
        by_street = prow("55 N New Street", "Peoria", "IL", prop="PROP-1", status="Sold")
        self.assertEqual(pick([mrow("55 New St", "PROP-9")], [by_id]), [])
        self.assertEqual(pick([mrow("55 New St", "PROP-9")], [by_street]), [])

    def test_the_same_street_in_another_town_is_another_home(self):
        other = prow("55 New St", "Decatur", "IL", prop="PROP-1")
        self.assertEqual(len(pick([mrow("55 New St", "PROP-9")], [other])), 1)

    def test_a_leftover_backup_row_does_not_hide_a_relisted_home(self):
        old = prow("55 New St", "Peoria", "IL", prop="OLD", status="Not in portal")
        self.assertEqual(len(pick([mrow("55 New St", "PROP-9")], [old])), 1)

    def test_one_area_two_city_names_is_one_home(self):
        backup = prow("12 Oak St", "Centreville", "IL", prop="A", status="Sold")
        self.assertEqual(pick([mrow("12 Oak St", "B", city="Cahokia Heights")], [backup]), [])

    def test_old_and_future_rows_count_for_nothing_but_sold_and_gone_still_close(self):
        rows = [mrow("55 New St", "PROP-9", days_old=4), mrow("56 New St", "PROP-8", days_old=-30),
                mrow("57 New St", "PROP-7", gone="2026-12-01", days_old=20),
                mrow("58 New St", "PROP-6", status="Sold", gone="2026-12-01", days_old=20)]
        with redirect_stdout(io.StringIO()):
            self.assertEqual([r["Status"] for r in pick(rows)], ["Not in portal", "Sold"])

    def run_sync(self, feed_status):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "homes.js").write_text(HOMES_JS, encoding="utf-8")
            filler = [prow(f"{n} Filler Ave", "Peoria", "IL", status="Sold", prop=f"F-{n}") for n in range(100, 201)]
            (t / "portal.json").write_text(json.dumps(filler), encoding="utf-8")
            (t / "mirror.json").write_text(json.dumps([mrow("55 New St", "PROP-9")]), encoding="utf-8")
            (t / "direct.json").write_text('{"homes": []}', encoding="utf-8")
            (t / "status.json").write_text(json.dumps({"generated_at": ps.datetime.now(ps.timezone.utc).isoformat(),
                                                       "homes": [{"id": "peoria-il-55-new", "status": feed_status}]}),
                                           encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                ps.main(["--site", str(t), "--dry-run", "--portal-json", str(t / "portal.json"),
                         "--mirror-json", str(t / "mirror.json"), "--direct-json", str(t / "direct.json"),
                         "--status-json", str(t / "status.json")])
            return out.getvalue()

    def test_the_sync_adds_it(self):
        self.assertIn("1 new", self.run_sync("available"))

    def test_the_crm_sold_still_beats_the_list(self):
        text = self.run_sync("sold")
        self.assertIn("0 new", text)
        self.assertIn("Held by the CRM", text)


class CrmPendingStaysListed(unittest.TestCase):
    def test_a_listed_home_the_crm_marks_pending_gets_the_badge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "homes.js").write_text(HOMES_JS, encoding="utf-8")
            portal = ps.whitelist([prow("2207 K St", "Barling", "AR")])
            feed = {"barling-ar-2207-k": "Pending"}
            plan = ps.plan(root, portal, ps.crm_rows_from_feed(feed, portal), [], feed)
            ps.apply(root, plan, "en", geocoder=lambda *a: None)
            block = ps.blocks((root / "homes.js").read_text(encoding="utf-8"))["barling-ar-2207-k"].group(0)
            self.assertEqual(ps.field(block, "status"), "Pending")


def site_plan(portal, mirror, feed, added=()):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "homes.js").write_text(HOMES_JS, encoding="utf-8")
        if added:
            (root / "data").mkdir()
            (root / ps.MIRROR_ADDED).write_text(json.dumps(list(added)), encoding="utf-8")
        rows = ps.whitelist(list(portal))
        rows += ps.whitelist(ps.mirror_rows(mirror, rows, TODAY))
        return ps.plan(root, rows, ps.crm_rows_from_feed(feed, rows), [], feed)


class ThroughThePlan(unittest.TestCase):
    def test_a_list_row_never_touches_the_same_street_in_another_town(self):
        p = site_plan([], [mrow("2207 K St", "PROP-9", city="Elsewhere", state="AR", gone="2026-12-01")], {})
        self.assertEqual(p["retire"], [])

    def test_a_crm_sold_under_the_other_town_name_is_not_added(self):
        p = site_plan([], [mrow("12 Oak St", "PROP-9", city="Cahokia")], {"cahokiaheights-il-12-oak": "Sold"})
        self.assertEqual(p["add"], [])

    def test_the_crm_closes_a_site_home_under_the_other_town_name(self):
        site = prow("12 Oak St", "Cahokia", "IL", prop="A")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "homes.js").write_text(HOMES_JS.replace("Barling", "Cahokia").replace("barling-ar", "cahokia-il")
                                           .replace("2207 K St", "12 Oak St").replace("2207-k", "12-oak").replace('"AR"', '"IL"'), encoding="utf-8")
            sid = next(iter(ps.blocks((root / "homes.js").read_text(encoding="utf-8"))))
            feed = {ps.home_id("12 Oak St", "Cahokia Heights", "IL"): "Sold"}
            rows = ps.whitelist([site])
            plan = ps.plan(root, rows, ps.crm_rows_from_feed(feed, rows), [], feed)
            self.assertIn(sid, [r["id"] for r in plan["retire"]], sid)

    def test_a_home_the_feed_lists_itself_keeps_its_own_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "homes.js").write_text(HOMES_JS.replace("barling-ar", "cahokia-il").replace('"AR"', '"IL"'), encoding="utf-8")
            feed = {"cahokia-il-2207-k": "Available", "centreville-il-2207-k": "Sold"}
            plan = ps.plan(root, [], ps.crm_rows_from_feed(feed, []), [], feed)
            self.assertEqual(plan["retire"], [])

    def test_a_different_town_on_the_list_is_not_listed_twice(self):
        p = site_plan([], [mrow("2207 K St", "PROP-9", city="Fort Smith", state="AR")], {})
        self.assertEqual(p["add"], [])

    def test_the_crm_can_close_a_listed_home_after_the_list_goes_quiet(self):
        p = site_plan([], [], {"barling-ar-2207-k": "Sold"}, added=["barling-ar-2207-k"])
        self.assertEqual([(r["id"], r["why"]) for r in p["retire"]], [("barling-ar-2207-k", "sold")])


if __name__ == "__main__":
    unittest.main()
