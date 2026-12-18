"""Stateless, evidence-led first notice of loss. Confirmation uses the ordinary claims API."""
import re
from copy import copy
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, ValidationError, create_model

from .auth import current_user
from .models import User
from .schemas import ClaimInput, Payload

router = APIRouter(prefix="/api/claims/intake", tags=["concierge"])
IntakeField = Literal["description", "claimant", "incident_type", "location", "amount", "injury"]
QUESTIONS = {
    "description": "What happened? Describe the damage and how you first noticed it.",
    "claimant": "What is the full name of the person filing this claim?",
    "incident_type": "What type of loss was it, such as a collision, water damage, hail, or theft?",
    "location": "Where did the loss occur? A city, road, or property address works.",
    "amount": "What repair or loss amount are you claiming, in US dollars?",
    "injury": "Was anyone injured? Please answer yes or no, or return to this draft when you know.",
}


def draft_model():
    # Change requiredness only. Every field keeps its original length, range and custom validators.
    fields = {}
    for name, original in ClaimInput.model_fields.items():
        field = copy(original)
        field.default = None
        fields[name] = (original.annotation, field)
    return create_model("ClaimDraft", __base__=ClaimInput, **fields)


ClaimDraft = draft_model()


class IntakeTurn(Payload):
    draft: ClaimDraft = Field(default_factory=ClaimDraft)
    message: str = Field(default="", max_length=4000)
    field: IntakeField | None = None


def extract_facts(text, requested):
    """Return (field, value, source excerpt, extraction method, confidence) for explicit statements."""
    found = {}

    def accept(key, value, quote, method, confidence):
        found[key] = (value, quote.strip()[:180], method, confidence)

    # Labels let a caller state a value without depending on capitalization or a city dictionary.
    labels = {"name": "claimant", "claimant": "claimant", "location": "location", "incident type": "incident_type",
              "loss type": "incident_type", "description": "description"}
    for match in re.finditer(r"(?:^|[;\n])\s*(name|claimant|location|incident type|loss type|description)\s*:\s*([^;\n]+)", text, re.I):
        accept(labels[match[1].lower()], match[2].strip(), match[0].lstrip(";"), "Explicitly labeled in the statement.", .99)
    proper = r"[A-ZÀ-ÖØ-Þ][\w'’-]*(?:[ -][A-ZÀ-ÖØ-Þ][\w'’-]*){0,3}"
    name = re.search(r"(?i:\b(?:my name is|I am|I'm|I’m))\s+(" + proper + r")", text)
    if not name:
        name = re.search(r"\bmy name is\s+([^,.;\n]{2,120}?)(?=\s+and\b|[.,;\n]|$)", text, re.I)
        if name and (len(name[1].split()) > 6 or not all(c.isalpha() or c in " '’-" for c in name[1])):
            name = None
    if name and "claimant" not in found and len(name[1].split()) >= 2:
        accept("claimant", name[1], name[0], "The caller introduced themselves by name.", .93)
    place = re.search(r"(?i:\b(?:in|near|outside of))\s+(" + proper + r")", text)
    if not place:
        place = re.search(r"\b(?:loss|accident|incident) (?:occurred|happened) (?:in|at) ([^.,;\n]{2,80})", text, re.I)
    if place and "location" not in found:
        accept("location", place[1], place[0], "A place was named in the loss statement.", .86)
    types = {"Rear impact": r"rear[- ]end(?:ed)?|rear impact", "Side impact": r"sideswip\w*|side[- ]impact",
             "Windshield": r"windshield|windscreen", "Hail": r"hail(?:storm)?", "Water damage": r"flood(?:ed|ing)?|leak(?:ed|ing)?|water damage|burst pipe|pipe burst",
             "Theft": r"theft|stolen|burglary", "Fire": r"fire damage|caught fire"}
    matches = [(kind, m) for kind, pattern in types.items() if (m := re.search(r"\b(?:" + pattern + r")\b", text, re.I))]
    if not matches and (m := re.search(r"\b(?:collision|collided|crash(?:ed)?|car accident|vehicle accident|fender bender|hit my (?:car|vehicle)|car was hit)\b", text, re.I)):
        matches = [("Collision", m)]
    if len(matches) == 1 and "incident_type" not in found:
        kind, match = matches[0]
        accept("incident_type", kind, match[0], "The reported loss matches this incident category.", .88)

    # Ignore ages, policy numbers, dates and competing monetary amounts.
    number = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?"
    cash = re.compile(r"(?:(?<![-0-9])\$|\bUSD\s*|\b(?:amount|estimate|repair cost)\s*(?:is|of|:|=)\s*)\s*(" + number
                      + r")(?!\w|[.,]\d)|(?<![-\w])(" + number + r")\s+(?:USD|dollars)\b", re.I)
    amounts = []
    for match in cash.finditer(text):
        # A deductible or premium is not a claim amount. Use the closest explicit financial label.
        clause = re.split(r"[.;\n]", text[:match.start()])[-1]
        labels = re.findall(r"\b(deductible|premium|deposit|policy limit|repair|estimate|amount|damage)\b", clause, re.I)
        if not labels or labels[-1].lower() not in {"deductible", "premium", "deposit", "policy limit"}:
            amounts.append(match)
    values = {float((m[1] or m[2]).replace(",", "")) for m in amounts}
    if len(values) == 1 and (amount := next(iter(values))) > 0:
        accept("amount", amount, amounts[0][0], "An explicit dollar amount was stated.", .97)
    elif requested == "amount" and re.fullmatch(number, text):
        accept("amount", float(text.replace(",", "")), text, "Direct response to the USD amount question.", .98)

    uncertain = re.search(r"\b(?:unknown|unsure|not sure|don't know|do not know|don’t know|don't think|cannot confirm|except|other than|apart from|maybe|might be|possibly)\b", text, re.I)
    negative = re.search(r"\b(?:no injuries|no one (?:was |is )?(?:hurt|injured)|nobody (?:was |is )?(?:hurt|injured)|"
                         r"(?:was not|wasn't|weren't|were not|not) (?:hurt|injured)|no bodily injury)\b", text, re.I)
    remainder = negative.re.sub("", text) if negative else text
    positive = re.search(r"\b(?:(?:was|is|got|were|are) (?:hurt|injured)|(?:an injury|injuries) (?:was|were) reported)\b",
                         remainder, re.I)
    labeled = list(re.finditer(r"(?:^|[;\n])\s*injur(?:y|ies)\s*:\s*(yes|no)\b", text, re.I))
    direct = re.match(r"^(yes|no)(?:[.!]?$|,)", text, re.I) if requested == "injury" else None
    if not uncertain:
        answers = {bool(value) for value, marker in ((False, negative), (True, positive)) if marker}
        for marker in (direct, *labeled):
            if marker:
                answers.add(marker[1].lower() == "yes")
        if len(answers) == 1:
            source = direct or next(iter(labeled), None) or negative or positive
            accept("injury", answers.pop(), source[0], "The caller explicitly described injury status.", .98)

    conversational = text.lower().strip(" .!?") in {"", "yes", "no", "hello", "thanks", "thank you", "skip", "n/a",
                                                     "unknown", "maybe", "not sure", "i don't know", "i do not know"}
    if not conversational and (requested == "description" or (not requested and (matches or re.search(
            r"\b(?:damage[d]?|incident|accident|scraped|cracked|struck|hit|broke|broken)\b", text, re.I)))) and "description" not in found:
        accept("description", text, text, "The caller's own account is retained as the loss description.", .99)
    if requested in {"claimant", "location", "incident_type"} and requested not in found and not uncertain and any(ch.isalpha() for ch in text):
        valid_name = requested != "claimant" or (len(text.split()) <= 6 and all(c.isalpha() or c in "'’-. " for c in text))
        if valid_name and text.strip(".!?").lower() not in {"yes", "no", "skip", "n/a"}:
            accept(requested, text, text, "Direct answer to the requested field.", .97)
    return found


@router.post("/turn")
def intake_turn(turn: IntakeTurn, user: User = Depends(current_user)):
    draft = turn.draft.model_dump(exclude_unset=True, exclude_none=True)
    if "customer_email" in draft and user.role == "customer":
        raise HTTPException(403, "Customers can file only for their own account")
    if turn.field and turn.message.strip():
        draft.pop(turn.field, None)
    missing = next((key for key in QUESTIONS if key not in draft), None)
    requested = turn.field or (missing if draft else None)
    explanation = []
    for key, (value, source, reasoning, confidence) in extract_facts(turn.message.strip(), requested).items():
        if key in draft and key != turn.field:
            continue
        try:
            checked = ClaimDraft.model_validate({key: value})
        except ValidationError:
            continue
        draft[key] = getattr(checked, key)
        explanation.append({"field": key, "evidence": source, "reasoning": reasoning, "confidence": confidence,
                            "recommendation": "Confirm this value or edit it before filing."})
    missing = next((key for key in QUESTIONS if key not in draft), None)
    if missing is None:
        ClaimInput.model_validate(draft)
    return {"draft": draft, "field": missing, "ready": missing is None, "explanation": explanation,
            "question": QUESTIONS[missing] if missing else "Review the details and confirm when you are ready to file."}
