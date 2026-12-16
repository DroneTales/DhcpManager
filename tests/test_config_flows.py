from __future__ import annotations

from dhcp_manager_isc.parser import parse_config

from tests.helpers import (
    BASE_CONFIG,
    AppHarness,
    form_data,
    login_admin,
    reservation_form_values,
    submit_and_apply,
    token_from,
)


def _apply_preview(client, location: str):
    preview = client.get(location)
    assert preview.status_code == 200, preview.text[:1000]
    return client.post(
        f"{location}/apply",
        data={"csrf_token": token_from(preview)},
        follow_redirects=False,
    )


def test_add_reservation_preview_apply(tmp_path):
    env = AppHarness(tmp_path)
    original = env.config_path.read_text()
    with env.session() as client:
        login_admin(client)
        data = form_data(
            client,
            "/records/new",
            name="printer",
            mac="02:00:00:00:00:20",
            ip="192.0.2.21",
        )
        response = client.post("/records/new", data=data, follow_redirects=False)
        assert response.status_code == 303
        location = response.headers["location"]
        assert location.startswith("/changes/")

        # The config is untouched until the explicit confirmation.
        assert env.config_path.read_text() == original
        assert env.backend.applied == 0
        preview = client.get(location)
        assert preview.status_code == 200
        assert "Добавление закрепления «printer»" in preview.text
        assert "+host printer {" in preview.text
        assert "+    fixed-address 192.0.2.21;" in preview.text
        # preview must not change anything either
        assert env.config_path.read_text() == original

        result = client.post(
            f"{location}/apply",
            data={"csrf_token": token_from(preview)},
            follow_redirects=False,
        )
        assert result.status_code == 303
        assert result.headers["location"] == "/records"
        assert env.backend.applied == 1
        saved = env.config_path.read_text()
        assert "host printer {" in saved
        assert "hardware ethernet 02:00:00:00:00:20;" in saved
        assert "fixed-address 192.0.2.21;" in saved
        assert client.get("/records").status_code == 200
        assert "printer" in client.get("/records").text
        assert parse_config(saved).reservations[-1].name == "printer"
        # The consumed preview cannot be applied again.
        assert client.get(location).status_code == 404


def test_cancel_preview_leaves_config_unchanged(tmp_path):
    env = AppHarness(tmp_path)
    original = env.config_path.read_text()
    host = parse_config(original).reservations[0]
    with env.session() as client:
        login_admin(client)
        data = form_data(
            client,
            "/records/0/edit",
            **reservation_form_values(host, name="workstation-renamed"),
        )
        response = client.post("/records/0/edit", data=data, follow_redirects=False)
        assert response.status_code == 303
        location = response.headers["location"]
        preview = client.get(location)
        cancel = client.post(
            f"{location}/cancel",
            data={"csrf_token": token_from(preview)},
            follow_redirects=False,
        )
        assert cancel.status_code == 303
        assert cancel.headers["location"] == "/records/0/edit"
        assert env.config_path.read_text() == original
        assert client.get(location).status_code == 404
        assert env.backend.applied == 0


def test_edit_reservation_and_preserve_unknown_directives(tmp_path):
    config = BASE_CONFIG.replace(
        "max-lease-time 7200;",
        "max-lease-time 7200;\nddns-update-style none;\nclass special {\n"
        "    match if substring(hardware, 1, 3) = 02:00:00;\n}",
    )
    env = AppHarness(tmp_path, config_text=config)
    host = parse_config(config).reservations[0]
    with env.session() as client:
        login_admin(client)
        data = form_data(
            client, "/records/0/edit", **reservation_form_values(host, ip="192.0.2.22")
        )
        response = client.post("/records/0/edit", data=data, follow_redirects=False)
        assert response.status_code == 303
        assert _apply_preview(client, response.headers["location"]).status_code == 303
        saved = env.config_path.read_text()
        assert "fixed-address 192.0.2.22;" in saved
        assert "ddns-update-style none;" in saved
        assert "class special" in saved
        assert "option vendor-encapsulated-options" not in saved
        # Other host fields must be preserved by an edit form.
        parsed = parse_config(saved)
        host = parsed.reservations[0]
        assert host.ip == "192.0.2.22"
        assert host.options.routers == ["192.0.2.1"]
        assert host.options.default_lease_time == 604800


def test_invalid_reservation_is_rejected_before_preview(tmp_path):
    env = AppHarness(tmp_path)
    original = env.config_path.read_text()
    with env.session() as client:
        login_admin(client)
        data = form_data(
            client,
            "/records/new",
            name="conflict",
            mac="02:00:00:00:00:10",
            ip="192.0.2.21",
        )
        response = client.post("/records/new", data=data, follow_redirects=False)
        assert response.status_code == 422
        assert "MAC-адрес уже закреплён" in response.text
        assert env.config_path.read_text() == original
        assert not list(env.settings.pending_dir.glob("*.json"))

        data = form_data(
            client,
            "/records/new",
            name="inpool",
            mac="02:00:00:00:00:42",
            ip="192.0.2.220",
        )
        response = client.post("/records/new", data=data, follow_redirects=False)
        assert response.status_code == 422
        assert "попадает в динамический диапазон" in response.text
        assert env.config_path.read_text() == original


def test_stale_revision_is_rejected(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)
        data = form_data(
            client,
            "/records/new",
            name="newhost",
            mac="02:00:00:00:00:50",
            ip="192.0.2.50",
        )
        # Simulate another editor or a manual change after the form was opened.
        env.config_path.write_text(env.config_path.read_text() + "\n# changed elsewhere\n")
        before = env.config_path.read_text()
        response = client.post("/records/new", data=data, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/records"
        assert env.config_path.read_text() == before
        assert not list(env.settings.pending_dir.glob("*.json"))
        assert "уже изменилась" in client.get("/records").text


def test_native_validation_failure_blocks_preview(tmp_path):
    env = AppHarness(tmp_path)
    original = env.config_path.read_text()
    env.backend.native_ok = False
    with env.session() as client:
        login_admin(client)
        data = form_data(
            client, "/records/new", name="validated", mac="02:00:00:00:00:30", ip="192.0.2.30"
        )
        response = client.post("/records/new", data=data, follow_redirects=False)
        assert response.status_code == 422
        assert "Тестовая ошибка dhcpd -t" in response.text
        assert env.config_path.read_text() == original


def test_unhealthy_backend_blocks_writes_but_allows_reads(tmp_path):
    env = AppHarness(tmp_path, healthy=False)
    original = env.config_path.read_text()
    with env.session() as client:
        login_admin(client)
        assert client.get("/records").status_code == 200
        assert "ISC DHCP недоступен для управления" in client.get("/records").text
        data = form_data(
            client, "/records/new", name="blocked", mac="02:00:00:00:00:31", ip="192.0.2.31"
        )
        response = client.post("/records/new", data=data, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/records"
        assert env.config_path.read_text() == original
        assert "Изменение конфигурации недоступно" in client.get("/records").text
        assert client.get("/settings").status_code == 200
        assert "fieldset disabled" in client.get("/settings").text


def test_csrf_required_for_config_changes(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)
        data = form_data(
            client, "/records/new", name="no-csrf", mac="02:00:00:00:00:32", ip="192.0.2.32"
        )
        data.pop("csrf_token")
        response = client.post("/records/new", data=data, follow_redirects=False)
        assert response.status_code == 400
        assert env.config_path.read_text() == BASE_CONFIG


def test_global_settings_edit(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)
        data = form_data(
            client,
            "/settings",
            domain_name="changed.test",
            default_lease_time="900",
            max_lease_time="7200",
            authoritative="on",
            next_server="192.0.2.5",
            boot_file="pxelinux.0",
        )
        response = client.post("/settings", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text[:1000]
        assert env.config_path.read_text() == BASE_CONFIG
        applied = _apply_preview(client, response.headers["location"])
        assert applied.status_code == 303
        config = parse_config(env.config_path.read_text())
        assert config.authoritative is True
        assert config.server_options.domain_name == "changed.test"
        assert config.server_options.default_lease_time == 900
        assert config.server_options.max_lease_time == 7200
        assert config.next_server == "192.0.2.5"
        assert config.boot_file == "pxelinux.0"
        assert len(config.subnets) == 1
        assert len(config.reservations) == 1


def test_add_network_range_and_pool(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)

        # Create a second subnet together with its primary range.
        data = form_data(
            client,
            "/networks/new",
            network="198.51.100.0",
            netmask="255.255.255.0",
            ranges="198.51.100.100 198.51.100.150",
        )
        response = client.post("/networks/new", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text[:1000]
        assert _apply_preview(client, response.headers["location"]).status_code == 303
        parsed = parse_config(env.config_path.read_text())
        assert len(parsed.subnets) == 2
        assert parsed.subnets[1].pools[0].implicit
        assert parsed.subnets[1].pools[0].ranges[0].start == "198.51.100.100"

        # Add a second range to the primary range of that subnet.
        data = form_data(
            client,
            "/networks/1/ranges/new",
            ranges="198.51.100.151 198.51.100.199",
        )
        response = client.post("/networks/1/ranges/new", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text[:1000]
        assert _apply_preview(client, response.headers["location"]).status_code == 303
        parsed = parse_config(env.config_path.read_text())
        assert len(parsed.subnets[1].pools[0].ranges) == 2

        # Add an explicit pool with its own DNS option to the original subnet.
        data = form_data(
            client,
            "/networks/0/pools/new",
            ranges="192.0.2.100 192.0.2.150",
            routers="192.0.2.1",
            dns_servers="192.0.2.53",
        )
        response = client.post("/networks/0/pools/new", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text[:1000]
        assert _apply_preview(client, response.headers["location"]).status_code == 303
        parsed = parse_config(env.config_path.read_text())
        assert len(parsed.subnets[0].pools) == 2
        pool = parsed.subnets[0].pools[1]
        assert not pool.implicit
        assert pool.options.dns_servers == ["192.0.2.53"]
        assert pool.ranges[0].start == "192.0.2.100"

        # Edit the explicit pool.
        data = form_data(
            client,
            "/networks/0/pools/1/edit",
            ranges="192.0.2.100 192.0.2.160",
            routers="192.0.2.254",
            dns_servers="192.0.2.54, 192.0.2.55",
        )
        response = client.post("/networks/0/pools/1/edit", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text[:1000]
        assert _apply_preview(client, response.headers["location"]).status_code == 303
        parsed = parse_config(env.config_path.read_text())
        pool = parsed.subnets[0].pools[1]
        assert pool.ranges[0].end == "192.0.2.160"
        assert pool.options.routers == ["192.0.2.254"]
        assert pool.options.dns_servers == ["192.0.2.54", "192.0.2.55"]

        # Delete the explicit pool.
        data = form_data(client, "/networks/0/pools/1/edit")
        response = client.post("/networks/0/pools/1/delete", data=data, follow_redirects=False)
        assert response.status_code == 303, response.text[:1000]
        assert _apply_preview(client, response.headers["location"]).status_code == 303
        parsed = parse_config(env.config_path.read_text())
        assert len(parsed.subnets[0].pools) == 1


def test_network_validation_and_revision_protection(tmp_path):
    env = AppHarness(tmp_path)
    original = env.config_path.read_text()
    with env.session() as client:
        login_admin(client)
        # Overlapping subnet is rejected by semantic validation.
        data = form_data(
            client, "/networks/new", network="192.0.2.0", netmask="255.255.255.0"
        )
        response = client.post("/networks/new", data=data, follow_redirects=False)
        assert response.status_code == 422
        assert "пересекается с сетью" in response.text
        assert env.config_path.read_text() == original

        # A network with host records cannot be deleted: validation would make
        # those reservations point outside any configured network.
        form = client.get("/networks/0/edit")
        assert form.status_code == 200
        token = token_from(form)
        revision = form.text.split('name="revision" value="')[1].split('"')[0]
        response = client.post(
            "/networks/0/delete",
            data={"csrf_token": token, "revision": revision},
            follow_redirects=False,
        )
        assert response.status_code == 422
        assert "не принадлежит ни одной настроенной сети" in response.text
        assert env.config_path.read_text() == original


def test_read_only_user_can_view_but_cannot_post(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin:
        login_admin(admin)
        from tests.helpers import create_user

        assert create_user(admin, "reader", "reader-pass-123", view=True).status_code == 303
    with env.session() as reader:
        from tests.helpers import login

        assert login(reader, "reader", "reader-pass-123").status_code == 303
        page = reader.get("/records")
        assert page.status_code == 200
        assert "Добавить закрепление" not in page.text
        assert reader.get("/config").status_code == 200
        assert reader.get("/users").status_code == 403
        data = form_data(reader, "/records/new")
        data.update(name="x", mac="02:00:00:00:00:61", ip="192.0.2.61")
        assert reader.post("/records/new", data=data, follow_redirects=False).status_code == 403


def test_submit_and_apply_helper(tmp_path):
    # A compact end-to-end check of the common staged flow for edits.
    env = AppHarness(tmp_path)
    host = parse_config(env.config_path.read_text()).reservations[0]
    with env.session() as client:
        login_admin(client)
        first, applied = submit_and_apply(
            client, "/records/0/edit", **reservation_form_values(host, name="workstation2")
        )
        assert first.status_code == 303
        assert applied is not None and applied.status_code == 303
        assert "host workstation2 {" in env.config_path.read_text()
