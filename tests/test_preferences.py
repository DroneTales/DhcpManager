from __future__ import annotations

import re
import sqlite3

from dhcp_manager.i18n import (
    detect_language,
    resolve_language,
    resolve_theme_attr,
    translate_text,
)
from dhcp_manager.models import User
from dhcp_manager.security import hash_password
from tests.helpers import (
    ADMIN_PASSWORD,
    INITIAL_PASSWORD,
    AppHarness,
    create_user,
    login,
    login_admin,
    token_from,
)


def _save_preferences(client, language: str, theme: str):
    page = client.get("/profile")
    assert page.status_code == 200
    return client.post(
        "/profile/preferences",
        data={"csrf_token": token_from(page), "language": language, "theme": theme},
        follow_redirects=False,
    )


def test_language_detection_and_translation_helpers():
    assert detect_language("ru-RU,ru;q=0.9,en;q=0.5") == "ru"
    assert detect_language("en-US,en;q=0.9,ru;q=0.8") == "en"
    assert detect_language("fr-FR,fr;q=0.9,ru;q=0.3,en;q=0.2") == "ru"
    assert detect_language("de-DE,de;q=0.9") == "en"
    assert detect_language("") == "en"
    assert detect_language("en;q=0,ru;q=0.5") == "ru"
    assert resolve_language("ru", "en-US") == "ru"
    assert resolve_language("auto", "en-US,en;q=0.9") == "en"
    assert resolve_language("auto", "ru-RU") == "ru"
    assert translate_text("en", "Профиль") == "Profile"
    assert translate_text("ru", "Профиль") == "Профиль"
    assert translate_text("en", "Показано {p0} из {p1}", p0=2, p1=5) == "Showing 2 of 5"
    assert (
        translate_text("en", "Служба isc-dhcp-server работает.")
        == "The isc-dhcp-server service is running."
    )
    assert (
        translate_text(
            "en",
            "Служба isc-dhcp-server работает. "
            "Файл конфигурации /etc/dhcp/dhcpd.conf недоступен для чтения.",
        )
        == "The isc-dhcp-server service is running. "
        "The configuration file /etc/dhcp/dhcpd.conf is not readable."
    )
    assert (
        translate_text("en", "Не удалось запустить dhcpd -t: boom")
        == "Could not run dhcpd -t: boom"
    )
    assert resolve_theme_attr("dark") == "dark"
    assert resolve_theme_attr("system") == "light"


def test_auto_language_follows_browser_header(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin_ru:
        login_admin(admin_ru)
        assert "Закрепления" in admin_ru.get("/records").text

    with env.session("en-US,en;q=0.9") as admin_en:
        assert login(admin_en, "Admin", ADMIN_PASSWORD).status_code == 303
        page = admin_en.get("/records")
        assert page.status_code == 200
        assert "Reservations" in page.text
        assert "Add reservation" in page.text
        assert "Закрепления" not in page.text
        assert '<html lang="en"' in page.text


def test_english_ui_pages_have_no_russian_fragments(tmp_path):
    env = AppHarness(tmp_path)
    with env.session("en-US") as client:
        login_admin(client)
        assert _save_preferences(client, "en", "system").status_code == 303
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
            "/profile",
            "/users",
            "/users/new",
            "/users/1/edit",
            "/config",
        ):
            page = client.get(path)
            assert page.status_code == 200, (path, page.status_code)
            assert not re.search("[А-Яа-яЁё]", page.text), (path, re.findall("[А-Яа-яЁё]+", page.text)[:10])


def test_preferences_are_saved_and_applied(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)
        response = _save_preferences(client, "en", "dark")
        assert response.status_code == 303
        assert response.headers["location"] == "/profile"
        page = client.get("/profile")
        assert page.status_code == 200
        assert '<html lang="en" data-bs-theme="dark" data-theme-preference="dark">' in page.text
        assert "Profile · DHCP Manager" in page.text
        assert "Save preferences" in page.text
        assert "Язык интерфейса" not in page.text
        # Selected options reflect the stored user preferences.
        assert re.search(r'<option value="dark"[^>]*selected', page.text)
        assert re.search(r'<option value="en"[^>]*selected', page.text)
        with env.app.state.session_factory() as db:
            admin = db.query(User).filter(User.username == "Admin").one()
            assert admin.language == "en" and admin.theme == "dark"

        # Explicit English wins over a Russian browser header, including
        # messages from semantic validation.
        data = {"name": "duplicate", "mac": "02:00:00:00:00:10", "ip": "192.0.2.21"}
        page = client.get("/records/new")
        token = token_from(page)
        revision = re.search(r'name="revision" value="([0-9a-f]{64})"', page.text).group(1)
        response = client.post(
            "/records/new",
            data={"csrf_token": token, "revision": revision, **data},
            follow_redirects=False,
        )
        assert response.status_code == 422
        assert "already reserved" in response.text
        assert "уже закреплён" not in response.text

        response = _save_preferences(client, "ru", "light")
        assert response.status_code == 303
        page = client.get("/profile")
        assert '<html lang="ru" data-bs-theme="light" data-theme-preference="light">' in page.text
        assert "Профиль · DHCP Manager" in page.text
        assert "Сохранить настройки" in page.text

        response = _save_preferences(client, "auto", "system")
        assert response.status_code == 303
        page = client.get("/profile")
        assert '<html lang="ru" data-bs-theme="light" data-theme-preference="system">' in page.text
        with env.app.state.session_factory() as db:
            admin = db.query(User).filter(User.username == "Admin").one()
            assert admin.language == "auto" and admin.theme == "system"


def test_preferences_validation_and_csrf(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        login_admin(client)
        page = client.get("/profile")
        response = client.post(
            "/profile/preferences",
            data={"csrf_token": token_from(page), "language": "de", "theme": "dark"},
            follow_redirects=False,
        )
        assert response.status_code == 422
        assert "Недопустимое значение" in response.text
        assert client.get("/profile").text.count('value="de"') == 0
        with env.app.state.session_factory() as db:
            admin = db.query(User).filter(User.username == "Admin").one()
            assert admin.language == "auto" and admin.theme == "system"

        response = client.post(
            "/profile/preferences",
            data={"language": "en", "theme": "dark"},
            follow_redirects=False,
        )
        assert response.status_code == 400
        with env.app.state.session_factory() as db:
            admin = db.query(User).filter(User.username == "Admin").one()
            assert admin.language == "auto"


def test_preferences_available_without_config_permissions(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin:
        login_admin(admin)
        assert create_user(admin, "lightuser", "lightuser-pass", own=True).status_code == 303
    with env.session("en-US") as user:
        assert login(user, "lightuser", "lightuser-pass").status_code == 303
        page = user.get("/profile")
        assert page.status_code == 200
        assert "Interface language" in page.text
        response = _save_preferences(user, "en", "light")
        assert response.status_code == 303
        with env.app.state.session_factory() as db:
            target = db.query(User).filter(User.username == "lightuser").one()
            assert target.language == "en" and target.theme == "light"


def test_existing_users_table_is_migrated(tmp_path):
    env = AppHarness(tmp_path)
    db_path = env.settings.database_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    try:
        connection.executescript(
            """
            CREATE TABLE users (
                id INTEGER NOT NULL PRIMARY KEY,
                username VARCHAR(100) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                is_admin BOOLEAN NOT NULL,
                is_active BOOLEAN NOT NULL,
                can_view_config BOOLEAN NOT NULL,
                can_edit_config BOOLEAN NOT NULL,
                can_change_own_password BOOLEAN NOT NULL,
                must_change_password BOOLEAN NOT NULL,
                session_version INTEGER NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                UNIQUE (username)
            );
            """
        )
        connection.execute(
            """
            INSERT INTO users (
                username, password_hash, is_admin, is_active, can_view_config,
                can_edit_config, can_change_own_password, must_change_password,
                session_version
            ) VALUES (?, ?, 1, 1, 1, 1, 1, 1, 0)
            """,
            ("Admin", hash_password(INITIAL_PASSWORD)),
        )
        connection.commit()
    finally:
        connection.close()
    with env.session() as client:
        assert login(client, "Admin", INITIAL_PASSWORD).status_code == 303
        assert client.get("/", follow_redirects=False).headers["location"] == "/change-password"
        page = client.get("/change-password")
        response = client.post(
            "/change-password",
            data={
                "csrf_token": token_from(page),
                "old_password": INITIAL_PASSWORD,
                "new_password": ADMIN_PASSWORD,
                "confirm_password": ADMIN_PASSWORD,
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert client.get("/records").status_code == 200
        with env.app.state.session_factory() as db:
            admin = db.query(User).filter(User.username == "Admin").one()
            assert admin.language == "auto"
            assert admin.theme == "system"
