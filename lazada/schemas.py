"""Marshmallow request schemas for every /lazada/* route.

ONE param per input (tripadvisor QueryOrIdField convention, never a sibling
`url`/`id` pair): `product`, `store` and `category` each accept a bare id /
key / slug OR any Lazada link (lazada/refs.py). A link names its storefront,
which then overrides `country`; `country` picks the storefront for a bare
id (default sg).

Listing filters mirror the catalog's own query string (lazada/fetch.py):
sort popularity | price_asc | price_desc, min_price / max_price (the
storefront's currency), rating (minimum stars), and the raw `brand` /
`service` / `location` tokens that every listing response lists under
`filters` (brand ids, "flashsale" / "freeShipping" / "FBL" ..., region
codes like R536780).
"""
from marshmallow import ValidationError, validates_schema

from schema_fields import (BaseSchema, ChoiceField, PageField, PositiveInt, Price, QueryField,
                           RefField, StrippedString)
from lazada import refs

# The catalog keeps serving 40 rows a page well past its advertised 102
# pages (page 103 answered 40 rows, 2026-11-03); deeper pages are noise.
MAX_LISTING_PAGE = 200
# Review pages: 441 reviews = 23 pages of 20; big sellers run to thousands.
MAX_REVIEW_PAGE = 1000

SORTS = {"popularity": "popularity", "price_asc": "priceasc", "price_desc": "pricedesc"}
REVIEW_SORTS = {"relevance": 0, "recent": 1, "with_media": 2}
# Literal copies of refs.COUNTRIES / refs.DEFAULT_COUNTRY so the publishing
# AST parser (derive_facts.py) can read the enum and default; test_schemas
# pins them to refs.
COUNTRIES = ["sg", "my", "th", "vn", "ph", "id"]
DEFAULT_COUNTRY = "sg"


class ProductRefField(RefField):
    resolver = staticmethod(refs.resolve_product)


class StoreRefField(RefField):
    resolver = staticmethod(refs.resolve_store)


class CategoryRefField(RefField):
    resolver = staticmethod(refs.resolve_category)


def _country_field():
    return ChoiceField(COUNTRIES, load_default="sg", metadata={   # = DEFAULT_COUNTRY (literal for derive_facts)
        "description": "storefront: sg (default), my, th, vn, ph or id; a link in another "
                       "param overrides it"})


class _ListingFilters(BaseSchema):
    """The filter / sort params every catalogue listing takes."""
    page = PageField(max_page=MAX_LISTING_PAGE, metadata={"description": "page number (40 products per page)"})
    sort = ChoiceField(SORTS, metadata={
        "description": "popularity (default, best match), price_asc or price_desc"})
    min_price = Price(metadata={"description": "minimum price in the storefront's currency"})
    max_price = Price(metadata={"description": "maximum price in the storefront's currency"})
    rating = PositiveInt(max_value=5, metadata={"description": "minimum star rating, 1-5"})
    brand = StrippedString(load_default=None, metadata={
        "description": "brand id from the response's filters block (e.g. 127197227 for Apple)"})
    service = StrippedString(load_default=None, metadata={
        "description": "service / promotion token from the filters block: flashsale, "
                       "freeShipping, FBL, lazpick, ..."})
    location = StrippedString(load_default=None, metadata={
        "description": "shipped-from token from the filters block (a region code such as "
                       "R536780, or Overseas)"})

    @validates_schema
    def _price_range(self, data, **kwargs):
        lo, hi = data.get("min_price"), data.get("max_price")
        if lo is not None and hi is not None and lo > hi:
            raise ValidationError("min_price must not exceed max_price.", "max_price")


class ProductsSearchSchema(_ListingFilters):
    query = QueryField(metadata={"description": "search keywords"})
    country = _country_field()


class ProductsCategorySchema(_ListingFilters):
    category = CategoryRefField(metadata={
        "description": "category slug (mobiles, shop-mobiles, ...) or a Lazada category link"})
    country = _country_field()


class ProductSchema(BaseSchema):
    product = ProductRefField(metadata={
        "description": "item id (the digits after -i in a product link) or a Lazada product link"})
    country = _country_field()


class ProductReviewsSchema(BaseSchema):
    product = ProductRefField(metadata={
        "description": "item id (the digits after -i in a product link) or a Lazada product link"})
    country = _country_field()
    page = PageField(max_page=MAX_REVIEW_PAGE, metadata={"description": "page number (20 reviews per page)"})
    rating = PositiveInt(max_value=5, metadata={"description": "only reviews with this star rating, 1-5"})
    sort = ChoiceField(REVIEW_SORTS, metadata={
        "description": "relevance (default), recent, or with_media (photo / video reviews first)"})


class StoreSchema(BaseSchema):
    store = StoreRefField(metadata={
        "description": "store key (the segment after /shop/ in a store link, e.g. apple) or a "
                       "Lazada store link"})
    country = _country_field()


class StoreProductsSchema(BaseSchema):
    store = StoreRefField(metadata={
        "description": "store key (the segment after /shop/ in a store link, e.g. apple) or a "
                       "Lazada store link"})
    country = _country_field()
    query = StrippedString(load_default=None, metadata={
        "description": "optional keywords to search inside the store (default: the whole catalogue)"})
    page = PageField(max_page=MAX_LISTING_PAGE, metadata={"description": "page number (40 products per page)"})
    sort = ChoiceField(SORTS, metadata={
        "description": "popularity (default, best match), price_asc or price_desc"})
