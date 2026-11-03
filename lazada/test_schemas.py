"""Offline tests for the /lazada/* request schemas.

    python -m pytest lazada/test_schemas.py -q
"""
import os
import sys

import pytest
from marshmallow import ValidationError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lazada import schemas  # noqa: E402


def _error(schema, data):
    with pytest.raises(ValidationError) as info:
        schema().load(data)
    return info.value.normalized_messages()


def test_country_literals_match_refs():
    from lazada import refs
    assert schemas.COUNTRIES == list(refs.COUNTRIES)
    assert schemas.DEFAULT_COUNTRY == refs.DEFAULT_COUNTRY


def test_search_schema_defaults():
    loaded = schemas.ProductsSearchSchema().load({"query": " wireless  earbuds "})
    assert loaded == {"query": "wireless earbuds", "country": "sg", "page": 1, "sort": None, "min_price": None,
                      "max_price": None, "rating": None, "brand": None, "service": None, "location": None}


def test_search_schema_filters():
    loaded = schemas.ProductsSearchSchema().load({
        "query": "iphone", "country": "MY", "page": "3", "sort": "Price_Desc", "min_price": "100",
        "max_price": "800.5", "rating": "4", "brand": "127197227", "service": "flashsale", "location": "R536780"})
    assert loaded["country"] == "my" and loaded["page"] == 3 and loaded["sort"] == "pricedesc"
    assert loaded["min_price"] == 100.0 and loaded["max_price"] == 800.5 and loaded["rating"] == 4
    assert loaded["brand"] == "127197227" and loaded["service"] == "flashsale" and loaded["location"] == "R536780"


def test_search_schema_rejections():
    assert "query" in _error(schemas.ProductsSearchSchema, {})
    assert "country" in _error(schemas.ProductsSearchSchema, {"query": "x", "country": "us"})
    assert "sort" in _error(schemas.ProductsSearchSchema, {"query": "x", "sort": "cheapest"})
    assert "rating" in _error(schemas.ProductsSearchSchema, {"query": "x", "rating": "6"})
    assert "page" in _error(schemas.ProductsSearchSchema, {"query": "x", "page": "0"})
    assert "page" in _error(schemas.ProductsSearchSchema, {"query": "x", "page": str(schemas.MAX_LISTING_PAGE + 1)})
    errors = _error(schemas.ProductsSearchSchema, {"query": "x", "min_price": "50", "max_price": "10"})
    assert errors == {"max_price": ["min_price must not exceed max_price."]}
    assert "url" in _error(schemas.ProductsSearchSchema, {"query": "x", "url": "https://www.lazada.sg/"})


def test_category_schema():
    loaded = schemas.ProductsCategorySchema().load({"category": "Mobiles"})
    assert loaded["category"] == {"slug": "shop-mobiles", "country": None} and loaded["country"] == "sg"
    loaded = schemas.ProductsCategorySchema().load({"category": "https://www.lazada.co.th/shop-laptops/", "page": "2"})
    assert loaded["category"] == {"slug": "shop-laptops", "country": "th"} and loaded["page"] == 2
    errors = _error(schemas.ProductsCategorySchema, {"category": "https://example.com/shop-mobiles/"})
    assert "category" in errors and "lazada" in errors["category"][0]
    assert "category" in _error(schemas.ProductsCategorySchema, {})


def test_product_schema_accepts_id_and_links():
    assert schemas.ProductSchema().load({"product": "13907853520"}) == {
        "product": {"item_id": "13907853520", "sku_id": None, "country": None}, "country": "sg"}
    loaded = schemas.ProductSchema().load({
        "product": "https://www.lazada.com.my/products/apple-i4799342542-s1234567.html", "country": "sg"})
    assert loaded["product"] == {"item_id": "4799342542", "sku_id": "1234567", "country": "my"}


def test_product_schema_rejections():
    for value in ["", "iphone", "https://www.lazada.sg/shop/apple/", "https://amazon.com/dp/B0"]:
        assert "product" in _error(schemas.ProductSchema, {"product": value})
    assert "id" in _error(schemas.ProductSchema, {"product": "13907853520", "id": "1"})


def test_reviews_schema():
    loaded = schemas.ProductReviewsSchema().load({"product": "13907853520"})
    assert loaded == {"product": {"item_id": "13907853520", "sku_id": None, "country": None}, "country": "sg",
                      "page": 1, "rating": None, "sort": None}
    loaded = schemas.ProductReviewsSchema().load({"product": "13907853520", "rating": "5", "sort": "Recent", "page": "2"})
    assert loaded["rating"] == 5 and loaded["sort"] == 1 and loaded["page"] == 2
    assert schemas.ProductReviewsSchema().load({"product": "1234567", "sort": "with_media"})["sort"] == 2
    assert "sort" in _error(schemas.ProductReviewsSchema, {"product": "1234567", "sort": "oldest"})
    assert "rating" in _error(schemas.ProductReviewsSchema, {"product": "1234567", "rating": "0"})


def test_store_schema():
    assert schemas.StoreSchema().load({"store": "Apple"}) == {"store": {"seller_key": "apple", "country": None},
                                                             "country": "sg"}
    loaded = schemas.StoreSchema().load({"store": "https://www.lazada.co.id/shop/taobao/", "country": "sg"})
    assert loaded["store"] == {"seller_key": "taobao", "country": "id"}
    errors = _error(schemas.StoreSchema, {"store": "https://example.com/shop/apple/"})
    assert "store" in errors
    assert "store" in _error(schemas.StoreSchema, {})


def test_store_products_schema():
    loaded = schemas.StoreProductsSchema().load({"store": "apple", "query": " watch ", "sort": "price_asc", "page": "2"})
    assert loaded == {"store": {"seller_key": "apple", "country": None}, "country": "sg", "query": "watch",
                      "page": 2, "sort": "priceasc"}
    assert schemas.StoreProductsSchema().load({"store": "apple", "query": "  "})["query"] is None
    assert "sort" in _error(schemas.StoreProductsSchema, {"store": "apple", "sort": "newest"})
    assert "min_price" in _error(schemas.StoreProductsSchema, {"store": "apple", "min_price": "1"})
