import pytest
from solution import is_valid_ipv4


@pytest.mark.parametrize(
    "address",
    ["0.0.0.0", "127.0.0.1", "192.168.1.1", "255.255.255.255", "10.0.0.255", "1.2.3.4",
     "100.20.3.0", "249.250.199.200"],
)
def test_valid(address: str) -> None:
    assert is_valid_ipv4(address) is True


@pytest.mark.parametrize(
    "address",
    ["", "1.2.3", "1.2.3.4.5", "256.0.0.1", "1.2.3.256", "300.300.300.300", "01.2.3.4",
     "1.2.3.04", "1.2.00.4", "1..3.4", ".1.2.3", "1.2.3.", "a.b.c.d", "1.2.3.4a",
     " 1.2.3.4", "1.2.3.4 ", "1.2 .3.4", "+1.2.3.4", "1.-2.3.4", "1,2,3,4", "...",
     "1.2.3.4.", "1e2.0.0.1", "0x1.0.0.1"],
)
def test_invalid(address: str) -> None:
    assert is_valid_ipv4(address) is False
