import scrapy
from urllib.parse import urlencode
from scrapy_playwright.page import PageMethod
from ScrapyCrawlers.items import GroceryItem

class WalmartSpider(scrapy.Spider):
    name = "walmart"
    allowed_domains = ["walmart.ca"]

    def __init__(self, query=None, *args, **kwargs):
        super(WalmartSpider, self).__init__(*args, **kwargs)
        self.query = query

    def start_requests(self):
        queries = [self.query] if self.query else ["milk", "eggs", "bread", "apples"]
        for q in queries:
            url = f"https://www.walmart.ca/search?{urlencode({'q': q})}"
            self.logger.info(f"Crawling Walmart for query: {q}")
            yield scrapy.Request(
                url,
                meta={
                    "playwright": True,
                    "playwright_include_page": True,
                    # We wait for the products grid or cards to load
                    "playwright_page_methods": [
                        PageMethod("wait_for_timeout", 5000),
                    ],
                },
                callback=self.parse,
                cb_kwargs={"query": q}
            )

    async def parse(self, response, query):
        page = response.meta.get("playwright_page")
        if page:
            await page.close()

        self.logger.info(f"Parsing Walmart search results page for {query}")
        
        # Walmart's product cards usually match standard patterns:
        # e.g., elements containing product details. Let's select divs with data-testid or common class names.
        product_cards = response.css('div[data-testid="product-card"]') or response.css('div[class*="product-card"]') or response.css('div.mb0')
        
        if not product_cards:
            self.logger.warning("No product cards found using selectors, falling back to general divs.")
            # Fallback to search any wrapper divs
            product_cards = response.xpath("//div[contains(@class, 'product')]")

        count = 0
        for card in product_cards:
            # Extract name, URL, price details
            name = card.css('span[data-automation="product-title"]::text').get() or \
                   card.css('p[data-testid="product-title"]::text').get() or \
                   card.xpath('.//a//span/text()').get()
            
            relative_url = card.css('a::attr(href)').get()
            url = response.urljoin(relative_url) if relative_url else None
            
            # Extract pricing
            price_text = "".join(card.css('[data-automation="current-price"] *::text').getall()) or \
                         "".join(card.css('[class*="price"] *::text').getall()) or \
                         card.xpath('.//*[contains(text(), "$")]/text()').get()

            # Cleanup name and price
            if name:
                name = name.strip()
            
            unit_price = -1.0
            scientific_price = ""
            if price_text:
                price_text = price_text.strip().replace("\xa0", " ")
                # Simple parser based on the original Parser.py
                import re
                prices = re.findall(r'\$\s*\d+(?:\.\d+)?', price_text)
                if prices:
                    try:
                        unit_price = float(prices[0].replace("$", "").replace(" ", ""))
                    except ValueError:
                        pass
                
                # Check for unit pricing like "/100g", "per lb"
                units = re.findall(r'(?:per\s+\w+|\/\s*\d*\s*(?:g|kg|L|ml|lb|lbs|oz))', price_text, re.IGNORECASE)
                if units:
                    scientific_price = f"{prices[0] if prices else ''} {units[0]}".strip()
            
            if name and (unit_price > 0 or price_text):
                count += 1
                yield GroceryItem(
                    product_name=name,
                    product_url=url,
                    store_name="Walmart",
                    unit_price=unit_price if unit_price > 0 else None,
                    scientific_price=scientific_price or price_text or None
                )

        self.logger.info(f"Successfully scraped {count} items for {query} from Walmart.")
