"""Migration Assurance tables: inventory, dependencies, backups, validations, rollback.

Revision ID: b7e3f1c9a2d4
Revises: 94f0ac658d5c
Create Date: 2026-12-29

Enum-like columns are VARCHAR here, matching the models' ``native_enum=False`` enums, so
the same migration works on SQLite and PostgreSQL and ``alembic check`` sees no drift.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b7e3f1c9a2d4"
down_revision = "94f0ac658d5c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "infra_resources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("migration_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("resource_type", sa.String(length=30), nullable=False),
        sa.Column("environment", sa.String(length=20), nullable=False),
        sa.Column("side", sa.String(length=10), nullable=False),
        sa.Column("os_name", sa.String(length=100), nullable=True),
        sa.Column("cpu_cores", sa.Integer(), nullable=True),
        sa.Column("ram_gb", sa.Float(), nullable=True),
        sa.Column("storage_gb", sa.Float(), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("location", sa.String(length=120), nullable=True),
        sa.Column("encryption_at_rest", sa.Boolean(), nullable=True),
        sa.Column("network_verified", sa.Boolean(), nullable=True),
        sa.Column("health_status", sa.String(length=20), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "project_id", "side", "name", name="uq_infra_resources_project_side_name"
        ),
    )
    op.create_index("ix_infra_resources_project_id", "infra_resources", ["project_id"])
    op.create_index(
        "ix_infra_resources_project_type", "infra_resources", ["project_id", "resource_type"]
    )

    op.create_table(
        "infra_dependencies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("migration_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            sa.Integer(),
            sa.ForeignKey("infra_resources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_id",
            sa.Integer(),
            sa.ForeignKey("infra_resources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("dependency_type", sa.String(length=30), nullable=False, server_default="network"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source_id", "target_id", name="uq_infra_dependencies_source_target"),
    )
    op.create_index("ix_infra_dependencies_project", "infra_dependencies", ["project_id"])
    op.create_index("ix_infra_dependencies_source_id", "infra_dependencies", ["source_id"])
    op.create_index("ix_infra_dependencies_target_id", "infra_dependencies", ["target_id"])

    op.create_table(
        "migration_backups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("migration_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "resource_id",
            sa.Integer(),
            sa.ForeignKey("infra_resources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("backup_name", sa.String(length=150), nullable=False),
        sa.Column("backup_type", sa.String(length=20), nullable=False, server_default="full"),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
        sa.Column("taken_at", sa.DateTime(), nullable=True),
        sa.Column("verified_at", sa.DateTime(), nullable=True),
        sa.Column("restore_tested", sa.Boolean(), nullable=False),
        sa.Column("restore_tested_at", sa.DateTime(), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_migration_backups_project_id", "migration_backups", ["project_id"])
    op.create_index("ix_migration_backups_resource_id", "migration_backups", ["resource_id"])
    op.create_index(
        "ix_migration_backups_project_resource", "migration_backups", ["project_id", "resource_id"]
    )

    op.create_table(
        "cutover_validations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("migration_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("phase", sa.String(length=20), nullable=False),
        sa.Column("outcome", sa.String(length=30), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_cutover_validations_project_phase",
        "cutover_validations",
        ["project_id", "phase", "created_at"],
    )

    op.create_table(
        "rollback_assessments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("migration_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_rollback_assessments_project", "rollback_assessments", ["project_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_rollback_assessments_project", table_name="rollback_assessments")
    op.drop_table("rollback_assessments")
    op.drop_index("ix_cutover_validations_project_phase", table_name="cutover_validations")
    op.drop_table("cutover_validations")
    op.drop_index("ix_migration_backups_project_resource", table_name="migration_backups")
    op.drop_index("ix_migration_backups_resource_id", table_name="migration_backups")
    op.drop_index("ix_migration_backups_project_id", table_name="migration_backups")
    op.drop_table("migration_backups")
    op.drop_index("ix_infra_dependencies_target_id", table_name="infra_dependencies")
    op.drop_index("ix_infra_dependencies_source_id", table_name="infra_dependencies")
    op.drop_index("ix_infra_dependencies_project", table_name="infra_dependencies")
    op.drop_table("infra_dependencies")
    op.drop_index("ix_infra_resources_project_type", table_name="infra_resources")
    op.drop_index("ix_infra_resources_project_id", table_name="infra_resources")
    op.drop_table("infra_resources")
