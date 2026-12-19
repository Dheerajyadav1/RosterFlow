from dataclasses import dataclass
from typing import Dict, Optional

from app.scheduling.types import EmployeeSpec, WeeklyOffPolicySpec


@dataclass(frozen=True)
class ResolvedEmployeePolicy:
    weekly_off_count: int
    max_consecutive_working_days: int
    max_working_days_per_week: int
    enforce_fixed_off: bool


def resolve_employee_policy(
    emp: EmployeeSpec,
    pod_rules: Dict[int, WeeklyOffPolicySpec],
    company_default: Optional[WeeklyOffPolicySpec],
) -> ResolvedEmployeePolicy:
    """
    Deterministic scheduling-rule precedence:
      Employee override > Pod configuration > Company default.
    Shared by both RosterSolverService and IndependentValidatorService.
    """
    pod_rule = pod_rules.get(emp.pod_id)

    base_wo = (
        pod_rule.min_offs_per_week
        if pod_rule is not None
        else (company_default.min_offs_per_week if company_default is not None else 1)
    )
    base_consec = (
        pod_rule.max_consecutive_working_days
        if pod_rule is not None
        else (company_default.max_consecutive_working_days if company_default is not None else 6)
    )
    base_max_wk = (
        pod_rule.max_working_days_per_week
        if pod_rule is not None
        else (company_default.max_working_days_per_week if company_default is not None else 6)
    )
    enforce_fixed = (
        pod_rule.enforce_fixed_off
        if pod_rule is not None
        else (company_default.enforce_fixed_off if company_default is not None else True)
    )

    eff_wo = emp.weekly_off_count if emp.weekly_off_count is not None else base_wo
    eff_consec = emp.max_consecutive_days if emp.max_consecutive_days is not None else base_consec
    eff_max_wk = max(0, 7 - eff_wo) if emp.weekly_off_count is not None else min(base_max_wk, max(0, 7 - eff_wo))

    return ResolvedEmployeePolicy(
        weekly_off_count=eff_wo,
        max_consecutive_working_days=eff_consec,
        max_working_days_per_week=eff_max_wk,
        enforce_fixed_off=enforce_fixed,
    )
