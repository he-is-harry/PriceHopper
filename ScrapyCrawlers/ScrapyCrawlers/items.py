import scrapy


class GroceryItem(scrapy.Item):
    name = scrapy.Field()
    price = scrapy.Field()
    scientific_price = scrapy.Field()
    sci_unit_amount = scrapy.Field()
    sci_unit = scrapy.Field()
    company = scrapy.Field()
    url = scrapy.Field()
    image = scrapy.Field()
    source_listing_url = scrapy.Field()
