# DHCP Manager

A standalone web interface for managing DHCP server configuration.
The first version works with **ISC DHCP** on Debian/Raspberry Pi OS, while the
application core does not know about its configuration format: support for a
specific server is provided by a separate backend module.

**The source of truth is the native DHCP configuration.** DHCP Manager does not
keep its own database of devices, networks, or pools. SQLite is used only for
user accounts, their preferences, and sessions.

<img width="1280" height="640" alt="DHCP Manager" src=".github/social-preview.png" />

## Features

- sign-in with a username and password (bcrypt, signed HttpOnly sessions);
- forced temporary-password change on first sign-in;
- an administrator with full access;
- independent permissions for other users:
  - view configuration;
  - edit configuration (implies view access);
  - change own password;
- user management: create, edit, disable, delete, and reset a password with a
  forced change at the next sign-in;
- global DHCP settings: authoritative, options, lease time, next-server, and
  filename;
- multiple subnets, masks, routers, DNS, domains, NTP, broadcast, and per-subnet
  lease times;
- dynamic ranges and pools, with per-pool options;
- `host` reservations: name, MAC, IPv4, and per-host options;
- sorting of the reservation list by name, IPv4, effective gateway, and DNS in
  ascending or descending order; IP values are compared numerically;
- desktop-only bulk gateway change for reservations: set gateway and DNS to
  one new address, preview the combined diff, and apply through the normal
  safety flow;
- semantic validation before generating changes: duplicate addresses and MACs,
  overlapping networks and ranges, out-of-network ranges, reservations inside a
  dynamic pool, and other errors;
- diff preview before applying;
- candidate validation with `dhcpd -t`;
- backup, atomic replacement, `isc-dhcp-server` restart, health check, and
  automatic rollback;
- backend module and ISC DHCP status, including a startup check;
- preservation of unsupported directives: they are kept in the file and shown
  read-only;
- interface language in the user profile: Russian, English, or automatic based
  on the browser's `Accept-Language` header;
- interface theme in the user profile: system, light, or dark;
- responsive layout and localized form, validation, and status messages.

### Screenshots

![Reservations list](docs/screenshots/01-records.png)

![Networks and pools](docs/screenshots/02-networks.png)

![Change preview](docs/screenshots/03-preview.png)

![Profile: interface language and theme](docs/screenshots/06-profile.png)

## Current limitations

- comparison with Home Network Inventory;
- client leases and statistics;
- an editor for shared networks, classes, failover, DDNS, OMAPI, and hooks;
- IPv6 and client identifiers (IPv4 and MAC only for now);
- arbitrary custom DHCP options (unknown `option ...` statements are preserved
  but cannot be edited through the form);
- interface configuration from `/etc/default/isc-dhcp-server`.

These directives can still be used manually: the parser preserves unknown
blocks and statements when the configuration is edited through the interface.

## Architecture

```text
FastAPI / Jinja / Bootstrap
          │
          ▼
dhcp_manager.backends.models — shared DHCP model
          │
          ▼
DhcpBackend contract + entry point registry
          ├── dhcp_manager_isc  (in this repository)
          └── future adapters: Kea, dnsmasq, …
```

The core (`src/dhcp_manager`) works with the backend-agnostic `DhcpConfig` model
and calls the backend through this contract:

```python
probe() -> BackendProbe
load_config() -> ConfigSnapshot
validate_config(DhcpConfig, language="ru") -> list[ValidationIssue]
render_config(DhcpConfig) -> str
validate_native(candidate_text) -> ValidationResult
apply_config(candidate_text, expected_revision) -> ApplyResult
```

A backend module is registered in the `dhcp_manager.backends` entry point
group. The ISC adapter is a separate installable package in
`plugins/isc_dhcp` and is registered as `isc_dhcp`.

### ISC adapter

- `parser.py` is a small parser for the supported subset of `dhcpd.conf`:
  global options, lease times, `subnet`, `range`, `pool`, `host`, and `option`.
  Unknown blocks and statements are preserved as source text.
- `validation.py` implements semantic validation.
- `system.py` runs `dhcpd -t`, creates backups, writes files atomically, runs
  `systemctl restart`, checks UDP/67, and rolls back on failure.
- `ctl.py` is the root helper. It reads one JSON request from stdin, accepts
  only the `probe`, `validate`, and `apply` operations, and never invokes a
  shell.

The reservation list, networks, and settings are re-read from the file every
time a page is opened. If the file was edited manually, the interface notices
and refuses to apply a form opened before the change (SHA-256 revision check).

### Applying changes

1. The form changes the in-memory model, which is then validated semantically.
2. The candidate is rendered to text and checked with `dhcpd -t`.
3. The candidate and diff are stored as a temporary preview for 30 minutes.
4. After confirmation, the helper verifies the revision again, creates a
   backup, atomically replaces the file, and restarts the service.
5. If the service does not become active or does not listen on UDP/67, the
   previous file is restored, the service is restarted, and the user sees an
   error.

The latest 30 backups are kept in
`/var/lib/dhcp-manager/backups/dhcpd.conf.<timestamp>.bak`.

## Installing on a DHCP server

Requirements: Linux with systemd, Python ≥ 3.11, installed and running ISC DHCP
(`isc-dhcp-server`), `sudo`, and `nginx` for HTTPS publication.

```bash
# on Raspberry Pi, from a checkout of the repository
sudo ./deploy/install.sh
```

The script:

- creates the `dhcp-manager` system user;
- copies the application to `/opt/dhcp-manager` (owned by root);
- creates a venv and installs the core and the ISC adapter;
- creates `/var/lib/dhcp-manager` and
  `/etc/dhcp-manager/dhcp-manager.env`;
- grants `dhcp-manager` permission to run only
  `/opt/dhcp-manager/.venv/bin/dhcp-manager-isc-ctl` via passwordless sudo;
- installs and starts `dhcp-manager.service` on `127.0.0.1:8440`.

The script **does not modify** `/etc/dhcp/dhcpd.conf`, Nginx, or network
settings.

First launch creates the `Admin` account with a random temporary password.
The password is written to
`/var/lib/dhcp-manager/initial_admin_password.txt` (mode 0600) and printed to
the log. At the first sign-in, the user must change it; the file is deleted
after the change. The password is not stored in plaintext in the database.

### Access

The application listens only on `127.0.0.1:8440` and is published externally
through Nginx over HTTPS at **https://dhcp.dronetales.net**. The DNS record is
managed by Cloudflare; Uvicorn is not directly reachable from the network.

The Let's Encrypt origin certificate (ECDSA) for `dhcp.dronetales.net` was
issued with `certbot --nginx` and is renewed by the standard `certbot.timer`.
See the Nginx configuration example at
[deploy/nginx-dhcp-manager.conf.example](deploy/nginx-dhcp-manager.conf.example).
When publishing, do not disable `DHCPM_COOKIE_SECURE`: cookies must only be
transmitted over HTTPS.

## Development and testing

Development and tests run on the Raspberry Pi in `/opt/dhcp-manager`, using the
virtual environment of the deployed instance. The checkout contains no local
virtual environment. The deployed tree is owned by root, so the test commands
use `sudo`.

```bash
cd /opt/dhcp-manager
sudo env PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider
sudo .venv/bin/ruff check --no-cache src plugins tests
```

The test suite lives beside the deployed application. It uses the test backend
in `tests/helpers.py` for a run without a real `dhcpd`; the application accepts
a backend object through `create_app(settings, backend=...)`.

Environment variables:

| Variable | Purpose |
|---|---|
| `DHCPM_DATA_DIR` | data directory (defaults to `data/` next to the project) |
| `DHCPM_DATABASE_PATH` | path to the SQLite database containing users |
| `DHCPM_SESSION_SECRET` | cookie-signing secret; otherwise a file is created in the data directory |
| `DHCPM_BACKEND` | backend module id, `isc_dhcp` by default |
| `DHCPM_HOST`, `DHCPM_PORT` | Uvicorn bind address, `127.0.0.1:8440` by default |
| `DHCPM_COOKIE_SECURE` | `true` for HTTPS; `false` only for local HTTP |
| `DHCPM_SESSION_TIMEOUT` | idle session timeout in seconds |
| `DHCPM_INITIAL_ADMIN_PASSWORD` | optional initial password for Admin |
| `DHCPM_ISC_CONFIG_PATH` | path to `dhcpd.conf` |
| `DHCPM_ISC_BINARY` | path to `dhcpd` |
| `DHCPM_ISC_SERVICE` | systemd service name |
| `DHCPM_ISC_BACKUPS_DIR` | backup directory |

## Security

- the web process runs without root; privilege escalation is available only
  through a fixed helper executable that takes no arguments;
- the application and helper code are owned by root and must not be writable
  by the service user (`install.sh` enforces this);
- all mutating requests are protected by a CSRF token bound to the session;
- after a password reset or user deactivation, that user's sessions are
  invalidated;
- sign-in attempts are rate-limited and sessions have an idle timeout;
- only root and the service user can access the native configuration and
  backups (with default Debian permissions `/etc/dhcp/dhcpd.conf` is 0644, so
  the web process can read it as well; do not store failover/DDNS secrets in it
  unless the file permissions are restricted);
- do not run the service with `DHCPM_COOKIE_SECURE=false` over public HTTP.

## License

AGPL-3.0-or-later. Visual and architectural ideas were inspired by
[Home Network Inventory](https://github.com/DroneTales/HomeNetworkInventory),
but DHCP Manager does not use its database or sessions and does not depend on
it. Comparison with HNI is not included in the first version.
