<div align="center">

#  Maira Bijouterie

**A phone-first jewellery shop for Morocco, in English and Arabic**

![Django](https://img.shields.io/badge/Django-5.1-092E20?logo=django&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![Tests](https://github.com/ouka4123/mariav0.1/actions/workflows/ci.yml/badge.svg)

<img src="docs/screenshots/home.jpg" width="24%" alt="Home page"> <img src="docs/screenshots/shop.jpg" width="24%" alt="Catalogue"> <img src="docs/screenshots/product.jpg" width="24%" alt="Product page"> <img src="docs/screenshots/dashboard.jpg" width="24%" alt="Seller dashboard">

</div>

## Features

- 🛒 Cart, quick order with cash on delivery
- 🔎 Search and filters 
- 🎁 Gift packs, wishlist and reviews
- 📦 Order tracking
- 💬 Auto WhatsApp chat 
- 🌍 English and Arabic
- 📊 Seller dashboard with details orders and stock alerts
- 🌙 Best Admin panel for it
- 🤖 Telegram bot that turns supplier posts into products 

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env              # Windows: copy .env.example .env
python manage.py migrate
python seed_demo_products.py      # optional sample products, without it the app comes empty
python manage.py runserver
```

Open http://127.0.0.1:8000

## More

[All features and deployment](docs/DETAILS.md) · [Telegram bot setup](README_TO_RUN_BOT.md)
