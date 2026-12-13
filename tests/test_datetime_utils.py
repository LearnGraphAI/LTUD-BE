from datetime import datetime, timezone, timedelta

import pytest

from app.utils.datetime_utils import iso_utc, parse_iso_utc, to_utc


def test_utc_serialization_and_nullable_timestamp():
    moment = datetime(2023, 11, 15, 5, 13, 20, 123456, tzinfo=timezone(timedelta(hours=7)))
    assert iso_utc(moment) == "2023-11-14T22:13:20.123Z"
    assert iso_utc(None) is None


def test_parse_requires_explicit_timezone_and_normalizes_offset():
    assert parse_iso_utc("2023-11-15T05:13:20.123+07:00") == datetime(2023, 11, 14, 22, 13, 20, 123000, tzinfo=timezone.utc)
    for value in ("2023-11-15T05:13:20", "not a date", "2023-11-15"):
        with pytest.raises(ValueError):
            parse_iso_utc(value)
    with pytest.raises(ValueError):
        to_utc(datetime(2023, 11, 15, 5, 13, 20))
