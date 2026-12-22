"""Walmart spider (plain HTTP, no browser).

walmart.ca listing pages embed the full product list as JSON in a
__NEXT_DATA__ script tag, so a plain GET + JSON parse replaces the
headless browser entirely. Verified live 2026-12-20: search page
returns ~46 items with name/price/unit-price/image/category-path,
pagination via ?page=N. Falls back to DOM cards if the JSON shape
changes. See PROGRESS.md spike notes.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, List, Optional
from urllib.parse import urlencode

import scrapy

from ScrapyCrawlers.items import GroceryItem
from ScrapyCrawlers.parsing import parse_price_info
from ScrapyCrawlers.spiders.base_spider import BaseGrocerySpider
from ScrapyCrawlers.store_config import walmart_postal_code, walmart_store_id

_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


class WalmartSpider(BaseGrocerySpider):
    name = "walmart"
    company_name = "Walmart"
    allowed_domains = ["walmart.ca"]
    requires_playwright = False

    def __init__(
        self,
        *args: Any,
        store_id: str | None = None,
        postal_code: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        # Pin prices to one store. Explicit -a store_id/-a postal_code
        # args win; otherwise WALMART_STORE_ID / WALMART_POSTAL_CODE are
        # read from the environment or ScrapyCrawlers/.env (see
        # store_config.py and .env.example). The location cookies below
        # are the recipe the walmart.ca website itself uses to scope a
        # session to a store; parse() logs the store Walmart actually
        # reports so a mismatch is visible immediately. With no store
        # configured, no cookies are sent and Walmart falls back to
        # IP-based location.
        self.store_id = str(store_id) if store_id else walmart_store_id()
        self.postal_code = (
            postal_code.replace(" ", "").upper() if postal_code else walmart_postal_code()
        )
        self.location_cookies: dict[str, str] = {}
        if self.store_id:
            self.location_cookies.update(
                {
                    "defaultNearestStoreId": self.store_id,
                    "deliveryCatchment": self.store_id,
                    "assortmentStoreId": self.store_id,
                }
            )
        if self.postal_code:
            self.location_cookies.update(
                {
                    "walmart.nearestPostalCode": self.postal_code,
                    "walmart.shippingPostalCode": self.postal_code,
                }
            )
        if not self.store_id:
            self.logger.warning(
                "WALMART_STORE_ID not set (env or ScrapyCrawlers/.env); "
                "Walmart prices will follow IP-based location"
            )

    # Pace (slow, randomised 3-10s) comes from settings.py defaults.
    custom_settings = {
        "ROBOTSTXT_OBEY": False,
    }

    def start_requests(self) -> Iterable[scrapy.Request]:
        if self.query:
            targets = [{"label": self.query, "url": self._search_url(self.query)}]
        else:
            targets = self.load_seeds("walmart")
            if not targets:
                targets = [
                    {"label": q, "url": self._search_url(q)} for q in self.default_queries
                ]

        for target in targets:
            listing_url = target["url"]
            yield self.make_request(
                listing_url,
                callback=self.parse,
                cookies=self.location_cookies,
                cb_kwargs={
                    "label": target.get("label", listing_url),
                    "listing_url": listing_url,
                    "page_num": 1,
                    "empty_streak": 0,
                    "seen_urls": set(),
                },
            )

    @staticmethod
    def _search_url(query: str) -> str:
        return f"https://www.walmart.ca/search?{urlencode({'q': query})}"

    def parse(
        self,
        response: scrapy.http.Response,
        label: str,
        listing_url: str,
        page_num: int,
        empty_streak: int,
        seen_urls: set,
    ) -> Iterable[Any]:
        if self.is_blocked(response):
            self.logger.warning("Walmart returned block/captcha (%s) for %s", response.status, response.url)
            return

        location = self._response_location(response)
        if location:
            actual_store = str(location.get("storeId") or location.get("pickupStore") or "")
            self.logger.info(
                "Walmart location for %s: store %s, %s %s",
                response.url,
                actual_store or "?",
                location.get("city") or "",
                location.get("postalCode") or "",
            )
            if self.store_id and actual_store and actual_store != self.store_id:
                self.logger.warning(
                    "Walmart priced this page at store %s, expected %s - "
                    "location cookies may not have taken effect",
                    actual_store,
                    self.store_id,
                )

        items = self.extract_items_from_response(response, listing_url=listing_url)
        new_items = self.deduplicate_items(items, seen_urls)
        for item in new_items:
            yield item

        self.logger.info(
            "Walmart [%s] page %d: %d items (%d new)", label, page_num, len(items), len(new_items)
        )

        next_streak = empty_streak + 1 if len(new_items) == 0 else 0
        if page_num < self.max_pages and next_streak < 2:
            next_page = page_num + 1
            yield self.make_request(
                self.with_page_param(listing_url, next_page, "page"),
                callback=self.parse,
                cookies=self.location_cookies,
                cb_kwargs={
                    "label": label,
                    "listing_url": listing_url,
                    "page_num": next_page,
                    "empty_streak": next_streak,
                    "seen_urls": seen_urls,
                },
            )

    @staticmethod
    def _response_location(response: scrapy.http.Response) -> dict:
        """Store/location Walmart actually priced the page at, from
        __NEXT_DATA__ pageMetadata.location ({storeId, city, postalCode})."""
        m = _NEXT_DATA_RE.search(response.text)
        if not m:
            return {}
        try:
            data = json.loads(m.group(1))
        except ValueError:
            return {}
        page_props = data.get("props", {}).get("pageProps", {})
        initial = page_props.get("initialData", {}) or {}
        return (initial.get("pageMetadata", {}) or {}).get("location", {}) or {}

    def extract_items_from_response(
        self,
        response: scrapy.http.Response,
        listing_url: Optional[str] = None,
    ) -> List[GroceryItem]:
        items = self._extract_from_next_data(response, listing_url)
        if items:
            return items
        return self._extract_from_dom(response, listing_url)

    # -- __NEXT_DATA__ JSON -------------------------------------------------
    def _extract_from_next_data(self, response, listing_url) -> List[GroceryItem]:
        m = _NEXT_DATA_RE.search(response.text)
        if not m:
            return []
        try:
            data = json.loads(m.group(1))
        except ValueError:
            return []
        result = (
            data.get("props", {}).get("pageProps", {})
            .get("initialData", {}).get("searchResult", {})
        )
        results: List[GroceryItem] = []
        for stack in result.get("itemStacks") or []:
            for raw in stack.get("items") or []:
                item = self._item_from_json(raw, response, listing_url)
                if item:
                    results.append(item)
        return results

    def _item_from_json(self, raw, response, listing_url) -> Optional[GroceryItem]:
        name = (raw.get("name") or "").strip()
        price_info = raw.get("priceInfo") or {}

        price = raw.get("price")
        if not isinstance(price, (int, float)):
            current = price_info.get("currentPrice")
            if isinstance(current, dict):
                price = current.get("price")
            elif isinstance(current, (int, float)):
                price = current
        unit_text = self._unit_price_text(price_info.get("unitPrice"))
        if isinstance(price, str):
            price_text = price
        elif price is None:
            price_text = price_info.get("linePrice") or ""
        else:
            price_text = ""
        parsed_price, sci_price, sci_amt, sci_unit = parse_price_info(price_text, unit_text)
        if price is None:
            price = parsed_price

        image_info = raw.get("imageInfo") or {}
        image = image_info.get("thumbnailUrl") or image_info.get("url")
        if not image and isinstance(raw.get("image"), str):
            image = raw["image"]

        url = raw.get("canonicalUrl") or raw.get("url") or ""
        return self.build_item(
            name=name,
            price=price,
            url=response.urljoin(url) if url else None,
            image=image,
            scientific_price=sci_price,
            sci_unit_amount=sci_amt,
            sci_unit=sci_unit,
            source_listing_url=listing_url or response.url,
        )

    @staticmethod
    def _unit_price_text(unit_price: Any) -> str:
        if isinstance(unit_price, dict):
            return unit_price.get("priceString") or unit_price.get("unitPrice") or ""
        return unit_price or ""

    # -- DOM fallback -------------------------------------------------------
    def _extract_from_dom(self, response, listing_url) -> List[GroceryItem]:
        cards = (
            response.css('div[data-testid="item-stack"]')
            or response.css('div[data-testid="product-card"]')
            or response.css("div.mb0")
        )
        results: List[GroceryItem] = []
        for card in cards:
            name = (
                card.css('span[data-automation="product-title"]::text').get()
                or card.css('p[data-testid="product-title"]::text').get()
                or card.css('img[data-testid="productTileImage"]::attr(alt)').get()
                or card.xpath(".//a//span/text()").get()
            )
            relative_url = card.css("a::attr(href)").get()
            price_text = " ".join(
                card.css('[data-automation="current-price"] *::text').getall()
                or card.css('[class*="price"] *::text').getall()
            )
            image_url = card.css('img[data-testid="productTileImage"]::attr(src)').get()
            price, sci_price, sci_amt, sci_unit = parse_price_info(price_text)
            item = self.build_item(
                name=name,
                price=price,
                url=response.urljoin(relative_url) if relative_url else None,
                image=image_url,
                scientific_price=sci_price,
                sci_unit_amount=sci_amt,
                sci_unit=sci_unit,
                source_listing_url=listing_url or response.url,
            )
            if item:
                results.append(item)
        return results
