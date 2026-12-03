from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class MissingLocationRequestCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    village_name: str = Field(min_length=2, max_length=200)
    state_code: str = Field(min_length=1, max_length=20)
    district_code: str = Field(min_length=1, max_length=20)
    subdistrict_code: str = Field(min_length=1, max_length=20)
    pin_code: str | None = Field(default=None, pattern=r"^\d{6}$")


class MissingLocationRequestReview(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    status: Literal["APPROVED", "REJECTED"]
    review_note: str | None = Field(default=None, max_length=1000)
