import importlib.util
import sys
import unittest
from pathlib import Path

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
if str(SCRAPY_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRAPY_ROOT))

_spec = importlib.util.spec_from_file_location(
    "cdp_fetch", SCRAPY_ROOT / "scripts" / "cdp_fetch.py"
)
cdp_fetch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cdp_fetch)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class CdpFetchTest(unittest.TestCase):
    def test_parse_walmart_fixture(self):
        html = (FIXTURES / "walmart_next_data.html").read_text(encoding="utf-8")
        location, rows = cdp_fetch.parse_walmart_page(html, "https://www.walmart.ca/search?q=milk")
        self.assertEqual(location, {})  # fixture has no pageMetadata
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Natrel Fine Filtered 2% Milk 4L")
        self.assertEqual(rows[0]["price"], 6.48)
        self.assertEqual(rows[0]["company"], "Walmart")
        self.assertEqual(rows[1]["scientific_price"], 0.249)
        self.assertEqual(rows[1]["sci_unit"], "ml")

    def test_build_targets_query_and_shards(self):
        targets = cdp_fetch.build_targets("walmart", "eggs", "discover", "all")
        self.assertEqual(targets, [("eggs", "https://www.walmart.ca/search?q=eggs")])

        all_targets = cdp_fetch.build_targets("walmart", None, "discover", "all")
        self.assertEqual(len(all_targets), 60)

        shard0 = cdp_fetch.build_targets("walmart", None, "discover", "0")
        self.assertTrue(shard0)
        self.assertLess(len(shard0), len(all_targets))

    def test_search_urls_per_store(self):
        self.assertIn("search?q=milk", cdp_fetch.search_url("walmart", "milk"))
        self.assertIn("search-bar=milk", cdp_fetch.search_url("nofrills", "milk"))
        self.assertIn("searchTerm=milk", cdp_fetch.search_url("foodbasics", "milk"))
        self.assertIn("query=milk", cdp_fetch.search_url("tnt", "milk"))


if __name__ == "__main__":
    unittest.main()
