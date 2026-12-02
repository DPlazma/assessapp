# Supported stack (Phase A sell)

AssessApp is sold today as a **configured per-school install**, not self-serve SaaS.

## Explicitly supported

| Area | Support |
|------|---------|
| Marking | Progress ladder (NYA→EME→DEV→SEC) or tick-off (two labels remapped to NYA/SEC) |
| Curriculum | Custom frameworks, labels, personalisation, CSV/paste import, teacher guides |
| Organisation | Four pathway codes (PREP/EXP/FUT/HOR) with **renameable labels**; optional phases on one pathway |
| Auth | Microsoft Entra SSO (recommended) or local Django accounts |
| MIS | Arbor import/sync **or** CSV-only (no live MIS) |
| SEN extras | EHCP targets, evidence, optional MAPP (learning priorities / CSD — not statement mode) |
| Reports | Class/school progress, cohort, EOY writer |

## Not yet (document to buyers)

- Arbitrary mark schemes with different underlying codes (see `MARK_SCHEMES.md`)
- Live adapters for Sims / Bromcom / others (CSV tier is the non-Arbor path)
- Multi-tenant single database for a MAT (use one instance per academy — `MAT_DEPLOYMENT.md`)
- Self-serve signup / billing portal

## MAPP positioning

MAPP in AssessApp is an **EHCP progress tool**: learning priorities scored on
prompt/fluency/maintenance (CSD-style), optionally linked to EHCP outcomes.

It is **not** a third statement-marking mode alongside ladder/tick. Schools that
do not use MAPP should leave **Uses MAPP** unchecked in School settings.
