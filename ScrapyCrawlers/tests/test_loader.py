import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from Database.load_prices import (
    check_safety_gate,
    load_and_validate_jsonl,
    match_categories,
    parse_category_rules,
)


class LoaderTest(unittest.TestCase):
    def test_validate_and_deduplicate_jsonl(self):
        rows = [
            {"name": "Milk 2%", "price": 5.99, "company": "Walmart", "url": "https://www.walmart.ca/en/ip/1"},
            {"name": "Milk 2% Updated", "price": 5.49, "company": "Walmart", "url": "https://www.walmart.ca/en/ip/1"},
            {"name": "Bad Price", "price": -2.0, "company": "Walmart", "url": "https://www.walmart.ca/en/ip/2"},
            {"name": "Bad URL", "price": 3.0, "company": "Walmart", "url": "/relative/url"},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "out.jsonl"
            p.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            valid, stats = load_and_validate_jsonl(p)
        self.assertEqual(stats["raw_count"], 4)
        self.assertEqual(stats["invalid_count"], 2)
        self.assertEqual(stats["duplicate_count"], 1)
        self.assertEqual(stats["valid_count"], 1)
        self.assertEqual(valid[0]["price"], 5.49)

    def test_safety_gate(self):
        self.assertFalse(check_safety_gate(0, 100)[0])
        self.assertFalse(check_safety_gate(40, 100)[0])
        self.assertTrue(check_safety_gate(60, 100)[0])
        self.assertTrue(check_safety_gate(10, 100, force=True)[0])

    def test_category_matching(self):
        rules = parse_category_rules()
        cats = match_categories("Natrel Fine Filtered 2% Milk 4L", rules)
        self.assertIn("Milk", cats)


if __name__ == "__main__":
    unittest.main()
