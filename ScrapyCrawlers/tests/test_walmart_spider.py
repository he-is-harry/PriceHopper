import json
import sys
import unittest
from pathlib import Path

from scrapy.http import HtmlResponse

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
if str(SCRAPY_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRAPY_ROOT))

from ScrapyCrawlers.spiders.walmart_spider import WalmartSpider

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class WalmartSpiderTest(unittest.TestCase):
    def setUp(self):
        # Explicit dummy store values: tests must not depend on a
        # developer's ScrapyCrawlers/.env being present.
        self.spider = WalmartSpider(store_id="9999", postal_code="X0X 0X0")

    def test_extracts_from_next_data(self):
        html = (FIXTURES / "walmart_next_data.html").read_text(encoding="utf-8")
        resp = HtmlResponse(
            url="https://www.walmart.ca/search?q=milk",
            body=html,
            encoding="utf-8",
        )
        items = self.spider.extract_items_from_response(resp)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["name"], "Natrel Fine Filtered 2% Milk 4L")
        self.assertEqual(items[0]["price"], 6.48)
        self.assertEqual(items[0]["company"], "Walmart")
        self.assertEqual(
            items[0]["url"],
            "https://www.walmart.ca/en/ip/Natrel-Fine-Filtered-2-Milk-4L/6000191271234",
        )
        self.assertEqual(
            items[0]["image"],
            "https://i5.walmartimages.ca/asr/natrel-2-milk.jpeg",
        )
        self.assertEqual(items[1]["scientific_price"], 0.249)
        self.assertEqual(items[1]["sci_unit"], "ml")

    def test_extracts_from_dom_fallback(self):
        html = (FIXTURES / "walmart_dom.html").read_text(encoding="utf-8")
        resp = HtmlResponse(
            url="https://www.walmart.ca/search?q=eggs",
            body=html,
            encoding="utf-8",
        )
        items = self.spider.extract_items_from_response(resp)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "Great Value Large Eggs 12 Pack")
        self.assertEqual(items[0]["price"], 3.88)
        self.assertEqual(items[0]["scientific_price"], 0.32)
        self.assertEqual(items[0]["sci_unit"], "ea")
        self.assertEqual(
            items[0]["url"],
            "https://www.walmart.ca/en/ip/Great-Value-Large-Eggs-12-Pack/10293847",
        )

    def test_store_cookies_from_args(self):
        self.assertEqual(self.spider.store_id, "9999")
        self.assertEqual(self.spider.location_cookies["defaultNearestStoreId"], "9999")
        self.assertEqual(self.spider.location_cookies["walmart.nearestPostalCode"], "X0X0X0")

    def test_response_location_parsing(self):
        payload = {
            "props": {"pageProps": {"initialData": {"pageMetadata": {"location": {
                "storeId": "9999", "city": "Testville", "postalCode": "X0X 0X0",
            }}}}}
        }
        html = f'<script id="__NEXT_DATA__">{json.dumps(payload)}</script>'
        resp = HtmlResponse(url="https://www.walmart.ca/search?q=milk", body=html, encoding="utf-8")
        location = self.spider._response_location(resp)
        self.assertEqual(location["storeId"], "9999")
        self.assertEqual(location["city"], "Testville")


if __name__ == "__main__":
    unittest.main()
