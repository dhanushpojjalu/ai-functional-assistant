import re
from typing import Annotated, Literal

from pydantic import StringConstraints, field_validator, model_validator

from app.access_models import Profile
from app.project_models import Input

Name = Annotated[str, StringConstraints(min_length=1, max_length=100)]
OptionalText = Annotated[str, StringConstraints(max_length=100)]
Phone = Annotated[str, StringConstraints(max_length=32)]


class OwnProfile(Profile):
    phone_number: str | None
    designation: str | None
    department: str | None
    email_verified: Literal[True] = True


class ProfileUpdate(Input):
    name: Name | None = None
    phone_number: Phone | None = None
    designation: OptionalText | None = None
    department: OptionalText | None = None

    @field_validator("name", "designation", "department", "phone_number", mode="before")
    @classmethod
    def clean(cls, value):
        if isinstance(value, str):
            if re.search(r"[\x00-\x1f\x7f]", value):
                raise ValueError("Control characters are unavailable.")
            return " ".join(value.split()) or None
        return value

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, value):
        if value is not None and (not re.fullmatch(r"\+?[0-9][0-9 ().-]*", value)
                                  or not 6 <= sum(ch.isdigit() for ch in value) <= 15):
            raise ValueError("Enter a valid phone number.")
        return value

    @model_validator(mode="after")
    def has_changes(self):
        if not self.model_fields_set or ("name" in self.model_fields_set and self.name is None):
            raise ValueError("Provide a nonempty name or a field to update.")
        return self
