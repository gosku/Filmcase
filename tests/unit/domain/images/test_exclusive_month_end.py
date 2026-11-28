from datetime import datetime, timezone

import pytest

from src.domain.images.timeline_queries import exclusive_month_end


class TestExclusiveMonthEnd:
    def test_returns_the_first_moment_of_the_next_month(self) -> None:
        assert exclusive_month_end(year_month="2026-03", tz=timezone.utc) == datetime(
            2026, 4, 1, tzinfo=timezone.utc
        )

    def test_december_rolls_into_the_next_year(self) -> None:
        assert exclusive_month_end(year_month="2026-12", tz=timezone.utc) == datetime(
            2027, 1, 1, tzinfo=timezone.utc
        )

    def test_rejects_an_out_of_range_month(self) -> None:
        with pytest.raises(ValueError):
            exclusive_month_end(year_month="2026-13", tz=timezone.utc)

    def test_rejects_a_malformed_value(self) -> None:
        with pytest.raises(ValueError):
            exclusive_month_end(year_month="nope", tz=timezone.utc)
