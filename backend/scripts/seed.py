import logging
from datetime import date
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.org import Brand, Employee, EmployeeAllocation, Pod, PodLead, Process
from app.models.roster import Roster
from app.models.rules import (
    BrandProcessConfig,
    CoverageOverride,
    EmployeeAbsence,
    PublicHoliday,
    WeeklyOffRule,
)
from app.scheduling.types import BaselineEntrySpec
from app.services.roster_service import generate_roster, log_audit, validate_roster

logger = logging.getLogger(__name__)


def ensure_demo_overrides(db: Session, workspace_id: str) -> set[date]:
    cfg = BrandProcessConfig
    urban_cs_cfg = db.scalar(
        select(cfg).join(Brand, Brand.id == cfg.brand_id).join(Process, Process.id == cfg.process_id)
        .where(Brand.code == "URBAN", Process.code == "CS", cfg.is_active)
    )
    if urban_cs_cfg is None:
        return set()
    existing = set(db.scalars(select(CoverageOverride.override_date).where(
        CoverageOverride.workspace_id == workspace_id,
        CoverageOverride.brand_process_config_id == urban_cs_cfg.id,
    )))
    added = set()
    for ov_date in (date(2027, 1, 15), date(2027, 1, 16)):
        if ov_date in existing:
            continue
        added.add(ov_date)
        db.add(
            CoverageOverride(
                workspace_id=workspace_id,
                brand_process_config_id=urban_cs_cfg.id,
                override_date=ov_date,
                min_coverage=3,
                reason="Mid-month D2C End-of-Season Flash Sale Peak",
            )
        )

    db.flush()
    return added


def _seed_calendar(db: Session, emp_map: Dict[str, Employee]) -> None:
    ensure_demo_overrides(db, "default")
    # 7. Public Holidays
    db.add_all(
        [
            PublicHoliday(workspace_id="default", holiday_date=date(2027, 1, 1), name="New Year's Day", region="NATIONAL"),
            PublicHoliday(workspace_id="default", holiday_date=date(2027, 1, 26), name="Republic Day", region="NATIONAL"),
        ]
    )

    # 9. Staggered Feasible Planned Leaves & Approved Comp-Offs
    absences = [
        EmployeeAbsence(
            workspace_id="default",
            employee_id=emp_map["EMP-002"].id,
            start_date=date(2027, 1, 11),
            end_date=date(2027, 1, 12),
            absence_type="PLANNED_LEAVE",
            status="APPROVED",
            reason="Family travel (covered by Pod Alpha relief)",
        ),
        EmployeeAbsence(
            workspace_id="default",
            employee_id=emp_map["EMP-009"].id,
            start_date=date(2027, 1, 18),
            end_date=date(2027, 1, 19),
            absence_type="PLANNED_LEAVE",
            status="APPROVED",
            reason="Personal leave",
        ),
        EmployeeAbsence(
            workspace_id="default",
            employee_id=emp_map["EMP-016"].id,
            start_date=date(2027, 1, 7),
            end_date=date(2027, 1, 7),
            absence_type="APPROVED_COMP_OFF",
            status="APPROVED",
            reason="Comp-off for holiday peak coverage",
        ),
        EmployeeAbsence(
            workspace_id="default",
            employee_id=emp_map["EMP-023"].id,
            start_date=date(2027, 1, 21),
            end_date=date(2027, 1, 22),
            absence_type="PLANNED_LEAVE",
            status="APPROVED",
            reason="Medical appointment",
        ),
        EmployeeAbsence(
            workspace_id="default",
            employee_id=emp_map["EMP-020"].id,
            start_date=date(2027, 1, 28),
            end_date=date(2027, 1, 29),
            absence_type="APPROVED_COMP_OFF",
            status="APPROVED",
            reason="Comp-off post flash sale",
        ),
    ]
    db.add_all(absences)


def _demo_shifts(db: Session, employees: Dict[str, Employee], month: str) -> Tuple[BaselineEntrySpec, ...]:
    """Keep the guided disruption examples reproducible across solver runs."""
    if month != "2027-01":
        return ()
    shifts = []
    for code, days in (("EMP-001", (1,)), ("EMP-002", (14, 15, 16)), ("EMP-004", (19,))):
        employee = employees.get(code)
        if not employee or not employee.is_active:
            continue
        configs = tuple(db.scalars(select(EmployeeAllocation.brand_process_config_id).where(
            EmployeeAllocation.employee_id == employee.id, EmployeeAllocation.is_active.is_(True),
            EmployeeAllocation.allocation_role == "PRIMARY",
        )))
        if configs:
            shifts.extend(BaselineEntrySpec(employee.id, date(2027, 1, d), "WORKING", configs) for d in days)
    # Reserve relief on the example dates so dispatch never needs to override mandatory rest.
    relief = employees.get("EMP-029")
    if relief and relief.is_active and relief.employee_type == "RELIEF":
        shifts.extend(BaselineEntrySpec(relief.id, date(2027, 1, d), "STANDBY", ()) for d in (1, 14, 15, 16))
    return tuple(shifts)


def seed_database(db: Session, generate_initial_roster: bool = True) -> Dict[str, int]:
    """
    Idempotent seed script for RosterFlow.
    Populates 4 pods, 4 pod leads (via pod_leads), 34 employees (28 primary, 6 relief),
    5 processes, 20 D2C brands (16 single-resource, 4 multi-resource derived dynamically),
    operating calendars, policy rules, holidays, absences, and generates the Jan 2027 demo roster.
    Never overwrites existing reviewer data if employees already exist.
    """
    existing_emp_count = db.scalar(select(func.count(Employee.id))) or 0
    if existing_emp_count > 0:
        logger.info("Database already initialized (%s employees); skipping seed to preserve data.", existing_emp_count)
        return {"skipped": 1, "employees": existing_emp_count}

    # 1. Operational Processes (5 types)
    process_defs = [
        ("CS", "Customer Support", 4, "Omnichannel customer queries, tickets, and escalations"),
        ("ACC", "Abandoned Cart Conversion", 2, "Proactive outreach and checkout recovery"),
        ("RETENTION", "Retention", 2, "Repeat purchase, subscription saves, and win-back flows"),
        ("NDR", "Non-Delivery Report Management", 2, "Courier exception handling and address verification"),
        ("OM", "Order Management", 2, "Order verification, edits, and fulfillment coordination"),
    ]
    proc_map: Dict[str, Process] = {}
    for code, name, units, desc in process_defs:
        p = Process(code=code, name=name, default_workload_units=units, description=desc)
        db.add(p)
        proc_map[code] = p
    db.flush()

    # 2. Operational Pods (4 pods)
    pod_defs = [
        ("POD-ALPHA", "Alpha Beauty & Care", "Skincare, cosmetics, and personal care D2C accounts"),
        ("POD-BETA", "Beta Wellness & Nutrition", "Supplements, functional foods, and wellness brands"),
        ("POD-GAMMA", "Gamma Apparel & Lifestyle", "Fast-moving D2C fashion, footwear, and accessories"),
        ("POD-DELTA", "Delta Home & Electronics", "Smart home, kitchenware, and consumer gadgets"),
    ]
    pod_map: Dict[str, Pod] = {}
    for code, name, desc in pod_defs:
        pod = Pod(code=code, name=name, description=desc)
        db.add(pod)
        pod_map[code] = pod
    db.flush()

    # 3. 34 Employees (28 Primary incl. 4 Pod Leads + 6 Relief)
    # weekly_off_count / max_consecutive_days are None unless employee-specific override is specified
    emp_defs: List[Tuple[str, str, str, str, str, str, int, int, Optional[int], List[int], Optional[int], Optional[int]]] = [
        # Pod Alpha (7 Primary + 2 Relief)
        ("EMP-001", "Aarav Mehta", "POD-ALPHA", "POD_LEAD", "PRIMARY", "DAY", 2, 10, None, [6], None, None),
        ("EMP-002", "Ananya Sharma", "POD-ALPHA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [6], None, None),
        ("EMP-003", "Vikram Desai", "POD-ALPHA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [1], None, None),
        ("EMP-004", "Neha Kapoor", "POD-ALPHA", "AGENT", "PRIMARY", "DAY", 2, 10, 6, [6], 1, 6),  # Employee override
        ("EMP-005", "Kabir Joshi", "POD-ALPHA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [2], None, None),
        ("EMP-006", "Meera Nair", "POD-ALPHA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [3], None, None),
        ("EMP-007", "Siddharth Rao", "POD-ALPHA", "AGENT", "PRIMARY", "DAY", 2, 10, 6, [6], None, None),
        # Pod Beta (7 Primary + 1 Relief)
        ("EMP-008", "Priya Menon", "POD-BETA", "POD_LEAD", "PRIMARY", "DAY", 2, 10, None, [6], None, None),
        ("EMP-009", "Arjun Verma", "POD-BETA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [0], None, None),
        ("EMP-010", "Divya Krishnan", "POD-BETA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [4], None, None),
        ("EMP-011", "Karan Malhotra", "POD-BETA", "AGENT", "PRIMARY", "DAY", 2, 10, 6, [6], 1, 6),
        ("EMP-012", "Ishita Bose", "POD-BETA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [5], None, None),
        ("EMP-013", "Nikhil Bansal", "POD-BETA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [2], None, None),
        ("EMP-014", "Pooja Kulkarni", "POD-BETA", "AGENT", "PRIMARY", "DAY", 2, 10, 6, [6], None, None),
        # Pod Gamma (7 Primary + 2 Relief)
        ("EMP-015", "Rohan Kulkarni", "POD-GAMMA", "POD_LEAD", "PRIMARY", "DAY", 2, 10, None, [6], None, None),
        ("EMP-016", "Tanya Sengupta", "POD-GAMMA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [1], None, None),
        ("EMP-017", "Aditya Pillai", "POD-GAMMA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [3], None, None),
        ("EMP-018", "Ritika Sinha", "POD-GAMMA", "AGENT", "PRIMARY", "DAY", 2, 10, 6, [6], None, None),
        ("EMP-019", "Manish Tiwari", "POD-GAMMA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [4], None, None),
        ("EMP-020", "Shreya Chatterjee", "POD-GAMMA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [5], None, None),
        ("EMP-021", "Devansh Jain", "POD-GAMMA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [0], None, None),
        # Pod Delta (7 Primary + 1 Relief)
        ("EMP-022", "Sneha Iyer", "POD-DELTA", "POD_LEAD", "PRIMARY", "DAY", 2, 10, None, [6], None, None),
        ("EMP-023", "Harsh Vardhan", "POD-DELTA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [2], None, None),
        ("EMP-024", "Kavya Reddy", "POD-DELTA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [4], None, None),
        ("EMP-025", "Pranav Nambiar", "POD-DELTA", "AGENT", "PRIMARY", "DAY", 2, 10, 6, [6], None, None),
        ("EMP-026", "Simran Gill", "POD-DELTA", "AGENT", "PRIMARY", "DAY", 2, 10, 6, [6], None, None),
        ("EMP-027", "Yash Agarwal", "POD-DELTA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [5], None, None),
        ("EMP-028", "Rhea Dsouza", "POD-DELTA", "AGENT", "PRIMARY", "DAY", 2, 10, None, [3], None, None),
        # 6 Cross-Trained Relief Employees (FLEX shift, STANDBY when unallocated & not off)
        ("EMP-029", "Saurabh Mishra", "POD-ALPHA", "AGENT", "RELIEF", "FLEX", 2, 12, None, [4], None, None),
        ("EMP-030", "Nandini Bhatt", "POD-ALPHA", "AGENT", "RELIEF", "FLEX", 2, 12, None, [0], None, None),
        ("EMP-031", "Varun Hegde", "POD-BETA", "AGENT", "RELIEF", "FLEX", 2, 12, None, [3], None, None),
        ("EMP-032", "Aishwarya Roy", "POD-GAMMA", "AGENT", "RELIEF", "FLEX", 2, 12, None, [2], None, None),
        ("EMP-033", "Gaurav Saxena", "POD-GAMMA", "AGENT", "RELIEF", "FLEX", 2, 12, None, [5], None, None),
        ("EMP-034", "Tanvi Deshpande", "POD-DELTA", "AGENT", "RELIEF", "FLEX", 2, 12, None, [0], None, None),
    ]

    emp_map: Dict[str, Employee] = {}
    for code, name, pod_code, role, etype, shift, max_b, max_u, fixed_off, pref_offs, wo_ovr, consec_ovr in emp_defs:
        slug = name.lower().replace(" ", ".")
        emp = Employee(
            employee_code=code,
            name=name,
            email=f"{slug}@datastraw-ops.demo",
            pod_id=pod_map[pod_code].id,
            role=role,
            employee_type=etype,
            shift_type=shift,
            max_brands_per_day=max_b,
            max_daily_workload_units=max_u,
            max_consecutive_days=consec_ovr,
            weekly_off_count=wo_ovr,
            fixed_off_day=fixed_off,
            preferred_off_days=pref_offs,
            is_active=True,
        )
        db.add(emp)
        emp_map[code] = emp
    db.flush()

    # Assign Pod Leads via dedicated pod_leads table (zero circular FK)
    db.add_all(
        [
            PodLead(pod_id=pod_map["POD-ALPHA"].id, employee_id=emp_map["EMP-001"].id),
            PodLead(pod_id=pod_map["POD-BETA"].id, employee_id=emp_map["EMP-008"].id),
            PodLead(pod_id=pod_map["POD-GAMMA"].id, employee_id=emp_map["EMP-015"].id),
            PodLead(pod_id=pod_map["POD-DELTA"].id, employee_id=emp_map["EMP-022"].id),
        ]
    )

    # 4. 20 Fictional D2C Brands (single-resource vs multi-resource derived dynamically from allocations!)
    brand_defs = [
        ("AURA", "GlowAura Skincare", "POD-ALPHA", "FLAGSHIP", "Single dedicated specialist; 365 CS + Mon-Sat NDR/ACC"),
        ("VERVE", "Verve Botanicals", "POD-ALPHA", "GROWTH", "Single dedicated specialist; all-except-holidays"),
        ("KAYA", "Kaya Pure", "POD-ALPHA", "STANDARD", "Single-resource paired on cross-brand primary EMP-004"),
        ("ZEST", "Zest Organics", "POD-ALPHA", "STANDARD", "Single-resource paired on cross-brand primary EMP-004"),
        ("LUMINA", "Lumina Cosmetics", "POD-ALPHA", "FLAGSHIP", "Multi-resource brand with separate process specialists"),
        ("VITAL", "VitalRoots Nutrition", "POD-BETA", "FLAGSHIP", "Single dedicated specialist; 365 CS + excl. holidays ACC"),
        ("ZEN", "ZenBite Snacks", "POD-BETA", "GROWTH", "Single dedicated specialist; daily except holidays"),
        ("PURE", "PureFuel Hydration", "POD-BETA", "STANDARD", "Single-resource paired on cross-brand primary EMP-011"),
        ("HIVE", "HiveHoney Co.", "POD-BETA", "STANDARD", "Single-resource paired on cross-brand primary EMP-011"),
        ("NUTRA", "NutraPulse Labs", "POD-BETA", "FLAGSHIP", "Multi-resource brand with separate process specialists"),
        ("LOOM", "LoomCraft Apparel", "POD-GAMMA", "FLAGSHIP", "Single dedicated specialist; 365 CS + Mon-Sat NDR"),
        ("DRIFT", "DriftWear Studio", "POD-GAMMA", "GROWTH", "Single dedicated specialist; daily except holidays"),
        ("SOLE", "SoleVibe Footwear", "POD-GAMMA", "GROWTH", "Single dedicated specialist; Mon-Sat operations"),
        ("THREAD", "ThreadTheory", "POD-GAMMA", "STANDARD", "Single dedicated specialist; daily except holidays"),
        ("URBAN", "UrbanPulse Fashion", "POD-GAMMA", "FLAGSHIP", "Multi-resource brand with shared CS (min 2) + flash-sale override"),
        ("VOLT", "VoltHome Smart", "POD-DELTA", "FLAGSHIP", "Single dedicated specialist; 365 CS + Mon-Sat OM"),
        ("HEARTH", "HearthCraft Kitchen", "POD-DELTA", "GROWTH", "Single dedicated specialist; all-except-holidays"),
        ("CREST", "CrestGear Tech", "POD-DELTA", "GROWTH", "Single dedicated specialist; Mon-Sat operations"),
        ("NEST", "NestLuxe Living", "POD-DELTA", "STANDARD", "Single dedicated specialist; all-except-holidays"),
        ("APEX", "ApexSound Audio", "POD-DELTA", "FLAGSHIP", "Multi-resource brand with shared CS (min 2) + NDR/OM"),
    ]
    brand_map: Dict[str, Brand] = {}
    for code, name, pod_code, tier, notes in brand_defs:
        b = Brand(code=code, name=name, pod_id=pod_map[pod_code].id, tier=tier, notes=notes)
        db.add(b)
        brand_map[code] = b
    db.flush()

    # 5. Brand-Process Configurations
    cfg_map: Dict[Tuple[str, str], BrandProcessConfig] = {}

    def add_cfg(b_code: str, p_code: str, cal_type: str, min_cov: int = 1, weekdays: Optional[List[int]] = None) -> BrandProcessConfig:
        wd = weekdays if weekdays is not None else ([0, 1, 2, 3, 4, 5] if cal_type == "MON_SAT_EXCEPT_HOLIDAYS" else [0, 1, 2, 3, 4, 5, 6])
        cfg = BrandProcessConfig(
            brand_id=brand_map[b_code].id,
            process_id=proc_map[p_code].id,
            calendar_type=cal_type,
            active_weekdays=wd,
            min_coverage_default=min_cov,
            required_shift_type="DAY",
            workload_units=proc_map[p_code].default_workload_units,
        )
        db.add(cfg)
        cfg_map[(b_code, p_code)] = cfg
        return cfg

    add_cfg("AURA", "CS", "365_DAYS", 1)
    add_cfg("AURA", "ACC", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("AURA", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("VERVE", "CS", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("VERVE", "RETENTION", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("VERVE", "OM", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("KAYA", "CS", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("ZEST", "ACC", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("ZEST", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("LUMINA", "CS", "365_DAYS", 1)
    add_cfg("LUMINA", "ACC", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("LUMINA", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("LUMINA", "RETENTION", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("LUMINA", "OM", "MON_SAT_EXCEPT_HOLIDAYS", 1)

    add_cfg("VITAL", "CS", "365_DAYS", 1)
    add_cfg("VITAL", "ACC", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("VITAL", "RETENTION", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("ZEN", "CS", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("ZEN", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("PURE", "CS", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("HIVE", "ACC", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("HIVE", "OM", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("NUTRA", "CS", "365_DAYS", 1)
    add_cfg("NUTRA", "ACC", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("NUTRA", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("NUTRA", "RETENTION", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("NUTRA", "OM", "MON_SAT_EXCEPT_HOLIDAYS", 1)

    add_cfg("LOOM", "CS", "365_DAYS", 1)
    add_cfg("LOOM", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("LOOM", "ACC", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("DRIFT", "CS", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("DRIFT", "RETENTION", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("SOLE", "CS", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("SOLE", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("THREAD", "CS", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("THREAD", "OM", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("URBAN", "CS", "365_DAYS", 2)
    add_cfg("URBAN", "ACC", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("URBAN", "RETENTION", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("URBAN", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)

    add_cfg("VOLT", "CS", "365_DAYS", 1)
    add_cfg("VOLT", "OM", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("VOLT", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("HEARTH", "CS", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("HEARTH", "ACC", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("CREST", "CS", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("CREST", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("NEST", "CS", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("NEST", "RETENTION", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("APEX", "CS", "365_DAYS", 2)
    add_cfg("APEX", "ACC", "ALL_EXCEPT_HOLIDAYS", 1)
    add_cfg("APEX", "NDR", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    add_cfg("APEX", "OM", "MON_SAT_EXCEPT_HOLIDAYS", 1)
    db.flush()

    # 6. Employee Allocations referencing brand_process_config_id
    def add_alloc(e_code: str, b_code: str, p_codes: List[str], role: str, rank: int = 1) -> None:
        for pc in p_codes:
            db.add(
                EmployeeAllocation(
                    employee_id=emp_map[e_code].id,
                    brand_process_config_id=cfg_map[(b_code, pc)].id,
                    allocation_role=role,
                    priority_rank=rank,
                    is_active=True,
                )
            )

    # Pod Alpha
    add_alloc("EMP-002", "AURA", ["CS", "ACC", "NDR"], "PRIMARY", 1)
    add_alloc("EMP-003", "VERVE", ["CS", "RETENTION", "OM"], "PRIMARY", 1)
    add_alloc("EMP-004", "KAYA", ["CS"], "PRIMARY", 1)
    add_alloc("EMP-004", "ZEST", ["ACC", "NDR"], "PRIMARY", 1)
    add_alloc("EMP-001", "LUMINA", ["CS"], "PRIMARY", 1)
    add_alloc("EMP-005", "LUMINA", ["ACC"], "PRIMARY", 1)
    add_alloc("EMP-006", "LUMINA", ["NDR"], "PRIMARY", 1)
    add_alloc("EMP-007", "LUMINA", ["RETENTION", "OM"], "PRIMARY", 1)
    for b_code, procs in [
        ("AURA", ["CS", "ACC", "NDR"]),
        ("VERVE", ["CS", "RETENTION", "OM"]),
        ("KAYA", ["CS"]),
        ("ZEST", ["ACC", "NDR"]),
        ("LUMINA", ["CS", "ACC", "NDR", "RETENTION", "OM"]),
    ]:
        add_alloc("EMP-029", b_code, procs, "BACKUP", 2)
        add_alloc("EMP-030", b_code, procs, "BACKUP", 2)
    add_alloc("EMP-005", "LUMINA", ["CS"], "BACKUP", 3)
    add_alloc("EMP-006", "LUMINA", ["ACC", "OM"], "BACKUP", 3)

    # Pod Beta
    add_alloc("EMP-009", "VITAL", ["CS", "ACC", "RETENTION"], "PRIMARY", 1)
    add_alloc("EMP-010", "ZEN", ["CS", "NDR"], "PRIMARY", 1)
    add_alloc("EMP-011", "PURE", ["CS"], "PRIMARY", 1)
    add_alloc("EMP-011", "HIVE", ["ACC", "OM"], "PRIMARY", 1)
    add_alloc("EMP-008", "NUTRA", ["CS"], "PRIMARY", 1)
    add_alloc("EMP-012", "NUTRA", ["ACC"], "PRIMARY", 1)
    add_alloc("EMP-013", "NUTRA", ["NDR"], "PRIMARY", 1)
    add_alloc("EMP-014", "NUTRA", ["RETENTION", "OM"], "PRIMARY", 1)
    for b_code, procs in [
        ("VITAL", ["CS", "ACC", "RETENTION"]),
        ("ZEN", ["CS", "NDR"]),
        ("PURE", ["CS"]),
        ("HIVE", ["ACC", "OM"]),
        ("NUTRA", ["CS", "ACC", "NDR", "RETENTION", "OM"]),
    ]:
        add_alloc("EMP-031", b_code, procs, "BACKUP", 2)
        add_alloc("EMP-030", b_code, procs, "BACKUP", 3)
    add_alloc("EMP-012", "NUTRA", ["CS"], "BACKUP", 3)
    add_alloc("EMP-013", "NUTRA", ["ACC", "OM"], "BACKUP", 3)

    # Pod Gamma
    add_alloc("EMP-016", "LOOM", ["CS", "NDR", "ACC"], "PRIMARY", 1)
    add_alloc("EMP-017", "DRIFT", ["CS", "RETENTION"], "PRIMARY", 1)
    add_alloc("EMP-018", "SOLE", ["CS", "NDR"], "PRIMARY", 1)
    add_alloc("EMP-019", "THREAD", ["CS", "OM"], "PRIMARY", 1)
    add_alloc("EMP-015", "URBAN", ["CS"], "SHARED", 1)
    add_alloc("EMP-020", "URBAN", ["CS"], "SHARED", 1)
    add_alloc("EMP-021", "URBAN", ["ACC", "RETENTION", "NDR"], "PRIMARY", 1)
    for b_code, procs in [
        ("LOOM", ["CS", "NDR", "ACC"]),
        ("DRIFT", ["CS", "RETENTION"]),
        ("SOLE", ["CS", "NDR"]),
        ("THREAD", ["CS", "OM"]),
        ("URBAN", ["CS", "ACC", "RETENTION", "NDR"]),
    ]:
        add_alloc("EMP-032", b_code, procs, "BACKUP", 2)
        add_alloc("EMP-033", b_code, procs, "BACKUP", 2)
    add_alloc("EMP-021", "URBAN", ["CS"], "BACKUP", 2)

    # Pod Delta
    add_alloc("EMP-023", "VOLT", ["CS", "OM", "NDR"], "PRIMARY", 1)
    add_alloc("EMP-024", "HEARTH", ["CS", "ACC"], "PRIMARY", 1)
    add_alloc("EMP-025", "CREST", ["CS", "NDR"], "PRIMARY", 1)
    add_alloc("EMP-026", "NEST", ["CS", "RETENTION"], "PRIMARY", 1)
    add_alloc("EMP-022", "APEX", ["CS"], "SHARED", 1)
    add_alloc("EMP-027", "APEX", ["CS"], "SHARED", 1)
    add_alloc("EMP-028", "APEX", ["ACC", "NDR", "OM"], "PRIMARY", 1)
    for b_code, procs in [
        ("VOLT", ["CS", "OM", "NDR"]),
        ("HEARTH", ["CS", "ACC"]),
        ("CREST", ["CS", "NDR"]),
        ("NEST", ["CS", "RETENTION"]),
        ("APEX", ["CS", "ACC", "NDR", "OM"]),
    ]:
        add_alloc("EMP-034", b_code, procs, "BACKUP", 2)
        add_alloc("EMP-033", b_code, procs, "BACKUP", 3)
    add_alloc("EMP-028", "APEX", ["CS"], "BACKUP", 2)
    add_alloc("EMP-029", "VOLT", ["CS", "OM", "NDR"], "BACKUP", 3)

    # 8. Weekly-Off Rules (Company Default + Pod Override example)
    db.add_all(
        [
            WeeklyOffRule(
                name="Company Default Weekly-Off Policy",
                pod_id=None,
                min_offs_per_week=1,
                max_consecutive_working_days=6,
                max_working_days_per_week=6,
                enforce_fixed_off=True,
            ),
            WeeklyOffRule(
                name="Pod Gamma Apparel Policy",
                pod_id=pod_map["POD-GAMMA"].id,
                min_offs_per_week=1,
                max_consecutive_working_days=6,
                max_working_days_per_week=6,
                enforce_fixed_off=True,
            ),
        ]
    )

    _seed_calendar(db, emp_map)

    log_audit(
        db,
        roster_id=None,
        workspace_id="default",
        actor="system_seed",
        action_type="SEED_DATABASE",
        entity_type="System",
        entity_id="initial",
        details={"employees": 34, "pods": 4, "brands": 20, "processes": 5},
    )
    db.commit()

    if generate_initial_roster:
        settings = get_settings()
        demo_month = settings.DEFAULT_DEMO_MONTH
        existing_roster = db.scalar(
            select(Roster).where(Roster.workspace_id == "default", Roster.month == demo_month)
        )
        if existing_roster is None:
            roster, run, summary = generate_roster(
                db,
                month=demo_month,
                name=f"Operations Roster — {demo_month} (Baseline Demo)",
                actor="system_seed",
                workspace_id="default",
                initial_entries=_demo_shifts(db, emp_map, demo_month),
            )
            logger.info(
                "Generated initial demo roster %s: solver=%s duration=%dms coverage=%.2f%% errors=%d",
                demo_month,
                run.solver_status,
                run.duration_ms,
                summary.coverage_percentage,
                summary.error_count,
            )
            if summary.is_publishable:
                validate_roster(db, roster.id, update_status=True)

    return {"skipped": 0, "employees": 34, "pods": 4, "brands": 20, "processes": 5}


def clear_workspace(db: Session, workspace_id: str) -> None:
    """Remove one workspace's planning data. Shared organization records stay intact."""
    from app.models.roster import ManualAssignmentLock, RosterAuditLog

    for model in (RosterAuditLog, ManualAssignmentLock, EmployeeAbsence, CoverageOverride, PublicHoliday):
        db.query(model).filter(model.workspace_id == workspace_id).delete()
    rosters = db.query(Roster).filter(Roster.workspace_id == workspace_id)
    rosters.update({Roster.parent_roster_id: None})
    for roster in rosters.all():
        db.delete(roster)
    db.flush()


def reset_demo_database(db: Session) -> Dict[str, int]:
    employees = {e.employee_code: e for e in db.scalars(select(Employee))}
    if not employees:
        return seed_database(db)
    clear_workspace(db, "default")
    _seed_calendar(db, employees)
    db.flush()
    month = get_settings().DEFAULT_DEMO_MONTH
    roster, _, summary = generate_roster(
        db, month=month, actor="system_seed", initial_entries=_demo_shifts(db, employees, month),
    )
    if summary.is_publishable:
        validate_roster(db, roster.id)
    return {"roster_id": roster.id, "employees": len(employees)}


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    session = SessionLocal()
    try:
        if "--reset-demo" in sys.argv:
            res = reset_demo_database(session)
        else:
            res = seed_database(session, generate_initial_roster=True)
        print("Seed result:", res)
    finally:
        session.close()
