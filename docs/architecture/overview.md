# Architecture

Single Django deployment with explicit modules. Account and finance app labels match legacy table identities; new migrations describe the new schema, not the historical migration graph. Data migration transfers records and semantic permissions, never copies `django_migrations` or old sessions. Finance models enforce sign and period constraints; services enforce ownership and category state. The I01 admin is read-only for financial and identity objects. I02 introduces the complete user-facing workflow.

## Source baseline

- Legacy frontend: `216140104d7e494fa9b7bd74eb4d42c97baf6b97`
- Legacy backend: `a81d7dea52048b01f2048d2609a49e8333ae6032`

Core contracts were reviewed. Exhaustive line-by-line legacy feature parity review and runtime verification remain open; complete these before I02 acceptance.
