# Django administration

The admin uses native Django templates, authentication and permissions, inspired by DRD Shop's compact tables, code-style email columns and status indicators. Shared helpers live in `apps/core/admin_ui/`. Theme colors inherit native light/dark/system selection; local CSS styles badges and branding.

Accounts, login history, categories and transactions remain inspection-only in I01. The admin does not expose password hashes or allow bulk write actions. Django group and permission administration retains its native behavior. Category counts are annotated and related users/categories are selected together. Full authorized finance write workflows belong to I02 and must use the existing services rather than bypass model invariants.
