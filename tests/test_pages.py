from __future__ import annotations

from tests.helpers import AppHarness, login, login_admin


def test_all_main_pages_render_after_login(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)
        for path in (
            "/records",
            "/records/new",
            "/records/0/edit",
            "/networks",
            "/networks/new",
            "/networks/0/edit",
            "/networks/0/ranges/new",
            "/networks/0/pools/new",
            "/networks/0/pools/0/edit",
            "/settings",
            "/status",
            "/config",
            "/profile",
            "/users",
            "/users/new",
            "/users/1/edit",
        ):
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 200, (path, response.status_code, response.text[:500])
            assert "DHCP Manager" in response.text
        assert "host workstation {" in client.get("/config").text
        assert "option domain-name" in client.get("/settings").text
        assert "workstation" in client.get("/records").text
        assert "Основной диапазон" in client.get("/networks").text
        assert "4.4.3-P1-test" in client.get("/status").text
        assert "Учётные записи" in client.get("/users").text
        # Own reset link redirects to the change-password flow.
        response = client.get("/users/1/reset-password", follow_redirects=False)
        assert response.status_code == 303


def test_login_page_has_no_navigation_or_records(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        page = client.get("/login")
        assert page.status_code == 200
        assert "Вход в DHCP Manager" in page.text
        assert "Закрепления" not in page.text
        assert "csrf_token" in page.text
        # Unauthenticated access is redirected.
        response = client.get("/records", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"


def test_logout_clears_session(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)
        page = client.get("/records")
        token = page.text.split('name="csrf_token" value="')[1].split('"')[0]
        response = client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"
        response = client.get("/records", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"


def test_non_admin_user_cannot_access_users_page(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin:
        login_admin(admin)
        from tests.helpers import create_user

        create_user(admin, "viewer2", "viewer2-pass", view=True)
    with env.session() as viewer:
        assert login(viewer, "viewer2", "viewer2-pass").status_code == 303
        forbidden = viewer.get("/users")
        assert forbidden.status_code == 403
        assert "Доступ запрещён" in forbidden.text
        assert viewer.get("/users/1/edit").status_code == 403


def test_unknown_page_renders_html_error(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)
        response = client.get("/no-such-page")
        assert response.status_code == 404
        assert "Страница не найдена" in response.text
        assert "text/html" in response.headers["content-type"]
