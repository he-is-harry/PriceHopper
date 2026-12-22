"""T&T Supermarket spider."""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlencode

import scrapy

from ScrapyCrawlers.items import GroceryItem
from ScrapyCrawlers.parsing import parse_price_info
from ScrapyCrawlers.spiders.base_spider import BaseGrocerySpider


class TntSpider(BaseGrocerySpider):
    name = "tnt"
    company_name = "T&T Supermarket"
    allowed_domains = ["tntsupermarket.com"]
    requires_playwright = False
    wait_selector = "li.product-item, div.product-card"

    # Pace (slow, randomised 3-10s) comes from settings.py defaults.
    custom_settings = {
        "ROBOTSTXT_OBEY": False,
    }

    def start_requests(self) -> Iterable[scrapy.Request]:
        if self.query:
            targets = [
                {
                    "label": self.query,
                    "url": f"https://www.tntsupermarket.com/eng/search.html?{urlencode({'query': self.query})}",
                }
            ]
        else:
            targets = self.load_seeds("tnt")
            if not targets:
                targets = [
                    {
                        "label": q,
                        "url": f"https://www.tntsupermarket.com/eng/search.html?{urlencode({'query': q})}",
                    }
                    for q in self.default_queries
                ]

        for target in targets:
            listing_url = target["url"]
            yield self.make_request(
                listing_url,
                callback=self.parse,
                cb_kwargs={
                    "label": target.get("label", listing_url),
                    "listing_url": listing_url,
                    "page_num": 1,
                    "empty_streak": 0,
                    "seen_urls": set(),
                },
            )

    async def parse(
        self,
        response: scrapy.http.Response,
        label: str,
        listing_url: str,
        page_num: int,
        empty_streak: int,
        seen_urls: set,
    ) -> Iterable[Any]:
        await self.close_playwright_page(response)

        if self.is_blocked(response):
            self.logger.warning("T&T returned block/captcha (%s) for %s", response.status, response.url)
            return

        items = self.extract_items_from_response(response, listing_url=listing_url)
        new_items = self.deduplicate_items(items, seen_urls)
        for item in new_items:
            yield item

        self.logger.info(
            "T&T [%s] page %d: %d items (%d new)",
            label,
            page_num,
            len(items),
            len(new_items),
        )

        next_streak = empty_streak + 1 if len(new_items) == 0 else 0
        if page_num < self.max_pages and next_streak < 2:
            next_page = page_num + 1
            next_url = self.with_page_param(listing_url, next_page, "page")
            yield self.make_request(
                next_url,
                callback=self.parse,
                cb_kwargs={
                    "label": label,
                    "listing_url": listing_url,
                    "page_num": next_page,
                    "empty_streak": next_streak,
                    "seen_urls": seen_urls,
                },
            )

    def extract_items_from_response(
        self,
        response: scrapy.http.Response,
        listing_url: Optional[str] = None,
    ) -> List[GroceryItem]:
        json_items = self._extract_from_next_data(response, listing_url=listing_url)
        if json_items:
            return json_items
        return self._extract_from_dom(response, listing_url=listing_url)

    def _extract_from_next_data(
        self,
        response: scrapy.http.Response,
        listing_url: Optional[str] = None,
    ) -> List[GroceryItem]:
        raw_json = response.css('script#__NEXT_DATA__::text').get()
        if not raw_json:
            return []
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError:
            return []

        results: List[GroceryItem] = []
        for prod in self._find_product_dicts(data):
            name = prod.get("name") or prod.get("title")
            url_key = prod.get("url_key") or prod.get("url")
            if url_key and not str(url_key).startswith("http"):
                url_key = f"/eng/{str(url_key).lstrip('/')}.html" if ".html" not in str(url_key) else url_key
            full_url = response.urljoin(url_key) if url_key else None
            raw_price = prod.get("price") or (prod.get("price_range") or {}).get("minimum_price", {}).get("final_price", {}).get("value")
            price, sci_price, sci_amt, sci_unit = parse_price_info(
                f"${raw_price}" if isinstance(raw_price, (int, float)) else str(raw_price or "")
            )
            image_url = prod.get("image") or (prod.get("small_image") or {}).get("url")
            item = self.build_item(
                name=name,
                price=price,
                url=full_url,
                image=image_url,
                scientific_price=sci_price,
                sci_unit_amount=sci_amt,
                sci_unit=sci_unit,
                source_listing_url=listing_url or response.url,
            )
            if item:
                results.append(item)
        return results

    def _find_product_dicts(self, node: Any) -> List[Dict[str, Any]]:
        found: List[Dict[str, Any]] = []
        if isinstance(node, dict):
            if "name" in node and ("url_key" in node or "price_range" in node):
                found.append(node)
            for value in node.values():
                if isinstance(value, (dict, list)):
                    found.extend(self._find_product_dicts(value))
        elif isinstance(node, list):
            for entry in node:
                if isinstance(entry, (dict, list)):
                    found.extend(self._find_product_dicts(entry))
        return found

    def _extract_from_dom(
        self,
        response: scrapy.http.Response,
        listing_url: Optional[str] = None,
    ) -> List[GroceryItem]:
        tiles = (
            response.css("li.product-item")
            or response.css(".product-item-info")
            or response.css("div.product-card")
        )
        results: List[GroceryItem] = []
        for tile in tiles:
            name = (
                tile.css(".product-item-name a::text").get()
                or tile.css(".product-name::text").get()
                or tile.css(".title::text").get()
            )
            relative_url = tile.css("a::attr(href)").get()
            full_url = response.urljoin(relative_url) if relative_url else None
            price_text = " ".join(
                tile.css(".price-box .price::text").getall()
                or tile.css(".price::text").getall()
                or tile.css('[class*="price"] *::text').getall()
            )
            image_url = (
                tile.css("img.product-image-photo::attr(src)").get()
                or tile.css("img::attr(data-src)").get()
                or tile.css("img::attr(src)").get()
            )
            price, sci_price, sci_amt, sci_unit = parse_price_info(price_text)

            item = self.build_item(
                name=name,
                price=price,
                url=full_url,
                image=image_url,
                scientific_price=sci_price,
                sci_unit_amount=sci_amt,
                sci_unit=sci_unit,
                source_listing_url=listing_url or response.url,
            )
            if item:
                results.append(item)
        return results
