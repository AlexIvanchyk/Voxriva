from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.infrastructure.database import Base, utcnow


class EmailDefaults(Base):
    __tablename__ = "email_defaults"
    scope: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), unique=True
    )
    generation: Mapped[int]
    test_provider_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("provider_revisions.id")
    )
    invitation_provider_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("provider_revisions.id")
    )
    template_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("template_versions.id")
    )
    locale: Mapped[str | None] = mapped_column(String(35))


class InvitationDelivery(Base):
    __tablename__ = "invitation_deliveries"
    __table_args__ = (UniqueConstraint("invitation_id", "generation"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    invitation_id: Mapped[UUID] = mapped_column(
        ForeignKey("invitations.id", ondelete="CASCADE")
    )
    generation: Mapped[int]
    provider_revision_id: Mapped[UUID] = mapped_column(
        ForeignKey("provider_revisions.id")
    )
    template_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("template_versions.id")
    )
    status: Mapped[str] = mapped_column(String(24), index=True)
    encrypted_payload: Mapped[str | None]
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
