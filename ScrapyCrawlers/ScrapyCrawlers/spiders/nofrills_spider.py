"""No Frills spider (plain HTTP to the PC Express API, no browser).

nofrills.ca is a PC Express (Loblaw) site: the website and mobile app
call the same JSON API at api.pcexpress.ca. Calling that endpoint
directly (public web API key, store id) returns structured product
tiles - brand, title, price, package size with unit price, image -
with no login and no browser. Verified live 2026-12-20 (see
PROGRESS.md). DOM extraction is kept as a fallback.
"""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any, Iterable, List, Optional
from urllib.parse import urlencode

import scrapy

from ScrapyCrawlers.items import GroceryItem
from ScrapyCrawlers.parsing import parse_price_info
from ScrapyCrawlers.spiders.base_spider import BaseGrocerySpider
from ScrapyCrawlers.store_config import nofrills_store_id

API_URL = "https://api.pcexpress.ca/pcx-bff/api/v2/products/search"
# Public web key shipped in the site's own JS (same one other
# open-source Canadian grocery tools use). No auth/login involved.
API_KEY = "C1xujSegT5j3ap3yexJjqhOfELwGKYvz"
ORIGIN = "https://www.nofrills.ca"
PAGE_SIZE = 48


class NoFrillsSpider(BaseGrocerySpider):
    name = "nofrills"
    company_name = "No Frills"
    allowed_domains = ["nofrills.ca", "api.pcexpress.ca"]
    requires_playwright = False

    # Pace (slow, randomised 3-10s) comes from settings.py defaults.
    custom_settings = {
        "ROBOTSTXT_OBEY": False,
    }

    def __init__(self, *args: Any, store_id: str | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # PC Express store the prices belong to. Explicit -a store_id=
        # wins; otherwise NOFRILLS_STORE_ID from the environment or
        # ScrapyCrawlers/.env (see store_config.py / .env.example).
        # The API cannot price without a store id, so fail loudly.
        self.store_id = store_id or nofrills_store_id()
        if not self.store_id:
            raise ValueError(
                "NoFrills store id not set: pass -a store_id=<id> or set "
                "NOFRILLS_STORE_ID in ScrapyCrawlers/.env (see .env.example)"
            )

    def start_requests(self) -> Iterable[scrapy.Request]:
        if self.query:
            targets = [{"label": self.query, "url": self._search_url(self.query)}]
        else:
            targets = self.load_seeds("nofrills")
            if not targets:
                targets = [
                    {"label": q, "url": self._search_url(q)} for q in self.default_queries
                ]

        for target in targets:
            listing_url = target["url"]
            yield self._api_request(
                label=target.get("label", listing_url),
                listing_url=listing_url,
                offset=1,
                page_num=1,
                empty_streak=0,
                seen_urls=set(),
            )

    @staticmethod
    def _search_url(query: str) -> str:
        return f"https://www.nofrills.ca/search?{urlencode({'search-bar': query})}"

    def _api_request(self, label, listing_url, offset, page_num, empty_streak, seen_urls):
        today = datetime.date.today().strftime("%d%m%Y")
        body = {
            "cart": {"cartId": str(uuid.uuid4())},
            "fulfillmentInfo": {
                "storeId": self.store_id,
                "pickupType": "STORE",
                "offerType": "OG",
                "date": today,
                "timeSlot": None,
            },
            "listingInfo": {
                "filters": {"search-bar": [label]},
                "sort": {},
                "pagination": {"from": offset},
                "includeFiltersInResponse": False,
            },
            "banner": "nofrills",
            "userData": {
                "domainUserId": str(uuid.uuid4()),
                "sessionId": str(uuid.uuid4()),
            },
            "device": {"screenSize": 1358},
            "searchRelatedInfo": {
                "term": label,
                "options": [{"name": "rmp.unifiedSearchVariant", "value": "Y"}],
            },
        }
        return scrapy.Request(
            API_URL,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "*/*",
                "Accept-Language": "en",
                "Origin": ORIGIN,
                "Referer": ORIGIN + "/",
                "X-Apikey": API_KEY,
                "X-Application-Type": "Web",
                "X-Channel": "web",
                "X-Loblaw-Tenant-Id": "ONLINE_GROCERIES",
                "Business-User-Agent": "PCXWEB",
            },
            body=json.dumps(body),
            callback=self.parse,
            cb_kwargs={
                "label": label,
                "listing_url": listing_url,
                "page_num": page_num,
                "empty_streak": empty_streak,
                "seen_urls": seen_urls,
            },
        )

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
            self.logger.warning("No Frills returned block/captcha (%s) for %s", response.status, response.url)
            return

        items = self.extract_items_from_response(response, listing_url=listing_url)
        new_items = self.deduplicate_items(items, seen_urls)
        for item in new_items:
            yield item

        self.logger.info(
            "No Frills [%s] page %d: %d items (%d new)", label, page_num, len(items), len(new_items)
        )

        next_streak = empty_streak + 1 if len(new_items) == 0 else 0
        total = self._api_total_results(response)
        next_offset = 1 + page_num * PAGE_SIZE
        has_more = (total is not None and next_offset <= total) or (
            total is None and next_streak < 2
        )
        if page_num < self.max_pages and has_more:
            yield self._api_request(
                label=label,
                listing_url=listing_url,
                offset=next_offset,
                page_num=page_num + 1,
                empty_streak=next_streak,
                seen_urls=seen_urls,
            )

    @staticmethod
    def _api_total_results(response) -> Optional[int]:
        try:
            data = json.loads(response.text)
        except (ValueError, TypeError):
            return None
        components = (
            data.get("layout", {}).get("sections", {})
            .get("mainContentCollection", {}).get("components", [])
        )
        for comp in components:
            total = (comp.get("data") or {}).get("pagination", {}).get("totalResults")
            if total:
                return int(total)
        return None

    def extract_items_from_response(
        self,
        response: scrapy.http.Response,
        listing_url: Optional[str] = None,
    ) -> List[GroceryItem]:
        items = self._extract_from_api(response, listing_url)
        if items:
            return items
        return self._extract_from_dom(response, listing_url)

    # -- PC Express JSON API ------------------------------------------------
    def _extract_from_api(self, response, listing_url) -> List[GroceryItem]:
        try:
            data = json.loads(response.text)
        except (ValueError, TypeError):
            return []
        components = (
            data.get("layout", {}).get("sections", {})
            .get("mainContentCollection", {}).get("components", [])
        )
        results: List[GroceryItem] = []
        seen_ids = set()
        for comp in components:
            for tile in (comp.get("data") or {}).get("productTiles") or []:
                pid = tile.get("productId")
                if pid in seen_ids:
                    continue
                seen_ids.add(pid)
                brand = (tile.get("brand") or "").strip()
                title = (tile.get("title") or "").strip()
                name = title if brand.lower() in title.lower() else f"{brand} {title}".strip()
                pricing = tile.get("pricing") or {}
                try:
                    price = float(pricing.get("price"))
                except (TypeError, ValueError):
                    price = None
                _, sci_price, sci_amt, sci_unit = parse_price_info("", tile.get("packageSizing") or "")
                images = tile.get("productImage") or []
                image = images[0].get("largeUrl") if images else None
                link = tile.get("link") or ""
                item = self.build_item(
                    name=name,
                    price=price,
                    url=ORIGIN + link if link.startswith("/") else link,
                    image=image,
                    scientific_price=sci_price,
                    sci_unit_amount=sci_amt,
                    sci_unit=sci_unit,
                    source_listing_url=listing_url or response.url,
                )
                if item:
                    results.append(item)
        return results

    # -- DOM fallback -------------------------------------------------------
    def _extract_from_dom(self, response, listing_url) -> List[GroceryItem]:
        tiles = (
            response.css('div[data-testid="product-grid-item"]')
            or response.css("div.product-tile")
            or response.css("div.product-card")
            or response.xpath("//div[contains(@class, 'product')]")
        )
        results: List[GroceryItem] = []
        for tile in tiles:
            name = (
                tile.css('span[data-testid="product-title"]::text').get()
                or tile.css('h3[data-testid="product-title"]::text').get()
                or tile.css("h3.product-title::text").get()
                or tile.css(".product-name::text").get()
                or tile.xpath(".//a//text()").get()
            )
            relative_url = tile.css("a::attr(href)").get()
            price_text = " ".join(
                tile.css('[data-testid="regular-price"] *::text').getall()
                or tile.css("span.price-value *::text").getall()
                or tile.css(".price *::text").getall()
            )
            unit_text = " ".join(
                tile.css('[data-testid="product-package-size"] *::text').getall()
                or tile.css('[data-testid="package-size"] *::text').getall()
            )
            image_url = (
                tile.css('img[data-testid="productTileImage"]::attr(src)').get()
                or tile.css("img::attr(src)").get()
            )
            price, sci_price, sci_amt, sci_unit = parse_price_info(price_text, unit_text)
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
