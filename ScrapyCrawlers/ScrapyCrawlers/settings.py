# Scrapy settings for ScrapyCrawlers project

BOT_NAME = "ScrapyCrawlers"

SPIDER_MODULES = ["ScrapyCrawlers.spiders"]
NEWSPIDER_MODULE = "ScrapyCrawlers.spiders"

ADDONS = {}

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/148.0.0.0 Safari/537.36"
)

DEFAULT_REQUEST_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-CA,en;q=0.9",
}

# Default robots.txt policy; spiders override via custom_settings based on Phase 0 findings.
ROBOTSTXT_OBEY = False

# Playwright is opt-in per spider via custom_settings so HTTP-only spiders
# do not require Chromium in CI. Shared Playwright launch defaults live here:
PLAYWRIGHT_DEFAULT_NAVIGATION_TIMEOUT = 45000
PLAYWRIGHT_BROWSER_TYPE = "chromium"
PLAYWRIGHT_LAUNCH_OPTIONS = {
    "headless": True,
    "args": [
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--no-sandbox",
    ],
}
PLAYWRIGHT_CONTEXTS = {
    "default": {
        "user_agent": USER_AGENT,
        "locale": "en-CA",
    }
}

# Slow & polite by default: one request at a time per store, with a
# random ~3-10s between requests. Scrapy's RANDOMIZE_DOWNLOAD_DELAY
# picks uniform(0.5 * delay, 1.5 * delay) per request, so a base delay
# of 6.5s gives roughly 3.25-9.75s between requests. Keep
# CONCURRENT_REQUESTS_PER_DOMAIN at 1 so that spacing is real - with
# concurrency the effective gap between requests shrinks.
# AutoThrottle is off: it would override this chosen range based on
# latency, which is the opposite of a predictable slow pace.
CONCURRENT_REQUESTS_PER_DOMAIN = 1
DOWNLOAD_DELAY = 6.5
RANDOMIZE_DOWNLOAD_DELAY = True
AUTOTHROTTLE_ENABLED = False

FEED_EXPORT_ENCODING = "utf-8"
