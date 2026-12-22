import sys
import unittest
from pathlib import Path

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
if str(SCRAPY_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRAPY_ROOT))

from ScrapyCrawlers.spiders.walmart_spider import WalmartSpider


class ShardingAndPaginationTest(unittest.TestCase):
    def test_shard_filters_seeds_evenly(self):
        all_spider = WalmartSpider(mode="discover", shard="all")
        all_seeds = all_spider.load_seeds("walmart")
        self.assertGreaterEqual(len(all_seeds), 50)

        shard_counts = []
        for shard in range(7):
            s = WalmartSpider(mode="discover", shard=str(shard))
            subset = s.load_seeds("walmart")
            self.assertGreater(len(subset), 0)
            self.assertTrue(all(item["shard"] == shard for item in subset))
            shard_counts.append(len(subset))
        self.assertEqual(sum(shard_counts), len(all_seeds))

    def test_with_page_param_replaces_existing_page(self):
        url = "https://www.walmart.ca/search?q=milk&page=1"
        self.assertEqual(
            WalmartSpider.with_page_param(url, 3, "page"),
            "https://www.walmart.ca/search?q=milk&page=3",
        )


if __name__ == "__main__":
    unittest.main()
