from dhcp_manager_isc.parser import ConfigParseError, parse_config, render_config
from dhcp_manager_isc.validation import validate_config

from dhcp_manager.backends.models import (
    DhcpConfig,
    IpRange,
    Pool,
    ScopeOptions,
    Subnet,
)

CONFIG = """
# Lab DHCP configuration
option domain-name "example.test";

default-lease-time 600;
max-lease-time 7200;

subnet 192.0.2.0 netmask 255.255.255.0 {
    option routers 192.0.2.1;
    option domain-name-servers 192.0.2.1;
    range 192.0.2.200 192.0.2.250;

    pool {
        range 192.0.2.150 192.0.2.199;
        option domain-name-servers 192.0.2.53;
        default-lease-time 3600;
    }
}

host workstation {
    hardware ethernet 02:00:00:00:00:10;
    fixed-address 192.0.2.20;
    option subnet-mask 255.255.255.0;
    option routers 192.0.2.1;
    default-lease-time 604800;
    max-lease-time 2592000;
}
"""


def test_parse_realistic_config():
    config = parse_config(CONFIG)
    assert config.comments == ["# Lab DHCP configuration"]
    assert config.server_options.domain_name == "example.test"
    assert config.server_options.default_lease_time == 600
    assert config.server_options.max_lease_time == 7200
    assert len(config.subnets) == 1
    subnet = config.subnets[0]
    assert subnet.network == "192.0.2.0"
    assert subnet.netmask == "255.255.255.0"
    assert subnet.options.routers == ["192.0.2.1"]
    assert [p.implicit for p in subnet.pools] == [True, False]
    assert subnet.pools[0].ranges == [IpRange(start="192.0.2.200", end="192.0.2.250")]
    assert subnet.pools[1].ranges == [IpRange(start="192.0.2.150", end="192.0.2.199")]
    assert subnet.pools[1].options.dns_servers == ["192.0.2.53"]
    assert len(config.reservations) == 1
    host = config.reservations[0]
    assert host.name == "workstation"
    assert host.mac == "02:00:00:00:00:10"
    assert host.ip == "192.0.2.20"
    assert host.options.default_lease_time == 604800
    assert validate_config(config) == []


def test_render_parse_roundtrip():
    original = parse_config(CONFIG)
    rendered = render_config(original)
    reparsed = parse_config(rendered)
    assert reparsed == original
    # Rendering twice is stable.
    assert render_config(reparsed) == rendered


def test_unknown_statements_are_preserved():
    text = CONFIG.replace(
        "max-lease-time 7200;",
        "max-lease-time 7200;\nddns-update-style none;\n\n"
        "class special {\n    match if substring(hardware, 1, 3) = 00:11:22;\n}\n",
    ).replace(
        "host workstation {",
        "host workstation {\n    option vendor-encapsulated-options 01:04:31:32:33:34;",
    )
    config = parse_config(text)
    assert len(config.extras) == 2
    assert any("ddns-update-style none;" in item for item in config.extras)
    assert any("class special" in item for item in config.extras)
    assert config.reservations[0].extras
    assert "vendor-encapsulated-options" in config.reservations[0].extras[0]
    rendered = render_config(config)
    assert "ddns-update-style none;" in rendered
    assert "class special" in rendered
    assert "vendor-encapsulated-options 01:04:31:32:33:34;" in rendered
    assert parse_config(rendered) == config


def test_parse_error_has_line_number():
    try:
        parse_config("subnet 192.0.2.0 netmask 255.255.255.0 {\n")
    except ConfigParseError as exc:
        assert exc.line == 1
        assert "Строка 1" in str(exc)
    else:
        raise AssertionError("Expected ConfigParseError")


def test_validation_detects_duplicates_and_pool_overlap():
    config = parse_config(CONFIG)
    config.reservations.append(config.reservations[0].model_copy(deep=True))
    config.subnets[0].pools[1].ranges = [
        IpRange(start="192.0.2.190", end="192.0.2.210")
    ]
    messages = [issue.message for issue in validate_config(config)]
    assert any("имя закрепления уже используется" in message for message in messages)
    assert any("MAC-адрес уже закреплён" in message for message in messages)
    assert any("IP-адрес 192.0.2.20 уже закреплён" in message for message in messages)
    assert any("пересекается" in message for message in messages)


def test_validation_rejects_host_in_dynamic_pool_and_bad_mac():
    config = parse_config(CONFIG)
    config.reservations[0].ip = "192.0.2.220"
    config.reservations[0].mac = "not-a-mac"
    messages = [issue.message for issue in validate_config(config)]
    assert any("попадает в динамический диапазон" in message for message in messages)
    assert any("MAC-адрес должен иметь вид" in message for message in messages)


def test_validation_checks_subnet_limits():
    config = parse_config(CONFIG)
    config.subnets[0].pools[0].ranges[0].end = "192.0.2.255"
    messages = [issue.message for issue in validate_config(config)]
    assert any("выходит за пределы адресов узлов" in message for message in messages)


def test_from_model_creation():
    config = DhcpConfig(
        authoritative=True,
        server_options=ScopeOptions(domain_name="example.test"),
        subnets=[
            Subnet(
                network="192.0.2.0",
                netmask="255.255.255.0",
                options=ScopeOptions(),
                pools=[
                    Pool(
                        implicit=True,
                        ranges=[IpRange(start="192.0.2.100", end="192.0.2.150")],
                    )
                ],
            )
        ],
    )
    assert "authoritative;" in render_config(config)
