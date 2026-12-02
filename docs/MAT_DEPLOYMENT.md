# MAT deployment — multi-instance platform

AssessApp is **single-tenant per database**. For a MAT, run **one Docker stack
per academy**, not one shared schema.

## Model

```
Trust ops ──► academy-a.assess.example  (DB A, slug=academy-a)
         ──► academy-b.assess.example  (DB B, slug=academy-b)
```

Each instance has its own `SchoolSettings.instance_slug`, branding, pathways,
Arbor credentials, and users.

## Provisioning

```bash
./scripts/provision_school_instance.sh academy-c "Academy C School"
```

See the script for compose project naming, env file stubs, and migrate steps.

Set **School settings → Instance slug** to the same id used in DNS / compose.

## Trust reporting (near-term)

There is no live cross-DB UI yet. Aggregate via:

```bash
python manage.py export_trust_snapshot > /tmp/academy-c.json
```

Run on each academy host (or against each DB URL) and merge JSON in your trust
data warehouse / spreadsheet. Fields include pupil counts, mark totals by
status, and branding metadata.

## Billing / commercial shell

Contracts, DPA, and licence seats are tracked outside the app for now — see
`COMMERCIAL.md`. `instance_slug` is the join key between billing and deploy.

## Later (true multi-tenant)

- Shared control plane + per-school schema or row tenancy
- Central billing and trust dashboards inside the product
- Cross-academy SSO / role federation
