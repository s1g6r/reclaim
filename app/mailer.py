"""Email delivery.

Every family-facing email flows through queue_email(): it writes the
Notification row (so the Outbox tab always has a record) AND attempts delivery.

Configure real sending with env vars — if SMTP_HOST is unset, emails are
"delivered" to the server console and marked `console`, so the app runs with
zero setup and you can see exactly what would have been sent.

    export SMTP_HOST=smtp.sendgrid.net
    export SMTP_PORT=587
    export SMTP_USER=apikey
    export SMTP_PASSWORD=SG.xxxxx
    export SMTP_FROM="Reclaim <lostandfound@yourschool.org>"
    export SMTP_STARTTLS=1          # 1 for STARTTLS (587), 0 for SSL (465) or none

Works with SendGrid, Amazon SES (SMTP interface), Mailgun, Postmark, or a
plain Gmail app-password — they're all SMTP.

Delivery is best-effort and synchronous here (fine for one school's volume). To
make it robust at scale, leave rows as `queued` and drain them from a
background worker instead of sending inline — see send_pending().
"""
import os
import smtplib
import ssl
from email.message import EmailMessage

from sqlalchemy.orm import Session

from . import models
from .models import utcnow

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "Reclaim <no-reply@reclaim.local>")
SMTP_STARTTLS = os.environ.get("SMTP_STARTTLS", "1") == "1"

_configured = bool(SMTP_HOST)


def _send_smtp(to: str, subject: str, body: str):
    msg = EmailMessage()
    msg["From"] = SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    if SMTP_STARTTLS:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
            s.starttls(context=ssl.create_default_context())
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)
    else:  # implicit SSL (port 465) or unauthenticated relay
        cls = smtplib.SMTP_SSL if SMTP_PORT == 465 else smtplib.SMTP
        with cls(SMTP_HOST, SMTP_PORT, timeout=15) as s:
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)


def queue_email(db: Session, *, recipient: str, subject: str, body: str,
                item_id: int | None = None, report_id: int | None = None) -> models.Notification:
    """Create the Notification row and attempt delivery. Returns the row.
    Callers should still commit the session (matching/claim already do)."""
    note = models.Notification(
        item_id=item_id, report_id=report_id,
        recipient=recipient, subject=subject, body=body,
    )
    db.add(note)
    db.flush()  # assign an id without forcing the caller's commit

    if not _configured:
        note.delivery = "console"
        note.sent_at = utcnow()
        print(f"\n[email:console] to={recipient}\n  subj: {subject}\n{body}\n")
        return note

    try:
        _send_smtp(recipient, subject, body)
        note.delivery = "sent"
        note.sent_at = utcnow()
    except Exception as e:  # never let a mail failure break intake/claim
        note.delivery = "failed"
        note.error = str(e)[:400]
        print(f"[email:failed] to={recipient}: {e}")
    return note


def send_pending(db: Session, limit: int = 50) -> dict:
    """Retry any queued/failed emails. Wire this to a background worker or a
    cron for at-scale reliability instead of sending inline in queue_email()."""
    rows = (
        db.query(models.Notification)
        .filter(models.Notification.delivery.in_(["queued", "failed"]))
        .limit(limit)
        .all()
    )
    sent = 0
    for note in rows:
        if not _configured:
            note.delivery = "console"
            note.sent_at = utcnow()
            sent += 1
            continue
        try:
            _send_smtp(note.recipient, note.subject, note.body)
            note.delivery = "sent"
            note.sent_at = utcnow()
            note.error = ""
            sent += 1
        except Exception as e:
            note.delivery = "failed"
            note.error = str(e)[:400]
    db.commit()
    return {"attempted": len(rows), "sent": sent, "configured": _configured}