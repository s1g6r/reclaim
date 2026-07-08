"""Seed demo data: a school, a shelf of found items (with generated photos),
two missing reports, and one pre-fired name match so every screen has life.

Run once:  python seed.py     (safe to re-run; it resets the database)
"""
import os
import random

from PIL import Image, ImageDraw

from app.database import DATA_DIR, Base, SessionLocal, engine
from app.matching import run_matching_for_item
from app.models import FoundItem, JSONColumn, MissingReport, School
from app.ml.placeholder import hashed_bow_embedding

random.seed(7)
PHOTOS = os.path.join(DATA_DIR, "photos")

PALETTE = {
    "red": (198, 55, 46), "orange": (232, 121, 40), "yellow": (238, 202, 66),
    "green": (66, 138, 82), "blue": (62, 108, 196), "navy": (33, 44, 92),
    "purple": (122, 68, 158), "pink": (232, 132, 168), "black": (34, 34, 36),
    "gray": (128, 132, 130), "brown": (114, 78, 48), "white": (240, 240, 236),
}


def make_photo(ticket, colors, category):
    """Synthetic 'item on the intake mat' photo: mat background + colored shape."""
    img = Image.new("RGB", (640, 480), (226, 231, 222))  # the felt mat
    d = ImageDraw.Draw(img)
    main = PALETTE.get(colors[0], (120, 120, 120))
    second = PALETTE.get(colors[1], main) if len(colors) > 1 else main
    if "bottle" in category:
        d.rounded_rectangle([250, 90, 390, 420], radius=48, fill=main)
        d.rectangle([270, 60, 370, 110], fill=second)
    elif "backpack" in category or "lunchbox" in category:
        d.rounded_rectangle([150, 110, 490, 410], radius=36, fill=main)
        d.rounded_rectangle([220, 170, 420, 300], radius=20, fill=second)
    elif "hat" in category:
        d.ellipse([170, 200, 470, 400], fill=main)
        d.ellipse([230, 130, 410, 290], fill=second)
    elif "glasses" in category:
        d.ellipse([160, 190, 300, 300], outline=main, width=16)
        d.ellipse([340, 190, 480, 300], outline=main, width=16)
        d.line([300, 235, 340, 235], fill=main, width=14)
    elif "book" in category:
        d.rectangle([180, 100, 460, 400], fill=main)
        d.rectangle([180, 100, 220, 400], fill=second)
    elif "shoes" in category:
        d.rounded_rectangle([140, 250, 360, 380], radius=40, fill=main)
        d.rounded_rectangle([300, 220, 520, 350], radius=40, fill=second)
    else:  # clothing-ish
        d.rounded_rectangle([170, 130, 470, 420], radius=28, fill=main)
        d.polygon([(170, 200), (110, 300), (170, 330)], fill=main)
        d.polygon([(470, 200), (530, 300), (470, 330)], fill=main)
        d.rounded_rectangle([260, 130, 380, 190], radius=18, fill=second)
    path = os.path.join(PHOTOS, f"{ticket}.png")
    img.save(path)
    return path


ITEMS = [
    # (category, colors, ocr_name, bin, days_ago)
    ("hoodie / sweatshirt", ["red", "black"], "", "1", 2),
    ("hoodie / sweatshirt", ["gray"], "Maya R", "1", 5),
    ("jacket / coat", ["green"], "", "2", 0),          # will name/visual-match the fleece report
    ("water bottle", ["blue", "white"], "", "3", 1),
    ("water bottle", ["navy"], "Sam Ortiz", "3", 9),
    ("backpack / bag", ["purple", "black"], "", "2", 12),
    ("lunchbox", ["yellow"], "", "3", 3),
    ("hat / beanie", ["navy", "white"], "", "4", 20),
    ("glasses", ["black"], "", "4", 6),
    ("book / binder", ["orange", "white"], "", "4", 33),  # old enough to expire
    ("shoes", ["pink", "white"], "", "2", 15),
    ("t-shirt / top", ["blue"], "", "1", 4),
]

REPORTS = [
    dict(parent_name="Dana Whitfield", parent_email="dana@example.com", child_name="Alex Carter",
         category="jacket / coat", colors=["green"],
         description="Patagonia fleece, green, youth M, zipper pull missing"),
    dict(parent_name="Priya Nair", parent_email="priya@example.com", child_name="Sam Ortiz",
         category="water bottle", colors=["navy"],
         description="Navy Hydro Flask with shark sticker on the lid"),
]


def main():
    db_path = os.path.join(DATA_DIR, "reclaim.db")
    if os.path.exists(db_path):
        os.remove(db_path)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    db.add(School(id=1, name="Jefferson Elementary", pickup_location="Front office"))
    db.commit()

    import datetime
    from app.models import utcnow

    items = []
    for i, (cat, colors, name, bin_loc, days) in enumerate(ITEMS, start=1):
        ticket = f"R-{1000 + i}"
        photo = make_photo(ticket, colors, cat)
        item = FoundItem(
            ticket=ticket, school_id=1, photo_path=photo, category=cat,
            colors_json=JSONColumn.dumps(colors), ocr_name=name, bin_location=bin_loc,
            embedding_json=JSONColumn.dumps(hashed_bow_embedding(cat + " " + " ".join(colors))),
            created_at=utcnow() - datetime.timedelta(days=days),
        )
        db.add(item)
        items.append(item)
    db.commit()

    for r in REPORTS:
        report = MissingReport(
            school_id=1, parent_name=r["parent_name"], parent_email=r["parent_email"],
            child_name=r["child_name"], category=r["category"],
            colors_json=JSONColumn.dumps(r["colors"]), description=r["description"],
            embedding_json=JSONColumn.dumps(
                hashed_bow_embedding(r["category"] + " " + " ".join(r["colors"]) + " " + r["description"])),
        )
        db.add(report)
    db.commit()

    # Fire the matcher for every seeded item (event-driven in real use).
    total = 0
    for item in items:
        total += len(run_matching_for_item(db, item))
    print(f"Seeded {len(items)} items, {len(REPORTS)} reports, {total} matches created.")
    db.close()


if __name__ == "__main__":
    main()
