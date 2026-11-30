"""Offline tests for portal_sync.streetview_into (no network, no real API key)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portal_sync as ps  # noqa: E402

# Minimal JPEG SOI; streetview_into only checks the first two bytes.
JPEG = b"\xff\xd8\xff\xd9"


def _homes_js(*homes: dict) -> str:
    chunks = []
    for home in homes:
        lines = ["  {", f'    id: "{home["id"]}",']
        for key, value in home.items():
            if key == "id":
                continue
            lines.append(f"    {key}: {json.dumps(value, ensure_ascii=False)},")
        lines.append("  },")
        chunks.append("\n".join(lines))
    return "const HOMES = [\n" + "\n".join(chunks) + "\n];\n"


def _write_site(root: Path, *homes: dict) -> None:
    (root / "homes.js").write_text(_homes_js(*homes), encoding="utf-8")
    (root / "images").mkdir(exist_ok=True)
    (root / "images" / "sv").mkdir(exist_ok=True)


PRAIRIE = {
    "id": "decatur-il-2109-prairie",
    "address": "2109 E Prairie",
    "city": "Decatur",
    "state": "IL",
    "zip": "62521",
    "heroPhoto": "",
    "photos": [],
}


class StreetViewInto(unittest.TestCase):
    def test_no_key_skips_fetch_and_leaves_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_site(root, PRAIRIE)
            calls = []

            def get(url, timeout=20):
                calls.append(url)
                raise AssertionError("must not call Street View without a key")

            result = ps.streetview_into(root, key="", get=get)
            self.assertEqual(result["fetched"], [])
            self.assertEqual(result["none"], [])
            self.assertEqual(result["pruned"], [])
            self.assertGreaterEqual(result["skipped"], 1)
            self.assertFalse((root / "images" / "sv" / "decatur-il-2109-prairie.jpg").is_file())
            self.assertEqual(calls, [])

    def test_metadata_miss_keeps_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_site(root, PRAIRIE)

            def get(url, timeout=20):
                if "streetview/metadata" in url:
                    return json.dumps({"status": "ZERO_RESULTS"}).encode()
                raise AssertionError("must not fetch an image after a metadata miss")

            result = ps.streetview_into(root, key="test-key", get=get)
            self.assertEqual(result["fetched"], [])
            self.assertTrue(any(
                item.startswith("decatur-il-2109-prairie") and "ZERO_RESULTS" in item
                for item in result["none"]
            ))
            self.assertFalse((root / "images" / "sv" / "decatur-il-2109-prairie.jpg").is_file())

    def test_ok_metadata_writes_street_view_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_site(root, PRAIRIE)

            def get(url, timeout=20):
                if "streetview/metadata" in url:
                    return json.dumps({"status": "OK"}).encode()
                if "maps/api/streetview?" in url or url.startswith(ps.SV_IMG):
                    return JPEG
                raise AssertionError(url.split("key=")[0])

            result = ps.streetview_into(root, key="test-key", get=get)
            self.assertEqual(result["fetched"], ["decatur-il-2109-prairie"])
            self.assertEqual(result["none"], [])
            dest = root / "images" / "sv" / "decatur-il-2109-prairie.jpg"
            self.assertTrue(dest.is_file())
            self.assertEqual(dest.read_bytes(), JPEG)

    def test_real_cover_prunes_street_view_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = dict(PRAIRIE)
            home["heroPhoto"] = "images/decatur-il-2109-prairie.jpg"
            _write_site(root, home)
            (root / "images" / "decatur-il-2109-prairie.jpg").write_bytes(JPEG)
            sv = root / "images" / "sv" / "decatur-il-2109-prairie.jpg"
            sv.write_bytes(JPEG)
            calls = []

            def get(url, timeout=20):
                calls.append("called")
                raise AssertionError("must not fetch when a real cover exists")

            result = ps.streetview_into(root, key="test-key", get=get)
            self.assertEqual(result["pruned"], ["decatur-il-2109-prairie"])
            self.assertEqual(result["fetched"], [])
            self.assertFalse(sv.is_file())
            self.assertEqual(calls, [])

    def test_does_not_read_env_when_key_is_passed_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_site(root, PRAIRIE)
            with mock.patch.dict("os.environ", {"GOOGLE_MAPS_API_KEY": "env-must-not-be-used"}):
                result = ps.streetview_into(root, key="", get=lambda url, timeout=20: b"")
            self.assertGreaterEqual(result["skipped"], 1)
            self.assertFalse((root / "images" / "sv" / "decatur-il-2109-prairie.jpg").is_file())


if __name__ == "__main__":
    unittest.main()
