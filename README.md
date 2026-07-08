# Reclaim

**Lost things, found families.** A school lost & found that photographs every
item at intake, extracts what it is, and matches it back to the family that
reported it missing — instantly and privately when there's a name on the tag.

Reclaim replaces the overflowing bin + the PTA Facebook album. Intake is one
photo and one tap. Families search in plain language ("blue water bottle") or
file a 30-second report and get emailed the moment something matching turns up.

---

## Why it's built this way

The original brief called for segmentation + fine-grained classification +
brand/logo detection + freeform attribute captioning + a dedicated vector DB.
This build deliberately trims that to what actually ships and works:

- **A photography protocol replaces segmentation.** Items are shot on a solid
  mat, so a plain classifier works and there's no segmentation model to train.
- **The name on the tag is the hero, not a footnote.** ~⅓–½ of school items
  have a name written in them. A name match is deterministic and beats every
  neural net in the pipeline, so it's the primary matching path (Tier 1), with
  visual matching as the fallback (Tier 2).
- **One model you train; everything else off-the-shelf.** Your job is the
  category classifier. Color extraction is classical CV, OCR and embeddings are
  off-the-shelf. See "The model contract" below.
- **Postgres/pgvector-scale, not Pinecone.** A school holds a few hundred open
  items; similarity search runs in-process. No vector-DB infrastructure.
- **Event-driven matching, not a cron.** The matcher runs the instant an item
  is scanned or a report is filed, so families hear back the same afternoon.

---

## Architecture

```
                 ┌─────────────────────────────────────────────┐
                 │  Web app (one PWA-style frontend)            │
                 │  Families: Find · Report                     │
                 │  Front office: Intake · Matches · Manage ·   │
                 │                Outbox                        │
                 └───────────────┬─────────────────────────────┘
                                 │ JSON over HTTP
                 ┌───────────────▼─────────────────────────────┐
                 │  FastAPI backend (app/main.py)               │
                 │   /intake/analyze ─► model.analyze_image()   │
                 │   /intake/confirm ─► save + run matcher      │
                 │   /items          ─► search (embed + kw)     │
                 │   /reports        ─► save + run matcher      │
                 │   /items/{}/claim ─► anti-fraud claim        │
                 │   lifecycle: pickup / expire / manifest      │
                 └───────┬───────────────────────┬──────────────┘
                         │                        │
              ┌──────────▼─────────┐   ┌──────────▼──────────────┐
              │ Matching engine    │   │ Model (pluggable)       │
              │ Tier 1 name match  │   │ app/ml/interface.py  ◄─ YOU implement
              │ Tier 2 visual      │   │ app/ml/placeholder.py   │
              │ Tier 3 browse      │   │ (stub, shipped)         │
              └──────────┬─────────┘   └─────────────────────────┘
                         │
              ┌──────────▼─────────┐
              │ SQLite (dev)       │  found_items · missing_reports · matches
              │ Postgres (prod)    │  corrections · notifications · schools
              └────────────────────┘
```

**Item lifecycle:** `unclaimed → matched → claimed → picked_up`, or
`unclaimed → expiring → donated`. Items untouched past 30 days get flagged for
a final broadcast and exported to a donation manifest at term end — that
"we returned $X and donated the rest" report is the pitch to the next school.

---

## The model contract (this is the part you build)

The app never imports your model directly. It only calls two methods through
`app/ml/interface.py`:

```python
analyze_image(image_bytes) -> ItemAnalysis(
    category, category_confidence,   # your trained classifier
    colors,                          # controlled vocab, most-dominant first
    ocr_name,                        # text on name tag, or "" (PRIVATE)
    embedding,                       # vector for semantic search
)
embed_text(query) -> list[float]     # SAME vector space as image embeddings
```

To plug your model in:

1. Create `app/ml/my_model.py` with a class implementing `ReclaimModel`.
2. `export RECLAIM_MODEL="app.ml.my_model:MyModel"`
3. Restart. Nothing else in the app changes.

**Suggested split** (all but the first are off-the-shelf, no training):

| Piece            | What it is                        | Train it? |
|------------------|-----------------------------------|-----------|
| Category         | EfficientNet/MobileNet or YOLO over ~12 classes in `CATEGORIES` | **Yes — your project** |
| Colors           | K-means on item pixels → color vocab | No (classical CV) |
| Name-tag OCR     | PaddleOCR / Tesseract on the photo | No |
| Search embedding | CLIP image encoder + text encoder (shared space) | No (fine-tune = optional stretch) |

`CATEGORIES`, `COLOR_VOCAB`, and `CONFIRM_THRESHOLD` all live in
`interface.py`. Edit the label set there and the intake UI updates itself.

### The training-data feedback loop

Every time a volunteer corrects a prediction at intake, the (predicted,
corrected) pair is logged to the `corrections` table. Export it any time from
**Manage → View correction log** or `GET /api/admin/corrections`. That's real,
in-distribution mislabels to retrain on — the difference between a class
project and a system that improves in the field.

### What the shipped placeholder does

`app/ml/placeholder.py` lets the whole app run today:

- **Colors** — real dominant-color extraction with Pillow. You may keep it.
- **Embeddings** — a hashed bag-of-words vector. Crude but consistent across
  image and text, so search and visual matching genuinely work in the demo.
- **Category** — a *fake*, deterministic low-confidence guess, so the intake UI
  always shows the "please confirm" state (what a real low-confidence
  prediction looks like).
- **OCR name** — always `""`. Name matching still works because volunteers can
  type the tag name at intake.

The UI shows a "placeholder model" banner until you swap yours in.

---

## Privacy

Names are student PII, so:

- `ocr_name` and child names are **never** returned by public endpoints. The
  public catalog only shows a "name on tag — ask at office" flag.
- Name-based matches trigger a **private** email to the reporting family, not a
  public listing.
- Claims require an identifying detail not visible in the photo, verified by
  staff at pickup — so a listing photo alone isn't enough to claim an item.

`schemas.ItemPublic` (parents) vs `schemas.ItemOffice` (staff) enforce this
split at the serialization layer.

---

## Run it

```bash
pip install -r requirements.txt
python seed.py                 # demo school, ~12 items, 2 reports, live matches
uvicorn app.main:app --reload
# open http://localhost:8000   ·   API docs at /docs
```

Toggle **Families / Front office** in the top-right to see both sides.
The seed data includes one name match and one visual match so every screen
has something in it; the **Outbox** tab shows the emails the matcher sent.

---

## Going to production

- **Database:** point `DATABASE_URL` at Postgres. For real embedding search at
  scale, store `embedding` in a `pgvector` column and replace the in-Python
  cosine loop in `matching.py` / the search route with a `<=>` ORDER BY. The
  interface doesn't change.
- **Photos:** swap local disk for S3-compatible storage; store the URL, not the
  path.
- **Email/push:** the `notifications` table is already the outbound queue. Add
  a worker that sends rows via SES/SendGrid/APNs. The Outbox tab is that table.
- **Auth & multi-school:** the demo is single-tenant (`SCHOOL_ID = 1`) with no
  login. Add accounts, verify parents against a school, and scope every query
  by `school_id` (columns are already there).
- **Expire sweep:** wire `POST /api/admin/expire` to a nightly job.

---

## Layout

```
reclaim/
├── app/
│   ├── main.py          FastAPI app + all routes
│   ├── models.py        ORM: items, reports, matches, corrections, notifications
│   ├── schemas.py       API shapes (public vs office split = privacy boundary)
│   ├── matching.py      tiered matcher (name / visual / browse)
│   ├── database.py      SQLite dev / Postgres prod
│   └── ml/
│       ├── interface.py    ◄── THE MODEL CONTRACT (edit CATEGORIES here)
│       ├── placeholder.py  shipped stub so the app runs today
│       └── __init__.py     model loader (RECLAIM_MODEL env var)
├── static/              index.html · styles.css · app.js
├── seed.py              demo data + synthetic item photos
└── requirements.txt
```
