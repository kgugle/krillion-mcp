"""Observed first-party wire contracts, not a claim about Krillion's SQL schema."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TIERS = {
    "miss": 0,
    "plankton": 10,
    "tooclever": 15,
    "schooler": 30,
    "rare": 60,
    "deepcut": 85,
    "krillion": 100,
}
EPOCH = date(2026, 7, 16)
Score = Annotated[int, Field(ge=0, le=700)]
Text = Annotated[str, Field(max_length=1000)]


class Wire(BaseModel):
    model_config = ConfigDict(strict=True, extra="allow", populate_by_name=True)


class Answer(Wire):
    prompt_id: Annotated[str, Field(max_length=128)] = Field(alias="promptId")
    prompt_text: Text = Field(alias="promptText")
    raw_answer: Text | None = Field(alias="rawAnswer")
    answer: Text | None
    tier: str | None
    score: Score
    display_answer: Text | None = Field(default=None, alias="displayAnswer")


class Completion(Wire):
    kind: Literal["daily", "archive", "pack"]
    scope: Annotated[str, Field(max_length=64)]
    game: Annotated[int, Field(ge=1, le=100000)]
    score: Score
    tiers: Annotated[list[str], Field(min_length=7, max_length=7)]
    prompts: Annotated[list[Text], Field(min_length=7, max_length=7)] | None = None
    results: Annotated[list[Answer], Field(min_length=7, max_length=7)] | None = None
    version: str | None = None

    @model_validator(mode="after")
    def validate_completion(self) -> "Completion":
        if any(t not in TIERS for t in self.tiers):
            raise ValueError("unknown tier")
        if sum(TIERS[t] for t in self.tiers) != self.score:
            raise ValueError("tier total mismatch")
        if self.kind == "daily" and (date.fromisoformat(self.scope) - EPOCH).days + 1 != self.game:
            raise ValueError("day identity mismatch")
        if self.kind == "archive" and self.scope != "archive":
            raise ValueError("archive scope mismatch")
        if self.kind == "pack":
            import re

            if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", self.scope):
                raise ValueError("invalid pack scope")
        if self.results:
            for tier, result in zip(self.tiers, self.results, strict=True):
                if result.score != TIERS[tier] or result.tier != (None if tier == "miss" else tier):
                    raise ValueError("round score/tier mismatch")
        return self


class History(Wire):
    records: Annotated[list[Completion], Field(max_length=5000)]
    next: Annotated[str, Field(max_length=4096)] | None


class FriendAnswer(Wire):
    prompt: Text
    answer: Text | None
    tier: str | None
    score: Score


class Friend(Wire):
    username: Annotated[str, Field(min_length=1, max_length=128)]
    self: bool
    rank: Annotated[int, Field(ge=1)] | None
    score: Score | None
    answers: Annotated[list[FriendAnswer], Field(max_length=7)] | None = None


class Friends(Wire):
    date: str
    unlocked: bool
    leaderboard: Annotated[list[Friend], Field(max_length=10000)]

    @field_validator("date")
    @classmethod
    def valid_date(cls, value: str) -> str:
        date.fromisoformat(value)
        return value


class Prompt(Wire):
    id: Annotated[str, Field(min_length=1, max_length=128)]
    text: Text


class Daily(Wire):
    date: str
    day_number: int = Field(alias="dayNumber")
    resets_at: str = Field(alias="resetsAt")
    prompts: Annotated[list[Prompt], Field(min_length=7, max_length=7)]

    @model_validator(mode="after")
    def validate_day(self) -> "Daily":
        if (date.fromisoformat(self.date) - EPOCH).days + 1 != self.day_number:
            raise ValueError("day mismatch")
        if len({p.id for p in self.prompts}) != 7:
            raise ValueError("duplicate prompt IDs")
        return self


class Popularity(Wire):
    date: str
    as_of: str = Field(alias="asOf")
    prompts: dict[str, dict[str, Annotated[int, Field(ge=0)]]]


class CatalogAnswer(Wire):
    answer: Text
    tier: str
    aliases: list[Text] | None = None
    display_answer: Text | None = Field(default=None, alias="displayAnswer")


class CatalogRound(Wire):
    round: str | int
    text: Text
    answers: list[CatalogAnswer]


class Catalog(Wire):
    rounds: Annotated[list[CatalogRound], Field(min_length=7, max_length=7)]
