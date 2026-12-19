"""Initial schema

Revision ID: 2cdd6b2e365b
Revises: none
Create Date: 2026-12-19 13:52:10.261949
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = '2cdd6b2e365b'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not _has_table("articles"):
        op.create_table(
            "articles",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("slug", sa.String(80), nullable=False),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("description", sa.String(300), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("published_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_table("contact_messages"):
        op.create_table(
            "contact_messages",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("email", sa.String(254), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("emailed", sa.Boolean(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_table("faqs"):
        op.create_table(
            "faqs",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("question", sa.String(300), nullable=False),
            sa.Column("answer", sa.Text(), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.Column("published", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_table("payments"):
        op.create_table(
            "payments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("public_id", sa.String(32), nullable=False),
            sa.Column("phone_masked", sa.String(20), nullable=False),
            sa.Column("amount", sa.Integer(), nullable=False),
            sa.Column("reason", sa.String(80), nullable=True),
            sa.Column("source", sa.String(10), server_default="site", nullable=False),
            sa.Column("status", sa.String(12), nullable=False),
            sa.Column("gateway_ref", sa.String(100), nullable=True),
            sa.Column("receipt", sa.String(40), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_table("projects"):
        op.create_table(
            "projects",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("slug", sa.String(80), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("tag", sa.String(80), nullable=False),
            sa.Column("status_label", sa.String(60), nullable=False),
            sa.Column("summary", sa.String(300), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("icon", sa.String(20), nullable=False),
            sa.Column("link_url", sa.String(300), nullable=True),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("published_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_table("site_pages"):
        op.create_table(
            "site_pages",
            sa.Column("path", sa.String(120), nullable=False),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("description", sa.String(300), nullable=False),
            sa.Column("h1", sa.String(200), nullable=False),
            sa.Column("lead", sa.String(400), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("faq", sa.Text(), nullable=False),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("path"),
        )
    if not _has_table("site_settings"):
        op.create_table(
            "site_settings",
            sa.Column("key", sa.String(50), nullable=False),
            sa.Column("value", sa.String(200), nullable=False),
            sa.PrimaryKeyConstraint("key"),
        )
    if not _has_table("reviews"):
        op.create_table(
            "reviews",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("payment_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(60), nullable=True),
            sa.Column("rating", sa.Integer(), nullable=False),
            sa.Column("text", sa.Text(), nullable=True),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("approved_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["payment_id"], ["payments.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("payment_id"),
        )

    if _has_table("payments"):
        if not _has_column("payments", "reason"):
            op.add_column("payments", sa.Column("reason", sa.String(80), nullable=True))
        if not _has_column("payments", "source"):
            op.add_column(
                "payments",
                sa.Column(
                    "source",
                    sa.String(10),
                    server_default="site",
                    nullable=False,
                ),
            )

    for table, columns in _REQUIRED_COLUMNS.items():
        if not context.is_offline_mode():
            missing = columns - _column_names(table)
            if missing:
                raise RuntimeError(
                    f"Cannot adopt {table}: missing columns {', '.join(sorted(missing))}; "
                    "create a dedicated migration for this schema."
                )

    for index, table, column, unique in _INDEXES:
        if not _has_index(table, index):
            op.create_index(index, table, [column], unique=unique)


def downgrade() -> None:
    raise NotImplementedError(
        "The initial migration can adopt pre-existing databases; downgrading could delete data."
    )


_REQUIRED_COLUMNS = {
    "articles": {
        "id", "slug", "title", "description", "body", "status",
        "created_at", "updated_at", "published_at",
    },
    "contact_messages": {"id", "name", "email", "message", "created_at", "emailed"},
    "faqs": {"id", "question", "answer", "position", "published", "created_at"},
    "payments": {
        "id", "public_id", "phone_masked", "amount", "reason", "source", "status",
        "gateway_ref", "receipt", "created_at", "completed_at",
    },
    "projects": {
        "id", "slug", "name", "tag", "status_label", "summary", "body", "icon",
        "link_url", "status", "created_at", "updated_at", "published_at",
    },
    "site_pages": {
        "path", "title", "description", "h1", "lead", "body", "faq", "status", "updated_at",
    },
    "site_settings": {"key", "value"},
    "reviews": {
        "id", "payment_id", "name", "rating", "text", "status", "created_at", "approved_at",
    },
}

_INDEXES = (
    ("ix_articles_slug", "articles", "slug", True),
    ("ix_articles_status", "articles", "status", False),
    ("ix_faqs_position", "faqs", "position", False),
    ("ix_payments_gateway_ref", "payments", "gateway_ref", False),
    ("ix_payments_public_id", "payments", "public_id", True),
    ("ix_payments_status", "payments", "status", False),
    ("ix_projects_slug", "projects", "slug", True),
    ("ix_projects_status", "projects", "status", False),
    ("ix_reviews_status", "reviews", "status", False),
)


def _has_table(table: str) -> bool:
    return not context.is_offline_mode() and sa.inspect(op.get_bind()).has_table(table)


def _column_names(table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def _has_column(table: str, column: str) -> bool:
    return not context.is_offline_mode() and column in _column_names(table)


def _has_index(table: str, index: str) -> bool:
    if context.is_offline_mode():
        return False
    names = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}
    return index in names
