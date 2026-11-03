"""Cache TTL per /lazada/* endpoint (cache.py, keyed on the validated
params). Every upstream read costs a sticky exit that may have to be hunted
(lazada/fetch.py), so nothing is cached for less than an hour; prices and
stock move within a day, so nothing is cached for more than one.
"""
from datetime import timedelta

# Keyword search: rankings and flash-sale prices reshuffle hourly.
SEARCH_CACHE = timedelta(hours=1)
# Category listings: same catalogue feed as search.
CATEGORY_CACHE = timedelta(hours=1)
# Product module: per-SKU price / stock / flash sale counters.
PRODUCT_CACHE = timedelta(hours=1)
# Reviews: new reviews land slowly, the histogram barely moves.
REVIEWS_CACHE = timedelta(hours=6)
# The parsed store record (page + render JSON), shared by stores/details and
# stores/products (which needs the shop id from it): names, ratings and
# category trees change rarely.
STORE_CACHE = timedelta(hours=12)
# Store catalogue / in-store search: a catalogue feed like search.
STORE_PRODUCTS_CACHE = timedelta(hours=1)
