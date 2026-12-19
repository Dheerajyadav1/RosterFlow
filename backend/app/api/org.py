from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.workspace import require_shared_editor
from app.database.session import get_db
from app.models.org import Brand, Employee, EmployeeAllocation, Pod, PodLead, Process
from app.models.rules import BrandProcessConfig, WeeklyOffRule
from app.scheduling.policy_resolver import resolve_employee_policy
from app.scheduling.types import EmployeeSpec, WeeklyOffPolicySpec
from app.schemas.org_rules import (
    AllocationCreate,
    AllocationOut,
    AllocationUpdate,
    BrandCreate,
    BrandOut,
    BrandUpdate,
    EmployeeCreate,
    EmployeeOut,
    EmployeeUpdate,
    PodCreate,
    PodOut,
    PodUpdate,
    ProcessCreate,
    ProcessOut,
)
from app.services.roster_service import commit_master_changes, compute_brand_single_resource_map, log_audit

router = APIRouter(dependencies=[Depends(require_shared_editor)], tags=["Organization & Allocations"])


def _pod_to_out(pod: Pod) -> PodOut:
    return PodOut(
        id=pod.id,
        code=pod.code,
        name=pod.name,
        description=pod.description,
        lead_employee_id=pod.pod_lead.employee_id if pod.pod_lead else None,
        is_active=pod.is_active,
    )


def _employee_to_out(
    e: Employee,
    pod_rules: dict[int, WeeklyOffPolicySpec],
    company_default: WeeklyOffPolicySpec | None,
) -> EmployeeOut:
    spec = EmployeeSpec(
        id=e.id,
        employee_code=e.employee_code,
        name=e.name,
        pod_id=e.pod_id,
        role=e.role,
        employee_type=e.employee_type,
        shift_type=e.shift_type,
        max_brands_per_day=e.max_brands_per_day,
        max_daily_workload_units=e.max_daily_workload_units,
        max_consecutive_days=e.max_consecutive_days,
        weekly_off_count=e.weekly_off_count,
        fixed_off_day=e.fixed_off_day,
        preferred_off_days=tuple(e.preferred_off_days or []),
        is_active=e.is_active,
    )
    policy = resolve_employee_policy(spec, pod_rules, company_default)
    return EmployeeOut(
        id=e.id,
        employee_code=e.employee_code,
        name=e.name,
        email=e.email,
        pod_id=e.pod_id,
        role=e.role,
        employee_type=e.employee_type,
        shift_type=e.shift_type,
        max_brands_per_day=e.max_brands_per_day,
        max_daily_workload_units=e.max_daily_workload_units,
        max_consecutive_days=e.max_consecutive_days,
        weekly_off_count=e.weekly_off_count,
        effective_weekly_off_count=policy.weekly_off_count,
        effective_max_consecutive_days=policy.max_consecutive_working_days,
        fixed_off_day=e.fixed_off_day,
        preferred_off_days=list(e.preferred_off_days or []),
        is_active=e.is_active,
        version_id=e.version_id,
    )


def _load_policy_maps(db: Session) -> tuple[dict[int, WeeklyOffPolicySpec], WeeklyOffPolicySpec | None]:
    rules = db.scalars(select(WeeklyOffRule).where(WeeklyOffRule.is_active.is_(True))).all()
    pod_rules: dict[int, WeeklyOffPolicySpec] = {}
    company_default: WeeklyOffPolicySpec | None = None
    for r in rules:
        spec = WeeklyOffPolicySpec(
            id=r.id,
            pod_id=r.pod_id,
            min_offs_per_week=r.min_offs_per_week,
            max_consecutive_working_days=r.max_consecutive_working_days,
            max_working_days_per_week=r.max_working_days_per_week,
            enforce_fixed_off=r.enforce_fixed_off,
        )
        if r.pod_id is not None:
            pod_rules[r.pod_id] = spec
        elif company_default is None:
            company_default = spec
    return pod_rules, company_default


# --- Pods ---
@router.get("/pods", response_model=List[PodOut])
def list_pods(include_inactive: bool = False, db: Session = Depends(get_db)):
    stmt = select(Pod).options(selectinload(Pod.pod_lead)).order_by(Pod.id)
    if not include_inactive:
        stmt = stmt.where(Pod.is_active.is_(True))
    return [_pod_to_out(p) for p in db.scalars(stmt).all()]


@router.post("/pods", response_model=PodOut, status_code=201)
def create_pod(payload: PodCreate, db: Session = Depends(get_db)):
    pod = Pod(code=payload.code, name=payload.name, description=payload.description)
    db.add(pod)
    db.flush()
    if payload.lead_employee_id is not None:
        db.add(PodLead(pod_id=pod.id, employee_id=payload.lead_employee_id))
    commit_master_changes(db)
    pod = db.scalar(select(Pod).options(selectinload(Pod.pod_lead)).where(Pod.id == pod.id))
    return _pod_to_out(pod)


@router.patch("/pods/{pod_id}", response_model=PodOut)
def update_pod(pod_id: int, payload: PodUpdate, db: Session = Depends(get_db)):
    pod = db.scalar(select(Pod).options(selectinload(Pod.pod_lead)).where(Pod.id == pod_id))
    if not pod:
        raise HTTPException(status_code=404, detail="Pod not found")
    data = payload.model_dump(exclude_unset=True)
    lead_id = data.pop("lead_employee_id", None) if "lead_employee_id" in data else None
    for k, v in data.items():
        setattr(pod, k, v)
    if "lead_employee_id" in payload.model_fields_set:
        if lead_id is None:
            if pod.pod_lead is not None:
                db.delete(pod.pod_lead)
        else:
            if not db.scalar(select(Employee.id).where(
                Employee.id == lead_id, Employee.is_active.is_(True), Employee.pod_id == pod.id,
            )):
                raise HTTPException(422, "Choose an active member of this pod.")
            if pod.pod_lead is not None:
                pod.pod_lead.employee_id = lead_id
            else:
                db.add(PodLead(pod_id=pod.id, employee_id=lead_id))
    commit_master_changes(db)
    pod = db.scalar(select(Pod).options(selectinload(Pod.pod_lead)).where(Pod.id == pod_id))
    return _pod_to_out(pod)


# --- Employees ---
@router.get("/employees", response_model=List[EmployeeOut])
def list_employees(include_inactive: bool = False, pod_id: int | None = None, db: Session = Depends(get_db)):
    stmt = select(Employee).order_by(Employee.employee_code)
    if not include_inactive:
        stmt = stmt.where(Employee.is_active.is_(True))
    if pod_id is not None:
        stmt = stmt.where(Employee.pod_id == pod_id)
    pod_rules, company_default = _load_policy_maps(db)
    return [_employee_to_out(e, pod_rules, company_default) for e in db.scalars(stmt).all()]


@router.post("/employees", response_model=EmployeeOut, status_code=201)
def create_employee(payload: EmployeeCreate, db: Session = Depends(get_db)):
    emp = Employee(**payload.model_dump())
    db.add(emp)
    log_audit(db, None, "CREATE_EMPLOYEE", "Employee", payload.employee_code, payload.model_dump())
    commit_master_changes(db)
    db.refresh(emp)
    pod_rules, company_default = _load_policy_maps(db)
    return _employee_to_out(emp, pod_rules, company_default)


@router.patch("/employees/{employee_id}", response_model=EmployeeOut)
def update_employee(employee_id: int, payload: EmployeeUpdate, db: Session = Depends(get_db)):
    emp = db.scalar(select(Employee).where(Employee.id == employee_id).with_for_update())
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    if payload.version_id is not None and emp.version_id != payload.version_id:
        raise HTTPException(status_code=409, detail="Stale employee edit; refresh and retry.")

    data = payload.model_dump(exclude_unset=True, exclude={"version_id", "clear_fixed_off_day"})
    if payload.clear_fixed_off_day:
        emp.fixed_off_day = None
    for k, v in data.items():
        setattr(emp, k, v)
    emp.version_id += 1
    log_audit(db, None, "UPDATE_EMPLOYEE", "Employee", emp.id, data)
    commit_master_changes(db)
    db.refresh(emp)
    pod_rules, company_default = _load_policy_maps(db)
    return _employee_to_out(emp, pod_rules, company_default)


@router.delete("/employees/{employee_id}", response_model=EmployeeOut)
def deactivate_employee(employee_id: int, db: Session = Depends(get_db)):
    emp = db.scalar(select(Employee).where(Employee.id == employee_id).with_for_update())
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    emp.is_active = False
    emp.version_id += 1
    log_audit(db, None, "DEACTIVATE_EMPLOYEE", "Employee", emp.id, {"employee_code": emp.employee_code})
    commit_master_changes(db)
    db.refresh(emp)
    pod_rules, company_default = _load_policy_maps(db)
    return _employee_to_out(emp, pod_rules, company_default)


# --- Brands (single-resource derived dynamically from allocations) ---
def _brand_to_out(b: Brand, single_map: dict[int, tuple[bool, int]]) -> BrandOut:
    is_single, pri_cnt = single_map.get(b.id, (False, 0))
    return BrandOut(
        id=b.id,
        code=b.code,
        name=b.name,
        pod_id=b.pod_id,
        tier=b.tier,
        is_single_resource=is_single,
        primary_employee_count=pri_cnt,
        is_active=b.is_active,
        notes=b.notes,
        version_id=b.version_id,
    )


@router.get("/brands", response_model=List[BrandOut])
def list_brands(include_inactive: bool = False, pod_id: int | None = None, db: Session = Depends(get_db)):
    stmt = select(Brand).order_by(Brand.id)
    if not include_inactive:
        stmt = stmt.where(Brand.is_active.is_(True))
    if pod_id is not None:
        stmt = stmt.where(Brand.pod_id == pod_id)
    single_map = compute_brand_single_resource_map(db)
    return [_brand_to_out(b, single_map) for b in db.scalars(stmt).all()]


@router.post("/brands", response_model=BrandOut, status_code=201)
def create_brand(payload: BrandCreate, db: Session = Depends(get_db)):
    brand = Brand(**payload.model_dump())
    db.add(brand)
    log_audit(db, None, "CREATE_BRAND", "Brand", payload.code, payload.model_dump())
    commit_master_changes(db)
    db.refresh(brand)
    return _brand_to_out(brand, compute_brand_single_resource_map(db))


@router.patch("/brands/{brand_id}", response_model=BrandOut)
def update_brand(brand_id: int, payload: BrandUpdate, db: Session = Depends(get_db)):
    brand = db.scalar(select(Brand).where(Brand.id == brand_id))
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")
    if payload.version_id is not None and brand.version_id != payload.version_id:
        raise HTTPException(status_code=409, detail="Stale brand edit; refresh and retry.")
    data = payload.model_dump(exclude_unset=True, exclude={"version_id"})
    for k, v in data.items():
        setattr(brand, k, v)
    brand.version_id += 1
    commit_master_changes(db)
    db.refresh(brand)
    return _brand_to_out(brand, compute_brand_single_resource_map(db))


@router.delete("/brands/{brand_id}", response_model=BrandOut)
def deactivate_brand(brand_id: int, db: Session = Depends(get_db)):
    brand = db.scalar(select(Brand).where(Brand.id == brand_id))
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")
    brand.is_active = False
    brand.version_id += 1
    commit_master_changes(db)
    db.refresh(brand)
    return _brand_to_out(brand, compute_brand_single_resource_map(db))


# --- Processes ---
@router.get("/processes", response_model=List[ProcessOut])
def list_processes(db: Session = Depends(get_db)):
    return db.scalars(select(Process).where(Process.is_active.is_(True)).order_by(Process.id)).all()


@router.post("/processes", response_model=ProcessOut, status_code=201)
def create_process(payload: ProcessCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Process.id).where(Process.code == payload.code)):
        raise HTTPException(409, "Process code already exists.")
    proc = Process(**payload.model_dump())
    db.add(proc)
    commit_master_changes(db)
    db.refresh(proc)
    return proc


# --- Employee Allocations (FK -> brand_process_configs) ---
@router.get("/allocations", response_model=List[AllocationOut])
def list_allocations(
    employee_id: int | None = None,
    brand_id: int | None = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
):
    stmt = (
        select(EmployeeAllocation)
        .options(selectinload(EmployeeAllocation.brand_process_config))
        .order_by(EmployeeAllocation.id)
    )
    if not include_inactive:
        stmt = stmt.where(EmployeeAllocation.is_active.is_(True))
    if employee_id is not None:
        stmt = stmt.where(EmployeeAllocation.employee_id == employee_id)
    rows = db.scalars(stmt).all()
    if brand_id is not None:
        rows = [r for r in rows if r.brand_process_config and r.brand_process_config.brand_id == brand_id]
    return rows


@router.post("/allocations", response_model=AllocationOut, status_code=201)
def create_allocation(payload: AllocationCreate, db: Session = Depends(get_db)):
    cfg_id = payload.brand_process_config_id
    if cfg_id is None:
        if payload.brand_id is None or payload.process_id is None:
            raise HTTPException(status_code=422, detail="Provide brand_process_config_id or (brand_id, process_id).")
        cfg = db.scalar(
            select(BrandProcessConfig).where(
                BrandProcessConfig.brand_id == payload.brand_id,
                BrandProcessConfig.process_id == payload.process_id,
                BrandProcessConfig.is_active.is_(True),
            )
        )
        if cfg is None:
            raise HTTPException(status_code=404, detail="Brand-process configuration not found for this pair.")
        cfg_id = cfg.id

    existing = db.scalar(
        select(EmployeeAllocation).where(
            EmployeeAllocation.employee_id == payload.employee_id,
            EmployeeAllocation.brand_process_config_id == cfg_id,
        )
    )
    if existing is not None:
        existing.allocation_role = payload.allocation_role
        existing.priority_rank = payload.priority_rank
        existing.is_active = True
        existing.version_id += 1
        commit_master_changes(db)
        return db.scalar(
            select(EmployeeAllocation)
            .options(selectinload(EmployeeAllocation.brand_process_config))
            .where(EmployeeAllocation.id == existing.id)
        )

    alloc = EmployeeAllocation(
        employee_id=payload.employee_id,
        brand_process_config_id=cfg_id,
        allocation_role=payload.allocation_role,
        priority_rank=payload.priority_rank,
    )
    db.add(alloc)
    commit_master_changes(db)
    return db.scalar(
        select(EmployeeAllocation)
        .options(selectinload(EmployeeAllocation.brand_process_config))
        .where(EmployeeAllocation.id == alloc.id)
    )


@router.patch("/allocations/{allocation_id}", response_model=AllocationOut)
def update_allocation(allocation_id: int, payload: AllocationUpdate, db: Session = Depends(get_db)):
    alloc = db.scalar(
        select(EmployeeAllocation)
        .options(selectinload(EmployeeAllocation.brand_process_config))
        .where(EmployeeAllocation.id == allocation_id)
    )
    if not alloc:
        raise HTTPException(status_code=404, detail="Allocation not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(alloc, k, v)
    alloc.version_id += 1
    commit_master_changes(db)
    db.refresh(alloc)
    return alloc


@router.delete("/allocations/{allocation_id}", response_model=AllocationOut)
def deactivate_allocation(allocation_id: int, db: Session = Depends(get_db)):
    alloc = db.scalar(
        select(EmployeeAllocation)
        .options(selectinload(EmployeeAllocation.brand_process_config))
        .where(EmployeeAllocation.id == allocation_id)
    )
    if not alloc:
        raise HTTPException(status_code=404, detail="Allocation not found")
    alloc.is_active = False
    alloc.version_id += 1
    commit_master_changes(db)
    db.refresh(alloc)
    return alloc
