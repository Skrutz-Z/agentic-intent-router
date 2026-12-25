import pytest

from intent_router.schema import SlotSpec
from intent_router.slots import (
    match_enum,
    parse_amount,
    parse_count,
    parse_date,
    parse_duration_days,
    parse_duration_minutes,
    parse_text,
    parse_ticket,
    parse_time,
)
from tests.conftest import TODAY


@pytest.mark.parametrize(
    "text,expected",
    [
        ("tomorrow at 3", "2026-12-17"),
        ("day after tomorrow", "2026-12-18"),
        ("today please", "2026-12-16"),
        ("on friday", "2026-12-18"),
        ("next wednesday", "2026-12-23"),  # same weekday means next week
        ("2027-02-01", "2027-02-01"),
        ("dec 23rd", "2026-12-23"),
        ("5 january", "2027-01-05"),  # nearest January 5th
        ("parking on dec 14", "2026-12-14"),  # recent past stays in this year
        ("12/30", "2026-12-30"),
        ("1/2/27", "2027-01-02"),
        ("no date here", None),
    ],
)
def test_parse_date(text, expected):
    assert parse_date(text, TODAY) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("3pm", "15:00"),
        ("at 9:30 am", "09:30"),
        ("12am", "00:00"),
        ("noon", "12:00"),
        ("13:45", "13:45"),
        ("at 3", "15:00"),
        ("at 10", "10:00"),
        ("for 3 people", None),
    ],
)
def test_parse_time(text, expected):
    assert parse_time(text) == expected


def test_durations():
    assert parse_duration_minutes("for an hour") == 60
    assert parse_duration_minutes("half an hour") == 30
    assert parse_duration_minutes("90 minutes") == 90
    assert parse_duration_minutes("two hours") == 120
    assert parse_duration_days("for 2 weeks") == 14
    assert parse_duration_days("6 months") == 180
    assert parse_duration_days("permanently") == 9999
    assert parse_duration_days("nothing") is None


@pytest.mark.parametrize(
    "text,answering,expected",
    [
        ("$1,200.50 for flights", False, 1200.5),
        ("45 dollars", False, 45),
        ("usd 300", False, 300),
        ("$2k", False, 2000),
        ("room 4", False, None),
        ("200", True, 200),
        ("it was 19.99", True, 19.99),
        ("12/30", True, None),
        ("at 3pm", True, None),
    ],
)
def test_parse_amount(text, answering, expected):
    assert parse_amount(text, answering) == expected


def test_parse_count():
    assert parse_count("for 6 people") == 6
    assert parse_count("three of us") == 3
    assert parse_count("8", answering=True) == 8
    assert parse_count("8") is None


def test_parse_ticket():
    assert parse_ticket("status of inc-1234") == "INC-1234"
    assert parse_ticket("ticket #5521") == "INC-5521"
    assert parse_ticket("case number 7781") == "INC-7781"
    assert parse_ticket("no ticket") is None


def test_match_enum_aliases_longest_first_and_typos():
    values = {"customer data warehouse": ["customer data", "dwh"], "billing system": ["billing"]}
    assert match_enum("look at customer data about billing", values) == "customer data warehouse"
    assert match_enum("need DWH access", values) == "customer data warehouse"
    assert match_enum("photoshp", {"Adobe Photoshop": ["photoshop"]}) == "Adobe Photoshop"
    assert match_enum("product", {"production database": ["prod"]}) is None


def test_justification():
    spec = SlotSpec("justification", "text")
    assert parse_text("access please because I'm on call", spec) == "because I'm on call"
    assert parse_text("dwh access to build the churn report", spec) == "to build the churn report"
    assert parse_text("access to billing", spec) is None
