"""Which model an agent turn may use (B6).

The local Qwen served by the existing llama-server is the only model this
version runs. A cloud model is a policy decision, not a frontend option:

- off unless the server is configured for it (AGENT_CLOUD_MODEL_ENABLED,
  read from the backend settings only - no API route changes it);
- even then, only for data classifications the administrator listed
  (AGENT_CLOUD_ALLOWED_CLASSIFICATIONS); "confidential" and "secret" never;
- never a fallback: when the local model is unavailable the turn fails with
  the usual "model unavailable" message - it does not go to the cloud.

No cloud client exists in this version: a request the policy would allow
is still refused with CloudModelUnavailable, so enabling the flag alone
can never send data outside.
"""
from dataclasses import dataclass

from app.core.config import get_settings

LOCAL = "local"
NEVER_CLOUD = frozenset({"confidential", "secret"})


class CloudModelUnavailable(Exception):
    """A cloud model was asked for; this version has none to use."""


@dataclass(frozen=True)
class ModelChoice:
    kind: str  # "local"
    name: str


def cloud_allowed(classification: str) -> bool:
    settings = get_settings()
    if not getattr(settings, "agent_cloud_model_enabled", False):
        return False
    allowed = {c.strip().lower() for c in str(getattr(settings, "agent_cloud_allowed_classifications", "")).split(",")
               if c.strip()}
    level = (classification or "").lower()
    return level not in NEVER_CLOUD and level in allowed


def select_model(classification: str, *, want_cloud: bool = False) -> ModelChoice:
    """The local model, always. `want_cloud` is refused unless the server
    policy allows this classification - and even then no cloud client
    exists, so it is refused explicitly rather than silently degraded."""
    if want_cloud:
        if not cloud_allowed(classification):
            raise CloudModelUnavailable("cloud model not allowed for this data")
        raise CloudModelUnavailable("no cloud model is configured in this version")
    settings = get_settings()
    return ModelChoice(LOCAL, settings.llm_model_name)
