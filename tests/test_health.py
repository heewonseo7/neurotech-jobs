from datetime import date
from ntj import health, reu


def test_empty_board_requires_confirmation_on_later_day():
    records = {}
    d1, d2 = date(2026, 12, 26), date(2026, 12, 27)
    assert not health.record(records, "X|ats", d1, 0, 5)
    assert not health.record(records, "X|ats", d1, 0, 5)
    assert health.record(records, "X|ats", d2, 0, 5)


def test_failure_resets_empty_confirmation():
    records = {}
    d1, d2 = date(2026, 12, 26), date(2026, 12, 27)
    assert not health.record(records, "X|ats", d1, 0, 5)
    assert not health.record(records, "X|ats", d1, None, 5, "timeout")
    assert not health.record(records, "X|ats", d2, 0, 5)


def test_program_deadline_is_not_rolled_forward():
    program = {"cycle": "2027", "opens": "2026-11-01", "deadline": "2027-02-01"}
    assert reu.program_status(program, date(2026, 10, 31)) == "Upcoming"
    assert reu.program_status(program, date(2026, 12, 26)) == "Deadline listed"
    assert reu.program_status(program, date(2027, 2, 2)) == "Deadline passed"
    assert reu.program_status(program, date(2028, 1, 1)) == "New cycle unverified"
