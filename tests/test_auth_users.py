from __future__ import annotations

from dhcp_manager.models import User
from tests.helpers import (
    ADMIN_PASSWORD,
    INITIAL_PASSWORD,
    AppHarness,
    create_user,
    get_token,
    login,
    login_admin,
    token_from,
)


def _user_id(env: AppHarness, username: str) -> int:
    with env.app.state.session_factory() as db:
        return db.query(User).filter(User.username == username).one().id


def test_first_run_creates_admin_and_forces_password_change(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        assert env.settings.initial_password_file.exists()
        assert INITIAL_PASSWORD in env.settings.initial_password_file.read_text()
        with env.app.state.session_factory() as db:
            admin = db.query(User).filter(User.username == "Admin").one()
            assert admin.is_admin and admin.must_change_password
            assert admin.password_hash != INITIAL_PASSWORD

        response = login(client, "Admin", INITIAL_PASSWORD)
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        for path in ("/records", "/networks", "/settings", "/users", "/status", "/config", "/profile"):
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 303
            assert response.headers["location"] == "/change-password"

        page = client.get("/change-password")
        assert page.status_code == 200
        assert "временным паролем" in page.text
        token = token_from(page)
        response = client.post(
            "/change-password",
            data={
                "csrf_token": token,
                "old_password": INITIAL_PASSWORD,
                "new_password": "short",
                "confirm_password": "short",
            },
            follow_redirects=False,
        )
        assert response.status_code == 422
        assert "не менее 8" in response.text

        token = token_from(page)
        response = client.post(
            "/change-password",
            data={
                "csrf_token": token,
                "old_password": INITIAL_PASSWORD,
                "new_password": ADMIN_PASSWORD,
                "confirm_password": ADMIN_PASSWORD,
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        assert not env.settings.initial_password_file.exists()
        assert client.get("/records").status_code == 200
        with env.app.state.session_factory() as db:
            admin = db.query(User).filter(User.username == "Admin").one()
            assert not admin.must_change_password

    with env.session() as fresh:
        assert login(fresh, "Admin", INITIAL_PASSWORD).status_code == 401
        assert login(fresh, "Admin", ADMIN_PASSWORD).status_code == 303


def test_login_rate_limit_and_csrf(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as client:
        response = client.post(
            "/login", data={"username": "Admin", "password": INITIAL_PASSWORD}, follow_redirects=False
        )
        assert response.status_code == 400
        token = get_token(client, "/login")
        for _ in range(5):
            response = client.post(
                "/login",
                data={"csrf_token": token, "username": "Admin", "password": "wrong-password"},
                follow_redirects=False,
            )
            assert response.status_code == 401
        response = client.post(
            "/login",
            data={"csrf_token": token, "username": "Admin", "password": INITIAL_PASSWORD},
            follow_redirects=False,
        )
        assert response.status_code == 429
        assert "Слишком много попыток" in response.text


def test_permissions_follow_flags_and_edit_implies_view(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin:
        login_admin(admin)
        assert create_user(admin, "viewer", "viewer-pass-123", view=True).status_code == 303
        assert create_user(admin, "editor", "editor-pass-123", edit=True).status_code == 303
        assert create_user(admin, "noaccess", "noaccess-pass-123", own=True).status_code == 303
        assert create_user(
            admin, "disabled", "disabled-pass-123", view=True, active=False
        ).status_code == 303

    with env.session() as viewer:
        assert login(viewer, "viewer", "viewer-pass-123").status_code == 303
        page = viewer.get("/records")
        assert page.status_code == 200
        form = viewer.get("/records/new")
        assert form.status_code == 200
        assert "fieldset disabled" in form.text
        data = {
            "csrf_token": token_from(form),
            "revision": form.text.split('name="revision" value="')[1].split('"')[0],
            "name": "should-not-be-created",
            "mac": "02:00:00:00:00:99",
            "ip": "192.0.2.99",
        }
        assert viewer.post("/records/new", data=data, follow_redirects=False).status_code == 403
        assert viewer.get("/users").status_code == 403
        assert viewer.get("/users/new").status_code == 403
        assert "Нет права" not in viewer.get("/records").text

    with env.session() as editor:
        assert login(editor, "editor", "editor-pass-123").status_code == 303
        # edit implied view when the user was saved
        assert editor.get("/records").status_code == 200
        assert editor.get("/networks").status_code == 200
        assert editor.get("/users").status_code == 403
        page = editor.get("/records/new")
        assert "fieldset disabled" not in page.text
        data = {
            "csrf_token": token_from(page),
            "revision": page.text.split('name="revision" value="')[1].split('"')[0],
            "name": "editor-created",
            "mac": "02:00:00:00:00:98",
            "ip": "192.0.2.98",
        }
        response = editor.post("/records/new", data=data, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"].startswith("/changes/")

    with env.session() as noaccess:
        assert login(noaccess, "noaccess", "noaccess-pass-123").status_code == 303
        root = noaccess.get("/", follow_redirects=False)
        assert root.status_code == 303 and root.headers["location"] == "/profile"
        assert noaccess.get("/profile").status_code == 200
        assert noaccess.get("/records").status_code == 403
        assert noaccess.get("/settings").status_code == 403
        assert noaccess.get("/users").status_code == 403

    with env.session() as disabled:
        response = login(disabled, "disabled", "disabled-pass-123")
        assert response.status_code == 401
        assert disabled.get("/records", follow_redirects=False).status_code == 303


def test_forced_password_change_for_user_without_own_password_permission(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin:
        login_admin(admin)
        assert create_user(
            admin,
            "forced",
            "temporary-pass-1",
            view=True,
            own=False,
            must_change=True,
        ).status_code == 303

    with env.session() as user:
        assert login(user, "forced", "temporary-pass-1").status_code == 303
        assert user.get("/records", follow_redirects=False).headers["location"] == "/change-password"
        page = user.get("/change-password")
        assert page.status_code == 200
        response = user.post(
            "/change-password",
            data={
                "csrf_token": token_from(page),
                "old_password": "temporary-pass-1",
                "new_password": "own-new-password-2",
                "confirm_password": "own-new-password-2",
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert user.get("/records").status_code == 200
        # The persistent self-change permission is still disabled.
        assert user.get("/change-password", follow_redirects=False).status_code == 403


def test_admin_can_reset_password_and_sessions_are_invalidated(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin:
        login_admin(admin)
        create_user(admin, "viewer", "viewer-old-pass", view=True)
        viewer_id = _user_id(env, "viewer")

    with env.session() as viewer:
        assert login(viewer, "viewer", "viewer-old-pass").status_code == 303
        assert viewer.get("/records").status_code == 200

        with env.session() as admin2:
            assert login(admin2, "Admin", ADMIN_PASSWORD).status_code == 303
            page = admin2.get(f"/users/{viewer_id}/reset-password")
            assert page.status_code == 200
            response = admin2.post(
                f"/users/{viewer_id}/reset-password",
                data={
                    "csrf_token": token_from(page),
                    "new_password": "viewer-reset-pass",
                    "must_change_password": "on",
                },
                follow_redirects=False,
            )
            assert response.status_code == 303

        # Existing session is invalidated by session_version increment.
        response = viewer.get("/records", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"
        assert login(viewer, "viewer", "viewer-old-pass").status_code == 401
        response = login(viewer, "viewer", "viewer-reset-pass")
        assert response.status_code == 303
        assert viewer.get("/records", follow_redirects=False).headers["location"] == "/change-password"


def test_admin_user_management_protections_and_validation(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin:
        login_admin(admin)
        admin_id = _user_id(env, "Admin")
        assert create_user(admin, "a", "password-123").status_code == 422
        assert create_user(admin, "validuser", "short").status_code == 422
        duplicate = create_user(admin, "validuser", "valid-password-1")
        assert duplicate.status_code == 303
        assert create_user(admin, "validuser", "valid-password-2").status_code == 422

        # The administrator cannot delete or demote their own account via the UI.
        page = admin.get("/users")
        assert page.status_code == 200
        response = admin.post(
            f"/users/{admin_id}/delete",
            data={"csrf_token": token_from(page)},
            follow_redirects=False,
        )
        assert response.status_code == 303
        with env.app.state.session_factory() as db:
            assert db.get(User, admin_id) is not None

        page = admin.get(f"/users/{admin_id}/edit")
        data = {
            "csrf_token": token_from(page),
            "username": "Admin",
            "can_view_config": "on",
            "can_edit_config": "on",
            "can_change_own_password": "on",
            "is_active": "on",
            # is_admin intentionally omitted: backend must refuse.
        }
        response = admin.post(f"/users/{admin_id}/edit", data=data, follow_redirects=False)
        assert response.status_code == 422
        assert "Нельзя снять права администратора" in response.text

        # CSRF protection applies to user management as well.
        response = admin.post(
            "/users/new",
            data={"username": "without-token", "password": "valid-password-1"},
            follow_redirects=False,
        )
        assert response.status_code == 400

        # Deleting a regular user works.
        target_id = _user_id(env, "validuser")
        token = token_from(admin.get("/users"))
        response = admin.post(
            f"/users/{target_id}/delete",
            data={"csrf_token": token},
            follow_redirects=False,
        )
        assert response.status_code == 303
        with env.app.state.session_factory() as db:
            assert db.get(User, target_id) is None


def test_admin_can_force_password_change_for_existing_user(tmp_path):
    env = AppHarness(tmp_path)
    with env.session() as admin:
        login_admin(admin)
        create_user(admin, "viewer3", "viewer3-old-pass", view=True)
        user_id = _user_id(env, "viewer3")

    with env.session() as user:
        assert login(user, "viewer3", "viewer3-old-pass").status_code == 303
        assert user.get("/records").status_code == 200

        with env.session() as admin2:
            assert login(admin2, "Admin", ADMIN_PASSWORD).status_code == 303
            page = admin2.get(f"/users/{user_id}/edit")
            assert page.status_code == 200
            response = admin2.post(
                f"/users/{user_id}/edit",
                data={
                    "csrf_token": token_from(page),
                    "username": "viewer3",
                    "is_active": "on",
                    "can_view_config": "on",
                    "can_change_own_password": "on",
                    "must_change_password": "on",
                },
                follow_redirects=False,
            )
            assert response.status_code == 303

        response = user.get("/records", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/change-password"
