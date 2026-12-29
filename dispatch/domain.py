from datetime import datetime, timedelta
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict

SLOTS = ("9–11 AM", "11 AM–1 PM", "1–3 PM", "3–5 PM")
Slot = Literal["09-11", "11-13", "13-15", "15-17"]
SLOT_IDS = ("09-11", "11-13", "13-15", "15-17")
MENU = "Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule."
CUSTOMERS = (
    ("Asha Rao", "Washing machine"), ("Kabir Shah", "Refrigerator"),
    ("Meera Das", "Microwave"), ("Dev Malhotra", "Dishwasher"),
    ("Ishita Roy", "Water purifier"), ("Vihaan Sen", "Washing machine"),
    ("Anaya Patil", "Refrigerator"), ("Rohan Iyer", "Microwave"),
    ("Nisha Joshi", "Dishwasher"), ("Arjun Rao", "Water purifier"),
    ("Tara Jain", "Refrigerator"), ("Neel Kapoor", "Washing machine"),
    ("Zoya Das", "Microwave"), ("Om Mehta", "Water purifier"),
)
TECHNICIANS = ("Ravi", "Farah", "Kiran")


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid")
    problem: str | None = None
    landmark: str | None = None
    preferred_slot: Slot | None = None
    availability: Literal["available", "unavailable", "unclear", "unspecified"] = "unspecified"
    urgent: bool = False
    do_not_call: bool = False


class CallState(TypedDict, total=False):
    run_id: str
    visit_id: str
    service_date: str
    created_at: str
    key: str | None
    reply: str
    transcript: list[dict]
    details: dict | None
    faq: dict | None
    request: str
    source: str
    outcome: str
    decisions: list[dict]
    alternatives: list[str]
    human_reason: str | None
    audit_pending: bool


def tomorrow():
    return (datetime.now().date() + timedelta(days=1)).isoformat()
