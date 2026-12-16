"""Console entry point for the DHCP Manager web service."""

from __future__ import annotations

import logging

import uvicorn

from .config import AppSettings


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = AppSettings.from_env()
    uvicorn.run(
        "dhcp_manager.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
        log_level="info",
    )


if __name__ == "__main__":
    main()

