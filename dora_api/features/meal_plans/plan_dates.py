"""The dates the planner accepts. A day near the ends of the calendar overflows
the week and budget-period arithmetic every planner route does."""
from datetime import date
from typing import Annotated

from pydantic import AfterValidator

EARLIEST_PLAN_DATE = date(2000, 1, 1)
LATEST_PLAN_DATE = date(2100, 12, 31)
PLAN_DATE_OUT_OF_RANGE = (
    f"Pick a date between {EARLIEST_PLAN_DATE.year} and {LATEST_PLAN_DATE.year}."
)


def check_plan_date(value: date) -> date:
    if not EARLIEST_PLAN_DATE <= value <= LATEST_PLAN_DATE:
        raise ValueError(PLAN_DATE_OUT_OF_RANGE)
    return value


PlanDate = Annotated[date, AfterValidator(check_plan_date)]
