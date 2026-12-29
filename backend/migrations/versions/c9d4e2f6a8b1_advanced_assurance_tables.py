"""Advanced assurance tables: metrics, alerts, incidents, DR test runs, security assessments.

Revision ID: c9d4e2f6a8b1
Revises: b7e3f1c9a2d4
Create Date: 2026-12-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c9d4e2f6a8b1"
down_revision = "b7e3f1c9a2d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "resource_metrics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource_id", sa.Integer(), sa.ForeignKey("infra_resources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("metric", sa.String(length=30), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("sampled_at", sa.DateTime(), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_resource_metrics_resource_id", "resource_metrics", ["resource_id"])
    op.create_index("ix_resource_metrics_lookup", "resource_metrics", ["project_id", "resource_id", "metric", "sampled_at"])

    op.create_table(
        "incidents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("priority_score", sa.Float(), nullable=False),
        sa.Column("business_impact", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("alert_count", sa.Integer(), nullable=False),
        sa.Column("unique_alert_count", sa.Integer(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_incidents_project", "incidents", ["project_id", "status"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("resource_id", sa.Integer(), sa.ForeignKey("infra_resources.id", ondelete="SET NULL"), nullable=True),
        sa.Column("alert_type", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_duplicate", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_alerts_resource_id", "alerts", ["resource_id"])
    op.create_index("ix_alerts_incident_id", "alerts", ["incident_id"])
    op.create_index("ix_alerts_project_time", "alerts", ["project_id", "occurred_at"])

    op.create_table(
        "dr_test_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("failure_resource_id", sa.Integer(), sa.ForeignKey("infra_resources.id", ondelete="SET NULL"), nullable=True),
        sa.Column("failure_resource_name", sa.String(length=150), nullable=True),
        sa.Column("rto_target_minutes", sa.Float(), nullable=False),
        sa.Column("rpo_target_minutes", sa.Float(), nullable=False),
        sa.Column("measured_rto_minutes", sa.Float(), nullable=False),
        sa.Column("measured_rpo_minutes", sa.Float(), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("checks", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_dr_test_runs_project", "dr_test_runs", ["project_id", "created_at"])

    op.create_table(
        "security_assessments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("findings", sa.JSON(), nullable=False),
        sa.Column("control_summary", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_security_assessments_project", "security_assessments", ["project_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_security_assessments_project", table_name="security_assessments")
    op.drop_table("security_assessments")
    op.drop_index("ix_dr_test_runs_project", table_name="dr_test_runs")
    op.drop_table("dr_test_runs")
    op.drop_index("ix_alerts_project_time", table_name="alerts")
    op.drop_index("ix_alerts_incident_id", table_name="alerts")
    op.drop_index("ix_alerts_resource_id", table_name="alerts")
    op.drop_table("alerts")
    op.drop_index("ix_incidents_project", table_name="incidents")
    op.drop_table("incidents")
    op.drop_index("ix_resource_metrics_lookup", table_name="resource_metrics")
    op.drop_index("ix_resource_metrics_resource_id", table_name="resource_metrics")
    op.drop_table("resource_metrics")
