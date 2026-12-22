"""Base spider class with shared request, Playwright, seed, and item helpers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import scrapy

from ScrapyCrawlers.items import GroceryItem
from ScrapyCrawlers.parsing import canonicalize_company, clean_image_url, clean_url

BLOCK_PATTERNS = [
    re.compile(r"<title>\s*(?:Access Denied|Verify Your Identity|Just a moment\.\.\.)\s*</title>", re.I),
    re.compile(r"id=[\"']px-captcha[\"']", re.I),
    re.compile(r"cf-browser-verification", re.I),
    re.compile(r"verify you are human|are you a robot", re.I),
]

PLAYWRIGHT_CUSTOM_SETTINGS: Dict[str, Any] = {
    "DOWNLOAD_HANDLERS": {
        "http": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
        "https": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
    },
    "TWISTED_REACTOR": "twisted.internet.asyncioreactor.AsyncioSelectorReactor",
}


class BaseGrocerySpider(scrapy.Spider):
    company_name: str = ""
    requires_playwright: bool = False
    wait_selector: Optional[str] = None
    default_queries: List[str] = ["milk", "eggs", "bread", "apples"]

    def __init__(
        self,
        query: Optional[str] = None,
        mode: str = "discover",
        shard: str = "all",
        max_pages: int = 5,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.query = query
        self.mode = (mode or "discover").strip().lower()
        self.shard = str(shard if shard is not None else "all").strip().lower()
        self.max_pages = max(1, int(max_pages))

    def load_seeds(self, store_key: str) -> List[Dict[str, Any]]:
        seeds_path = Path(__file__).resolve().parents[2] / "seeds" / f"{store_key}.json"
        if not seeds_path.exists():
            return []
        data = json.loads(seeds_path.read_text(encoding="utf-8"))
        seeds = data.get("seeds", [])
        if self.mode == "discover" and self.shard != "all":
            try:
                target_shard = int(self.shard)
            except ValueError:
                return seeds
            return [s for s in seeds if int(s.get("shard", 0)) == target_shard]
        return seeds

    def make_request(
        self,
        url: str,
        callback: Callable[..., Any],
        cb_kwargs: Optional[Dict[str, Any]] = None,
        wait_selector: Optional[str] = None,
        cookies: Optional[Dict[str, str]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> scrapy.Request:
        meta: Dict[str, Any] = {}
        if self.requires_playwright:
            from scrapy_playwright.page import PageMethod

            selector = wait_selector or self.wait_selector
            methods = [PageMethod("wait_for_selector", selector, timeout=15000)] if selector else []
            meta.update(
                {
                    "playwright": True,
                    "playwright_include_page": True,
                    "playwright_page_methods": methods,
                }
            )
        return scrapy.Request(
            url=url,
            callback=callback,
            cb_kwargs=cb_kwargs or {},
            meta=meta,
            cookies=cookies,
            headers=headers,
            dont_filter=False,
        )

    async def close_playwright_page(self, response: scrapy.http.Response) -> None:
        page = response.meta.get("playwright_page")
        if page:
            await page.close()

    def is_blocked(self, response: scrapy.http.Response) -> bool:
        if response.status in (403, 429):
            return True
        text = response.text[:50_000] if hasattr(response, "text") else ""
        return any(pat.search(text) for pat in BLOCK_PATTERNS)

    @staticmethod
    def with_page_param(url: str, page: int, param_name: str = "page") -> str:
        parsed = urlparse(url)
        query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != param_name]
        query.append((param_name, str(page)))
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", urlencode(query), ""))

    def build_item(
        self,
        *,
        name: Optional[str],
        price: Optional[float],
        url: Optional[str],
        image: Optional[str] = None,
        scientific_price: Optional[float] = None,
        sci_unit_amount: Optional[float] = None,
        sci_unit: Optional[str] = None,
        source_listing_url: Optional[str] = None,
    ) -> Optional[GroceryItem]:
        cleaned_name = name.strip() if name else ""
        cleaned_url = clean_url(url)
        if not cleaned_name or not cleaned_url or price is None or price <= 0:
            return None
        return GroceryItem(
            name=cleaned_name,
            price=round(float(price), 2),
            scientific_price=scientific_price,
            sci_unit_amount=sci_unit_amount,
            sci_unit=sci_unit,
            company=canonicalize_company(self.company_name or cleaned_url),
            url=cleaned_url,
            image=clean_image_url(image),
            source_listing_url=clean_url(source_listing_url) if source_listing_url else None,
        )

    def deduplicate_items(self, items: Iterable[GroceryItem], seen_urls: set) -> List[GroceryItem]:
        new_items: List[GroceryItem] = []
        for item in items:
            url = item.get("url")
            if url and url not in seen_urls:
                seen_urls.add(url)
                new_items.append(item)
        return new_items
