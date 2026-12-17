"""Initial RosterFlow normalized relational schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "pods",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    op.create_index("ix_pods_code", "pods", ["code"], unique=True)

    op.create_table(
        "employees",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("employee_code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=160), nullable=False),
        sa.Column("pod_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("employee_type", sa.String(length=24), nullable=False),
        sa.Column("shift_type", sa.String(length=24), nullable=False),
        sa.Column("max_brands_per_day", sa.Integer(), nullable=False),
        sa.Column("max_daily_workload_units", sa.Integer(), nullable=False),
        sa.Column("max_consecutive_days", sa.Integer(), nullable=True),
        sa.Column("weekly_off_count", sa.Integer(), nullable=True),
        sa.Column("fixed_off_day", sa.Integer(), nullable=True),
        sa.Column("preferred_off_days", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("max_brands_per_day >= 1", name="ck_emp_max_brands"),
        sa.CheckConstraint("max_daily_workload_units >= 1", name="ck_emp_max_units"),
        sa.CheckConstraint("max_consecutive_days IS NULL OR max_consecutive_days >= 1", name="ck_emp_max_consec"),
        sa.CheckConstraint(
            "weekly_off_count IS NULL OR (weekly_off_count >= 0 AND weekly_off_count <= 3)",
            name="ck_emp_weekly_off",
        ),
        sa.CheckConstraint("fixed_off_day IS NULL OR (fixed_off_day >= 0 AND fixed_off_day <= 6)", name="ck_emp_fixed_off"),
        sa.ForeignKeyConstraint(["pod_id"], ["pods.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
        sa.UniqueConstraint("employee_code"),
    )
    op.create_index("ix_employees_employee_code", "employees", ["employee_code"], unique=True)
    op.create_index("ix_employees_pod_id", "employees", ["pod_id"], unique=False)

    op.create_table(
        "pod_leads",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("pod_id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"]),
        sa.ForeignKeyConstraint(["pod_id"], ["pods.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pod_id"),
    )
    op.create_index("ix_pod_leads_employee_id", "pod_leads", ["employee_id"], unique=False)
    op.create_index("ix_pod_leads_pod_id", "pod_leads", ["pod_id"], unique=True)

    op.create_table(
        "brands",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=140), nullable=False),
        sa.Column("pod_id", sa.Integer(), nullable=False),
        sa.Column("tier", sa.String(length=24), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["pod_id"], ["pods.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    op.create_index("ix_brands_code", "brands", ["code"], unique=True)
    op.create_index("ix_brands_pod_id", "brands", ["pod_id"], unique=False)

    op.create_table(
        "processes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("default_workload_units", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.CheckConstraint("default_workload_units >= 1", name="ck_proc_default_units"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    op.create_index("ix_processes_code", "processes", ["code"], unique=True)

    op.create_table(
        "brand_process_configs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("process_id", sa.Integer(), nullable=False),
        sa.Column("calendar_type", sa.String(length=36), nullable=False),
        sa.Column("active_weekdays", sa.JSON(), nullable=False),
        sa.Column("min_coverage_default", sa.Integer(), nullable=False),
        sa.Column("required_shift_type", sa.String(length=24), nullable=False),
        sa.Column("workload_units", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("min_coverage_default >= 0", name="ck_bpc_min_cov"),
        sa.CheckConstraint("workload_units >= 1", name="ck_bpc_units"),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"]),
        sa.ForeignKeyConstraint(["process_id"], ["processes.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("brand_id", "process_id", name="uq_brand_process_config"),
    )
    op.create_index("ix_brand_process_configs_brand_id", "brand_process_configs", ["brand_id"], unique=False)
    op.create_index("ix_brand_process_configs_process_id", "brand_process_configs", ["process_id"], unique=False)

    op.create_table(
        "employee_allocations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("brand_process_config_id", sa.Integer(), nullable=False),
        sa.Column("allocation_role", sa.String(length=24), nullable=False),
        sa.Column("priority_rank", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("priority_rank >= 1", name="ck_emp_alloc_priority"),
        sa.ForeignKeyConstraint(["brand_process_config_id"], ["brand_process_configs.id"]),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("employee_id", "brand_process_config_id", name="uq_emp_bp_config"),
    )
    op.create_index("ix_employee_allocations_brand_process_config_id", "employee_allocations", ["brand_process_config_id"], unique=False)
    op.create_index("ix_employee_allocations_employee_id", "employee_allocations", ["employee_id"], unique=False)

    op.create_table(
        "coverage_overrides",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("brand_process_config_id", sa.Integer(), nullable=False),
        sa.Column("override_date", sa.Date(), nullable=False),
        sa.Column("min_coverage", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=240), nullable=True),
        sa.CheckConstraint("min_coverage >= 0", name="ck_cov_override_min"),
        sa.ForeignKeyConstraint(["brand_process_config_id"], ["brand_process_configs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "brand_process_config_id", "override_date", name="uq_ws_config_override_date"),
    )
    op.create_index("ix_coverage_overrides_brand_process_config_id", "coverage_overrides", ["brand_process_config_id"], unique=False)
    op.create_index("ix_coverage_overrides_override_date", "coverage_overrides", ["override_date"], unique=False)
    op.create_index("ix_coverage_overrides_workspace_id", "coverage_overrides", ["workspace_id"], unique=False)

    op.create_table(
        "public_holidays",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("holiday_date", sa.Date(), nullable=False),
        sa.Column("name", sa.String(length=140), nullable=False),
        sa.Column("region", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "holiday_date", name="uq_ws_holiday_date"),
    )
    op.create_index("ix_public_holidays_holiday_date", "public_holidays", ["holiday_date"], unique=False)
    op.create_index("ix_public_holidays_workspace_id", "public_holidays", ["workspace_id"], unique=False)

    op.create_table(
        "weekly_off_rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("pod_id", sa.Integer(), nullable=True),
        sa.Column("min_offs_per_week", sa.Integer(), nullable=False),
        sa.Column("max_consecutive_working_days", sa.Integer(), nullable=False),
        sa.Column("max_working_days_per_week", sa.Integer(), nullable=False),
        sa.Column("enforce_fixed_off", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.CheckConstraint("min_offs_per_week >= 0 AND min_offs_per_week <= 3", name="ck_wor_min_offs"),
        sa.CheckConstraint("max_consecutive_working_days >= 1", name="ck_wor_max_consec"),
        sa.CheckConstraint("max_working_days_per_week >= 1 AND max_working_days_per_week <= 7", name="ck_wor_max_wk"),
        sa.ForeignKeyConstraint(["pod_id"], ["pods.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_weekly_off_rules_pod_id", "weekly_off_rules", ["pod_id"], unique=False)

    op.create_table(
        "employee_absences",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("absence_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("end_date >= start_date", name="ck_absence_dates"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_employee_absences_employee_id", "employee_absences", ["employee_id"], unique=False)
    op.create_index("ix_employee_absences_end_date", "employee_absences", ["end_date"], unique=False)
    op.create_index("ix_employee_absences_start_date", "employee_absences", ["start_date"], unique=False)
    op.create_index("ix_employee_absences_workspace_id", "employee_absences", ["workspace_id"], unique=False)

    op.create_table(
        "rosters",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=140), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("parent_roster_id", sa.Integer(), nullable=True),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("summary_metrics", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("revision_number >= 1", name="ck_roster_revision"),
        sa.ForeignKeyConstraint(["parent_roster_id"], ["rosters.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "month", "revision_number", name="uq_ws_roster_month_revision"),
    )
    op.create_index("ix_rosters_month", "rosters", ["month"], unique=False)
    op.create_index("ix_rosters_status", "rosters", ["status"], unique=False)
    op.create_index("ix_rosters_workspace_id", "rosters", ["workspace_id"], unique=False)

    op.create_table(
        "scheduling_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("roster_id", sa.Integer(), nullable=False),
        sa.Column("run_type", sa.String(length=32), nullable=False),
        sa.Column("solver_status", sa.String(length=32), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("objective_value", sa.Float(), nullable=True),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["roster_id"], ["rosters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_scheduling_runs_roster_id", "scheduling_runs", ["roster_id"], unique=False)

    op.create_table(
        "roster_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("roster_id", sa.Integer(), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("daily_status", sa.String(length=32), nullable=False),
        sa.Column("total_workload_units", sa.Integer(), nullable=False),
        sa.Column("is_locked", sa.Boolean(), nullable=False),
        sa.Column("is_manual_override", sa.Boolean(), nullable=False),
        sa.Column("override_note", sa.String(length=240), nullable=True),
        sa.Column("version_id", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("total_workload_units >= 0", name="ck_entry_units"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"]),
        sa.ForeignKeyConstraint(["roster_id"], ["rosters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("roster_id", "work_date", "employee_id", name="uq_roster_date_employee"),
    )
    op.create_index("ix_roster_entries_employee_id", "roster_entries", ["employee_id"], unique=False)
    op.create_index("ix_roster_entries_roster_id", "roster_entries", ["roster_id"], unique=False)
    op.create_index("ix_roster_entries_work_date", "roster_entries", ["work_date"], unique=False)

    op.create_table(
        "roster_allocations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("roster_entry_id", sa.Integer(), nullable=False),
        sa.Column("brand_process_config_id", sa.Integer(), nullable=False),
        sa.Column("allocation_source", sa.String(length=24), nullable=False),
        sa.Column("workload_units", sa.Integer(), nullable=False),
        sa.CheckConstraint("workload_units >= 1", name="ck_alloc_units"),
        sa.ForeignKeyConstraint(["brand_process_config_id"], ["brand_process_configs.id"]),
        sa.ForeignKeyConstraint(["roster_entry_id"], ["roster_entries.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("roster_entry_id", "brand_process_config_id", name="uq_entry_bp_config"),
    )
    op.create_index("ix_roster_allocations_brand_process_config_id", "roster_allocations", ["brand_process_config_id"], unique=False)
    op.create_index("ix_roster_allocations_roster_entry_id", "roster_allocations", ["roster_entry_id"], unique=False)

    op.create_table(
        "manual_assignment_locks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("roster_id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("lock_date", sa.Date(), nullable=False),
        sa.Column("locked_status", sa.String(length=32), nullable=False),
        sa.Column("locked_brand_process_pairs", sa.JSON(), nullable=False),
        sa.Column("reason", sa.String(length=240), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"]),
        sa.ForeignKeyConstraint(["roster_id"], ["rosters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("roster_id", "employee_id", "lock_date", name="uq_manual_lock"),
    )
    op.create_index("ix_manual_assignment_locks_employee_id", "manual_assignment_locks", ["employee_id"], unique=False)
    op.create_index("ix_manual_assignment_locks_lock_date", "manual_assignment_locks", ["lock_date"], unique=False)
    op.create_index("ix_manual_assignment_locks_roster_id", "manual_assignment_locks", ["roster_id"], unique=False)
    op.create_index("ix_manual_assignment_locks_workspace_id", "manual_assignment_locks", ["workspace_id"], unique=False)

    op.create_table(
        "roster_conflicts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("roster_id", sa.Integer(), nullable=False),
        sa.Column("conflict_date", sa.Date(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("conflict_type", sa.String(length=48), nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=True),
        sa.Column("process_id", sa.Integer(), nullable=True),
        sa.Column("employee_id", sa.Integer(), nullable=True),
        sa.Column("expected_staffing", sa.Integer(), nullable=True),
        sa.Column("actual_staffing", sa.Integer(), nullable=True),
        sa.Column("shortage", sa.Integer(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("recommended_actions", sa.JSON(), nullable=False),
        sa.Column("is_resolved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"]),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"]),
        sa.ForeignKeyConstraint(["process_id"], ["processes.id"]),
        sa.ForeignKeyConstraint(["roster_id"], ["rosters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_roster_conflicts_brand_id", "roster_conflicts", ["brand_id"], unique=False)
    op.create_index("ix_roster_conflicts_conflict_date", "roster_conflicts", ["conflict_date"], unique=False)
    op.create_index("ix_roster_conflicts_conflict_type", "roster_conflicts", ["conflict_type"], unique=False)
    op.create_index("ix_roster_conflicts_employee_id", "roster_conflicts", ["employee_id"], unique=False)
    op.create_index("ix_roster_conflicts_is_resolved", "roster_conflicts", ["is_resolved"], unique=False)
    op.create_index("ix_roster_conflicts_process_id", "roster_conflicts", ["process_id"], unique=False)
    op.create_index("ix_roster_conflicts_roster_id", "roster_conflicts", ["roster_id"], unique=False)
    op.create_index("ix_roster_conflicts_severity", "roster_conflicts", ["severity"], unique=False)

    op.create_table(
        "roster_audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("roster_id", sa.Integer(), nullable=True),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("entity_type", sa.String(length=48), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["roster_id"], ["rosters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_roster_audit_logs_action_type", "roster_audit_logs", ["action_type"], unique=False)
    op.create_index("ix_roster_audit_logs_roster_id", "roster_audit_logs", ["roster_id"], unique=False)
    op.create_index("ix_roster_audit_logs_workspace_id", "roster_audit_logs", ["workspace_id"], unique=False)


def downgrade() -> None:
    op.drop_table("roster_audit_logs")
    op.drop_table("roster_conflicts")
    op.drop_table("manual_assignment_locks")
    op.drop_table("roster_allocations")
    op.drop_table("roster_entries")
    op.drop_table("scheduling_runs")
    op.drop_table("rosters")
    op.drop_table("employee_absences")
    op.drop_table("weekly_off_rules")
    op.drop_table("public_holidays")
    op.drop_table("coverage_overrides")
    op.drop_table("employee_allocations")
    op.drop_table("brand_process_configs")
    op.drop_table("processes")
    op.drop_table("brands")
    op.drop_table("pod_leads")
    op.drop_table("employees")
    op.drop_table("pods")
