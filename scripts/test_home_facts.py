"""home-facts.json matches the contractor notes and the documented schema.

    python3 scripts/test_home_facts.py
"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import listing_facts as lf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SYSTEMS = {"furnace", "plumbing", "electrical", "roof", "foundation"}


def homes():
    text = (ROOT / "homes.js").read_text(encoding="utf-8").split("const SOLD_CARDS")[0]
    rows = []
    for match in re.finditer(r'\n  \{\n    id: "([^"]+)",[\s\S]*?\n  \},', text):
        note = re.search(r'\n    contractor:\s*("(?:\\.|[^"\\])*"),', match.group(0))
        rows.append({"id": match.group(1), "contractor": json.loads(note.group(1)) if note else ""})
    return rows


class Facts(unittest.TestCase):
    def test_schema_and_seed(self):
        doc = json.loads((ROOT / "data" / "home-facts.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["version"], 1)
        self.assertRegex(doc["updated"], r"^\d{4}-\d{2}-\d{2}$")
        seeded = lf.seed_document(homes(), doc["updated"])
        self.assertEqual(doc["homes"], seeded["homes"])
        blob = json.dumps(doc)
        for banned in ("lockedPrice", "monthlyPayment", "moveIn", '"price"', '"down"'):
            self.assertNotIn(banned, blob)
        for hid, rec in doc["homes"].items():
            self.assertEqual(set(rec), {"condition", "fit"})
            for key, row in rec["condition"].items():
                self.assertIn(key, SYSTEMS)
                self.assertEqual(row["status"], "reported")
                self.assertTrue(row["en"] and row["es"] and row["source"])
                self.assertRegex(row["as_of"], r"^\d{4}-\d{2}-\d{2}$")
            blob_home = json.dumps(rec)
            for banned in ("rate", "monthly_covers", "deed_transfer", "cash_before_keys", "interest"):
                self.assertNotIn(banned, blob_home)

    def test_unnamed_systems_are_skipped(self):
        self.assertEqual(lf.notes_to_systems("full gut rehab; not livable as it stands"), {})
        mapped = lf.notes_to_systems("no electrical (copper wiring taken); furnace needs work")
        self.assertEqual(set(mapped), {"electrical", "furnace"})

    def test_prune_drops_a_home_that_left_the_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "homes.js").write_text(
                'const HOMES = [\n  {\n    id: "keep-il-1-main",\n    address: "1 Main St",\n  },\n];\n'
                'const SOLD_CARDS = [\n];\n',
                encoding="utf-8",
            )
            doc = {
                "version": 1,
                "updated": "2026-11-25",
                "homes": {
                    "keep-il-1-main": {"condition": {}, "fit": {}},
                    "gone-mo-2-oak": {"condition": {}, "fit": {}},
                },
            }
            path = root / "data" / "home-facts.json"
            path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            before = path.read_bytes()
            self.assertEqual(lf.prune_unlisted(root), ["gone-mo-2-oak"])
            left = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(list(left["homes"]), ["keep-il-1-main"])
            unchanged = path.read_bytes()
            self.assertEqual(lf.prune_unlisted(root), [])
            self.assertEqual(path.read_bytes(), unchanged)
            # A catalog we cannot read is not a reason to wipe the file.
            (root / "homes.js").write_text("const HOMES = [\n];\n", encoding="utf-8")
            kept = path.read_bytes()
            self.assertEqual(lf.prune_unlisted(root), [])
            self.assertEqual(path.read_bytes(), kept)
            self.assertNotEqual(kept, before)

    def test_portal_retire_drops_the_facts_row(self):
        import portal_sync as ps

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "homes.js").write_text(
                'const HOMES = [\n'
                '  {\n    id: "keep-il-1-main",\n    address: "1 Main St",\n'
                '    city: "Decatur",\n    state: "IL",\n    status: "Available",\n    photos: [],\n  },\n'
                '  {\n    id: "gone-mo-2-oak",\n    address: "2 Oak St",\n'
                '    city: "St. Louis",\n    state: "MO",\n    status: "Available",\n    photos: [],\n  },\n'
                '];\nconst SOLD_CARDS = [];\n',
                encoding="utf-8",
            )
            doc = {
                "version": 1,
                "updated": "2026-11-25",
                "homes": {
                    "keep-il-1-main": {"condition": {}, "fit": {}},
                    "gone-mo-2-oak": {"condition": {}, "fit": {}},
                },
            }
            (root / "data" / "home-facts.json").write_text(
                json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            ps.apply(root, {
                "add": [],
                "update": [],
                "retire": [{"id": "gone-mo-2-oak", "why": "gone"}],
                "photos": [],
                "pending": [],
            }, "en", geocoder=lambda *a: None)
            left = json.loads((root / "data" / "home-facts.json").read_text(encoding="utf-8"))
            self.assertEqual(list(left["homes"]), ["keep-il-1-main"])
            self.assertNotIn('id: "gone-mo-2-oak"', (root / "homes.js").read_text(encoding="utf-8"))
            self.assertEqual(ps.summary({"add": [], "update": [], "retire": [], "hand": [],
                                         "facts_dropped": ["gone-mo-2-oak"]}),
                             "Portal sync: 0 new, 0 terms changed, 0 retired\n\n"
                             "Home facts dropped (no longer listed): gone-mo-2-oak\n")

if __name__ == "__main__":
    unittest.main()
