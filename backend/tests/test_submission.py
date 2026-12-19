from datetime import date
from unittest.mock import MagicMock

import pytest

from conftest import check_test_database
from app.scheduling.calendar_service import (
    parse_month_dates, prior_month_trailing_dates, required_staffing_on_date,
)
from app.scheduling.types import CalendarConfigSpec


def test_reject_demo_database_before_reset():
    engine = MagicMock()
    engine.dialect.name = "postgresql"
    engine.connect.return_value.__enter__.return_value.scalar.return_value = "rosterflow"
    with pytest.raises(RuntimeError, match="Refusing to reset"):
        check_test_database(engine)


def test_leap_day_and_year_boundary():
    assert parse_month_dates("2028-02")[-1] == date(2028, 2, 29)
    assert parse_month_dates("2027-02")[-1] == date(2027, 2, 28)
    assert prior_month_trailing_dates("2028-03", 1) == [date(2028, 2, 29)]
    assert prior_month_trailing_dates("2027-01") == [
        date(2026, 12, day) for day in range(26, 32)
    ]


def test_custom_calendar_overrides_take_priority_over_holidays():
    monday, tuesday, sunday = (date(2027, 1, day) for day in (4, 5, 10))
    cfg = CalendarConfigSpec(
        config_id=1, brand_id=1, brand_code="B", brand_name="Brand",
        brand_pod_id=1, is_single_resource=False, process_id=1,
        process_code="CS", process_name="Support", calendar_type="CUSTOM_DAYS",
        active_weekdays=(0, 1), min_coverage_default=1, required_shift_type="DAY",
        workload_units=1, overrides={tuesday: 0, sunday: 2},
    )
    holidays = {monday, sunday}
    assert required_staffing_on_date(cfg, monday, holidays) == (False, 0)
    assert required_staffing_on_date(cfg, tuesday, holidays) == (False, 0)
    assert required_staffing_on_date(cfg, sunday, holidays) == (True, 2)
