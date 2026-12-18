import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Payload):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s.]+", value):
            raise ValueError("Enter a valid email address")
        return value


class Register(Login):
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=256)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if not value.strip():
            raise ValueError("Enter a name")
        return value.strip()


class ClaimInput(Payload):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    claim_title: str = Field(default="", max_length=120)
    claimant: str = Field(min_length=1, max_length=120)
    customer_email: str | None = Field(default=None, min_length=3, max_length=254)
    phone: str = Field(default="", max_length=40)
    address: str = Field(default="", max_length=250)
    vehicle: str = Field(default="", max_length=150)
    repair_shop: str = Field(default="", max_length=150)
    incident_type: str = Field(min_length=1, max_length=80)
    location: str = Field(min_length=1, max_length=250)
    amount: float = Field(gt=0, le=1_000_000_000)
    description: str = Field(min_length=5, max_length=12000)
    injury: bool = False

    @field_validator("customer_email")
    @classmethod
    def customer_address(cls, value):
        return Login.valid_email(value) if value is not None else None


class NoteInput(Payload):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=6000)


class Assignment(Payload):
    investigator_id: str = Field(min_length=1, max_length=128)


class Decision(Payload):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["Approve", "Escalate", "Manual Review", "SIU Investigation"]
    reason: str = Field(min_length=3, max_length=4000)
