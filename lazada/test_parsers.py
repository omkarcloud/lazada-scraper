"""Offline tests for the Lazada parsers, reference resolvers and value
helpers.

    python -m pytest lazada/test_parsers.py -q

Fixtures are real Lazada payloads captured 2026-11-03 (lazada/fixtures/):
the SG search JSON (page 1, 8 cards + the brand store banner), a VN search
(dong prices), a category page 2 (brand / attribute filters), a store
catalogue page, the product module of a 16-SKU LazMall phone, its review
pages (page 1, the 1-star filter) and an empty VN review reply, two store
pages + one render payload, the Thai not-found page, the interstitial and
the unknown-item module reply. No network.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lazada import parsers as P, refs  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return json.load(f) if name.endswith(".json") else f.read()


@pytest.fixture(scope="module")
def search_sg():
    return P.parse_listing(fixture("search_iphone_sg_p1.json"), "sg", 1)


@pytest.fixture(scope="module")
def product():
    raw = fixture("product_module_iphone_sg.json")
    return P.parse_product(json.loads(raw["data"]["module"]), "sg")


@pytest.fixture(scope="module")
def store():
    html = fixture("store_taobao_page_sg.html")
    return P.parse_store(P.store_page_data(html), fixture("store_taobao_render_sg.json"), "sg", "taobao")


# ---- refs ----------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("13907853520", {"item_id": "13907853520", "sku_id": None, "country": None}),
    ("https://www.lazada.sg/products/pdp-i13907853520.html",
     {"item_id": "13907853520", "sku_id": None, "country": "sg"}),
    ("https://www.lazada.sg/products/apple-iphone-18-pro-max-i13907853520-s124925162668.html?spm=x",
     {"item_id": "13907853520", "sku_id": "124925162668", "country": "sg"}),
    ("https://www.lazada.co.th/products/i2378352847.html", {"item_id": "2378352847", "sku_id": None, "country": "th"}),
    ("//www.lazada.vn/products/pdp-i3179765981.html", {"item_id": "3179765981", "sku_id": None, "country": "vn"}),
])
def test_resolve_product(value, expected):
    assert refs.resolve_product(value) == expected


@pytest.mark.parametrize("value", ["", "iphone", "123", "https://example.com/products/pdp-i13907853520.html",
                                   "https://www.lazada.sg/shop/apple/"])
def test_resolve_product_invalid(value):
    with pytest.raises(ValueError):
        refs.resolve_product(value)


@pytest.mark.parametrize("value,expected", [
    ("apple", {"seller_key": "apple", "country": None}),
    ("Apple", {"seller_key": "apple", "country": None}),
    ("no1-store1629974184", {"seller_key": "no1-store1629974184", "country": None}),
    ("https://www.lazada.sg/shop/apple/", {"seller_key": "apple", "country": "sg"}),
    ("https://www.lazada.com.my/shop/taobao?from=x", {"seller_key": "taobao", "country": "my"}),
    ("https://www.lazada.sg/apple/?q=All-Products&from=wangpu", {"seller_key": "apple", "country": "sg"}),
])
def test_resolve_store(value, expected):
    assert refs.resolve_store(value) == expected


@pytest.mark.parametrize("value", ["", "shop-mobiles", "https://www.lazada.sg/catalog/?q=x",
                                   "https://example.com/shop/apple/", "a b"])
def test_resolve_store_invalid(value):
    with pytest.raises(ValueError):
        refs.resolve_store(value)


@pytest.mark.parametrize("value,expected", [
    ("mobiles", {"slug": "shop-mobiles", "country": None}),
    ("shop-mobiles", {"slug": "shop-mobiles", "country": None}),
    ("/shop-mobiles/", {"slug": "shop-mobiles", "country": None}),
    ("https://www.lazada.sg/shop-mobiles/?page=2", {"slug": "shop-mobiles", "country": "sg"}),
    ("https://www.lazada.co.id/shop-laptops", {"slug": "shop-laptops", "country": "id"}),
])
def test_resolve_category(value, expected):
    assert refs.resolve_category(value) == expected


@pytest.mark.parametrize("value", ["", "https://www.lazada.sg/catalog/?q=x", "https://example.com/shop-mobiles/"])
def test_resolve_category_invalid(value):
    with pytest.raises(ValueError):
        refs.resolve_category(value)


def test_market_hosts():
    assert refs.www("my") == "https://www.lazada.com.my"
    assert refs.reviews_host("th") == "https://my.lazada.co.th"
    assert refs.mtop_host("vn") == "https://acs-m.lazada.vn"
    assert refs.product_link("sg", "1", "2") == "https://www.lazada.sg/products/pdp-i1-s2.html"
    assert refs.store_link("ph", "apple") == "https://www.lazada.com.ph/shop/apple/"


# ---- value helpers ---------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("$1,999.00", 1999.0), ("1999", 1999.0), ("₫37,990,000", 37990000.0), ("Rp27.990.000", 27990000.0),
    ("RM1,299.90", 1299.9), ("", None), (None, None), (2376, 2376.0),
])
def test_money(text, expected):
    assert P._money(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("1.8K sold", 1800), ("220 sold", 220), ("Đã bán 7.5K", 7500), ("1M", 1000000), ("", None), (None, None),
    ("1,234 sold", 1234), ("Đã bán 1.234", 1234), ("12,345,678", 12345678),
])
def test_count(text, expected):
    assert P._count(text) == expected


@pytest.mark.parametrize("text,expected", [("5% Off", 5), ("-5%", 5), ("96%", 96), ("", None), ("12.5%", 12.5)])
def test_percent(text, expected):
    assert P._percent(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("07 Oct 2026", "2026-10-07"), ("30 Sep 2026", "2026-09-30"), ("3 weeks ago", None), ("04 เม.ย. 2025", None),
])
def test_iso_date(text, expected):
    assert P._iso_date(text) == expected


# ---- page classification ---------------------------------------------------------------

def test_challenge_and_not_found_pages():
    assert P.is_challenge(fixture("challenge_page.html"))
    assert not P.is_challenge(fixture("store_taobao_page_sg.html"))
    assert not P.is_challenge(json.dumps(fixture("search_iphone_sg_p1.json")))
    assert P.is_not_found_page(fixture("product_not_found_th.html"))
    assert not P.is_not_found_page(fixture("store_taobao_page_sg.html"))


def test_module_not_found():
    assert P.module_not_found(fixture("product_module_not_found.json"))
    assert not P.module_not_found(fixture("product_module_iphone_sg.json"))
    assert not P.module_not_found({})


# ---- listings -------------------------------------------------------------------------

def test_search_listing_shape(search_sg):
    assert search_sg["total_count"] == 35886          # the result tips, not the 4080 sentinel
    assert search_sg["title"] == "iphone"
    assert len(search_sg["results"]) == 8
    assert search_sg["pagination"] == {"page": 1, "items_per_page": 40, "has_next": True,
                                       "total_pages": None, "total_count": 35886}
    assert search_sg["shop"]["name"] == "Apple Flagship Store"
    assert search_sg["shop"]["link"].startswith("https://www.lazada.sg/shop/apple")
    assert [s["value"] for s in search_sg["sort_options"]] == ["popularity", "price_asc", "price_desc"]
    assert search_sg["sort_options"][0]["is_active"] is True


def test_search_listing_item(search_sg):
    item = search_sg["results"][0]
    assert item["id"] == "13907853520"
    assert item["name"] == "Apple iPhone 18 Pro Max"
    assert item["link"] == "https://www.lazada.sg/products/pdp-i13907853520.html"
    assert item["image"].startswith("https://")
    assert item["brand"] == {"id": "127197227", "name": "Apple"}
    assert item["pricing"] == {"price": 1999.0, "original_price": 2099.0, "discount_percent": 5,
                               "currency": "SGD", "price_text": "$1,999.00"}
    assert item["rating"] == pytest.approx(4.93, abs=0.01)
    assert item["review_count"] == 441
    assert item["sold_count"] == 1800
    assert item["in_stock"] is True and item["is_sponsored"] is False
    assert item["is_lazmall"] and item["has_free_shipping"] and item["is_flash_sale"] and item["has_trade_in"]
    assert "Trade In" in item["badges"]
    assert item["seller"] == {"id": "1000001005", "name": "Apple Flagship Store"}
    assert item["shipped_from"] == "Singapore"
    assert item["sku_id"] == "124925162668"
    assert item["category_ids"] == ["2", "3"]
    assert item["restricted_age"] is None
    assert len(item["variants"]) == 4 and item["variants"][0]["sku_id"] == "124925162673"


def test_search_filters(search_sg):
    by_type = {f["type"]: f for f in search_sg["filters"]}
    assert by_type["category"]["param"] == "category"
    assert by_type["category"]["options"] == [{"name": "Mobiles", "value": "shop-mobiles"}]
    assert by_type["service"]["param"] == "service"
    assert {"name": "LazFlash", "value": "flashsale"} in by_type["service"]["options"]
    assert by_type["location"]["options"][0] == {"name": "Singapore", "value": "R536780"}
    assert by_type["price"]["param"] == "min_price / max_price" and by_type["price"]["options"] is None
    attributes = [f for f in search_sg["filters"] if f["type"] == "attribute"]
    assert attributes[0]["param"] is None and attributes[0]["attribute_id"] == "31084"
    assert attributes[0]["options"] == [{"name": "iOS", "value": "31084:3969"}]


def test_vietnam_listing_prices():
    listing = P.parse_listing(fixture("search_iphone_vn.json"), "vn", 1)
    item = listing["results"][0]
    assert item["pricing"]["currency"] == "VND"
    assert item["pricing"]["price"] == 37990000.0
    assert item["pricing"]["original_price"] is None
    assert item["sold_count"] == 7500
    assert item["link"].startswith("https://www.lazada.vn/products/")
    assert listing["total_count"] == 4260
    assert listing["pagination"]["has_next"] is True        # 11 cards, but 4260 in total


def test_category_listing():
    listing = P.parse_listing(fixture("category_mobiles_sg_p2.json"), "sg", 2)
    assert listing["title"] == "Smartphones"
    assert listing["pagination"] == {"page": 2, "items_per_page": 40, "has_next": True,
                                     "total_pages": None, "total_count": 6464}
    assert len(listing["results"]) == 40
    assert listing["breadcrumb"][-1] == {"name": "Smartphones", "link": "https://www.lazada.sg/shop-mobiles/"}
    brand = next(f for f in listing["filters"] if f["type"] == "brand")
    assert brand["param"] == "brand"
    assert brand["options"][0] == {"name": "OPPO", "value": "127166814"}   # the catalog's brand= id
    assert listing["shop"] is None


def test_store_listing():
    listing = P.parse_listing(fixture("store_taobao_products_sg_p1.json"), "sg", 1)
    assert listing["total_count"] == 8184
    assert len(listing["results"]) == 40
    assert {i["seller"]["name"] for i in listing["results"]} == {"Taobao"}
    assert listing["pagination"]["has_next"] is True
    assert listing["breadcrumb"] is None


def test_short_first_page_still_has_next():
    """Page 1 of "airpods pro" was one hero card, page 2 forty (2026-11-03)."""
    listing = P.parse_listing(fixture("search_airpods_pro_sg_p1_hero.json"), "sg", 1)
    assert len(listing["results"]) == 1 and listing["results"][0]["name"] == "AirPods Pro 3"
    assert listing["total_count"] == 9706
    assert listing["pagination"]["has_next"] is True


@pytest.mark.parametrize("n_items,page,total,max_page,no_more,expected", [
    (40, 1, None, None, False, True),       # no total: a full page goes on
    (12, 1, None, None, False, False),      # no total: a short page ends
    (1, 1, 9706, None, False, True),        # short page, big total: goes on
    (40, 3, 120, None, False, False),       # 3 x 40 = the whole total
    (40, 200, 35886, 200, False, False),    # the API's page cap
    (40, 1, 35886, None, True, False),      # upstream says no more pages
    (0, 5, 35886, None, False, False),      # an empty page always ends
])
def test_listing_has_next(n_items, page, total, max_page, no_more, expected):
    main = {"noMorePages": no_more}
    assert P._listing_has_next([{}] * n_items, page, 40, total, main, max_page) is expected


def test_listing_never_crashes_on_sparse_payload():
    empty = P.parse_listing({}, "sg", 3)
    assert empty["results"] == [] and empty["total_count"] is None
    assert empty["pagination"] == {"page": 3, "items_per_page": 40, "has_next": False,
                                   "total_pages": None, "total_count": None}
    item = P.parse_listing_item({"itemId": "1", "icons": [None, {"bizType": "lazMall"}]}, "sg")
    assert item["id"] == "1" and item["is_lazmall"] is True and item["pricing"]["price"] is None
    assert item["in_stock"] is None and item["variants"] is None


# ---- product module ----------------------------------------------------------------

def test_product_identity(product):
    assert product["id"] == "13907853520"
    assert product["name"] == "Apple iPhone 18 Pro Max"
    assert product["link"] == "https://www.lazada.sg/products/apple-iphone-18-pro-max-i13907853520-s124925162667.html"
    assert product["country"] == "sg"
    assert product["brand"] == {"id": "127197227", "name": "Apple",
                                "link": "https://www.lazada.sg/lazada6916025_apple-127197227/"}
    assert product["category"] == {"id": "3", "path": ["Mobiles & Tablets", "Smartphones"]}
    assert product["breadcrumb"][0] == {"name": "Mobiles & Tablets", "link": "https://www.lazada.sg/shop-mobiles-tablets/"}
    assert product["is_lazmall"] is True


def test_product_pricing_and_stock(product):
    assert product["pricing"] == {"price": 1999.0, "original_price": 2099.0, "discount_percent": 5,
                                  "price_text": "$1,999.00", "currency": "SGD"}
    assert product["in_stock"] is True and product["purchase_limit"] == {"min": 1, "max": 3}
    assert product["default_sku_id"] == "124925162667"
    assert product["rating"] == 4.9 and product["review_count"] == 441
    assert product["rating_histogram"] == {"5": 428, "4": 4, "3": 4, "2": 1, "1": 4}
    assert product["flash_sale"] == {"status": "started", "sold": 23, "total": 191, "text": "23 in LazFlash"}
    assert product["installment"].startswith("0% Interest Instalment Plan")


def test_product_media_and_text(product):
    assert len(product["images"]) == 8 and all(u.startswith("https://") for u in product["images"])
    assert product["videos"] is None
    assert product["description"].startswith("Purchase limit: one unit per customer.")
    assert product["description_html"].startswith("<article")
    assert product["specifications"]["Model"] == "iPhone 18 Pro Max"
    assert product["specifications"]["Battery Capacity (mAh)"] == "5391 mAh"


def test_product_variants(product):
    assert [o["name"] for o in product["options"]] == ["Color Family", "Storage Capacity"]
    assert product["options"][0]["values"][0] == {"id": "3809", "name": "Burgundy",
                                                  "image": "https://laz-img-sg.alicdn.com/p/6d0547e15576a889602e598b3a5ddb38.jpg"}
    assert len(product["variants"]) == 16
    first = product["variants"][0]
    assert first["sku_id"] == "124925162667"
    assert first["options"] == {"Color Family": "Burgundy", "Storage Capacity": "256GB"}
    assert first["price"] == 1999.0 and first["original_price"] == 2099.0 and first["in_stock"] is True
    assert first["link"].endswith("-i13907853520-s124925162667.html")
    out_of_stock = next(v for v in product["variants"] if v["sku_id"] == "124925162673")
    assert out_of_stock["in_stock"] is False and out_of_stock["stock_text"] == "Out of stock"
    assert out_of_stock["price"] == 2376.0 and out_of_stock["original_price"] == 2399.0
    assert out_of_stock["specifications"]["Manufacturer Part Number"] == "MJXT4X/A"


def test_product_seller_delivery_warranty(product):
    seller = product["seller"]
    assert seller["id"] == "100047849" and seller["shop_id"] == "3162"
    assert seller["name"] == "Apple Flagship Store"
    assert seller["link"].startswith("https://www.lazada.sg/shop/apple/")
    assert seller["positive_rating_percent"] == 96 and seller["is_new_seller"] is False
    assert "706K Sold by Store" in seller["tags"]
    assert product["delivery"]["summary"] == "Priority 48H,with shipping fee Free"
    assert product["delivery"]["estimated_delivery"] == "Guaranteed by Thurs, 5 Nov"
    kinds = {o["type"] for o in product["delivery"]["options"]}
    assert "FBL" in kinds
    assert [w["name"] for w in product["warranties"]][:2] == ["100% Authentic", "Change of Mind"]


def test_product_never_crashes_on_sparse_module():
    record = P.parse_product({}, "my")
    assert record["id"] is None and record["variants"] is None and record["pricing"]["currency"] == "MYR"
    record = P.parse_product({"primaryKey": {"itemId": "5", "defaultSkuId": "9"},
                              "skuInfos": {"9": {"price": {"salePrice": {"text": "RM10.00"}}}}}, "my")
    assert record["id"] == "5" and record["pricing"]["price"] == 10.0
    assert record["link"] == "https://www.lazada.com.my/products/pdp-i5.html"


# ---- reviews ------------------------------------------------------------------------

def test_reviews_page():
    page = P.parse_reviews(fixture("reviews_iphone_sg_p1.json"), "sg", 1, 10)
    assert page["product"]["id"] == "13907853520" and page["product"]["category"] == "Smartphones"
    assert page["rating_summary"]["average"] == 4.9 and page["rating_summary"]["rating_count"] == 441
    assert page["rating_summary"]["with_image_count"] == 83
    assert page["rating_summary"]["histogram"] == {"5": 428, "4": 4, "3": 4, "2": 1, "1": 4}
    assert page["pagination"] == {"page": 1, "items_per_page": 10, "total_pages": 45, "total_count": 441}
    assert len(page["results"]) == 10
    review = page["results"][0]
    assert review["id"] == "206934141253520" and review["rating"] == 5
    assert review["sub_ratings"] == {"product": 5, "seller": 5, "delivery": 5}
    assert review["content"].startswith("Fast delivery.")
    assert review["content_parts"][0] == {"attribute": "🔋Battery Life", "content": "Excellent"}
    assert review["posted_at"] is None and review["posted_at_text"] == "3 weeks ago"
    assert review["bought_at"] == "2026-10-07"
    assert review["buyer"] == {"id": "1709123", "name": "Tan Yee Pei", "is_anonymous": False}
    assert review["variant"] == "Color Family:Glacier, Storage Capacity:1TB"
    assert review["is_verified_purchase"] is True and review["likes"] == 1
    assert review["images"] == ["https://lzd-u.slatic.net/b63fb6b1c37f4c32b9fce55dc51b615f_1_1792028146.252068.jpg"]
    assert review["videos"][0]["link"].startswith("https://lazvideo.lazcdn.com/")
    assert review["replies"] is None


def test_reviews_star_filter_and_absolute_dates():
    page = P.parse_reviews(fixture("reviews_iphone_sg_1star.json"), "sg", 1, 3)
    assert page["pagination"]["total_count"] == 4
    assert all(r["rating"] == 1 for r in page["results"])
    dated = [r for r in page["results"] if r["posted_at"]]
    assert dated and dated[0]["posted_at"] == "2026-09-19"


def test_reviews_empty_reply_is_an_empty_page():
    page = P.parse_reviews(fixture("reviews_vn_empty.json"), "vn", 1, 20)
    assert page["results"] == []
    assert page["product"]["id"] == "2900636163" and page["product"]["name"] is None
    assert page["pagination"] == {"page": 1, "items_per_page": 20, "total_pages": 0, "total_count": 0}
    assert page["rating_summary"]["histogram"] == {"5": 0, "4": 0, "3": 0, "2": 0, "1": 0}
    assert P.parse_reviews({}, "vn", 2, 20)["pagination"]["page"] == 2


# ---- store --------------------------------------------------------------------------

def test_store_page_data_and_render_api():
    html = fixture("store_taobao_page_sg.html")
    data = P.store_page_data(html)
    assert data["sellerKey"] == "taobao" and data["sellerId"] == 100005188 and data["bizId"] == 75087
    assert P.store_render_api(html, "sg") == ("https://www.lazada.sg/shop/renderApi/lzdPcPageData"
                                               "?pageId=152275695&shopId=75087&clientType=pc&lang=en&pageType=1")
    apple = P.store_page_data(fixture("store_apple_page_sg.html"))
    assert apple["sellerKey"] == "apple" and apple["bizId"] == 3162
    assert P.store_page_data("<html></html>") is None
    assert P.store_page_data(fixture("product_not_found_th.html")) is None


def test_store_record(store):
    assert store["key"] == "taobao" and store["id"] == "100005188" and store["shop_id"] == "75087"
    assert store["name"] == "Taobao" and store["link"] == "https://www.lazada.sg/shop/taobao/"
    assert store["logo"].startswith("https://sg-test-11.slatic.net/shop/")
    assert store["positive_rating_percent"] == 92 and store["rating_text"] == "92% Seller Ratings"
    assert store["follower_count"] == 323782 and store["is_lazmall"] is False
    assert store["seller_type"] == "seller" and store["has_chat"] is True
    assert store["profile_link"].startswith("https://pages.lazada.sg/")
    assert "air purifier" in store["hot_search_keywords"]
    assert len(store["categories"]) == 16 and store["categories"][0]["name"] == "Women's Fashion"
    child = store["categories"][0]["children"][0]
    assert child["name"] == "Tops" and child["id"] == "4372" and child["link"].startswith("https://www.lazada.sg/")
    assert store["banners"][0]["image"].startswith("https://") and store["banners"][0]["link"].startswith("https://")


def test_store_record_without_render_payload():
    apple = P.parse_store(P.store_page_data(fixture("store_apple_page_sg.html")), None, "sg", "apple")
    assert apple["key"] == "apple" and apple["id"] == "1000001005" and apple["shop_id"] == "3162"
    assert apple["name"] == "Homepage" or apple["name"]      # only the page title is known
    assert apple["categories"] is None and apple["banners"] is None and apple["follower_count"] is None
    bare = P.parse_store(None, None, "th", "somebody")
    assert bare["key"] == "somebody" and bare["link"] == "https://www.lazada.co.th/shop/somebody/"


# ---- transport: the attempt loop (no network) ------------------------------------------

def test_refused_direct_ip_without_a_proxy_stops_at_once(monkeypatch):
    """With no proxy to rotate to, a refused direct IP is not retried 16 times."""
    import config
    from lazada import fetch
    fetch.reset()
    monkeypatch.setattr(config, "lazada_proxy", lambda: None)
    monkeypatch.setattr(config, "lazada_fallback_proxy", lambda: None)
    calls = []

    def once(ex):
        calls.append(ex.proxy)
        raise fetch._Refused("interstitial")

    with pytest.raises(fetch.LazadaBlocked):
        fetch._attempts("www", "sg", "test", once)
    assert calls == [None]
    fetch.reset()


def test_refused_direct_ip_moves_to_the_fallback_proxy(monkeypatch):
    import config
    from lazada import fetch
    fetch.reset()
    monkeypatch.setattr(config, "lazada_proxy", lambda: None)
    monkeypatch.setattr(config, "lazada_fallback_proxy", lambda: "http://fallback:1")
    calls = []

    def once(ex):
        calls.append(ex.proxy)
        if ex.proxy is None:
            raise fetch._Refused("interstitial")
        return "data"

    assert fetch._attempts("www", "sg", "test", once) == "data"
    assert calls[0] is None and "http://fallback:1" in calls[1:]
    fetch.reset()


def test_gallery_video_frames_keep_their_id():
    module = {"primaryKey": {"itemId": "3544945444", "defaultSkuId": "1"},
              "skuGalleries": {"0": [
                  {"type": "img", "src": "//img.example/a.jpg"},
                  {"type": "video", "videoID": "8000134642253", "soundPlay": False,
                   "poster": "https://filebroker-cdn.lazada.com.my/kf/poster.jpg"}]}}
    record = P.parse_product(module, "sg")
    assert record["images"] == ["https://img.example/a.jpg"]
    assert record["videos"] == [{"id": "8000134642253", "link": None,
                                 "poster": "https://filebroker-cdn.lazada.com.my/kf/poster.jpg"}]


def test_a_refusal_on_one_storefront_does_not_reroute_another(monkeypatch):
    import config
    from lazada import fetch
    fetch.reset()
    monkeypatch.setattr(config, "lazada_proxy", lambda: None)
    monkeypatch.setattr(config, "lazada_fallback_proxy", lambda: "http://fallback:1")
    fetch._note_refusal(fetch._Exit(None), "vn")
    assert fetch._mint_proxy("vn") == "http://fallback:1"
    assert fetch._mint_proxy("sg") is None
    fetch.reset()
    assert fetch._mint_proxy("vn") is None
