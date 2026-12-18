"""First-run administrator creation."""

from __future__ import annotations

import logging
import os
import secrets

from sqlalchemy.orm import Session, sessionmaker

from .config import AppSettings
from .models import User
from .security import hash_password

logger = logging.getLogger(__name__)


def ensure_default_admin(
    session_factory: sessionmaker[Session], settings: AppSettings
) -> str | None:
    """Create the only initial user if the users table is empty.

    Returns the temporary password when a user was created. The password is
    also written to a root/service-owned file; it is never stored in clear
    text in the database.
    """
    with session_factory() as db:
        if db.query(User).count() > 0:
            return None
        password = settings.initial_admin_password or secrets.token_urlsafe(12)
        admin = User(
            username="Admin",
            password_hash=hash_password(password),
            is_admin=True,
            is_active=True,
            can_view_config=True,
            can_edit_config=True,
            can_change_own_password=True,
            must_change_password=True,
        )
        db.add(admin)
        db.commit()
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.initial_password_file.write_text(
            "DHCP Manager: temporary password for user Admin\n"
            f"Username: Admin\nPassword: {password}\n"
            "You will be required to change this password at first sign-in.\n",
            encoding="utf-8",
        )
        os.chmod(settings.initial_password_file, 0o600)
    except OSError:
        logger.exception("Could not write the initial password file")
    logger.warning(
        "Created initial administrator Admin with a temporary password. "
        "The password is in %s",
        settings.initial_password_file,
    )
    return password


def remove_initial_password_file(settings: AppSettings) -> None:
    try:
        settings.initial_password_file.unlink(missing_ok=True)
    except OSError:
        pass
