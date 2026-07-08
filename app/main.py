"""Reclaim — school lost & found, matched back to families.

Run:  uvicorn app.main:app --reload
Docs: http://localhost:8000/docs
App:  http://localhost:8000
"""
import datetime
import os
import secrets

import anyio
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import matching, models, schemas
from .database import DATA_DIR, Base, engine, get_db
from .ml import CATEGORIES, COLOR_VOCAB, CONFIRM_THRESHOLD, get_model
from .models import JSONColumn, utcnow

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Reclaim", version="0.1.0")

PHOTOS_DIR = os.path.join(DATA_DIR, "photos")
PENDING_DIR = os.path.join(DATA_DIR, "pending")
os.makedirs(PENDING_DIR, exist_ok=True)

EXPIRE_AFTER_DAYS = int(os.environ.get("RECLAIM_EXPIRE_DAYS", "30"))

# In-demo single-tenant: school id 1. Multi-school = add school scoping to auth.
SCHOOL_ID = 1

# Pending analyses awaiting intake confirmation: token -> analysis dict
_pending: dict = {}


def _ensure_school(db: Session):
    school = db.get(models.School, SCHOOL_ID)
    if not school:
        school = models.School(id=SCHOOL_ID, name="Jefferson Elementary", pickup_location="Front office")
        db.add(school)
        db.commit()
    return school


def _days_ago(dt) -> int:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return max(0, (utcnow() - dt).days)


def _item_public(item: models.FoundItem, score=None) -> schemas.ItemPublic:
    return schemas.ItemPublic(
        id=item.id, ticket=item.ticket, photo_url=f"/photos/{os.path.basename(item.photo_path)}",
        category=item.category, colors=item.colors, status=item.status,
        days_ago=_days_ago(item.created_at), has_name_tag=bool(item.ocr_name), score=score,
    )


def _item_office(item: models.FoundItem) -> schemas.ItemOffice:
    pub = _item_public(item)
    return schemas.ItemOffice(
        **pub.model_dump(), ocr_name=item.ocr_name, bin_location=item.bin_location,
        notes=item.notes, claimed_by_name=item.claimed_by_name, claim_detail=item.claim_detail,
    )


def _report_out(r: models.MissingReport) -> schemas.ReportOut:
    return schemas.ReportOut(
        id=r.id, parent_name=r.parent_name, child_name=r.child_name, category=r.category,
        colors=r.colors, description=r.description, status=r.status, created_at=r.created_at,
    )


# --------------------------------------------------------------------------
# Meta
# --------------------------------------------------------------------------
@app.get("/api/meta")
def meta(db: Session = Depends(get_db)):
    school = _ensure_school(db)
    return {
        "school": school.name,
        "pickup_location": school.pickup_location,
        "categories": CATEGORIES,
        "colors": COLOR_VOCAB,
        "confirm_threshold": CONFIRM_THRESHOLD,
        "expire_after_days": EXPIRE_AFTER_DAYS,
    }


# --------------------------------------------------------------------------
# Intake (staff/volunteer): analyze -> human confirms -> save + match
# --------------------------------------------------------------------------
@app.post("/api/intake/analyze", response_model=schemas.AnalyzeResponse)
async def intake_analyze(photo: UploadFile = File(...)):
    image_bytes = await photo.read()
    if not image_bytes:
        raise HTTPException(400, "Empty upload.")
    model = get_model()
    analysis = await anyio.to_thread.run_sync(model.analyze_image, image_bytes)

    token = secrets.token_urlsafe(12)
    ext = os.path.splitext(photo.filename or "")[1].lower() or ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    pending_path = os.path.join(PENDING_DIR, f"{token}{ext}")
    with open(pending_path, "wb") as f:
        f.write(image_bytes)
    _pending[token] = {"path": pending_path, "analysis": analysis}

    return schemas.AnalyzeResponse(
        category=analysis.category,
        category_confidence=analysis.category_confidence,
        colors=analysis.colors,
        ocr_name=analysis.ocr_name,
        is_placeholder=analysis.is_placeholder,
        needs_confirmation=analysis.category_confidence < CONFIRM_THRESHOLD,
        photo_token=token,
    )


@app.post("/api/intake/confirm")
def intake_confirm(payload: schemas.IntakeConfirm, db: Session = Depends(get_db)):
    _ensure_school(db)
    pending = _pending.pop(payload.photo_token, None)
    if not pending:
        raise HTTPException(410, "Photo session expired — retake the photo.")
    analysis = pending["analysis"]

    seq = (db.query(func.max(models.FoundItem.id)).scalar() or 0) + 1
    ticket = f"R-{1000 + seq}"
    final_name = os.path.join(PHOTOS_DIR, f"{ticket}{os.path.splitext(pending['path'])[1]}")
    os.replace(pending["path"], final_name)

    item = models.FoundItem(
        ticket=ticket, school_id=SCHOOL_ID, photo_path=final_name,
        category=payload.category, colors_json=JSONColumn.dumps(payload.colors),
        ocr_name=payload.ocr_name.strip(), bin_location=payload.bin_location.strip(),
        notes=payload.notes.strip(),
        embedding_json=JSONColumn.dumps(analysis.embedding),
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    # Training-data feedback loop: log every human correction of the model.
    def log(field, predicted, corrected):
        if str(predicted) != str(corrected):
            db.add(models.Correction(item_id=item.id, field=field,
                                     predicted=str(predicted), corrected=str(corrected)))
    log("category", payload.predicted_category or analysis.category, payload.category)
    log("colors", ",".join(payload.predicted_colors or analysis.colors), ",".join(payload.colors))
    log("ocr_name", payload.predicted_ocr_name or analysis.ocr_name, payload.ocr_name.strip())
    db.commit()

    new_matches = matching.run_matching_for_item(db, item)
    return {
        "item": _item_office(db.get(models.FoundItem, item.id)).model_dump(),
        "matches_created": len(new_matches),
        "match_types": [m.match_type for m in new_matches],
    }


# --------------------------------------------------------------------------
# Catalog (public): search + browse. Never exposes names.
# --------------------------------------------------------------------------
@app.get("/api/items")
def list_items(q: str = "", category: str = "", status: str = "", office: bool = False,
               db: Session = Depends(get_db)):
    _ensure_school(db)
    query = db.query(models.FoundItem).filter(models.FoundItem.school_id == SCHOOL_ID)
    if status:
        query = query.filter(models.FoundItem.status == status)
    elif not office:
        query = query.filter(models.FoundItem.status.in_(["unclaimed", "matched", "expiring"]))
    if category:
        query = query.filter(models.FoundItem.category == category)
    items = query.order_by(models.FoundItem.created_at.desc()).all()

    scores = {}
    if q.strip():
        model = get_model()
        q_embed = model.embed_text(q)
        q_tokens = set(q.lower().split())
        for it in items:
            sem = matching.cosine(q_embed, it.embedding)
            kw = 0.0
            hay = (it.category + " " + " ".join(it.colors)).lower()
            for tok in q_tokens:
                if tok in hay:
                    kw += 0.5
            scores[it.id] = round(sem + kw, 3)
        items = [it for it in items if scores[it.id] > 0.05]
        items.sort(key=lambda it: -scores[it.id])

    serialize = _item_office if office else _item_public
    out = []
    for it in items:
        row = serialize(it) if office else serialize(it, scores.get(it.id))
        out.append(row.model_dump())
    return out


# --------------------------------------------------------------------------
# Missing reports (parents)
# --------------------------------------------------------------------------
@app.post("/api/reports")
def create_report(payload: schemas.ReportCreate, db: Session = Depends(get_db)):
    _ensure_school(db)
    if payload.category not in CATEGORIES:
        raise HTTPException(400, f"Unknown category. Choose one of: {', '.join(CATEGORIES)}")
    model = get_model()
    embed_text = f"{payload.category} {' '.join(payload.colors)} {payload.description}"
    report = models.MissingReport(
        school_id=SCHOOL_ID, parent_name=payload.parent_name.strip(),
        parent_email=payload.parent_email, child_name=payload.child_name.strip(),
        category=payload.category, colors_json=JSONColumn.dumps(payload.colors),
        description=payload.description.strip(),
        embedding_json=JSONColumn.dumps(model.embed_text(embed_text)),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    new_matches = matching.run_matching_for_report(db, report)
    return {
        "report": _report_out(db.get(models.MissingReport, report.id)).model_dump(),
        "matches_found": len(new_matches),
        "match_types": [m.match_type for m in new_matches],
    }


@app.get("/api/reports")
def list_reports(db: Session = Depends(get_db)):
    reports = (
        db.query(models.MissingReport)
        .filter(models.MissingReport.school_id == SCHOOL_ID)
        .order_by(models.MissingReport.created_at.desc())
        .all()
    )
    return [_report_out(r).model_dump() for r in reports]


# --------------------------------------------------------------------------
# Claims & lifecycle
# --------------------------------------------------------------------------
@app.post("/api/items/{item_id}/claim")
def claim_item(item_id: int, payload: schemas.ClaimCreate, db: Session = Depends(get_db)):
    item = db.get(models.FoundItem, item_id)
    if not item:
        raise HTTPException(404, "Item not found.")
    if item.status in ("claimed", "picked_up", "donated"):
        raise HTTPException(409, "This item has already been claimed.")
    school = _ensure_school(db)
    item.status = "claimed"
    item.claimed_by_name = payload.name.strip()
    item.claimed_by_email = payload.email
    item.claim_detail = payload.detail.strip()
    db.add(models.Notification(
        item_id=item.id, recipient=payload.email,
        subject=f"Claim received — ticket {item.ticket}",
        body=(f"Hi {payload.name},\n\nYour claim for the {', '.join(item.colors)} {item.category} "
              f"(ticket {item.ticket}) is in. Pick it up at the {school.pickup_location}"
              + (f", bin {item.bin_location}" if item.bin_location else "")
              + f". Staff will verify the detail you provided.\n\n— Reclaim"),
    ))
    db.commit()
    return {"ok": True, "ticket": item.ticket, "pickup_location": school.pickup_location,
            "bin": item.bin_location}


@app.post("/api/items/{item_id}/pickup")
def mark_picked_up(item_id: int, db: Session = Depends(get_db)):
    item = db.get(models.FoundItem, item_id)
    if not item:
        raise HTTPException(404, "Item not found.")
    item.status = "picked_up"
    for m in item.matches:
        if m.status == "pending":
            m.status = "confirmed"
        if m.report and m.report.status != "resolved":
            m.report.status = "resolved"
    db.commit()
    return {"ok": True}


@app.post("/api/admin/expire")
def expire_old(db: Session = Depends(get_db)):
    """Flip stale unclaimed items to 'expiring' (final-call state)."""
    cutoff = utcnow() - datetime.timedelta(days=EXPIRE_AFTER_DAYS)
    stale = (
        db.query(models.FoundItem)
        .filter(models.FoundItem.school_id == SCHOOL_ID,
                models.FoundItem.status == "unclaimed",
                models.FoundItem.created_at < cutoff)
        .all()
    )
    for it in stale:
        it.status = "expiring"
    db.commit()
    return {"flagged": len(stale)}


@app.get("/api/admin/donation-manifest", response_class=PlainTextResponse)
def donation_manifest(db: Session = Depends(get_db)):
    """CSV of expiring items — the end-of-term donation run."""
    rows = ["ticket,category,colors,bin,logged_date"]
    items = (
        db.query(models.FoundItem)
        .filter(models.FoundItem.school_id == SCHOOL_ID,
                models.FoundItem.status == "expiring")
        .all()
    )
    for it in items:
        rows.append(f"{it.ticket},{it.category},{'|'.join(it.colors)},{it.bin_location},{it.created_at.date()}")
    return "\n".join(rows)


# --------------------------------------------------------------------------
# Matches, notifications, stats (office)
# --------------------------------------------------------------------------
@app.get("/api/matches")
def list_matches(db: Session = Depends(get_db)):
    matches = (
        db.query(models.Match)
        .join(models.FoundItem)
        .filter(models.FoundItem.school_id == SCHOOL_ID)
        .order_by(models.Match.created_at.desc())
        .all()
    )
    return [
        schemas.MatchOut(
            id=m.id, score=m.score, match_type=m.match_type, status=m.status,
            item=_item_office(m.item), report=_report_out(m.report),
        ).model_dump()
        for m in matches
    ]


@app.post("/api/matches/{match_id}/dismiss")
def dismiss_match(match_id: int, db: Session = Depends(get_db)):
    m = db.get(models.Match, match_id)
    if not m:
        raise HTTPException(404, "Match not found.")
    m.status = "dismissed"
    others = [x for x in m.item.matches if x.id != m.id and x.status == "pending"]
    if not others and m.item.status == "matched":
        m.item.status = "unclaimed"
    open_matches = [x for x in m.report.matches if x.id != m.id and x.status == "pending"]
    if not open_matches and m.report.status == "matched":
        m.report.status = "open"
    db.commit()
    return {"ok": True}


@app.get("/api/notifications")
def list_notifications(db: Session = Depends(get_db)):
    notes = db.query(models.Notification).order_by(models.Notification.created_at.desc()).limit(50).all()
    return [schemas.NotificationOut(
        id=n.id, recipient=n.recipient, subject=n.subject, body=n.body, created_at=n.created_at,
    ).model_dump() for n in notes]


@app.get("/api/admin/stats", response_model=schemas.Stats)
def stats(db: Session = Depends(get_db)):
    def count(status):
        return (db.query(func.count(models.FoundItem.id))
                .filter(models.FoundItem.school_id == SCHOOL_ID,
                        models.FoundItem.status == status).scalar() or 0)
    return schemas.Stats(
        unclaimed=count("unclaimed"),
        matched=count("matched") + count("claimed"),
        returned=count("picked_up"),
        expiring=count("expiring"),
        open_reports=db.query(func.count(models.MissingReport.id))
            .filter(models.MissingReport.school_id == SCHOOL_ID,
                    models.MissingReport.status == "open").scalar() or 0,
        corrections_logged=db.query(func.count(models.Correction.id)).scalar() or 0,
    )


@app.get("/api/admin/corrections")
def list_corrections(db: Session = Depends(get_db)):
    """Export the human-correction log — your future training data."""
    rows = db.query(models.Correction).order_by(models.Correction.created_at.desc()).all()
    return [{"item_id": c.item_id, "field": c.field, "predicted": c.predicted,
             "corrected": c.corrected, "at": c.created_at.isoformat()} for c in rows]


# --------------------------------------------------------------------------
# Static: photos + web app
# --------------------------------------------------------------------------
app.mount("/photos", StaticFiles(directory=PHOTOS_DIR), name="photos")
STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))
