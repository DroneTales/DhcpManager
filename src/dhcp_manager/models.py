"""Application user model."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    can_view_config: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    can_edit_config: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    can_change_own_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    # "auto" follows Accept-Language; otherwise "ru" or "en".
    language: Mapped[str] = mapped_column(
        String(10), nullable=False, default="auto", server_default="auto"
    )
    # "system" follows prefers-color-scheme; otherwise "light" or "dark".
    theme: Mapped[str] = mapped_column(
        String(10), nullable=False, default="system", server_default="system"
    )
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    @property
    def may_view_config(self) -> bool:
        return self.is_admin or self.can_view_config

    @property
    def may_edit_config(self) -> bool:
        return self.is_admin or self.can_edit_config

    @property
    def may_change_password(self) -> bool:
        return self.is_admin or self.can_change_own_password

    @property
    def display_role(self) -> str:
        return "Администратор" if self.is_admin else "Пользователь"
