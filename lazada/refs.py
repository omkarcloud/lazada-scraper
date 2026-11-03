"""Market table + reference resolvers for /lazada/*.

Lazada is six separate storefronts (one catalogue, one currency, one set of
item ids each; a Singapore item id 404s on the Thai site):

    sg  www.lazada.sg      SGD      my  www.lazada.com.my  MYR
    th  www.lazada.co.th   THB      vn  www.lazada.vn      VND
    ph  www.lazada.com.ph  PHP      id  www.lazada.co.id   IDR

Per market the hosts are www.<domain> (catalog JSON, product / store
pages), my.<domain> (the review JSON) and acs-m.<domain> (the mtop
gateway that serves the product module) — the client bundle's own table
(lzd-h5-utils-mtop 2.2.2, PROD block, read 2026-11-03).

ONE param per input (tripadvisor QueryOrIdField convention, never a sibling
`url` / `id` pair). Each resolver accepts a bare id / slug OR any Lazada
link and returns a dict; a link also names its market, which then wins
over the `country` param (`country` is for bare ids):

    product   "13907853520" | ".../products/pdp-i13907853520.html"
              | ".../products/apple-iphone-i13907853520-s124925162668.html"
              -> {"item_id": "13907853520", "sku_id": "124925162668"|None,
                  "country": "sg"|None}
    store     "apple" | ".../shop/apple/" | ".../apple/?from=wangpu..."
              -> {"seller_key": "apple", "country": ...}
    category  "mobiles" | "shop-mobiles" | ".../shop-mobiles/?page=2"
              -> {"slug": "shop-mobiles", "country": ...}

Resolvers raise ValueError with a user-facing message (RefField -> 400).
"""
import re
from urllib.parse import urlparse

MARKETS = {
    "sg": {"domain": "lazada.sg", "currency": "SGD", "region": "SG", "name": "Singapore"},
    "my": {"domain": "lazada.com.my", "currency": "MYR", "region": "MY", "name": "Malaysia"},
    "th": {"domain": "lazada.co.th", "currency": "THB", "region": "TH", "name": "Thailand"},
    "vn": {"domain": "lazada.vn", "currency": "VND", "region": "VN", "name": "Vietnam"},
    "ph": {"domain": "lazada.com.ph", "currency": "PHP", "region": "PH", "name": "Philippines"},
    "id": {"domain": "lazada.co.id", "currency": "IDR", "region": "ID", "name": "Indonesia"},
}
DEFAULT_COUNTRY = "sg"
COUNTRIES = tuple(MARKETS)

_DOMAIN_TO_COUNTRY = {m["domain"]: cc for cc, m in MARKETS.items()}

ITEM_ID_RE = re.compile(r"^[0-9]{6,16}$")
SELLER_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$", re.I)
CATEGORY_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,120}$", re.I)

_LINK_ITEM_RE = re.compile(r"-i([0-9]{6,16})(?:-s([0-9]{6,20}))?\.html", re.I)
_LINK_ITEM_SHORT_RE = re.compile(r"/products/(?:pdp-)?i([0-9]{6,16})\.html", re.I)
_LINK_SHOP_RE = re.compile(r"^/shop/([^/?#]+)", re.I)
_LINK_CATEGORY_RE = re.compile(r"^/(shop-[a-z0-9-]+)/?$", re.I)

# First path segments of www.<domain> that are NOT a store key.
_RESERVED_SEGMENTS = {"catalog", "products", "tag", "brands", "shop", "wow", "helpcenter", "pages",
                      "all-products", "searchinredmart", "redmart"}


def www(country):
    return "https://www." + MARKETS[country]["domain"]


def reviews_host(country):
    return "https://my." + MARKETS[country]["domain"]


def mtop_host(country):
    return "https://acs-m." + MARKETS[country]["domain"]


def currency(country):
    return MARKETS[country]["currency"]


def product_link(country, item_id, sku_id=None):
    base = f"{www(country)}/products/pdp-i{item_id}"
    return base + (f"-s{sku_id}.html" if sku_id else ".html")


def store_link(country, seller_key):
    return f"{www(country)}/shop/{seller_key}/"


def category_link(country, slug):
    return f"{www(country)}/{slug}/"


def _parse_link(value):
    """(url parts, country) for a Lazada link; ValueError for any other site."""
    url = value if not value.startswith("//") else "https:" + value
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    country = None
    for domain, cc in _DOMAIN_TO_COUNTRY.items():
        if host == domain or host.endswith("." + domain):
            country = cc
            break
    if country is None:
        raise ValueError("Must be a lazada.sg / lazada.com.my / lazada.co.th / lazada.vn / "
                         "lazada.com.ph / lazada.co.id link.")
    return parts, country


def _is_link(value):
    return value.startswith(("http://", "https://", "//"))


def resolve_product(value):
    """Bare item id or any Lazada product link -> {item_id, sku_id, country}."""
    value = (value or "").strip()
    if ITEM_ID_RE.match(value):
        return {"item_id": value, "sku_id": None, "country": None}
    if _is_link(value):
        parts, country = _parse_link(value)
        match = _LINK_ITEM_RE.search(parts.path) or _LINK_ITEM_SHORT_RE.search(parts.path)
        if match:
            sku = match.group(2) if match.lastindex and match.lastindex >= 2 else None
            return {"item_id": match.group(1), "sku_id": sku or None, "country": country}
        raise ValueError("Must be a Lazada product link "
                         "(https://www.lazada.sg/products/<name>-i<item id>.html).")
    raise ValueError("Must be a Lazada item id (the digits after \"-i\" in a product link) "
                     "or a Lazada product link.")


def resolve_store(value):
    """Bare seller key or a Lazada store link -> {seller_key, country}."""
    value = (value or "").strip()
    if _is_link(value):
        parts, country = _parse_link(value)
        path = parts.path or "/"
        match = _LINK_SHOP_RE.match(path)
        if match:
            return {"seller_key": match.group(1).lower(), "country": country}
        first = path.strip("/").split("/", 1)[0]
        if first and first.lower() not in _RESERVED_SEGMENTS and not first.lower().startswith("shop-") \
                and SELLER_KEY_RE.match(first):
            return {"seller_key": first.lower(), "country": country}
        raise ValueError("Must be a Lazada store link (https://www.lazada.sg/shop/<store>/).")
    if SELLER_KEY_RE.match(value) and not value.lower().startswith("shop-"):
        return {"seller_key": value.lower(), "country": None}
    raise ValueError("Must be a Lazada store key (the segment after /shop/ in a store link, "
                     "e.g. apple) or a Lazada store link.")


def resolve_category(value):
    """Bare category slug ("mobiles" / "shop-mobiles") or a Lazada category
    link -> {slug, country}. Slugs are the site's own /shop-<name>/ paths
    (the `category` filter options and the breadcrumb of any listing carry
    them)."""
    value = (value or "").strip()
    if _is_link(value):
        parts, country = _parse_link(value)
        match = _LINK_CATEGORY_RE.match(parts.path or "")
        if match:
            return {"slug": match.group(1).lower(), "country": country}
        raise ValueError("Must be a Lazada category link (https://www.lazada.sg/shop-<category>/).")
    slug = value.lower().strip("/")
    if slug and not slug.startswith("shop-"):
        slug = "shop-" + slug
    if CATEGORY_SLUG_RE.match(slug) and len(slug) > 5:
        return {"slug": slug, "country": None}
    raise ValueError("Must be a Lazada category slug (mobiles, shop-mobiles, ...) or a category link.")
