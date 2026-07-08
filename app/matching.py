"""The matchmaker. Runs event-driven: on every new found item and every new
missing report (no cron).

Tier 1 — NAME:   OCR/typed tag name fuzzy-matches the child name on a report.
                 Near-deterministic. Auto-notifies the parent immediately.
Tier 2 — VISUAL: same category + (color overlap OR embedding similarity).
                 Notifies as "possible match — is this yours?".
Tier 3 — BROWSE: no code needed; every item is in the searchable catalog.
"""
from difflib import SequenceMatcher

from sqlalchemy.orm import Session

from . import models
from .models import JSONColumn

NAME_MATCH_THRESHOLD = 0.82
VISUAL_EMBED_THRESHOLD = 0.45
NAME_SCORE_FLOOR = 0.95  # name matches always outrank visual ones


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def _norm_name(name: str) -> str:
    return " ".join(name.lower().replace(".", " ").split())


def name_similarity(a: str, b: str) -> float:
    a, b = _norm_name(a), _norm_name(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    # "Alex C" should match "Alex Carter": compare token-wise with initial support
    ta, tb = a.split(), b.split()
    if ta and tb and ta[0] == tb[0]:
        rest_a, rest_b = " ".join(ta[1:]), " ".join(tb[1:])
        if not rest_a or not rest_b:
            return 0.9
        if rest_a[0] == rest_b[0] and (len(rest_a) == 1 or len(rest_b) == 1):
            return 0.92
    return SequenceMatcher(None, a, b).ratio()


def _score_pair(item: models.FoundItem, report: models.MissingReport):
    """Returns (score, match_type) or None."""
    # Tier 1 — name on tag
    if item.ocr_name and report.child_name:
        sim = name_similarity(item.ocr_name, report.child_name)
        if sim >= NAME_MATCH_THRESHOLD:
            return (max(NAME_SCORE_FLOOR, sim), "name")

    # Tier 2 — visual
    if item.category != report.category:
        return None
    color_overlap = bool(set(item.colors) & set(report.colors))
    embed_sim = cosine(item.embedding, report.embedding)
    if color_overlap or embed_sim >= VISUAL_EMBED_THRESHOLD:
        score = 0.5 + (0.25 if color_overlap else 0.0) + 0.25 * embed_sim
        return (round(min(score, 0.94), 3), "visual")
    return None


def _create_match(db: Session, item, report, score, match_type):
    existing = (
        db.query(models.Match)
        .filter(models.Match.item_id == item.id, models.Match.report_id == report.id)
        .first()
    )
    if existing:
        return None
    match = models.Match(item_id=item.id, report_id=report.id, score=score, match_type=match_type)
    db.add(match)

    school = db.get(models.School, item.school_id)
    where = f"{school.pickup_location}" + (f" (bin {item.bin_location})" if item.bin_location else "")
    if match_type == "name":
        subject = f"Found: an item with {report.child_name}'s name on it"
        body = (
            f"Hi {report.parent_name},\n\nGood news — a {', '.join(item.colors)} "
            f"{item.category} with a name tag matching \"{report.child_name}\" was just "
            f"logged at {school.name}.\n\nReclaim it at the {where}. "
            f"Ticket {item.ticket}.\n\n— Reclaim, on behalf of {school.name}"
        )
    else:
        subject = f"Possible match for your lost {report.category}"
        body = (
            f"Hi {report.parent_name},\n\nAn item that looks like your report "
            f"(\"{report.description or report.category}\") was logged at {school.name}: "
            f"a {', '.join(item.colors)} {item.category}, ticket {item.ticket}.\n\n"
            f"Open Reclaim to view the photo and confirm. If it's yours, pick it up at the {where}.\n\n"
            f"— Reclaim, on behalf of {school.name}"
        )
    db.add(models.Notification(
        item_id=item.id, report_id=report.id,
        recipient=report.parent_email, subject=subject, body=body,
    ))
    if item.status == "unclaimed":
        item.status = "matched"
    report.status = "matched"
    return match


def run_matching_for_item(db: Session, item: models.FoundItem):
    """Called right after intake confirms a new found item."""
    reports = (
        db.query(models.MissingReport)
        .filter(
            models.MissingReport.school_id == item.school_id,
            models.MissingReport.status.in_(["open", "matched"]),
        )
        .all()
    )
    created = []
    for report in reports:
        scored = _score_pair(item, report)
        if scored:
            m = _create_match(db, item, report, scored[0], scored[1])
            if m:
                created.append(m)
    db.commit()
    return created


def run_matching_for_report(db: Session, report: models.MissingReport):
    """Called right after a parent files a missing report — checks the backlog."""
    items = (
        db.query(models.FoundItem)
        .filter(
            models.FoundItem.school_id == report.school_id,
            models.FoundItem.status.in_(["unclaimed", "matched"]),
        )
        .all()
    )
    created = []
    for item in items:
        scored = _score_pair(item, report)
        if scored:
            m = _create_match(db, item, report, scored[0], scored[1])
            if m:
                created.append(m)
    db.commit()
    return created
