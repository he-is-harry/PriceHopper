"""Food Basics spider (Ontario)."""

from __future__ import annotations

from typing import Any, Iterable, List, Optional
from urllib.parse import urlencode

import scrapy

from ScrapyCrawlers.items import GroceryItem
from ScrapyCrawlers.parsing import parse_price_info
from ScrapyCrawlers.spiders.base_spider import PLAYWRIGHT_CUSTOM_SETTINGS, BaseGrocerySpider


class FoodBasicsSpider(BaseGrocerySpider):
    name = "foodbasics"
    company_name = "Food Basics"
    allowed_domains = ["foodbasics.ca"]
    requires_playwright = True
    wait_selector = "div.tile-product, div.product-tile"

    # Pace (slow, randomised 3-10s) comes from settings.py defaults.
    custom_settings = {
        **PLAYWRIGHT_CUSTOM_SETTINGS,
        "ROBOTSTXT_OBEY": False,
    }

    def start_requests(self) -> Iterable[scrapy.Request]:
        if self.query:
            targets = [
                {
                    "label": self.query,
                    "url": f"https://www.foodbasics.ca/search?{urlencode({'searchTerm': self.query})}",
                }
            ]
        else:
            targets = self.load_seeds("foodbasics")
            if not targets:
                targets = [
                    {
                        "label": q,
                        "url": f"https://www.foodbasics.ca/search?{urlencode({'searchTerm': q})}",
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
            self.logger.warning("Food Basics returned block/captcha (%s) for %s", response.status, response.url)
            return

        items = self.extract_items_from_response(response, listing_url=listing_url)
        new_items = self.deduplicate_items(items, seen_urls)
        for item in new_items:
            yield item

        self.logger.info(
            "Food Basics [%s] page %d: %d items (%d new)",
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
        tiles = (
            response.css("div.tile-product")
            or response.css("div.product-tile")
            or response.css("div.product-card")
        )
        results: List[GroceryItem] = []
        for tile in tiles:
            name = (
                tile.css(".head__title::text").get()
                or tile.css("div.product-name::text").get()
                or tile.css("span.product-title::text").get()
                or tile.css(".product-title::text").get()
                or tile.attrib.get("data-product-name")
            )
            relative_url = tile.css("a.product-details-link::attr(href)").get() or tile.css("a::attr(href)").get()
            full_url = response.urljoin(relative_url) if relative_url else None
            price_text = " ".join(
                tile.css(".price-update *::text").getall()
                or tile.css("span.price::text").getall()
                or tile.css(".price-value *::text").getall()
                or tile.css(".price *::text").getall()
            )
            unit_text = " ".join(tile.css(".pricing__secondary-price *::text").getall())
            image_url = (
                tile.css("picture img::attr(src)").get()
                or tile.css("img::attr(data-src)").get()
                or tile.css("img::attr(src)").get()
            )
            price, sci_price, sci_amt, sci_unit = parse_price_info(price_text, unit_text)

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
