"""ORBIT Agents API schemas. Strict: unknown fields are refused, so a client
can never send user_id, role, status, learning_mode or a permission."""
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, field_validator, model_serializer, model_validator


def _no_control_characters(value: str, *, allow_newlines: bool) -> str:
    allowed = {"\n", "\t"} if allow_newlines else set()
    if any((ord(ch) < 32 or ord(ch) == 127) and ch not in allowed for ch in value):
        raise ValueError("Caractères de contrôle non autorisés.")
    return value


class AgentPreferences(BaseModel):
    """Bounded, known preferences - no free-form blob."""

    model_config = ConfigDict(extra="forbid")
    language: Literal["fr", "en"] | None = None
    tone: Literal["neutral", "formal", "friendly"] | None = None
    answer_length: Literal["short", "standard", "detailed"] | None = None

    @model_serializer(mode="wrap")
    def omit_unset_preferences(self, serializer: SerializerFunctionWrapHandler) -> dict:
        """Keep partial preferences sparse in API responses.

        This is intentionally scoped to this nested model: response fields
        such as AgentProfileOut.status_reason remain present when null.
        """
        return {key: value for key, value in serializer(self).items() if value is not None}


class AgentProfileUpdate(BaseModel):
    """What an employee may change on their own agent - nothing else."""

    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    work_context: str | None = Field(default=None, max_length=4000)
    preferences: AgentPreferences | None = None

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value):
        if value is None:
            return value
        value = _no_control_characters(value.strip(), allow_newlines=False)
        if not value:
            raise ValueError("Le nom de l'agent ne peut pas être vide.")
        return value

    @field_validator("work_context")
    @classmethod
    def clean_work_context(cls, value):
        return None if value is None else _no_control_characters(value.strip(), allow_newlines=True)

    @model_validator(mode="after")
    def at_least_one_explicit_value(self):
        sent = self.model_fields_set
        if not sent:
            raise ValueError("Aucune modification fournie.")
        if any(getattr(self, name) is None for name in sent):
            raise ValueError("Une valeur nulle n'est pas acceptée.")
        return self


class AgentProfileOut(BaseModel):
    id: uuid.UUID
    display_name: str
    work_context: str
    preferences: AgentPreferences
    learning_mode: str
    status: str
    status_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class SkillOut(BaseModel):
    id: str
    name: str
    description: str
    version: str
    category: str
    sensitivity: str


class UnavailableSkillOut(BaseModel):
    id: str
    name: str
    # permissions | policy | catalogue | agent_suspended
    reason: str


class AgentSkillsOut(BaseModel):
    agent_status: str
    skills: list[SkillOut]
    unavailable: list[UnavailableSkillOut]
