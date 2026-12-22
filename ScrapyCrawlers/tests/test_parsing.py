import sys
import unittest
from pathlib import Path

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
if str(SCRAPY_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRAPY_ROOT))

from ScrapyCrawlers.parsing import (
    canonicalize_company,
    clean_image_url,
    clean_url,
    parse_price_info,
)


class ParsingHelpersTest(unittest.TestCase):
    def test_clean_url_strips_tracking_params(self):
        raw = "https://www.walmart.ca/en/ip/Milk/123?utm_source=abc&athbdg=L1600&q=milk"
        self.assertEqual(clean_url(raw), "https://www.walmart.ca/en/ip/Milk/123?q=milk")

    def test_clean_image_url_strips_sizing_params(self):
        raw = "https://i5.walmartimages.ca/asr/abc.jpeg?odnHeight=580&odnWidth=580&odnBg=FFFFFF"
        self.assertEqual(clean_image_url(raw), "https://i5.walmartimages.ca/asr/abc.jpeg")

    def test_parse_price_info_dollar_and_cents_per_unit(self):
        price, sci, amt, unit = parse_price_info("$4.97", "24.9¢/100ml")
        self.assertEqual(price, 4.97)
        self.assertEqual(sci, 0.249)
        self.assertEqual(amt, 100.0)
        self.assertEqual(unit, "ml")

    def test_parse_price_info_dollar_per_unit(self):
        price, sci, amt, unit = parse_price_info("$6.48 $0.16 / 100 mL")
        self.assertEqual(price, 6.48)
        self.assertEqual(sci, 0.16)
        self.assertEqual(amt, 100.0)
        self.assertEqual(unit, "ml")

    def test_canonicalize_company(self):
        self.assertEqual(canonicalize_company("https://www.foodbasics.ca/search"), "Food Basics")
        self.assertEqual(canonicalize_company("nofrills"), "No Frills")
        self.assertEqual(canonicalize_company("walmart.ca"), "Walmart")


if __name__ == "__main__":
    unittest.main()
