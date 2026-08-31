import scrapy
from urllib.parse import urlencode
from scrapy_playwright.page import PageMethod
from ScrapyCrawlers.items import GroceryItem

class TntSpider(scrapy.Spider):
    name = "tnt"
    allowed_domains = ["tntsupermarket.com"]

    def __init__(self, query=None, *args, **kwargs):
        super(TntSpider, self).__init__(*args, **kwargs)
        self.query = query

    def start_requests(self):
        queries = [self.query] if self.query else ["milk", "eggs", "bread", "apples"]
        for q in queries:
            url = f"https://www.tntsupermarket.com/default/search/result/?q={urlencode({'q': q})[2:]}"
            self.logger.info(f"Crawling T&T Supermarket for query: {q}")
            yield scrapy.Request(
                url,
                meta={
                    "playwright": True,
                    "playwright_include_page": True,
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

        self.logger.info(f"Parsing T&T search results page for {query}")
        
        # T&T uses standard magento or custom templates for item lists
        product_tiles = response.css('li.product-item') or \
                        response.css('.product-item-info') or \
                        response.css('div.product-card') or \
                        response.xpath("//div[contains(@class, 'product')]")
        
        count = 0
        for tile in product_tiles:
            name = tile.css('.product-item-name a::text').get() or \
                   tile.css('.product-name::text').get() or \
                   tile.css('.title::text').get() or \
                   tile.xpath('.//a//text()').get()
            
            relative_url = tile.css('a::attr(href)').get()
            url = response.urljoin(relative_url) if relative_url else None
            
            price_text = "".join(tile.css('.price-box .price::text').getall()) or \
                         "".join(tile.css('.price::text').getall()) or \
                         "".join(tile.css('[class*="price"] *::text').getall()) or \
                         tile.xpath('.//*[contains(text(), "$")]/text()').get()
            
            unit_price = -1.0
            scientific_price = ""
            if price_text:
                price_text = price_text.strip().replace("\xa0", " ")
                import re
                prices = re.findall(r'\$\s*\d+(?:\.\d+)?', price_text)
                if prices:
                    try:
                        unit_price = float(prices[0].replace("$", "").replace(" ", ""))
                    except ValueError:
                        pass
                
                units = re.findall(r'(?:per\s+\w+|\/\s*\d*\s*(?:g|kg|L|ml|lb|lbs|oz))', price_text, re.IGNORECASE)
                if units:
                    scientific_price = f"{prices[0] if prices else ''} {units[0]}".strip()

            if name:
                name = name.strip()

            if name and (unit_price > 0 or price_text):
                count += 1
                yield GroceryItem(
                    product_name=name,
                    product_url=url,
                    store_name="TNT",
                    unit_price=unit_price if unit_price > 0 else None,
                    scientific_price=scientific_price or price_text or None
                )

        self.logger.info(f"Successfully scraped {count} items for {query} from T&T Supermarket.")
