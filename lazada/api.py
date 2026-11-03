"""The /lazada/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs). Every endpoint caches here through
cache.cached_call, keyed on the validated params; stores/details and
stores/products share ONE cached store record (the /shop/ page + render
API parse under lazada.store), so the catalogue call can carry the shop
id without a second page fetch.

A `product` / `store` / `category` link names its storefront, which wins
over the `country` param (lazada/refs.py); the response always says which
storefront it came from.
"""
from cache import cached_call
from lazada import cache_config as ttl
from lazada import parsers, refs
from lazada.schemas import MAX_LISTING_PAGE
from lazada.fetch import (REVIEW_PAGE_SIZE, fetch_category, fetch_product_module, fetch_reviews, fetch_search,
                          fetch_store, fetch_store_products)


def _country(ref, country):
    return (ref or {}).get("country") or country or refs.DEFAULT_COUNTRY


def _market(country):
    return {"country": country, "storefront": refs.www(country), "currency": refs.currency(country)}


# ---- products/search -----------------------------------------------------------

def _search(query, country, page, sort, min_price, max_price, rating, brand, service, location):
    payload = fetch_search(country, query, page=page, sort=sort, min_price=min_price, max_price=max_price,
                           rating=rating, brand=brand, service=service, location=location)
    return {"query": query, **_market(country), **parsers.parse_listing(payload, country, page, max_page=MAX_LISTING_PAGE)}


def products_search(**data):
    """Keyword search on one storefront: 40 product cards a page (price,
    discount, rating, reviews, units sold, seller, badges) plus the filter
    options, sort options and the brand store banner."""
    return cached_call("lazada.search", data, _search, ttl.SEARCH_CACHE)


# ---- products/category ---------------------------------------------------------

def _category(category, country, page, sort, min_price, max_price, rating, brand, service, location):
    country = _country(category, country)
    slug = category["slug"]
    payload = fetch_category(country, slug, page=page, sort=sort, min_price=min_price, max_price=max_price,
                             rating=rating, brand=brand, service=service, location=location)
    listing = parsers.parse_listing(payload, country, page, max_page=MAX_LISTING_PAGE)
    return {"category": {"slug": slug, "name": listing.get("title"), "link": refs.category_link(country, slug)},
            **_market(country), **listing}


def products_category(**data):
    """Browse one category: 40 product cards a page with the breadcrumb,
    brand / attribute filter options and sort options."""
    return cached_call("lazada.category", data, _category, ttl.CATEGORY_CACHE)


# ---- products/details ----------------------------------------------------------

def _product(country, item_id):
    return parsers.parse_product(fetch_product_module(country, item_id), country)


def product_details(product, country=None):
    """The full product record: per-SKU prices and stock, options, gallery,
    specifications, seller, rating histogram, delivery, warranty, flash
    sale. Cached per (storefront, item id)."""
    country = _country(product, country)
    item_id = product["item_id"]
    record = cached_call("lazada.product", {"country": country, "item_id": item_id},
                         lambda country, item_id: _product(country, item_id), ttl.PRODUCT_CACHE)
    sku_id = product.get("sku_id")
    if sku_id and record.get("variants"):
        # a link with -s<sku> asks for that variant: surface it first
        record = dict(record)
        record["requested_sku_id"] = sku_id
        record["requested_variant"] = next((v for v in record["variants"] if v.get("sku_id") == sku_id), None)
    return record


# ---- products/reviews ----------------------------------------------------------

def _reviews(country, item_id, page, rating, sort):
    payload = fetch_reviews(country, item_id, page=page, page_size=REVIEW_PAGE_SIZE, rating=rating, sort=sort or 0)
    return {**_market(country), **parsers.parse_reviews(payload, country, page, REVIEW_PAGE_SIZE)}


def product_reviews(product, country=None, page=1, rating=None, sort=None):
    """Buyer reviews, 20 a page: stars, product / seller / delivery
    sub-ratings, text, photos, videos, variant bought and seller replies,
    plus the rating summary and histogram."""
    country = _country(product, country)
    data = {"country": country, "item_id": product["item_id"], "page": page, "rating": rating, "sort": sort}
    return cached_call("lazada.reviews", data, _reviews, ttl.REVIEWS_CACHE)


# ---- the shared store record -----------------------------------------------------

def _store_record(country, seller_key):
    page_data, render = fetch_store(country, seller_key)
    return parsers.parse_store(page_data, render, country, seller_key)


def _store(country, seller_key):
    return cached_call("lazada.store", {"country": country, "seller_key": seller_key}, _store_record,
                       ttl.STORE_CACHE)


# ---- stores/details ------------------------------------------------------------

def store_details(store, country=None):
    """A seller's store: ids, logo, positive rating, followers, LazMall
    status, the store's category tree, banners and hot search keywords."""
    country = _country(store, country)
    return {**_store(country, store["seller_key"]), **_market(country)}


# ---- stores/products -----------------------------------------------------------

def _store_products(country, seller_key, query, page, sort):
    record = _store(country, seller_key)
    payload = fetch_store_products(country, seller_key, query=query, page=page, sort=sort,
                                   shop_id=record.get("shop_id"))
    listing = parsers.parse_listing(payload, country, page, max_page=MAX_LISTING_PAGE)
    listing.pop("shop", None)
    return {
        "store": {"key": record.get("key") or seller_key, "id": record.get("id"), "shop_id": record.get("shop_id"),
                  "name": record.get("name"), "link": record.get("link")},
        "query": query,
        **_market(country),
        **listing,
    }


def stores_products(store, country=None, query=None, page=1, sort=None):
    """A store's whole catalogue, or a keyword search inside it: 40 product
    cards a page."""
    country = _country(store, country)
    data = {"country": country, "seller_key": store["seller_key"], "query": query, "page": page, "sort": sort}
    return cached_call("lazada.store_products", data, _store_products, ttl.STORE_PRODUCTS_CACHE)
