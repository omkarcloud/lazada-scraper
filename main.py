"""Use the scraper straight from Python — no server needed.

    python main.py

Every function returns the same JSON the API does (paged endpoints carry a
`pagination` block instead of next / previous links); results are written
to output/*.json. The schemas fill in every default, exactly as the API does.
"""
import json
import os

from lazada import api, schemas

os.makedirs("output", exist_ok=True)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


def params(schema_cls, **query):
    """Validate a query exactly like the API: defaults filled, links resolved."""
    return schema_cls().load(query)


if __name__ == "__main__":
    # an item id or any Lazada product link (lazada.sg, .com.my, .co.th, .vn, .com.ph, .co.id)
    save("product_3544945444.json", api.product_details(
        **params(schemas.ProductSchema, product="https://www.lazada.sg/products/pdp-i3544945444.html")))

    # 40 products per page, with price, rating, brand and promo filters
    save("search_raspberry_pi.json", api.products_search(
        **params(schemas.ProductsSearchSchema, query="raspberry pi", sort="price_asc")))

    # 20 reviews per page; sort by relevance, recent or with_media
    save("reviews_3544945444.json", api.product_reviews(
        **params(schemas.ProductReviewsSchema, product="3544945444", sort="with_media")))
