from __future__ import annotations

import re
from types import SimpleNamespace

from dhcp_manager.routers.records import _sort_rows_by_ip
from tests.helpers import AppHarness, login_admin

SORT_CONFIG = """
option domain-name "example.test";
default-lease-time 600;
max-lease-time 7200;

subnet 192.0.2.0 netmask 255.255.255.0 {
    option routers 192.0.2.1;
    option domain-name-servers 192.0.2.1;
    range 192.0.2.200 192.0.2.250;
}

host high {
    hardware ethernet 02:00:00:00:00:01;
    fixed-address 192.0.2.100;
}

host low-nine {
    hardware ethernet 02:00:00:00:00:02;
    fixed-address 192.0.2.9;
}

host low-ten {
    hardware ethernet 02:00:00:00:00:03;
    fixed-address 192.0.2.10;
}

host low-two {
    hardware ethernet 02:00:00:00:00:04;
    fixed-address 192.0.2.2;
}
"""


def _desktop_ips(response) -> list[str]:
    desktop = response.text.split('class="d-md-none p-3"', 1)[0]
    return re.findall(r'<span class="badge badge-soft mono fs-6">([^<]+)</span>', desktop)


def test_records_are_sorted_by_ip_numerically_by_default(tmp_path):
    env = AppHarness(tmp_path, config_text=SORT_CONFIG)
    with env.session() as client:
        login_admin(client)
        page = client.get("/records")
        assert page.status_code == 200
        assert _desktop_ips(page) == ["192.0.2.2", "192.0.2.9", "192.0.2.10", "192.0.2.100"]
        assert 'aria-sort="ascending"' in page.text
        assert 'href="/records?sort=ip&amp;dir=desc"' in page.text

        page = client.get("/records?sort=ip&dir=desc")
        assert page.status_code == 200
        assert _desktop_ips(page) == ["192.0.2.100", "192.0.2.10", "192.0.2.9", "192.0.2.2"]
        assert 'aria-sort="descending"' in page.text
        assert 'href="/records?sort=ip&amp;dir=asc"' in page.text

        # Unknown direction falls back to ascending, it never breaks the page.
        page = client.get("/records?sort=ip&dir=unexpected")
        assert page.status_code == 200
        assert _desktop_ips(page) == ["192.0.2.2", "192.0.2.9", "192.0.2.10", "192.0.2.100"]


def test_ip_sort_preserves_search_filter_and_direction(tmp_path):
    env = AppHarness(tmp_path, config_text=SORT_CONFIG)
    with env.session() as client:
        login_admin(client)
        page = client.get("/records?q=low&sort=ip&dir=desc")
        assert page.status_code == 200
        assert _desktop_ips(page) == ["192.0.2.10", "192.0.2.9", "192.0.2.2"]
        assert '<input type="hidden" name="dir" value="desc">' in page.text
        assert '<input type="hidden" name="sort" value="ip">' in page.text
        assert 'href="/records?sort=ip&amp;dir=asc&amp;q=low"' in page.text
        assert 'href="/records?sort=ip&amp;dir=desc"' in page.text


def test_sort_puts_invalid_reservation_ips_last():
    rows = [
        {"reservation": SimpleNamespace(ip="192.0.2.10")},
        {"reservation": SimpleNamespace(ip="not-an-ip")},
        {"reservation": SimpleNamespace(ip="192.0.2.2")},
    ]
    assert [row["reservation"].ip for row in _sort_rows_by_ip(rows)] == [
        "192.0.2.2",
        "192.0.2.10",
        "not-an-ip",
    ]
    assert [row["reservation"].ip for row in _sort_rows_by_ip(rows, "desc")] == [
        "192.0.2.10",
        "192.0.2.2",
        "not-an-ip",
    ]

