from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NameLookupInput(ToolInput):
    name: str = Field(min_length=1, max_length=300)

    @field_validator("name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be blank")
        return value


class SearchInput(ToolInput):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=10, ge=1, le=100)

    @field_validator("query")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must not be blank")
        return value


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    query: dict[str, Any]
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: str
    source_url: str
    data: list[dict[str, Any]]
    warnings: list[str] = Field(default_factory=list)
