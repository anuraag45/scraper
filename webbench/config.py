from pydantic import BaseModel, ConfigDict, Field, model_validator

from .data import SEED, SUITES, UNITS


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    seed: int = Field(default=SEED, ge=0, le=2147483647)
    tools: list[str] = Field(default_factory=lambda: list(UNITS), min_length=1, max_length=3)
    suites: list[str] = Field(default_factory=lambda: list(SUITES), min_length=1, max_length=4)
    budget: int = Field(default=7200, ge=1, le=7200)
    fault: bool = False

    @model_validator(mode="after")
    def validate_selection(self):
        for values, allowed in [(self.tools, UNITS), (self.suites, SUITES)]:
            if len(values) != len(set(values)) or not set(values) <= allowed.keys():
                raise ValueError("invalid selection")
        return self
