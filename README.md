# 🛍️ Lazada Scraper

Lazada Scraper is a **free and open-source** scraper that gets you **unlimited** detailed Lazada data for free.

## ✨ What Can I Get?

- 🛍️ **Full product details on all 6 Lazada storefronts** — every variant's price & stock, photos, specs, seller & delivery
- 🔍 **Search & browse 18 categories** — filter by price, rating, brand & LazFlash deals; sort by price
- ⭐ **Buyer reviews with photos & videos** — stars, product/seller/delivery sub-ratings, variant bought
- 🏬 **Stores of 32,000+ LazMall brands** — rating, followers, category tree & the whole catalogue

## 🎥 Example: A Full Lazada Product

```json
{
  "id": "3544945444",
  "name": "AGATHA | Classic Fish-tear Design Sterling Silver Necklace",
  "link": "https://www.lazada.sg/products/agatha-classic-fish-tear-design-sterling-silver-necklace-i3544945444-s23395348311.html",
  "brand": { "id": "40431", "name": "AGATHA", "link": "https://www.lazada.sg/agatha/" },
  "category": { "id": "10100814", "path": ["Fashion Accessories", "Jewellery", "Necklaces"] },
  "pricing": { "price": 89.52, "original_price": 102.52, "discount_percent": 17, "price_text": "$89.52", "currency": "SGD" },
  "rating": 4.9,
  "review_count": 577,
  "is_lazmall": true,
  "in_stock": true,
  "images": [
    "https://filebroker-cdn.lazada.sg/kf/S952a4233af6048849a90c3a720e15d81h.jpg",
    "https://filebroker-cdn.lazada.sg/kf/S4d2f77435f6341709468e29dccec5a1cL.jpg"
  ],
  "specifications": { "Brand": "AGATHA", "Style": "Elegant", "Gem Type": "Artificial crystal" },
  "variants": [
    {
      "sku_id": "23395348306",
      "options": { "Color Family": "[clavicle chain] 2.96 carat mermaid tears (chain length: 39cm)" },
      "price": 73.55,
      "original_price": 92.55,
      "discount_percent": 25,
      "in_stock": true
    }
  ],
  "seller": {
    "name": "AGATHA Global",
    "positive_rating_percent": 99,
    "tags": ["Top 9 Seller for Accessories", "Fast Shipping: 100% Shipped in 48 hrs"]
  },
  "delivery": { "summary": "Standard,with shipping fee $1.99", "estimated_delivery": "Guaranteed by 10-13 Nov" },
  "warranties": [{ "name": "100% Authentic" }, { "name": "30 Days Free Return" }]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free Lazada Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/lazada-scraper
cd lazada-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

Lazada decides per IP address whether to serve its data or a robot check, and many home, office and cloud IPs get the robot check. Getting `lazada blocked the request` errors? Start it on a rotating proxy (a new IP per connection) instead:
```bash
LAZADA_PROXY=http://user:pass@host:port python run.py
```

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/products/details?product=3544945444"
```

```json
{
  "id": "3544945444",
  "name": "AGATHA | Classic Fish-tear Design Sterling Silver Necklace",
  "brand": { "id": "40431", "name": "AGATHA", "link": "https://www.lazada.sg/agatha/" },
  "category": { "id": "10100814", "path": ["Fashion Accessories", "Jewellery", "Necklaces"] },
  "pricing": { "price": 89.52, "original_price": 102.52, "discount_percent": 17, "price_text": "$89.52", "currency": "SGD" },
  "rating": 4.9,
  "review_count": 577,
  "rating_histogram": { "5": 411, "4": 66, "3": 0, "2": 0, "1": 0 },
  "is_lazmall": true,
  "in_stock": true,
  "videos": [
    { "id": "8000134642253", "link": null, "poster": "https://filebroker-cdn.lazada.com.my/kf/S4d7f75f19916482cad2fa86294537ab14.jpg" }
  ],
  "seller": { "id": "1683296080", "name": "AGATHA Global", "positive_rating_percent": 99 },
  "delivery": { "summary": "Standard,with shipping fee $1.99", "estimated_delivery": "Guaranteed by 10-13 Nov" }
}
```

All 6 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

6 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Product Details | `/products/details` | Every variant's price and stock, photos, specs, seller and delivery |
| Search Products | `/products/search` | 40 products per page with price, discount, rating and sold count |
| Category Products | `/products/category` | Any category's products with filters, breadcrumb and brand list |
| Product Reviews | `/products/reviews` | 20 reviews per page with photos, videos and sub-ratings |
| Store Details | `/stores/details` | Seller rating, followers, LazMall status and category tree |
| Store Products | `/stores/products` | A store's whole catalogue or an in-store search, 40 per page |

Every endpoint works on all 6 storefronts: pass `country` (`sg`, `my`, `th`, `vn`, `ph`, `id`), or just paste a Lazada link from any of them.

## 🔍 Exploring Parameters

The same API is hosted on Omkar Cloud, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Try the endpoints in the playground](https://www.omkar.cloud/tools/lazada-scraper/playground?utm_source=github&utm_medium=readme&utm_campaign=lazada-scraper&utm_content=exploring-parameters). Every parameter is pre-filled, so you see real data in one click. No sign-up needed.
2. [Sign up free](https://www.omkar.cloud/auth/sign-up?redirect=/tools/lazada-scraper/playground&utm_source=github&utm_medium=readme&utm_campaign=lazada-scraper&utm_content=exploring-parameters-sign-up) for 1,000 calls every month, no credit card.
3. Open the **Code** tab, copy the code, replace `https://lazada-scraper.omkar.cloud` with `http://localhost:8000` and drop the `API-Key` header. It now runs against your local API.

```python
import requests

# copied from the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/products/details",
    params={"product": "https://www.lazada.sg/products/pdp-i3544945444.html"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about Lazada Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/lazada-scraper-github-whatsapp)

[![Ask Us by Email about Lazada Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20Lazada%20Scraper%20API&body=I%20need%20help%20using%20the%20Lazada%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Shopee Scraper**](https://www.omkar.cloud/tools/shopee-scraper) — Shopee products, deals, shops & reviews across 9 markets

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/lazada-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/lazada-scraper)
