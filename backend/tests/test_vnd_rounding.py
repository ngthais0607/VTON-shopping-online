from decimal import Decimal

import pytest

from app.core.money import to_vnd_amount


@pytest.mark.parametrize("convert", [Decimal, float, int, str])
@pytest.mark.parametrize("value,expected", [("0", 0), ("1", 1), ("100", 100)])
def test_vnd_helper_accepts_all_supported_types(convert, value, expected):
    assert to_vnd_amount(convert(value)) == expected


@pytest.mark.parametrize(
    "value,expected", [(0.49, 0), (0.5, 1), (0.51, 1), (1.5, 2), (2.5, 3)]
)
def test_vnd_helper_uses_half_up(value, expected):
    assert to_vnd_amount(value) == expected
