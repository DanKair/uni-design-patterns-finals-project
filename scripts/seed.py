"""
Demo data: 7 categories, 20 electronics, and three accounts (admin, manager, customer).
Runs on startup and only inserts what is missing (idempotent).

Run manually:  python -m scripts.seed
"""
from sqlalchemy.orm import Session

from core.config import settings
from core.database import SessionLocal
from core.security import get_password_hash
from models.categories import Category
from models.products import Product
from models.users import User, UserRole

CATEGORIES = [
    ("Smartphones", "smartphones", "phone"),
    ("Laptops", "laptops", "laptop"),
    ("TVs", "tv", "tv"),
    ("Audio", "audio", "headphones"),
    ("Tablets", "tablets", "tablet"),
    ("Smartwatches", "watches", "watch"),
    ("Gaming", "gaming", "gamepad"),
]

# (name, brand, category_slug, price, old_price, stock, rating, reviews, description, specs)
PRODUCTS = [
    ("iPhone 16 Pro 256GB Desert Titanium", "Apple", "smartphones", 649990, 699990, 14, 4.9, 2841,
     "A18 Pro chip, 6.3\" Super Retina XDR display with ProMotion, 48 MP Fusion camera and Camera Control.",
     {"Display": "6.3\" OLED, 120 Hz", "Chip": "A18 Pro", "Storage": "256 GB", "Camera": "48 + 48 + 12 MP", "Battery": "Up to 27 h video"}),
    ("Samsung Galaxy S25 Ultra 512GB Titanium Black", "Samsung", "smartphones", 689990, 749990, 9, 4.8, 1530,
     "Flagship with built-in S Pen, 200 MP camera and Galaxy AI features.",
     {"Display": "6.9\" AMOLED, 120 Hz", "Chip": "Snapdragon 8 Elite", "Storage": "512 GB", "RAM": "12 GB", "Battery": "5000 mAh"}),
    ("Xiaomi Redmi Note 14 Pro 8/256GB", "Xiaomi", "smartphones", 149990, 169990, 40, 4.7, 4120,
     "Best-selling mid-ranger with 200 MP camera and 120 W-class fast charging.",
     {"Display": "6.67\" AMOLED, 120 Hz", "Storage": "256 GB", "RAM": "8 GB", "Battery": "5110 mAh"}),
    ("Google Pixel 9 128GB Obsidian", "Google", "smartphones", 389990, None, 6, 4.6, 412,
     "Clean Android with 7 years of updates and Google's best computational photography.",
     {"Display": "6.3\" OLED, 120 Hz", "Chip": "Tensor G4", "Storage": "128 GB", "RAM": "12 GB"}),
    ("MacBook Air 13 M3 16/512GB Midnight", "Apple", "laptops", 719990, 789990, 7, 4.9, 968,
     "Fanless, silent and all-day battery. M3 chip with 16 GB unified memory.",
     {"Display": "13.6\" Liquid Retina", "Chip": "Apple M3", "RAM": "16 GB", "SSD": "512 GB", "Weight": "1.24 kg"}),
    ("ASUS TUF Gaming A15 Ryzen 7 / RTX 4060", "ASUS", "laptops", 549990, 599990, 11, 4.7, 734,
     "Military-grade durable gaming laptop with 144 Hz display and RTX 4060.",
     {"Display": "15.6\" IPS, 144 Hz", "CPU": "Ryzen 7 7735HS", "GPU": "RTX 4060 8 GB", "RAM": "16 GB", "SSD": "512 GB"}),
    ("Lenovo IdeaPad Slim 3 i5 / 16GB / 512GB", "Lenovo", "laptops", 289990, None, 25, 4.5, 1288,
     "Reliable everyday laptop for study and office work.",
     {"Display": "15.6\" FHD IPS", "CPU": "Intel Core i5-12450H", "RAM": "16 GB", "SSD": "512 GB"}),
    ("Samsung 55\" Crystal UHD 4K DU7100", "Samsung", "tv", 239990, 279990, 18, 4.7, 2210,
     "4K Crystal processor, HDR10+ and Tizen Smart TV.",
     {"Diagonal": "55\" (139 cm)", "Resolution": "3840×2160", "HDR": "HDR10+", "Smart TV": "Tizen"}),
    ("LG OLED evo 65\" C4", "LG", "tv", 899990, 999990, 4, 4.9, 356,
     "Self-lit OLED pixels, α9 AI processor Gen7, 144 Hz for gaming.",
     {"Diagonal": "65\" (164 cm)", "Panel": "OLED evo", "Refresh": "144 Hz", "Smart TV": "webOS"}),
    ("Xiaomi TV A 43\" 2025", "Xiaomi", "tv", 119990, None, 30, 4.6, 1874,
     "Affordable 4K Google TV with metal frame design.",
     {"Diagonal": "43\" (108 cm)", "Resolution": "3840×2160", "Smart TV": "Google TV"}),
    ("Apple AirPods Pro 2 USB-C", "Apple", "audio", 119990, 134990, 50, 4.9, 6402,
     "Active Noise Cancellation, Adaptive Audio and hearing-health features.",
     {"Type": "In-ear, TWS", "ANC": "Yes", "Battery": "Up to 30 h with case", "Connector": "USB-C"}),
    ("Sony WH-1000XM5 Black", "Sony", "audio", 169990, 189990, 12, 4.8, 1590,
     "Industry-leading noise cancellation with 30-hour battery.",
     {"Type": "Over-ear", "ANC": "Yes", "Battery": "30 h", "Codecs": "LDAC, AAC, SBC"}),
    ("JBL Charge 5 Blue", "JBL", "audio", 69990, None, 33, 4.8, 3105,
     "Portable waterproof speaker with powerbank function.",
     {"Power": "40 W", "Protection": "IP67", "Battery": "20 h"}),
    ("iPad Air 11 M2 128GB Wi-Fi", "Apple", "tablets", 339990, 369990, 10, 4.8, 512,
     "M2 chip, Liquid Retina display, Apple Pencil Pro support.",
     {"Display": "11\" Liquid Retina", "Chip": "Apple M2", "Storage": "128 GB"}),
    ("Samsung Galaxy Tab S9 FE 6/128GB", "Samsung", "tablets", 189990, 219990, 15, 4.7, 880,
     "IP68 water-resistant tablet with S Pen in the box.",
     {"Display": "10.9\" TFT, 90 Hz", "RAM": "6 GB", "Storage": "128 GB", "Protection": "IP68"}),
    ("Apple Watch Series 10 46mm", "Apple", "watches", 229990, None, 16, 4.8, 704,
     "Thinnest Apple Watch with the biggest display and sleep apnea notifications.",
     {"Case": "46 mm aluminium", "Display": "LTPO3 OLED", "Water": "50 m"}),
    ("Samsung Galaxy Watch7 44mm", "Samsung", "watches", 139990, 159990, 20, 4.6, 431,
     "Advanced health tracking with BioActive sensor.",
     {"Case": "44 mm", "Display": "Super AMOLED", "OS": "Wear OS"}),
    ("Sony PlayStation 5 Slim Digital", "Sony", "gaming", 279990, 309990, 8, 4.9, 2950,
     "Ultra-high-speed SSD, ray tracing and DualSense haptic feedback.",
     {"Storage": "1 TB SSD", "Resolution": "Up to 4K 120 Hz", "Drive": "Digital edition"}),
    ("Nintendo Switch OLED White", "Nintendo", "gaming", 179990, None, 0, 4.8, 1702,
     "Vibrant 7\" OLED screen, play at home or on the go.",
     {"Display": "7\" OLED", "Storage": "64 GB"}),
    ("Logitech G Pro X Superlight 2", "Logitech", "gaming", 79990, 89990, 22, 4.8, 640,
     "60 g wireless esports mouse with HERO 2 sensor.",
     {"Weight": "60 g", "Sensor": "HERO 2, 32 000 DPI", "Battery": "95 h"}),
]

# Product image URLs migrated from the old electro-shop project (keyed by product name).
# Products missing here have no image yet and fall back to the category icon in templates.
IMAGE_URLS = {
    "iPhone 16 Pro 256GB Desert Titanium": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQT0qZRYZMDymxKLaDIaBVCxWdRk8wmhP2dqqxhE_m0OSqyv-9VKRUhEXGL&s=10",
    "Samsung Galaxy S25 Ultra 512GB Titanium Black": "https://video-shoper.ru/upload/iblock/bbe/00mpd10fol8q9rg9vqlbcc8f43wpxgdd.jpg",
    "Xiaomi Redmi Note 14 Pro 8/256GB": "https://e-katalog.kz/jpg_zoom1/2827823.jpg",
    "MacBook Air 13 M3 16/512GB Midnight": "https://evrika.com/_next/image?url=https%3A%2F%2Fcdn.evrika.com%2Fstorage%2Fproducts%2Fimages%2Fbig%2FGpPbimZXSCAha6yMenj442pRQBAYqjSoqgNwL3Um.jpg.webp&w=1080&q=75",
    "Samsung 55\" Crystal UHD 4K DU7100": "https://images.samsung.com/is/image/samsung/p6pim/ca/un85du7100fxzc/gallery/ca-crystal-uhd-du7000-un85du7100fxzc-540111712?$1164_776_PNG$",
    "Xiaomi TV A 43\" 2025": "https://xiaomiexclusive.ru/files/item/00114842208507____8__1200x1200.jpg",
    "Apple AirPods Pro 2 USB-C": "https://prod-cdn.prod.asbis.io/s3size/el:t/f:webp/h:900/rt:fill/w:900/plain/s3://cms/product/22/eb/22eb7fc3f878d6ca0127f8e71e02d257/250408160013641069.webp",
    "Sony WH-1000XM5 Black": "https://sonycenter.kz/image/cache/catalog/products/new_img/audio/wh1000xm5/naushniki-sony-wh1000xm5-01-600x600.png",
    "JBL Charge 5 Blue": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcTnF6tWjF2JBDth-wmCuTJEFDY1C0s96iQDe0QAsw8VxkiZwu6y_qmYR8M&s=10",
    "Samsung Galaxy Tab S9 FE 6/128GB": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSfBJ5U_pLBHzUFfLKVG81y6r5L98JCif80BcajqoBRmw&s=10",
    "Sony PlayStation 5 Slim Digital": "https://m.media-amazon.com/images/I/51fM0CKG+HL.jpg",
    "Nintendo Switch OLED White": "https://assets.nintendo.com/image/upload/ar_16:9,c_lpad,w_1240/b_white/f_auto/q_auto/ncom/en_US/products/merchandise/bundles/kirby-road-trip-bundle-115461-7/115461-switch-oled-white-console-front-1200x675",
    "Logitech G Pro X Superlight 2": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcTKtcf6WpVqKFkpQFzf_hEu7wr4IUfxUSnpaVTznMunkA&s",
}


DEMO_CUSTOMER =("customer@electromarket.kz", "Aruzhan Customer", "Customer12345!", "+77011234567")


def _ensure_user(db: Session, email: str, name: str, password: str, role: UserRole, phone: str | None = None):
    if db.query(User).filter(User.email == email).first() is None:
        db.add(User(email=email, full_name=name, password_hash=get_password_hash(password),
                    role=role.value, phone=phone))


def seed() -> None:
    db = SessionLocal()
    try:
        if db.query(Category).count() == 0:
            slug_to_category = {}
            for name, slug, icon in CATEGORIES:
                category = Category(name=name, slug=slug, icon=icon)
                db.add(category)
                slug_to_category[slug] = category
            db.flush()

            for name, brand, slug, price, old, stock, rating, reviews, desc, specs in PRODUCTS:
                db.add(Product(name=name, brand=brand, category_id=slug_to_category[slug].id,
                               price=price, old_price=old, stock_quantity=stock, rating=rating,
                               reviews_count=reviews, description=desc, specs=specs,
                               image_url=IMAGE_URLS.get(name)))
            db.flush()

        # Backfill for databases seeded before image URLs existed (never overwrites admin edits)
        for product in db.query(Product).filter(Product.image_url.is_(None)):
            if product.name in IMAGE_URLS:
                product.image_url = IMAGE_URLS[product.name]

        _ensure_user(db, settings.ADMIN_EMAIL, "Store Admin", settings.ADMIN_PASSWORD, UserRole.ADMIN)
        _ensure_user(db, settings.MANAGER_EMAIL, "Dana Manager", settings.MANAGER_PASSWORD, UserRole.MANAGER)
        email, name, password, phone = DEMO_CUSTOMER
        _ensure_user(db, email, name, password, UserRole.CUSTOMER, phone)
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    import models  # noqa: F401  (register tables)
    from core.database import Base, engine
    Base.metadata.create_all(bind=engine)
    seed()
    print("Seed complete.")
