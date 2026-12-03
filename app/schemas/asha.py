from uuid import UUID

from pydantic import BaseModel, Field, ConfigDict


class ASHAProfileCreate(BaseModel):
    village: str = Field(min_length=2, max_length=150)
    district: str = Field(min_length=2, max_length=150)
    state: str = Field(min_length=2, max_length=100)
    state_lgd_code: str | None = Field(default=None, max_length=20)
    district_lgd_code: str | None = Field(default=None, max_length=20)
    subdistrict_lgd_code: str | None = Field(default=None, max_length=20)
    village_lgd_code: str | None = Field(default=None, max_length=20)


class ASHAProfileResponse(BaseModel):
    id: UUID
    worker_code: str
    village: str
    district: str
    state: str
    state_lgd_code: str | None = None
    district_lgd_code: str | None = None
    subdistrict_lgd_code: str | None = None
    village_lgd_code: str | None = None

    model_config = ConfigDict(from_attributes=True)