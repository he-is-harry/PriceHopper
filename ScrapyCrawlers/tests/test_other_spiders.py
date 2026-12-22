import sys
import unittest
from pathlib import Path

from scrapy.http import HtmlResponse

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
if str(SCRAPY_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRAPY_ROOT))

from ScrapyCrawlers.spiders.foodbasics_spider import FoodBasicsSpider
from ScrapyCrawlers.spiders.nofrills_spider import NoFrillsSpider
from ScrapyCrawlers.spiders.tnt_spider import TntSpider

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class OtherSpidersTest(unittest.TestCase):
    def test_nofrills_dom_extraction(self):
        html = (FIXTURES / "nofrills_dom.html").read_text(encoding="utf-8")
        resp = HtmlResponse(url="https://www.nofrills.ca/search?search-bar=milk", body=html, encoding="utf-8")
        items = NoFrillsSpider(store_id="9999").extract_items_from_response(resp)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["company"], "No Frills")
        self.assertEqual(items[0]["price"], 5.89)
        self.assertEqual(items[0]["scientific_price"], 0.15)
        self.assertEqual(items[0]["sci_unit"], "ml")
        self.assertIn("loblaws.ca", items[0]["image"])

    def test_foodbasics_dom_extraction(self):
        html = (FIXTURES / "foodbasics_dom.html").read_text(encoding="utf-8")
        resp = HtmlResponse(url="https://www.foodbasics.ca/search?searchTerm=milk", body=html, encoding="utf-8")
        items = FoodBasicsSpider().extract_items_from_response(resp)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["company"], "Food Basics")
        self.assertEqual(items[0]["price"], 5.99)
        self.assertEqual(items[0]["scientific_price"], 0.15)
        self.assertIn("metro.ca", items[0]["image"])

    def test_tnt_dom_extraction(self):
        html = (FIXTURES / "tnt_dom.html").read_text(encoding="utf-8")
        resp = HtmlResponse(url="https://www.tntsupermarket.com/eng/search.html?query=milk", body=html, encoding="utf-8")
        items = TntSpider().extract_items_from_response(resp)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["company"], "T&T Supermarket")
        self.assertEqual(items[0]["price"], 4.29)
        self.assertIn("milk.jpg", items[0]["image"])


if __name__ == "__main__":
    unittest.main()
