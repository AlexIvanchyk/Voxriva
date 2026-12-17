"""Dashboard email defaults, invitation grants and encrypted delivery queue."""

import sqlalchemy as sa
from alembic import op

revision = "0015_dashboard_mail"
down_revision = "0014_email_layouts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_defaults",
        sa.Column("scope", sa.String(36), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            unique=True,
        ),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column(
            "test_provider_id", sa.Uuid(), sa.ForeignKey("provider_revisions.id")
        ),
        sa.Column(
            "invitation_provider_id", sa.Uuid(), sa.ForeignKey("provider_revisions.id")
        ),
        sa.Column(
            "template_version_id", sa.Uuid(), sa.ForeignKey("template_versions.id")
        ),
        sa.Column("locale", sa.String(35)),
    )
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, index=True),
        sa.Column(
            "inviter_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("grant_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("selection", sa.JSON(), nullable=False),
    )
    op.create_table(
        "invitation_grants",
        sa.Column(
            "invitation_id",
            sa.Uuid(),
            sa.ForeignKey("invitations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("role", sa.String(24), nullable=False),
    )
    op.create_table(
        "invitation_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "invitation_id",
            sa.Uuid(),
            sa.ForeignKey("invitations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column(
            "provider_revision_id",
            sa.Uuid(),
            sa.ForeignKey("provider_revisions.id"),
            nullable=False,
        ),
        sa.Column(
            "template_version_id", sa.Uuid(), sa.ForeignKey("template_versions.id")
        ),
        sa.Column("status", sa.String(24), nullable=False, index=True),
        sa.Column("encrypted_payload", sa.String()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("invitation_id", "generation"),
    )


def downgrade() -> None:
    op.drop_table("invitation_deliveries")
    op.drop_table("invitation_grants")
    op.drop_table("invitations")
    op.drop_table("email_defaults")
