# AssessApp onboarding (peer SEN school)

Use this checklist when configuring a **new school instance**. One Docker
deploy = one school. See also `SUPPORTED_STACK.md` and `MAT_DEPLOYMENT.md`.

## Before go-live

1. **Deploy** a fresh instance (compose / VM) with its own database and media volume.
2. **Migrate**: `python manage.py migrate`
3. **Create an SLT superuser** (or import via Entra + promote in Setup → Users).
4. Open **Setup → School settings**:
   - Set organisation name and optional logo
   - Rename pathways / phases to match the school
   - Tick the stack flags (Arbor / Microsoft SSO / MAPP)
5. Complete the **first-run checklist** on Setup Hub (years, classes, subjects,
   frameworks, staff).
6. If Arbor: enter API credentials and map grade sets.
7. If no Arbor: import students/staff via CSV (see Setup Hub → Import frameworks
   for statements; use admin or your agreed CSV process for pupils).
8. Walk through one class assess loop with a pathway lead before handover.

## Commercial packaging (peer sell)

- Licence per school + one-off setup fee
- Includes: branding, pathway labels, one framework import workshop, Arbor/SSO
  wiring if on the supported stack
- Explicitly out of scope until Phase B/C: custom mark codes, non-Arbor live MIS
  sync, MAT-wide tenancy

## Handover artefacts

- This file + `SUPPORTED_STACK.md`
- School settings screenshot / export of pathway labels
- Backup schedule (`BACKUP_RESTORE.md`)
