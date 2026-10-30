"""Per-mailbox grants evaluated by the email resource policy."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class EmailAccessGrant(Base):
    __tablename__ = "email_access_grants"
    __table_args__ = (Index("ix_email_access_grants_account", "connection_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("email_connections.id", ondelete="CASCADE"), nullable=False)
    principal_type: Mapped[str] = mapped_column(String(8), nullable=False)  # role | user
    principal: Mapped[str] = mapped_column(String(64), nullable=False)
    permissions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    granted_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EmailAccountSharing(Base):
    __tablename__ = "email_account_sharing"

    connection_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("email_connections.id", ondelete="CASCADE"), primary_key=True)
    owner_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    organization_managed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    organization_managed_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    organization_managed_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    organization_managed_confirmation_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    organization_managed_confirmation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class EmailAccessSuspension(Base):
    """Durable deny marker for a delegated access change awaiting finalization.

    A row is created and committed before attempting the normal permission and
    audit transaction. Its presence denies delegated access. Only the
    successful finalization transaction removes it; there is no delete API.
    """

    __tablename__ = "email_access_suspensions"
    __table_args__ = (
        Index("ix_email_access_suspensions_account", "connection_id"),
        CheckConstraint(
            "operation IN ('GRANT_REVOKE', 'OWNER_CONSENT_REVOKE', 'ORG_SHARING_REVOKE')",
            name="ck_email_access_suspensions_operation",
        ),
        CheckConstraint(
            "(operation = 'GRANT_REVOKE' AND grant_id IS NOT NULL AND principal_type IS NOT NULL AND principal IS NOT NULL) "
            "OR (operation <> 'GRANT_REVOKE' AND grant_id IS NULL AND principal_type IS NULL AND principal IS NULL)",
            name="ck_email_access_suspensions_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("email_connections.id", ondelete="CASCADE"), nullable=False
    )
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    grant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    principal_type: Mapped[str | None] = mapped_column(String(8), nullable=True)
    principal: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
