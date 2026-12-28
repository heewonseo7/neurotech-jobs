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


def test_partial_drop_requires_same_jobs_on_a_later_day():
    records = {}
    key = "X|ats"
    assert health.record(records, key, date(2026, 12, 23), 20, 20)
    for _ in range(2):
        assert not health.record(records, key, date(2026, 12, 24), 1, 20, ids=["A"])
    assert records[key]["status"] == "partial_pending"
    assert records[key]["last_success"] == "2026-12-23"
    assert not health.record(records, key, date(2026, 12, 25), 1, 20, ids=["B"])
    assert health.record(records, key, date(2026, 12, 26), 1, 20, ids=["B"])
    assert records[key]["status"] == "ok"


def test_partial_drop_resets_on_recovery_or_error():
    records = {}
    key = "X|ats"
    assert not health.record(records, key, date(2026, 12, 21), 1, 20)
    assert health.record(records, key, date(2026, 12, 22), 19, 20)
    assert not health.record(records, key, date(2026, 12, 23), 1, 19)
    assert not health.record(records, key, date(2026, 12, 24), None, 19, "timeout")
    assert not health.record(records, key, date(2026, 12, 25), None, 19, "timeout")
    assert records[key]["error_since"] == "2026-12-24"
    assert not health.record(records, key, date(2026, 12, 26), 1, 19)
    assert health.record(records, key, date(2026, 12, 27), 1, 2)


def test_review_warning_does_not_replace_deadline_status():
    program = {"cycle": "2027", "deadline": "2027-02-01", "review_note": "Check dates"}
    assert reu.program_status(program, date(2027, 2, 1)) == "Deadline listed"
    assert reu.program_status(program, date(2027, 2, 2)) == "Deadline passed"
