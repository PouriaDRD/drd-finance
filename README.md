<div align="center">
  <img src="static/brand/icon.svg" width="84" alt="DRD Finance logo" />
  <h1>DRD Finance</h1>
  <p><strong>Personal finance, built with clarity.</strong></p>
  <p>Unified Django · Persian-first · Privacy-conscious</p>
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white" />
  <img alt="Django 6" src="https://img.shields.io/badge/Django-6.0-092E20?style=flat-square&logo=django" />
  <img alt="Version: 1.0.1" src="https://img.shields.io/badge/Version-1.0.1-08734F?style=flat-square" />
</div>

---

## Overview

DRD Finance combines the former Next.js frontend and Django backend into one server-rendered, modular Django application. It tracks integer toman amounts, preserves user-owned financial records, and uses Solar Hijri reporting periods.

> **Version 1.0.1:** Financial workspace, transfers, reporting, authentication and guarded operations are implemented. Source version alone does not establish a published release or production readiness. See the [release acceptance record](docs/release/v1.0.1.md) before promotion and deployment.

## Architecture

```text
HTTP → Views / Forms → Services / Selectors → Repositories → Models / SQLite
              ↓
      Django Templates + local CSS / JS
```

| Domain | Responsibility |
| --- | --- |
| `accounts` | Email-based UUID identity and permissions |
| `authentication` | Session login, configurable registration, login history and protected active-session control |
| `finance` | Categories, signed transactions, aggregates, legacy migration |
| `dashboard` | User-scoped financial presentation |
| `core` | Shared middleware and formatting |
| `operations` | Restricted diagnostics, backup, restore and recovery tooling |

## Production installation — one-line bootstrap

Run this on the approved Ubuntu host `white-raven` as `pouria` (never root),
**after** `main`, the `v1.0.1` tag and the official GitHub Release are published.
Python 3.13, Git, Bash and the [manager prerequisites](docs/deployment/manager.md)
must already be available. Review the release source before execution.

```bash
( set -eu; tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT; git clone --quiet --depth 1 --branch v1.0.1 https://github.com/PouriaDRD/drd-finance.git "$tmp/source"; test "$(git -C "$tmp/source" rev-parse HEAD)" = "$(git -C "$tmp/source" ls-remote --exit-code origin refs/heads/main | cut -f1)"; bash "$tmp/source/install.sh" )
```

This installs only the guarded operator launcher. It does not activate the site,
change DNS, provision credentials or migrate financial data. The bootstrap rejects
an untagged or stale main checkout, linked paths and an existing launcher.
Use `$HOME/.local/bin/drd-finance-manager` to inspect available commands. For a
fresh production activation, explicitly provide the reviewed main commit, domain
and ACME email:

```bash
$HOME/.local/bin/drd-finance-manager install --commit FULL_APPROVED_SHA --domain APPROVED_DOMAIN --email ACME_EMAIL --confirm INSTALL
```

The manager stages and checks the release, installs scoped services and validates
TLS and readiness. It never deploys a development candidate. Existing private
state requires the separate reviewed recovery or migration procedure. See the
[production manager guide](docs/deployment/manager.md).

## Local development

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements/dev.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

If migrating a legacy database, **do not create a superuser first**; the legacy user and password hash will be imported into a fresh target.

Create a local `.env` from `.env.example` with a newly generated secret before running Django. Registration is enabled by default; set `DRD_ALLOW_REGISTRATION=0` to disable it explicitly.

Visit `http://127.0.0.1:8000/`. Development data is stored in `var/`, ignored by Git. Never reuse development settings on a public server.

## Migration

See [Legacy migration guide](docs/migration/legacy.md). The source is opened read-only, dry-runs roll back, conflicting records abort, and verification compares every imported field plus period totals. Sessions and legacy JWTs are not migrated.

## Quality gates

Run these checks locally and in guarded installers; this repository intentionally does not use GitHub Actions workflows.

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test --settings=config.settings.testing
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

## Roadmap

| Package | Scope |
| --- | --- |
| I01 | Foundation, schema, migration, authentication, design tokens |
| I02 | Complete financial workflows, reports, responsive UI, metadata and PWA |
| I03 | Hardened server manager, backup/restore, performance and release validation |

## Documentation

- [Architecture](docs/architecture/overview.md)
- [Data migration](docs/migration/legacy.md)
- [Deployment contract](docs/deployment/white-raven.md)
- [Development rules](AGENTS.md)
- [Contributing](docs/CONTRIBUTING.md) · [Security](docs/SECURITY.md) · [Changelog](docs/CHANGELOG.md)

<div align="center"><sub>DRD Finance · Built as a single Django application.</sub></div>

## Administration and logs

- [Administration design](docs/architecture/admin.md)
- [Operational logging and privacy](docs/architecture/logging.md)

Development log files are created on demand under `var/logs/`. Financial records remain read-only in individual admin forms; only explicit, superuser-authorized bulk actions may mutate them.

## Financial workflows and configuration

- [Security and central configuration](docs/architecture/security-configuration.md)
- [Financial web workflows](docs/architecture/finance-web.md)

After a verified local schema migration, open the dashboard to manage categories, transactions, reports and imports. Configure the admin prefix with `DRD_ADMIN_PATH`; registration remains controlled by `DRD_ALLOW_REGISTRATION`. Enable the local debug toolbar only for a trusted superuser. Production activation requires the separately approved deployment procedure.

## Presentation

See [UI and login recovery](docs/architecture/presentation.md) for local fonts, SVG icons and CSRF-safe browser behavior.

See [Legacy UI parity](docs/architecture/ui-parity.md) for the workspace, dialogs, language scoping and data transfer.

See [UI polish](docs/architecture/ui-polish.md) for private workspace access, public guide and unified data transfer.

## Operations and infrastructure

See [Operations architecture](docs/architecture/operations.md) and [Production manager](docs/deployment/manager.md). The operations center is superuser-only. Production activation requires explicit approval, protected backups and post-activation health checks. No Node runtime, workflow or finance schema change is introduced.

## v1.0.1 release acceptance

See [Final release checklist](docs/release/v1.0.1.md), [Private migration and cutover](docs/migration/release-cutover.md) and [Full backups](docs/deployment/full-backup.md). The compact transaction ledger preserves existing URLs, ownership checks and confirmation flows.

### v1.0.1 unified production manager

The interactive manager provides numbered operator menus and preserves explicit CLI commands. See `docs/deployment/v101-manager.md` for configuration, backup schedules, recovery and release inventory. It is not a web administration endpoint.

Existing installations: prepare the approved manager source with the separate verified-tag handoff before updating. See [v1.0.1 operator guide](docs/deployment/v101-final.md).
