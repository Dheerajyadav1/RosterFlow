import calendar
from datetime import date, timedelta
from typing import List, Set, Tuple

from app.scheduling.types import CalendarConfigSpec


def parse_month_dates(month: str) -> List[date]:
    parts = month.split("-")
    if len(parts) != 2:
        raise ValueError(f"Invalid month format '{month}'; expected YYYY-MM")
    year = int(parts[0])
    mon = int(parts[1])
    if mon < 1 or mon > 12:
        raise ValueError(f"Invalid month number '{mon}'")
    _, num_days = calendar.monthrange(year, mon)
    return [date(year, mon, day) for day in range(1, num_days + 1)]


def prior_month_trailing_dates(month: str, count: int = 6) -> List[date]:
    first_day = parse_month_dates(month)[0]
    return [first_day - timedelta(days=offset) for offset in range(count, 0, -1)]


def is_shift_compatible(employee_shift: str, required_shift: str) -> bool:
    if employee_shift == "FLEX" or required_shift == "FLEX":
        return True
    return employee_shift == required_shift


def required_staffing_on_date(
    cfg: CalendarConfigSpec,
    target_date: date,
    public_holidays: Set[date],
) -> Tuple[bool, int]:
    """Return (is_operating_day, min_required_staffing) for a brand-process on a date."""
    if target_date in cfg.overrides:
        override_val = cfg.overrides[target_date]
        return (override_val > 0, max(0, override_val))

    is_holiday = target_date in public_holidays
    weekday = target_date.weekday()  # 0=Mon .. 6=Sun

    if cfg.calendar_type == "365_DAYS":
        operating = True
    elif cfg.calendar_type == "ALL_EXCEPT_HOLIDAYS":
        operating = not is_holiday
    elif cfg.calendar_type == "MON_SAT_EXCEPT_HOLIDAYS":
        operating = (weekday != 6) and (not is_holiday)
    elif cfg.calendar_type == "CUSTOM_DAYS":
        operating = (weekday in cfg.active_weekdays) and (not is_holiday)
    else:
        operating = weekday in cfg.active_weekdays

    if not operating:
        return (False, 0)
    return (True, max(0, cfg.min_coverage_default))
