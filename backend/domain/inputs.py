from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class ZoneInput(Body):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,23}$")
    stall_group: str = Field(min_length=2, max_length=150)
    target_pressure_kpa: float = Field(ge=40, le=500)


class Interval(Body):
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @model_validator(mode="after")
    def ordered(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("Interval end must be after the start")
        return self


class WashInput(Interval):
    reason: str = Field(min_length=2, max_length=250)


class BackfillInput(WashInput):
    receipt_key: str = Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{7,79}$")


class ShiftInput(Interval):
    shift_code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,29}$")


class SensorInput(Body):
    captured_at: AwareDatetime
    temp_c: float = Field(ge=-10, le=45)
    relative_humidity: float = Field(ge=1, le=100)
    pressure_kpa: float = Field(ge=0, le=600)


class SampleBatch(Body):
    samples: list[SensorInput] = Field(min_length=1, max_length=500)


class ResolutionInput(Body):
    outcome: Literal["probe_drift", "nozzle_cleaned", "normal_on_site"]
    note: str = Field(min_length=5, max_length=350)
    meter_rh: float | None = Field(default=None, ge=1, le=100)
    probe_rh: float | None = Field(default=None, ge=1, le=100)
