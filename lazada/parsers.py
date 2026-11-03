"""Raw Lazada JSON / HTML -> clean dicts for every /lazada/* endpoint. Pure
functions, no I/O.

Upstream shapes (lazada/fetch.py fetches them):

  * LISTING   the catalog JSON (`?ajax=true` on /catalog/, /shop-<cat>/,
              /<store key>/): mods.listItems (40 cards), mods.filter,
              mods.sortBar, mods.breadcrumb, mods.resultTips ("35886 items
              found ..." — the real total; mainInfo.totalResults is a fixed
              4080 sentinel on every market), mainInfo.page / pageSize.
  * MODULE    the product module the page's own mtop call returns
              (mtop.global.detail.web.getDetailInfo -> data.module, a JSON
              string): product, primaryKey, skuInfos (per-SKU price / stock),
              productOption (option names and values, the SKU table),
              skuGalleries, specifications, seller, review (summary +
              histogram), Breadcrumb, flashSale, deliveryOptionsInfo,
              warranties, installments.
  * REVIEWS   my.<domain>/pdp/review/getReviewList -> model.items /
              model.paging / model.ratings / model.item.
  * STORE     the /shop/<key>/ page's `window.pageData` JSON (seller id,
              shop id, page id, title) + the render API JSON it names
              (components: categoryBar = name, logo, rating, followers,
              category tree, hot searches; cutImages = banners).

Value conventions (shared with the other scraper packages):
  * keys snake_case; `link` not `url`; booleans as questions
  * money as numbers in the storefront's currency ("$1,999.00" -> 1999.0,
    "27.990.000 ₫" -> 27990000.0) with a separate `currency`
  * dates ISO ("07 Oct 2026" -> "2026-10-07"); relative stamps ("3 weeks
    ago") keep their text and the ISO field is null
  * absent / masked values are null, never "" or "N/A"

Fixtures captured 2026-11-03 (lazada/fixtures/): search page 1 (SG) and a
Vietnamese search, a category page 2, a store catalogue page, the product
module of a LazMall phone (16 SKUs), its review pages (page 1, 1-star
filter) and an empty VN review reply, two store pages with one render
payload, the Thai not-found page, the challenge page and the unknown-item
module reply.
"""
import html as html_lib
import json
import re
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from lazada import refs

LISTING_PAGE_SIZE = 40
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DATE_RE = re.compile(r"^\s*(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})\s*$")
_NUMBER_RE = re.compile(r"-?\d[\d,.]*")
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_COUNT_RE = re.compile(r"(\d+(?:[.,]\d+)*)\s*([KkMm])?")
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.I | re.S)
_PAGE_DATA_RE = re.compile(r"window\.pageData\s*=\s*(\{)")
_RENDER_API_RE = re.compile(r"shopPageDataApi\s*=\s*'([^']+)'")
_DECODER = json.JSONDecoder()

# The bot gate's interstitial: HTTP 200, a <script> that bounces to the
# verification page (never a data page). Both markers appear in it.
_CHALLENGE_MARKERS = ("_____tmd_____/punish", "x5secdata")
# A market's "item does not exist" page title (the site answers HTTP 404
# with it; kept for the HTTP-200 variants).
_NOT_FOUND_TITLE_HINTS = ("ไม่พบ", "không còn tồn tại", "not found", "tidak ditemukan", "hindi mahanap")


# ---- value helpers -------------------------------------------------------------

def _str(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int(value):
    if value is None or value == "":
        return None
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _float(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _money(value):
    """A price as the site prints it or as a bare numeric string -> float.
    Handles "$1,999.00", "RM1,299.00", "₫27.990.000", "27990000", "฿1,200"."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    match = _NUMBER_RE.search(text)
    if not match:
        return None
    digits = match.group(0)
    # "27.990.000" (VN / ID thousands dots) vs "1,999.00" (decimal point)
    if digits.count(".") > 1 or (digits.count(".") == 1 and "," not in digits and len(digits.split(".")[1]) == 3):
        digits = digits.replace(".", "")
    digits = digits.replace(",", "")
    try:
        return float(digits)
    except ValueError:
        return None


def _percent(value):
    """"5% Off" / "-5%" / "96%" -> 5 / 5 / 96 (positive number)."""
    if value is None:
        return None
    match = _PERCENT_RE.search(str(value))
    if not match:
        return None
    number = float(match.group(1))
    return int(number) if number.is_integer() else number


def _count(value):
    """"1.8K sold" / "706K" / "441" / "Đã bán 220" -> 1800 / 706000 / 441 / 220."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = _COUNT_RE.search(str(value))
    if not match:
        return None
    digits = match.group(1)
    unit = (match.group(2) or "").lower()
    if not unit and re.search(r"[.,]\d{3}$", digits):
        # a bare count never has decimals: "1,234 sold" / "Đã bán 1.234" is
        # a thousands separator, not 1.234
        digits = digits.replace(",", "").replace(".", "")
    number = float(digits.replace(",", "."))
    if unit == "k":
        number *= 1000
    elif unit == "m":
        number *= 1_000_000
    return int(number)


def _iso_date(value):
    """"07 Oct 2026" -> "2026-10-07"; anything else (relative, localized) -> None."""
    match = _DATE_RE.match(str(value or ""))
    if not match:
        return None
    month = _MONTHS.get(match.group(2).lower())
    if not month:
        return None
    return f"{int(match.group(3)):04d}-{month:02d}-{int(match.group(1)):02d}"


def _abs(url, country=None):
    """Protocol-relative / site-relative links -> absolute https."""
    url = _str(url)
    if not url:
        return None
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("/"):
        return (refs.www(country) if country else "") + url
    return url


def _text(html_fragment):
    """Visible text of an HTML fragment (paragraphs joined by newlines)."""
    if not html_fragment:
        return None
    soup = BeautifulSoup(html_fragment, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    lines = [" ".join(chunk.split()) for chunk in soup.get_text("\n").split("\n")]
    text = "\n".join(line for line in lines if line)
    return text or None


def _first(*values):
    for value in values:
        if value not in (None, "", [], {}):
            return value
    return None


# ---- page classification -------------------------------------------------------

def is_challenge(text):
    """True for the bot gate's interstitial (served as HTTP 200)."""
    head = (text or "")[:4000]
    return all(marker in head for marker in _CHALLENGE_MARKERS)


def page_title(text):
    match = _TITLE_RE.search(text or "")
    return html_lib.unescape(" ".join(match.group(1).split())) if match else ""


def is_not_found_page(text):
    title = page_title(text).lower()
    return any(hint in title for hint in _NOT_FOUND_TITLE_HINTS)


def module_not_found(payload):
    """True when the detail mtop reply says the item does not exist
    (ret UNKNOWN_FAIL_CODE + data.errorCode.key PDP_FAILED, 2026-11-03)."""
    data = (payload or {}).get("data") or {}
    code = data.get("errorCode") or {}
    return bool(data.get("notSuccess")) and code.get("key") == "PDP_FAILED"


# ---- listings ------------------------------------------------------------------

_ICON_FLAGS = {"lazMall": "is_lazmall", "Freeshipping": "has_free_shipping", "flashsale": "is_flash_sale",
               "tradeIn": "has_trade_in"}


def parse_listing_item(item, country):
    """One card of mods.listItems -> product summary."""
    icons = item.get("icons") or []
    flags = {name: False for name in _ICON_FLAGS.values()}
    badges = []
    for icon in icons:
        if not isinstance(icon, dict):
            continue
        key = _ICON_FLAGS.get(icon.get("bizType"))
        if key:
            flags[key] = True
        text = _str(icon.get("text"))
        if text and text not in badges:
            badges.append(text)
    price = _money(_first(item.get("price"), item.get("priceShow")))
    original = _money(_first(item.get("originalPrice"), item.get("originalPriceShow")))
    if original is not None and price is not None and original <= price:
        original = None
    variants = []
    for thumb in item.get("thumbs") or []:
        if isinstance(thumb, dict) and thumb.get("skuId"):
            variants.append({"sku_id": _str(thumb.get("skuId")), "image": _abs(thumb.get("image"))})
    return {
        "id": _str(item.get("itemId") or item.get("nid")),
        "name": _str(item.get("name")),
        "link": _abs(item.get("itemUrl"), country),
        "image": _abs(item.get("image")),
        "brand": {"id": _str(item.get("brandId")), "name": _str(item.get("brandName"))},
        "pricing": {
            "price": price,
            "original_price": original,
            "discount_percent": _percent(item.get("discount")),
            "currency": refs.currency(country),
            "price_text": _str(item.get("priceShow")),
        },
        "rating": _float(item.get("ratingScore")),
        "review_count": _int(item.get("review")),
        "sold_count": _count(item.get("itemSoldCntShow")),
        "in_stock": bool(item.get("inStock")) if item.get("inStock") is not None else None,
        "is_sponsored": bool(item.get("isSponsored")) or str(item.get("adFlag")) == "1",
        **flags,
        "badges": badges,
        "seller": {"id": _str(item.get("sellerId")), "name": _str(item.get("sellerName"))},
        "shipped_from": _str(item.get("location")),
        "sku_id": _str(item.get("skuId")),
        "category_ids": [str(c) for c in (item.get("categories") or []) if c is not None] or None,
        "restricted_age": _int(item.get("restrictedAge")) or None,
        "variants": variants or None,
    }


def _brand_id(token):
    """"lazada6704003702_oppo-127166814" -> "127166814" (what the catalog's
    `brand=` param takes); a bare id passes through."""
    token = _str(token)
    if not token:
        return None
    tail = token.rsplit("-", 1)[-1]
    return tail if tail.isdigit() else token


# the filter's urlKey / name -> the /lazada/* query param that takes it
_FILTER_PARAMS = {"category": "category", "service": "service", "location": "location", "brand": "brand",
                  "price": "min_price / max_price", "rating": "rating"}


def parse_filters(mods):
    out = []
    for item in ((mods.get("filter") or {}).get("filterItems") or []):
        if not isinstance(item, dict):
            continue
        name = _str(item.get("name"))
        options = []
        for opt in item.get("options") or []:
            if not isinstance(opt, dict):
                continue
            value = _str(opt.get("value"))
            if name == "brand":
                value = _brand_id(value)
            options.append({"name": _str(opt.get("title")), "value": value})
        out.append({
            "name": _str(item.get("title")),
            "type": name,
            "param": _FILTER_PARAMS.get(name),          # None for product attributes (not a param)
            "attribute_id": _str(item.get("uniqueName")) if name == "attribute" else None,
            "options": options or None,
        })
    return out


def parse_sort_options(mods):
    return [{"name": _str(s.get("name")), "value": {"priceasc": "price_asc", "pricedesc": "price_desc"}.get(
        s.get("value"), _str(s.get("value"))), "is_active": str(s.get("isActive")).lower() == "true"}
        for s in ((mods.get("sortBar") or {}).get("sortItems") or []) if isinstance(s, dict)]


def parse_breadcrumb(mods, country):
    out = []
    for crumb in mods.get("breadcrumb") or []:
        if isinstance(crumb, dict) and crumb.get("title"):
            out.append({"name": _str(crumb.get("title")), "link": _abs(crumb.get("url"), country)})
    return out or None


def _tips_total(mods):
    tips = (mods.get("resultTips") or {}).get("tips")
    match = _NUMBER_RE.search(str(tips or ""))
    return _int(match.group(0)) if match else None


def _listing_has_next(items, page, page_size, total, main, max_page):
    """Whether a next page exists. Page 1 of a search is sometimes a single
    hero card while page 2 carries the full 40 ("airpods pro" on lazada.sg,
    2026-11-03: 1 card, then 40), so a short page is not the end: the result
    tips total decides, a full page decides when there is no total, an
    empty page always ends, and so does the API's page cap (`max_page`)."""
    if not items or main.get("noMorePages") or (max_page and page >= max_page):
        return False
    if total is not None:
        return page * page_size < total
    return len(items) >= page_size


def parse_listing(payload, country, page, max_page=None):
    """A catalog JSON -> {results, total_count, filters, sort_options,
    breadcrumb, shop (brand store banner) and the pagination block}.
    `total_count` is the result-tips figure (the only honest total);
    has_next follows it (_listing_has_next), total_pages stays null."""
    mods = (payload or {}).get("mods") or {}
    main = (payload or {}).get("mainInfo") or {}
    items = [parse_listing_item(i, country) for i in (mods.get("listItems") or []) if isinstance(i, dict)]
    page_size = _int(main.get("pageSize")) or LISTING_PAGE_SIZE
    current = _int(main.get("page")) or page
    banner = mods.get("shopBanner") or None
    shop = None
    if isinstance(banner, dict) and banner.get("name"):
        shop = {"id": _str(banner.get("id")), "name": _str(banner.get("name")),
                "link": _abs(banner.get("url"), country), "logo": _abs(banner.get("logo"))}
    seo = (payload or {}).get("seoInfo") or {}
    return {
        "title": _first(_str(seo.get("h1")), _str(main.get("title"))),
        "total_count": _tips_total(mods),
        "results": items,
        "filters": parse_filters(mods) or None,
        "sort_options": parse_sort_options(mods) or None,
        "breadcrumb": parse_breadcrumb(mods, country),
        "shop": shop,
        "pagination": {
            "page": current,
            "items_per_page": page_size,
            "has_next": _listing_has_next(items, current, page_size, _tips_total(mods), main, max_page),
            "total_pages": None,
            "total_count": _tips_total(mods),
        },
    }


# ---- product module ------------------------------------------------------------

def _sku_price(info):
    price = (info or {}).get("price") or {}
    sale = price.get("salePrice") or {}
    original = price.get("originalPrice") or {}
    sale_value = _first(sale.get("value"), _money(sale.get("text")))
    original_value = _first(original.get("value"), _money(original.get("text")))
    if original_value is not None and sale_value is not None and float(original_value) <= float(sale_value):
        original_value = None
    return {
        "price": _float(sale_value),
        "original_price": _float(original_value),
        "discount_percent": _percent(price.get("discount")),
        "price_text": _str(sale.get("text")),
    }


def _sku_stock(info):
    quantity = (info or {}).get("quantity") or {}
    limit = quantity.get("limit") or {}
    maximum = _int(limit.get("max"))
    operation = (info or {}).get("operation") or {}
    in_stock = None
    if maximum is not None:
        in_stock = maximum > 0
    elif operation.get("type"):
        in_stock = operation.get("type") in ("default", "buyNow")
    return {
        "in_stock": in_stock,
        "stock_text": _str(quantity.get("text")) or _str(operation.get("text")) if quantity.get("type") == "warning"
        else _str(quantity.get("text")),
        "purchase_limit": {"min": _int(limit.get("min")), "max": maximum} if limit else None,
    }


def _gallery(module, sku_id):
    galleries = module.get("skuGalleries") or {}
    frames = galleries.get(sku_id) or galleries.get("0") or next(iter(galleries.values()), None) or []
    images, videos = [], []
    for frame in frames:
        if not isinstance(frame, dict):
            continue
        src = _abs(frame.get("src"))
        if frame.get("type") == "video":
            # the gallery names a video by id only; the page resolves its URL
            # with a separate call, so `link` is null unless the frame has one
            videos.append({"id": _str(frame.get("videoID") or frame.get("videoId")), "link": src,
                           "poster": _abs(frame.get("poster"))})
        elif src and src not in images:
            images.append(src)
    return images, videos


def _delivery(module, sku_id):
    info = (module.get("deliveryOptionsInfo") or {}).get(sku_id)
    options = (module.get("deliveryOptions") or {}).get(sku_id) or []
    if not info and not options:
        return None
    out = {
        "summary": _str((info or {}).get("deliveryOptionDesc")),
        "estimated_delivery": _str((info or {}).get("estimateDeliveryDate")),
        "options": [],
    }
    for opt in options:
        if not isinstance(opt, dict):
            continue
        out["options"].append({
            "name": _str(opt.get("title")),
            "type": _str(opt.get("type")),
            "kind": _str(opt.get("dataType")),
            "fee": _float(opt.get("feeValue")),
            "fee_text": _str(opt.get("fee")),
            "delivery_from": _str(opt.get("deliveryWorkTimeMin")),
            "delivery_to": _str(opt.get("deliveryWorkTimeMax")),
            "description": _text(opt.get("description")),
        })
    out["options"] = out["options"] or None
    return out


def _warranties(module, sku_id):
    items = (module.get("warranties") or {}).get(sku_id) or []
    out = [{"name": _str(w.get("title")), "type": _str(w.get("type") or w.get("dataType")),
            "description": _text(w.get("description"))} for w in items if isinstance(w, dict)]
    return out or None


def _flash_sale(module, sku_id):
    sale = (module.get("flashSale") or {}).get(sku_id)
    if not isinstance(sale, dict):
        return None
    return {"status": _str(sale.get("status")), "sold": _int(sale.get("sold")), "total": _int(sale.get("total")),
            "text": _str(sale.get("soldText"))}


def _installment(module, sku_id):
    entry = ((module.get("installments") or {}).get("contentMap") or {}).get(sku_id) or {}
    return _str(entry.get("content"))


def _options(module):
    base = ((module.get("productOption") or {}).get("skuBase") or {})
    out = []
    for prop in base.get("properties") or []:
        if not isinstance(prop, dict):
            continue
        out.append({
            "id": _str(prop.get("pid")),
            "name": _str(prop.get("name")),
            "values": [{"id": _str(v.get("vid")), "name": _str(v.get("name")), "image": _abs(v.get("image"))}
                       for v in (prop.get("values") or []) if isinstance(v, dict)],
        })
    return out


def _variants(module, country, options):
    """The SKU table joined with per-SKU price / stock / specs."""
    base = ((module.get("productOption") or {}).get("skuBase") or {})
    names = {o["id"]: o["name"] for o in options}
    values = {(o["id"], v["id"]): v["name"] for o in options for v in o["values"]}
    infos = module.get("skuInfos") or {}
    specs = module.get("specifications") or {}
    out = []
    for sku in base.get("skus") or []:
        if not isinstance(sku, dict):
            continue
        sku_id = _str(sku.get("skuId"))
        chosen = {}
        for pair in str(sku.get("propPath") or "").split(";"):
            pid, _, vid = pair.partition(":")
            if pid:
                chosen[names.get(pid, pid)] = values.get((pid, vid), vid or None)
        info = infos.get(sku_id) or {}
        out.append({
            "sku_id": sku_id,
            "seller_sku": _str(sku.get("innerSkuId")),
            "options": chosen or None,
            "link": _abs(sku.get("pagePath"), country),
            "image": _abs(info.get("image")),
            **_sku_price(info),
            **_sku_stock(info),
            "specifications": (specs.get(sku_id) or {}).get("features") or None,
        })
    return out


def _seller(module, country):
    seller = module.get("seller") or {}
    if not seller:
        return None
    rating = seller.get("positiveSellerRating") or {}
    return {
        "id": _str(seller.get("sellerId")),
        "shop_id": _str(seller.get("shopId")),
        "name": _str(seller.get("name")),
        "link": _abs(seller.get("url"), country),
        "logo": _abs(seller.get("sellerIcon")),
        "positive_rating_percent": _percent(rating.get("value")),
        "is_new_seller": bool(seller.get("newSeller")) if seller.get("newSeller") is not None else None,
        "tags": [_str(t.get("value")) for t in (seller.get("storeSellingTags") or []) if isinstance(t, dict)
                 and t.get("value")] or None,
    }


def parse_product(module, country):
    """The product module (data.module, already JSON-decoded) -> the
    products/details record. Price / stock / delivery / warranty / flash
    sale are the default SKU's; every SKU is listed under `variants`."""
    module = module or {}
    product = module.get("product") or {}
    primary = module.get("primaryKey") or {}
    tracking = module.get("tracking") or {}
    review = module.get("review") or {}
    infos = module.get("skuInfos") or {}
    sku_id = _str(primary.get("defaultSkuId") or primary.get("skuId"))
    info = infos.get(sku_id) or infos.get("0") or next(iter(infos.values()), {}) or {}
    item_id = _str(primary.get("itemId") or tracking.get("pdt_sku") or info.get("itemId"))
    options = _options(module)
    images, videos = _gallery(module, sku_id)
    scores = review.get("scores") or []
    histogram = {str(5 - i): _int(n) for i, n in enumerate(scores[:5])} if scores else None
    crumbs = [{"name": _str(c.get("title")), "link": _abs(c.get("url"), country)}
              for c in (module.get("Breadcrumb") or []) if isinstance(c, dict) and c.get("title")]
    category_path = [c["name"] for c in crumbs if c.get("link")] or (tracking.get("pdt_category") or None)
    brand = product.get("brand") or {}
    rating = product.get("rating") or {}
    return {
        "id": item_id,
        "name": _first(_str(product.get("title")), _str(tracking.get("pdt_name"))),
        "link": _first(_abs(product.get("link"), country), refs.product_link(country, item_id) if item_id else None),
        "country": country,
        "brand": {"id": _str(tracking.get("brand_id")), "name": _str(brand.get("name")),
                  "link": _abs(brand.get("url"), country)} if (brand or tracking.get("brand_id")) else None,
        "category": {"id": _str(info.get("categoryId")), "path": category_path},
        "pricing": {**_sku_price(info), "currency": refs.currency(country)},
        "rating": _first(_float(review.get("averageRating")), _float(rating.get("score"))),
        "review_count": _first(_int(review.get("reviews")), _int(rating.get("total"))),
        "rating_histogram": histogram,
        "is_lazmall": product.get("titleTag") == "lazmallTitle",
        **_sku_stock(info),
        "default_sku_id": sku_id,
        "images": images or None,
        "videos": videos or None,
        "description": _text(product.get("desc")),
        "description_html": _str(product.get("desc")),
        "specifications": ((module.get("specifications") or {}).get(sku_id) or {}).get("features") or None,
        "options": options or None,
        "variants": _variants(module, country, options) or None,
        "seller": _seller(module, country),
        "flash_sale": _flash_sale(module, sku_id),
        "delivery": _delivery(module, sku_id),
        "warranties": _warranties(module, sku_id),
        "installment": _installment(module, sku_id),
        "breadcrumb": crumbs or None,
    }


# ---- reviews -------------------------------------------------------------------

def parse_review(item, country):
    grades = item.get("gradeItems") or {}
    media = item.get("mediaList") or []
    images = [_abs(i.get("url")) for i in (item.get("images") or []) if isinstance(i, dict) and i.get("url")]
    videos = [{"link": _abs(m.get("videoUrl")), "cover": _abs(m.get("coverUrl"))}
              for m in media if isinstance(m, dict) and m.get("videoUrl")]
    if not images:
        images = [_abs(m.get("coverUrl")) for m in media if isinstance(m, dict) and m.get("mediaType") == 1
                  and m.get("coverUrl")]
    parts = [{"attribute": _str(p.get("attribute")), "content": _str(p.get("content"))}
             for p in (item.get("reviewContentList") or []) if isinstance(p, dict) and _str(p.get("content"))]
    replies = []
    for reply in item.get("replies") or []:
        if not isinstance(reply, dict):
            continue
        replies.append({
            "author": _first(_str(reply.get("replyAuthor")), _str(reply.get("buyerName")), _str(reply.get("name"))),
            "content": _first(_str(reply.get("reviewContent")), _str(reply.get("content"))),
            "posted_at_text": _first(_str(reply.get("reviewTime")), _str(reply.get("time"))),
        })
    posted_text = _str(item.get("reviewTime"))
    bought_text = _str(item.get("boughtDate"))
    return {
        "id": _str(item.get("reviewRateId")),
        "rating": _int(item.get("rating")),
        "sub_ratings": {
            "product": _int(grades.get("PRODUCT_REVIEW")),
            "seller": _int(grades.get("SELLER_REVIEW")),
            "delivery": _int(grades.get("LOGISTICS_REVIEW")),
        } if grades else None,
        "title": _str(item.get("reviewTitle")),
        "content": _str(item.get("reviewContent")),
        "content_parts": [p for p in parts if p["attribute"]] or None,
        "posted_at": _iso_date(posted_text),
        "posted_at_text": posted_text,
        "bought_at": _iso_date(bought_text),
        "bought_at_text": bought_text,
        "buyer": {"id": _str(item.get("buyerId")), "name": _str(item.get("buyerName")),
                  "is_anonymous": bool(item.get("isAnonymous"))},
        "variant": _str(item.get("skuInfo")),
        "sku_id": _str(item.get("skuId")),
        "is_verified_purchase": bool(item.get("isPurchased")),
        "likes": _first(_int(item.get("likeCount")), _int(item.get("upVotes"))),
        "images": images or None,
        "videos": videos or None,
        "replies": replies or None,
        "is_auto_translated": bool(item.get("isAutoTranslated")) if item.get("isAutoTranslated") is not None else None,
        "origin_country": _str(item.get("originalCountry")),
    }


def parse_reviews(payload, country, page, page_size):
    """getReviewList -> {product, rating_summary, results, pagination}.
    An item nobody has reviewed yet (or an unknown id) is an empty page."""
    model = (payload or {}).get("model") or {}
    item = model.get("item") or {}
    ratings = model.get("ratings") or {}
    paging = model.get("paging") or {}
    scores = ratings.get("scores") or []
    total = _int(paging.get("totalItems"))
    results = [parse_review(r, country) for r in (model.get("items") or []) if isinstance(r, dict)]
    return {
        "product": {
            "id": _str(item.get("itemId")),
            "name": _str(item.get("itemTitle")),
            "link": _abs(item.get("itemUrl"), country),
            "image": _abs(item.get("itemPic")),
            "category": _str(item.get("categoryName")),
            "seller_id": _str(item.get("sellerId")),
        },
        "rating_summary": {
            "average": _float(ratings.get("average")),
            "rating_count": _int(ratings.get("rateCount")),
            "review_count": _int(ratings.get("reviewCount")),
            "with_image_count": _int(ratings.get("withImageCount")),
            "with_video_count": _int(ratings.get("withVideoCount")),
            "histogram": {str(5 - i): _int(n) for i, n in enumerate(scores[:5])} if scores else None,
        },
        "results": results,
        "pagination": {
            "page": _int(paging.get("currentPage")) or page,
            "items_per_page": page_size,
            "total_pages": _int(paging.get("totalPages")) if total is not None else None,
            "total_count": total,
        },
    }


# ---- store ---------------------------------------------------------------------

def store_page_data(html):
    """`window.pageData = {...}` of a /shop/<key>/ page, or None (the
    store-not-found landing page has none)."""
    match = _PAGE_DATA_RE.search(html or "")
    if not match:
        return None
    try:
        return _DECODER.raw_decode(html, match.end() - 1)[0]
    except ValueError:
        return None


def store_render_api(html, country):
    """The render-API URL the page names (shopPageDataApi), absolute."""
    match = _RENDER_API_RE.search(html or "")
    return _abs(match.group(1), country) if match else None


def _lang(value):
    """A {"en": ..., "zh": ...} localized value -> the English one (or any)."""
    if isinstance(value, dict):
        return _first(value.get("en"), *value.values())
    return value


def _store_categories(cats, country):
    out = []
    for cat in cats or []:
        if not isinstance(cat, dict):
            continue
        link = _str(cat.get("categoryLink"))
        out.append({
            "id": _str(cat.get("id")),
            "store_category_id": _str(cat.get("storeCategoryId")),
            "name": _str(_lang(cat.get("name"))),
            "link": _abs(link, country),
            "children": _store_categories(cat.get("subCategory"), country) or None,
        })
    return out


def _store_banners(components):
    banners = []
    for comp in components.values():
        if not isinstance(comp, dict) or comp.get("moduleName") != "cutImages":
            continue
        data = comp.get("moduleData") or {}
        images = _lang(data.get("images")) or []
        links = _lang(data.get("links")) or []
        if not isinstance(images, list):
            images = []
        if not isinstance(links, list):
            links = []
        # keep the index aligned with `images`: a link entry may be a dict or a bare href
        hrefs = [(l.get("href") or l.get("url")) if isinstance(l, dict) else (l if isinstance(l, str) else None)
                 for l in links]
        for i, image in enumerate(images):
            if isinstance(image, dict) and image.get("src"):
                banners.append({"image": _abs(image.get("src")), "link": _abs(hrefs[i]) if i < len(hrefs) else None})
    return banners or None


def _brand_image(bar):
    """categoryBar.brandImage.imageUrl -> the English image URL. The value is
    {"en": {"url", "width", "height"}} on the stores seen, but tolerate a
    bare URL string at either level."""
    image_url = (bar.get("brandImage") or {}).get("imageUrl") if isinstance(bar.get("brandImage"), dict) else None
    entry = _lang(image_url) if isinstance(image_url, dict) else image_url
    if isinstance(entry, dict):
        entry = entry.get("url")
    return _abs(entry) if isinstance(entry, str) else None


def parse_store(page_data, render, country, seller_key):
    """pageData (the /shop/ page) + the render API payload -> store record."""
    page_data = page_data or {}
    components = ((render or {}).get("result") or {}).get("components") or {}
    bar = next((c.get("moduleData") or {} for c in components.values()
                if isinstance(c, dict) and c.get("moduleName") == "categoryBar"), {})
    key = _first(_str(page_data.get("sellerKey")), seller_key)
    seller_id = _first(_str(bar.get("sellerId")), _str(page_data.get("sellerId")))
    shop_id = _first(_str(bar.get("shopId")), _str(page_data.get("bizId")))
    logo = _first(_abs(_lang(bar.get("shopLogo"))),
                  _abs((((bar.get("campaignContext") or {}).get("extParams") or {}).get("shop") or {}).get("shopLogo")))
    return {
        "key": key,
        "id": seller_id,
        "shop_id": shop_id,
        "name": _first(_str(_lang(bar.get("shopName"))), _str(page_data.get("title"))),
        "link": refs.store_link(country, key) if key else None,
        "country": country,
        "logo": logo,
        "brand_image": _brand_image(bar),
        "positive_rating_percent": _percent(bar.get("shopRating")),
        "rating_text": _str(bar.get("shopRating")),
        "follower_count": _first(_int(bar.get("followUserNumber")), _int(bar.get("followNum"))),
        "is_lazmall": bool(bar.get("isLazMall")) if bar.get("isLazMall") is not None else None,
        "seller_type": _str(bar.get("type")),
        "identity": _str(bar.get("identity")),
        "has_chat": bool(bar.get("isChatShown")) if bar.get("isChatShown") is not None else None,
        "profile_link": _abs(bar.get("profileUrl")),
        "page_title": _str(page_data.get("title")),
        "hot_search_keywords": [k for k in (bar.get("shopHotSearchKeys") or []) if _str(k)] or None,
        "categories": _store_categories(bar.get("catList"), country) or None,
        "banners": _store_banners(components),
    }
