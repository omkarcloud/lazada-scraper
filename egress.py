"""The one network helper the lazada module needs: the Accept-Language its
sessions send. Every Lazada storefront serves English, so every session
announces the list a desktop Chrome set to US English sends — on your own
connection or on LAZADA_PROXY alike."""

ENGLISH = "en-US,en;q=0.9"


def site_accept_language(site=None):
    return ENGLISH


def accept_language(proxy=None, country=None):
    return ENGLISH
