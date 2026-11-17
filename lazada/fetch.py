"""Lazada transport: plain curl_cffi with browser-impersonated TLS. No
browser, no login, no cookies beyond what one session earns.

Five upstream surfaces per storefront (lazada/refs.py MARKETS), all the
site's own JSON / HTML, researched 2026-11-03:

  * LISTING   GET www.<domain>/catalog/?q=..&ajax=true&page=N  (search)
              GET www.<domain>/shop-<category>/?ajax=true&page=N (category)
              GET www.<domain>/<store key>/?q=All-Products&from=wangpu
                  &search_scenario=store&ajax=true&page=N      (store)
              -> the catalog JSON (mods.listItems, 40 a page; filters, sort
              bar, breadcrumb, result tips). Filters are query params:
              sort, price=lo-hi, rating, brand, service, location.
  * MODULE    POST acs-m.<domain>/h5/mtop.global.detail.web.getdetailinfo/1.0/
              the page's own mtop call (appKey 24677475 from the client
              bundle, md5 sign over the session's _m_h5_tk token: a first
              call answers FAIL_SYS_TOKEN_EMPTY and sets the cookie, the
              re-signed call answers data.module, a JSON string with the
              full product record). An unknown item answers
              UNKNOWN_FAIL_CODE + errorCode.key PDP_FAILED -> NotFound.
  * REVIEWS   GET my.<domain>/pdp/review/getReviewList?itemId&pageSize
              &filter=<0|stars>&sort=<0 relevance|1 recent|2 media>&pageNo
              -> {success, model}. An unknown item is an empty page.
  * STORE     GET www.<domain>/shop/<key>/ (window.pageData: seller id,
              shop id, page id) then the render API it names
              (/shop/renderApi/lzdPcPageData?...) -> components JSON. An
              unknown key redirects to pages.<domain>/.../shop-enter-fail-page
              -> NotFound.

Access: Lazada decides per exit IP whether to serve a data page or its
interstitial (HTTP 200, a <script> bouncing to a verification page —
parsers.is_challenge). Pod probe 2026-11-03 (config.py's lazada block): the
pod's own IP served all seven surfaces, every proxied datacenter and
US residential port got the interstitial on each of them except the
CDN-cached catalog URL (s-maxage=120 — a page another exit fetched within
two minutes is served to anyone). From the Mac on fresh exits earlier that
day the listing JSON came back from 25-70 % of exits depending on the TLS
profile (chrome116 best), reviews from ~90 %, an exit that served once kept
serving (15/15 follow-ups), an exit that served the listing also served
the module and the product page on its first try, and one session got ~6
module calls before the gateway refused it. Hence: the direct tier
(config.LAZADA_EXIT) with pooled sessions per (surface, market), handed to
one thread at a time, dropped on refusal / fault; a refused direct exit
moves new exits to the fallback proxy (config.lazada_fallback_proxy) for
config.LAZADA_BLOCK_HOLD_S, where the hunt tries
config.LAZADA_HUNT_PARALLEL fresh exits at once (each one that answers
joins the pool), config.LAZADA_EXIT_ATTEMPTS exits in all before the
request is Blocked; an exit is retired after
config.LAZADA_DETAIL_CALLS_PER_EXIT module calls. Each session announces
its exit's language (egress.accept_language).

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  LazadaUpstreamError  transport failure / 5xx / malformed payload — retryable
  LazadaBlocked        the interstitial / 403 / 429 on every exit tried — retryable
  LazadaBadRequest     upstream 400                                   — never retried
  LazadaNotFound       unknown item / store / category                — never retried
"""
import collections
import hashlib
import json
import fastjson
import math
import os
import sys
import threading
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import egress
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from lazada import parsers, refs

TIMEOUT = 40
DETAIL_API = "mtop.global.detail.web.getDetailInfo"
DETAIL_APP_KEY = "24677475"        # lzd-h5-utils-mtop 2.2.2: isLzd() && !isDaily() -> "24677475"
DETAIL_JSV = "2.7.3"               # lib-mtop/2.7.3/mtop.js on the product page
STORE_FAIL_PAGE = "shop-enter-fail-page"
REVIEW_PAGE_SIZE = 20

AJAX_HEADERS = {"accept": "application/json, text/plain, */*", "x-requested-with": "XMLHttpRequest"}
PAGE_HEADERS = {"accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                           "image/avif,image/webp,*/*;q=0.8"),
                "upgrade-insecure-requests": "1"}


class LazadaUpstreamError(UpstreamError):
    """Transport failure, 5xx or a payload we cannot read — retryable."""


class LazadaBlocked(LazadaUpstreamError, Blocked):
    """The interstitial / 403 / 429 on every exit tried — retryable later."""


class LazadaBadRequest(BadRequest):
    """Upstream 400 — never retried."""


class LazadaNotFound(NotFound):
    """Unknown item / store / category — never retried."""


# ---- exits ---------------------------------------------------------------------

class _Exit:
    __slots__ = ("proxy", "session", "served", "detail_calls", "token")

    def __init__(self, proxy):
        self.proxy = proxy
        self.session = None
        self.served = 0
        self.detail_calls = 0
        self.token = ""

    def close(self):
        if self.session is not None:
            try:
                self.session.close()
            except Exception:
                pass
            self.session = None


# Per storefront: Lazada judges an IP separately on each of its six domains
# (2026-11-03: the pod IP was refused on lazada.vn while lazada.sg still
# served it), so a refusal on one storefront must not reroute the others.
_direct_blocked_until = {}


def _mint_proxy(country=None):
    """The proxy for a fresh exit on one storefront: config.lazada_proxy()
    (None = the pod's own IP on the direct tier). After the direct tier was
    refused on that storefront, its new exits ride
    config.lazada_fallback_proxy() (a fresh rotating datacenter exit each,
    None = none configured) for config.LAZADA_BLOCK_HOLD_S (the pod IP has
    nowhere to rotate to)."""
    proxy = config.lazada_proxy()
    if proxy is None and time.time() < _direct_blocked_until.get(country, 0.0):
        return config.lazada_fallback_proxy() or proxy
    return proxy


def _note_refusal(ex, country=None):
    """A refused direct exit moves the storefront's new exits to the fallback."""
    if ex.proxy is None:
        _direct_blocked_until[country] = time.time() + config.LAZADA_BLOCK_HOLD_S
        print(f"lazada fetch: the direct IP was refused on {country}; its new exits ride the fallback "
              f"proxy for {config.LAZADA_BLOCK_HOLD_S} s")


class _ExitPool:
    """Exits that have served one (surface, market): handed to one thread
    at a time, returned on success, dropped on refusal. A fresh exit is
    minted only when none is free."""

    def __init__(self, country):
        self.country = country
        self._ready = collections.deque()
        self._lock = threading.Lock()
        self.minted = 0

    def _new_session(self, proxy):
        from curl_cffi import requests as curl_requests
        sess = curl_requests.Session(impersonate=config.LAZADA_IMPERSONATE)
        if proxy:
            sess.proxies = {"http": proxy, "https": proxy}
        sess.headers["accept-language"] = egress.accept_language(proxy)   # the exit's language
        return sess

    def take_ready(self, n):
        """Up to n exits that served before (none when the pool is empty)."""
        out = []
        with self._lock:
            while self._ready and len(out) < n:
                out.append(self._ready.popleft())
        for ex in out:
            if ex.session is None:
                ex.session = self._new_session(ex.proxy)
        return out

    def mint(self, n):
        """n fresh exits, each with its own session (one when the exit is
        the pod's own IP: parallel copies of it would be the same exit)."""
        out = []
        for _ in range(max(1, n)):
            ex = _Exit(_mint_proxy(self.country))
            ex.session = self._new_session(ex.proxy)
            out.append(ex)
            if ex.proxy is None:
                break
        with self._lock:
            self.minted += len(out)
        return out

    def acquire(self):
        """One exit: a ready one, else a fresh one."""
        ready = self.take_ready(1)
        return ready[0] if ready else self.mint(1)[0]

    def release(self, ex):
        ex.served += 1
        with self._lock:
            if len(self._ready) < config.LAZADA_POOL_MAX:
                self._ready.append(ex)
                return
        ex.close()

    def drop(self, ex):
        ex.close()

    def size(self):
        with self._lock:
            return {"ready": len(self._ready), "minted": self.minted}


_POOLS = {}
_POOLS_LOCK = threading.Lock()


def _pool(surface, country):
    key = (surface, country)
    with _POOLS_LOCK:
        pool = _POOLS.get(key)
        if pool is None:
            pool = _POOLS[key] = _ExitPool(country)
        return pool


def pool_stats():
    with _POOLS_LOCK:
        return {f"{s}/{c}": p.size() for (s, c), p in _POOLS.items()}


def reset():
    """Forget every exit and session (tests)."""
    with _POOLS_LOCK:
        pools = list(_POOLS.values())
        _POOLS.clear()
    for pool in pools:
        for ex in list(pool._ready):
            ex.close()
    _direct_blocked_until.clear()


# ---- the request loop ----------------------------------------------------------

class _Refused(Exception):
    """This exit answered the interstitial / 403 / 429: drop it, try another."""


class _Faulted(Exception):
    """Transport fault or 5xx on this exit: drop it, try another (backoff)."""


def _try(pool, ex, once):
    """once(ex) on one exit -> ("ok", result) | ("refused" | "faulted", msg)
    | ("error", exc). The exit is released on success / NotFound /
    BadRequest and dropped otherwise."""
    try:
        result = once(ex)
    except _Refused as e:
        pool.drop(ex)
        _note_refusal(ex, pool.country)
        return "refused", str(e)
    except _Faulted as e:
        pool.drop(ex)
        return "faulted", str(e)
    except (NotFound, BadRequest) as e:
        pool.release(ex)
        return "error", e
    except Exception as e:
        pool.drop(ex)
        return "error", e
    pool.release(ex)
    return "ok", result


def _attempts(surface, country, label, once):
    """Run once(exit) until it returns: first on the pool's ready exits (one
    at a time: they served before), then on fresh exits hunted
    config.LAZADA_HUNT_PARALLEL at a time (every fresh exit that answers
    joins the pool, so one hunt warms the pool for the requests behind
    it), config.LAZADA_EXIT_ATTEMPTS exits in all. once() raises _Refused /
    _Faulted to move on; NotFound / BadRequest propagate at once."""
    pool = _pool(surface, country)
    last, refused, tried = None, 0, 0
    while tried < config.LAZADA_EXIT_ATTEMPTS:
        exits = pool.take_ready(1) or pool.mint(min(config.LAZADA_HUNT_PARALLEL,
                                                   config.LAZADA_EXIT_ATTEMPTS - tried))
        tried += len(exits)
        if len(exits) == 1:
            outcomes = [_try(pool, exits[0], once)]
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=len(exits)) as executor:
                outcomes = list(executor.map(lambda ex: _try(pool, ex, once), exits))
        result, error = None, None
        for kind, value in outcomes:
            if kind == "ok" and result is None:
                result = (value,)
            elif kind == "error" and error is None:
                error = value
            elif kind == "refused":
                refused += 1
                last = value
            elif kind == "faulted":
                last = value
        # a parallel hunt sends the same request to several exits: one that
        # answered the data wins over a sibling's NotFound / parser surprise
        if result is not None:
            return result[0]
        if error is not None:
            raise error
        # Lazada's verdict on an IP sticks: a refused direct IP with no proxy
        # to rotate to (nothing configured) would only be refused again
        if any(kind == "refused" for kind, _ in outcomes) and all(ex.proxy is None for ex in exits) \
                and _mint_proxy(pool.country) is None:
            break
        if all(kind == "faulted" for kind, _ in outcomes):
            time.sleep(min(config.RETRY_BACKOFF, 2))
    message = f"{label} failed after {tried} exits: {last}"
    print(f"lazada fetch: {message}")
    if refused:
        raise LazadaBlocked(message)
    raise LazadaUpstreamError(message)


def _classify(resp, label):
    """Common HTTP handling for a response; returns its text."""
    status = resp.status_code
    text = resp.text
    if status in (401, 403, 429) or parsers.is_challenge(text):
        raise _Refused(f"{label}: {'interstitial' if status == 200 else 'HTTP ' + str(status)}")
    if status == 404:
        raise LazadaNotFound(f"{label} not found")
    if status == 400:
        raise LazadaBadRequest(resp.text[:200])
    if status != 200:
        raise _Faulted(f"{label}: HTTP {status}")
    return text


def _get(ex, url, headers, label, **kw):
    try:
        return ex.session.get(url, headers=headers, timeout=TIMEOUT, **kw)
    except Exception as e:
        raise _Faulted(f"{label}: request failed: {type(e).__name__}: {str(e)[:120]}")


def _listing_params(page, sort=None, min_price=None, max_price=None, rating=None, brand=None,
                    service=None, location=None, **extra):
    params = {"ajax": "true", "page": page}
    if sort and sort != "popularity":
        params["sort"] = sort
    if min_price is not None or max_price is not None:
        # the catalog takes whole units: widen a fractional bound outwards so
        # an item priced at the bound is not excluded (800.5 -> 800..801)
        lo = math.floor(min_price) if min_price is not None else 0
        hi = math.ceil(max_price) if max_price is not None else ""
        params["price"] = f"{lo}-{hi}"
    if rating:
        params["rating"] = int(rating)
    if brand:
        params["brand"] = brand
    if service:
        params["service"] = service
    if location:
        params["location"] = location
    params.update({k: v for k, v in extra.items() if v not in (None, "")})
    return params


def _listing_json(country, path, params, label, referer=None):
    """GET one catalog JSON page over the market's www pool."""
    url = f"{refs.www(country)}{path}?{urllib.parse.urlencode(params)}"
    headers = {**AJAX_HEADERS, "referer": referer or refs.www(country) + "/"}

    def once(ex):
        resp = _get(ex, url, headers, label)
        text = _classify(resp, label)
        if STORE_FAIL_PAGE in str(resp.url) or parsers.is_not_found_page(text):
            raise LazadaNotFound(f"{label} not found")
        try:
            payload = fastjson.loads(text)
        except ValueError:
            raise _Faulted(f"{label}: non-JSON listing ({len(text)} B)")
        if not isinstance(payload, dict) or not isinstance(payload.get("mods"), dict):
            raise _Faulted(f"{label}: unexpected listing shape")
        return payload

    return _attempts("www", country, label, once)


def _page_exists(country, path, label):
    """One HTML GET to tell an unknown slug (404 / not-found page -> False)
    from a listing that is refused on every exit (True). Used only after
    the listing JSON failed on every exit."""
    url = refs.www(country) + path

    def once(ex):
        resp = _get(ex, url, {**PAGE_HEADERS, "referer": refs.www(country) + "/"}, label)
        if resp.status_code == 404 or STORE_FAIL_PAGE in str(resp.url):
            return False
        text = _classify(resp, label)
        return not parsers.is_not_found_page(text)

    try:
        return _attempts("www", country, label, once)
    except LazadaUpstreamError:
        return True


# ---- listings ------------------------------------------------------------------

def fetch_search(country, query, page=1, **filters):
    """Keyword search -> the catalog JSON."""
    params = {"q": query, **_listing_params(page, **filters)}
    return _listing_json(country, "/catalog/", params, f"search {query!r} ({country}) page {page}")


def fetch_category(country, slug, page=1, **filters):
    """Category listing -> the catalog JSON; an unknown slug -> NotFound."""
    label = f"category {slug} ({country}) page {page}"
    missing = LazadaNotFound(f"category {slug} not found on {refs.www(country)}")
    try:
        return _listing_json(country, f"/{slug}/", _listing_params(page, **filters), label)
    except LazadaNotFound:
        raise missing
    except LazadaBlocked:
        # an unknown slug may be refused on every exit instead of 404ing
        if not _page_exists(country, f"/{slug}/", label):
            raise missing
        raise


def fetch_store_products(country, seller_key, query=None, page=1, sort=None, shop_id=None):
    """A store's catalogue or in-store search -> the catalog JSON."""
    label = f"store {seller_key} products ({country}) page {page}"
    params = {"q": query or "All-Products", "from": "wangpu", "search_scenario": "store",
              **_listing_params(page, sort=sort)}
    if shop_id:
        params["shopId"] = shop_id
    referer = refs.store_link(country, seller_key)
    missing = LazadaNotFound(f"store {seller_key} not found on {refs.www(country)}")
    try:
        return _listing_json(country, f"/{seller_key}/", params, label, referer=referer)
    except LazadaNotFound:
        raise missing
    except LazadaBlocked:
        if not _page_exists(country, f"/shop/{seller_key}/", label):
            raise missing
        raise


# ---- product module (mtop) ------------------------------------------------------

def _detail_url(country, token, body):
    t = str(int(time.time() * 1000))
    sign = hashlib.md5(f"{token}&{t}&{DETAIL_APP_KEY}&{body}".encode("utf-8")).hexdigest()
    query = {"jsv": DETAIL_JSV, "appKey": DETAIL_APP_KEY, "t": t, "sign": sign, "api": DETAIL_API, "v": "1.0",
             "type": "originaljson", "isSec": "1", "AntiCreep": "true", "timeout": "20000", "dataType": "json",
             "sessionOption": "AutoLoginOnly", "x-i18n-language": "en",
             "x-i18n-regionID": refs.MARKETS[country]["region"]}
    return f"{refs.mtop_host(country)}/h5/{DETAIL_API.lower()}/1.0/?{urllib.parse.urlencode(query)}"


def _ret(payload):
    try:
        return str((payload.get("ret") or [""])[0])
    except Exception:
        return ""


def _h5_token(session):
    """The `_m_h5_tk` cookie's token half, or None. Read off the jar directly:
    the gateway may have set the cookie on both acs-m.<domain> and
    .<domain>, and curl_cffi's cookies.get() raises CookieConflict on two
    values for one name. The last cookie set wins."""
    value = None
    for cookie in session.cookies.jar:
        if cookie.name == "_m_h5_tk" and cookie.value:
            value = cookie.value
    return value.split("_")[0] if value else None


def fetch_product_module(country, item_id):
    """The product module (data.module decoded) for one item id."""
    label = f"product {item_id} ({country})"
    page = refs.product_link(country, item_id)
    data = {"deviceType": "pc", "path": page, "uri": f"pdp-i{item_id}",
            "headerParams": json.dumps({"user-agent": "Mozilla/5.0"}), "cookieParams": "{}", "requestParams": "{}"}
    body = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    headers = {"accept": "application/json", "content-type": "application/x-www-form-urlencoded",
               "origin": refs.www(country), "referer": page}

    def once(ex):
        for _mint in range(3):
            try:
                resp = ex.session.post(_detail_url(country, ex.token, body), data={"data": body},
                                       headers=headers, timeout=TIMEOUT)
            except Exception as e:
                raise _Faulted(f"{label}: request failed: {type(e).__name__}: {str(e)[:120]}")
            text = _classify(resp, label)
            try:
                payload = fastjson.loads(text)
            except ValueError:
                raise _Faulted(f"{label}: non-JSON module reply")
            if not isinstance(payload, dict):
                raise _Faulted(f"{label}: unexpected module reply shape")
            ret = _ret(payload)
            if "USER_VALIDATE" in ret or "RGV587" in ret:
                raise _Refused(f"{label}: {ret[:40]}")
            if "TOKEN" in ret or "ILLEGAL_ACCESS" in ret:
                token = _h5_token(ex.session)
                if not token:
                    raise _Faulted(f"{label}: no _m_h5_tk after {ret[:40]}")
                if token == ex.token:
                    # the gateway rejected the token it just handed us: the
                    # re-signed call cannot do better, move to another exit
                    raise _Faulted(f"{label}: {ret[:40]} with a fresh token")
                ex.token = token
                continue
            if parsers.module_not_found(payload):
                raise LazadaNotFound(f"product {item_id} not found on {refs.www(country)}")
            module = (payload.get("data") or {}).get("module")
            if isinstance(module, str):
                try:
                    module = fastjson.loads(module)
                except ValueError:
                    module = None
            if not isinstance(module, dict) or not module:
                raise _Faulted(f"{label}: {ret[:60] or 'empty module'}")
            ex.detail_calls += 1
            return module
        raise _Faulted(f"{label}: token dance did not settle")

    pool = _pool("www", country)
    module = _attempts("www", country, label, once)
    # a session is refused after ~6 module calls: retire the exit early
    with pool._lock:
        for ex in list(pool._ready):
            if ex.detail_calls >= config.LAZADA_DETAIL_CALLS_PER_EXIT:
                pool._ready.remove(ex)
                ex.close()
    return module


# ---- reviews -------------------------------------------------------------------

def fetch_reviews(country, item_id, page=1, page_size=REVIEW_PAGE_SIZE, rating=None, sort=0):
    """One review page -> the raw {success, model} payload."""
    label = f"reviews of {item_id} ({country}) page {page}"
    params = {"itemId": item_id, "pageSize": page_size, "filter": int(rating or 0), "sort": int(sort or 0),
              "pageNo": page}
    url = f"{refs.reviews_host(country)}/pdp/review/getReviewList?{urllib.parse.urlencode(params)}"
    headers = {**AJAX_HEADERS, "referer": refs.product_link(country, item_id)}

    def once(ex):
        resp = _get(ex, url, headers, label)
        text = _classify(resp, label)
        try:
            payload = fastjson.loads(text)
        except ValueError:
            raise _Faulted(f"{label}: non-JSON review reply")
        if not isinstance(payload, dict) or not payload.get("success") or not isinstance(payload.get("model"), dict):
            raise _Faulted(f"{label}: {str(payload)[:120]}")
        return payload

    return _attempts("reviews", country, label, once)


# ---- store ---------------------------------------------------------------------

def fetch_store(country, seller_key):
    """The /shop/<key>/ page's pageData + the render API payload
    -> (page_data, render). An unknown key -> NotFound."""
    label = f"store {seller_key} ({country})"
    url = refs.store_link(country, seller_key)
    headers = {**PAGE_HEADERS, "referer": refs.www(country) + "/"}

    def once(ex):
        resp = _get(ex, url, headers, label)
        if STORE_FAIL_PAGE in str(resp.url):
            raise LazadaNotFound(f"store {seller_key} not found on {refs.www(country)}")
        text = _classify(resp, label)
        if STORE_FAIL_PAGE in text[:20000] and "pageData" not in text:
            raise LazadaNotFound(f"store {seller_key} not found on {refs.www(country)}")
        page_data = parsers.store_page_data(text)
        if not page_data:
            raise _Faulted(f"{label}: no pageData on the store page ({len(text)} B)")
        render = None
        api_url = parsers.store_render_api(text, country)
        if api_url:
            try:
                resp = ex.session.get(api_url, headers={**AJAX_HEADERS, "referer": url}, timeout=TIMEOUT)
                if resp.status_code == 200 and not parsers.is_challenge(resp.text):
                    render = resp.json()
            except Exception:
                render = None
        return page_data, render

    return _attempts("www", country, label, once)
