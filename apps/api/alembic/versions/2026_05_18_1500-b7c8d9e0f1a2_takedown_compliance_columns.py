"""Extend takedowns table with public-submission + auto-flag columns.

Phase 11.1 introduces both a public takedown submission flow and an
auto-flagger for license-violation risks. The existing table covered
the operator-typed-it-in case (Phase 7.3) but not the structured
fields the public form requires. This migration adds those columns
without breaking the legacy ones:

    * requester_email, requester_name    — submission contact info
    * reason_code                         — closed enum value
    * details                             — long-form explanation
    * evidence_url                        — link the submitter provides
    * resolved_by                         — operator who closed it

Two new indexes (status, reason_code) — both columns drive the
``/v1/admin/takedowns`` filter UI.

Revision ID: b7c8d9e0f1a2
Revises: a6b7c8d9e0f1
Create Date: 2026-05-18 15:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c8d9e0f1a2"
down_revision: str | None = "a6b7c8d9e0f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "takedowns",
        sa.Column("requester_email", sa.String(255), nullable=True),
    )
    op.add_column(
        "takedowns",
        sa.Column("requester_name", sa.String(255), nullable=True),
    )
    op.add_column(
        "takedowns",
        sa.Column("reason_code", sa.String(64), nullable=True),
    )
    op.add_column(
        "takedowns",
        sa.Column("details", sa.Text(), nullable=True),
    )
    op.add_column(
        "takedowns",
        sa.Column("evidence_url", sa.Text(), nullable=True),
    )
    op.add_column(
        "takedowns",
        sa.Column("resolved_by", sa.String(255), nullable=True),
    )
    op.create_index("ix_takedowns_status", "takedowns", ["status"])
    op.create_index("ix_takedowns_reason_code", "takedowns", ["reason_code"])


def downgrade() -> None:
    op.drop_index("ix_takedowns_reason_code", table_name="takedowns")
    op.drop_index("ix_takedowns_status", table_name="takedowns")
    op.drop_column("takedowns", "resolved_by")
    op.drop_column("takedowns", "evidence_url")
    op.drop_column("takedowns", "details")
    op.drop_column("takedowns", "reason_code")
    op.drop_column("takedowns", "requester_name")
    op.drop_column("takedowns", "requester_email")
