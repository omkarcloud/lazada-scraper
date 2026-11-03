"""Configuration for the Lazada Scraper. Everything can be set with an
environment variable; the defaults work out of the box.

    PORT          port the API listens on (default 8000)
    LAZADA_PROXY  proxy URL for every request, e.g. http://user:pass@host:port
                  (default: none — direct). Lazada decides per IP address
                  whether to serve its data or a robot check, and many home
                  and office IPs get the robot check. If your requests come
                  back "lazada blocked the request", set a ROTATING proxy here
                  (a new IP per connection): the scraper then tries several
                  fresh IPs at once and keeps the ones Lazada serves.

Everything else below is a plain constant with a working default — edit it
here if you need to.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

# Retry policy for transport errors and blocks (every request).
MAX_RETRIES = 3
RETRY_BACKOFF = 2          # seconds, multiplied by the attempt number

LAZADA_PROXY = os.environ.get("LAZADA_PROXY") or None

# Lazada's robot check passes most often for this Chrome TLS fingerprint.
LAZADA_IMPERSONATE = "chrome116"
# After your own IP is refused, new connections use LAZADA_PROXY this long.
LAZADA_BLOCK_HOLD_S = 600
# IPs tried per request before it fails with "lazada blocked the request".
LAZADA_EXIT_ATTEMPTS = 16
# Fresh IPs tried at once when no served IP is free (each one that works is kept).
LAZADA_HUNT_PARALLEL = 4
# Lazada refuses a session after about 6 product-detail calls: retire it after 5.
LAZADA_DETAIL_CALLS_PER_EXIT = 5
# Served IPs kept per (data kind, storefront).
LAZADA_POOL_MAX = 32


def lazada_proxy():
    """The proxy for one new session (None = direct)."""
    return os.environ.get("LAZADA_PROXY") or None


def lazada_fallback_proxy():
    """The proxy new sessions use after your own IP was refused (None = none
    configured, keep going direct)."""
    return os.environ.get("LAZADA_PROXY") or None
