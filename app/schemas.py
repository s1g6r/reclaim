"""API request/response shapes.

Privacy rule enforced here: ItemPublic (what parents/browsers see) has no
ocr_name and no claimant details. ItemOffice (staff views) includes them.
"""
import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field


class AnalyzeResponse(BaseModel):
    category: str
    category_confidence: float
    colors: list[str]
    ocr_name: str
    is_placeholder: bool
    needs_confirmation: bool
    photo_token: str  # temp token; confirm step turns it into a stored item


class IntakeConfirm(BaseModel):
    photo_token: str
    category: str
    colors: list[str] = Field(default_factory=list)
    ocr_name: str = ""
    bin_location: str = ""
    notes: str = ""
    # what the model originally predicted, so we can log corrections
    predicted_category: str = ""
    predicted_colors: list[str] = Field(default_factory=list)
    predicted_ocr_name: str = ""


class ItemPublic(BaseModel):
    id: int
    ticket: str
    photo_url: str
    category: str
    colors: list[str]
    status: str
    days_ago: int
    has_name_tag: bool  # "name on tag: ask at office" — without revealing the name
    score: Optional[float] = None


class ItemOffice(ItemPublic):
    ocr_name: str
    bin_location: str
    notes: str
    claimed_by_name: str
    claim_detail: str


class ReportCreate(BaseModel):
    parent_name: str
    parent_email: EmailStr
    child_name: str = ""
    category: str
    colors: list[str] = Field(default_factory=list)
    description: str = ""


class ReportOut(BaseModel):
    id: int
    parent_name: str
    child_name: str
    category: str
    colors: list[str]
    description: str
    status: str
    created_at: datetime.datetime


class ClaimCreate(BaseModel):
    name: str
    email: EmailStr
    detail: str = Field(..., min_length=3, description="A detail not visible in the photo")


class MatchOut(BaseModel):
    id: int
    score: float
    match_type: str
    status: str
    item: ItemOffice
    report: ReportOut


class NotificationOut(BaseModel):
    id: int
    recipient: str
    subject: str
    body: str
    created_at: datetime.datetime


class Stats(BaseModel):
    unclaimed: int
    matched: int
    returned: int
    expiring: int
    open_reports: int
    corrections_logged: int
