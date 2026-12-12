"""Offline tests: the CRM status feed is the sync's only CRM input (2026-12-12). Synthetic rows only."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portal_sync as ps  # noqa: E402
from test_portal_sync_crm_wins import HOMES_JS, prow  # noqa: E402

NEW = prow("55 New St", "Peoria", "IL", prop="PROP-9")
NEW_ID = "peoria-il-55-new"


def plan(portal, feed):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "homes.js").write_text(HOMES_JS, encoding="utf-8")
        return ps.plan(root, list(portal), ps.crm_rows_from_feed(feed, portal), [], feed)


class FeedOnly(unittest.TestCase):
    def test_crm_properties_is_not_read(self):
        self.assertFalse(hasattr(ps, "CRM_RANGE"))
        self.assertNotIn("'CRM_Properties'", Path(ps.__file__).read_text(encoding="utf-8"))

    def test_feed_rows_keep_only_closed_homes_with_portal_address(self):
        rows = ps.crm_rows_from_feed({NEW_ID: "Sold", "barling-ar-2207-k": "Available", "x-il-1-a": "Pending"}, [NEW])
        self.assertEqual([(r["Unique ID"], r["Property Status"], r["Street Address"]) for r in rows],
                         [(NEW_ID, "Sold", "55 New St"), ("x-il-1-a", "Pending", "")])
        self.assertEqual(ps.crm_rows_from_feed(None, [NEW]), [])

    def test_new_portal_home_the_feed_closes_is_not_added(self):
        p = plan([NEW], {NEW_ID: "Sold"})
        self.assertEqual(p["add"], [])
        self.assertTrue(any(NEW_ID in h for h in p["held"]))

    def test_new_portal_home_the_feed_has_open_is_added(self):
        p = plan([NEW], {NEW_ID: "Available"})
        self.assertEqual([r["id"] for r in p["add"]], [NEW_ID])

    def test_site_home_the_feed_closes_is_retired(self):
        p = plan([prow("2207 K St", "Barling", "AR")], {"barling-ar-2207-k": "Pending"})
        self.assertEqual([(r["id"], r["why"]) for r in p["retire"]], [("barling-ar-2207-k", "pending")])

    def test_no_feed_fails_closed(self):
        p = plan([NEW], None)
        self.assertEqual([r["id"] for r in p["add"]], [NEW_ID])  # plan alone would add it
        ps.hold_new_homes(p, "the CRM status feed could not be read")
        self.assertEqual((p["add"], p["reopen"]), ([], []))
        self.assertNotIn(NEW_ID, [x["id"] for x in p["photos"]])
        self.assertTrue(any(NEW_ID in h and "not added" in h for h in p["hand"]))


if __name__ == "__main__":
    unittest.main()
