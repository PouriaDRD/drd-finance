# I03-A: Security and performance policy

## File trust boundary

CSV must be strict UTF-8 (optional BOM), at most 2 MiB, 1000 data rows, 14 columns, and 32767 characters per cell. Domain limits are tighter. XLSX uses a restricted single visible sheet, a finite allowlist of package parts and relationship types, 100 archive members, 24 MiB total expanded data, 12 MiB per part and 250000 XML nodes. The parser rejects formulas, DTDs/entities, external relationships, macros, unsupported parts, invalid row/cell addresses and excessive dimensions. No archive is extracted; no process, external URL or SQL is built from input. Ordinary formula-looking text is inert in the application and escaped on export. CSV uses quoting and apostrophe escaping; spreadsheet programs can change escaping when re-saving CSV, so use XLSX for untrusted text. Compatibility is intentionally narrower than general Excel; legacy plain/table workbooks are supported. New formats require explicit review.

Preview performs no writes; apply reparses the same bounded file and verifies owner-bound signed proof. UUID conflicts abort, identical rows are idempotent and all inserts use the ORM in one atomic transaction. No raw file or input values enter operational logs. All exports remain owner-scoped; text cells in XLSX are explicitly strings and large integers preserve their exact decimal text. Numeric expenses retain their sign.

## Runtime hardening

Keep Django on its patched 6.0 branch; Argon2 first, legacy password hash verification retained. Production SQLite uses WAL, full synchronous durability and immediate write transactions. The financial integrity migration adds an owner/period/date-order index and SQLite triggers protecting integer storage and category ownership/direction even when model saves are bypassed. Any future migration that rebuilds these tables must preserve/reinstall and test the triggers. Legacy database files are offline administrative inputs, never public uploads.

Production must bind Gunicorn only on loopback behind managed Nginx with a fixed request-body cap, bounded worker concurrency and overwritten proxy headers. The final deployment package owns these settings. No Redis, Celery or API framework is introduced without demonstrated need. The application cannot guarantee absence of all vulnerabilities; scanner results and manual review are release gates, not a proof.

## Quality gates

The installer inventories all committed files (including binary hashes), reports potentially dangerous call sites for review, runs Bandit, pip-audit and synthetic before/after query benchmarks, then runs the full Django regression suite and legacy synthetic migration. Reports are private and contain no real data. Real Linux concurrency/load testing, manual review of all flagged code, dependency lock validation on Linux and real migration acceptance remain final release gates.

References: https://www.djangoproject.com/weblog/2026/dec/02/security-releases/ ; https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html ; https://cheatsheetseries.owasp.org/cheatsheets/CSV_Injection.html ; https://openpyxl.readthedocs.io/en/stable/#security
