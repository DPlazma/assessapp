# Commercial shell (peer + MAT)

AssessApp does not embed Stripe/billing yet. Use this pack when selling.

## Peer SEN school (Phase A)

| Item | Guidance |
|------|----------|
| Licence | Annual per school / instance |
| Setup fee | Fixed days for branding, pathways, framework import, Arbor/SSO |
| Hosting | Vendor-hosted Docker **or** school-hosted with support retainer |
| Support | Named channel; SLA optional |
| Data | School owns data; export on exit; backups per `BACKUP_RESTORE.md` |

Pitch: purpose-built SEND assessment for schools like yours; we configure
frameworks, pathways, and Arbor/SSO. Not “works for every school out of the box”.

## MAT (Phase C packaging)

- One licence line per academy instance (+ trust ops retainer)
- DPA / UK GDPR schedule + security questionnaire pack (maintain separately)
- Trust snapshot exports (`export_trust_snapshot`) until in-product trust UI exists
- Central invoice still external; join on `instance_slug`

## Security / trust pack checklist

- [ ] Data Processing Agreement (controller/processor roles)
- [ ] Sub-processors list (hosting, AI provider if enabled, Microsoft if SSO)
- [ ] Penetration / vulnerability cadence statement
- [ ] Backup & restore RPO/RTO (`BACKUP_RESTORE.md`)
- [ ] Access model (SLT / leads / teachers / cover) summary
- [ ] Exit: DB dump + media archive procedure
