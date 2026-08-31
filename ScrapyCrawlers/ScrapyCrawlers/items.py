# Define here the models for your scraped items
#
# See documentation in:
# https://docs.scrapy.org/en/latest/topics/items.html

import scrapy


class GroceryItem(scrapy.Item):
    product_name = scrapy.Field()
    product_url = scrapy.Field()
    store_name = scrapy.Field()
    unit_price = scrapy.Field()
    scientific_price = scrapy.Field()

