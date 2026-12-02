"""Export a JSON trust snapshot for MAT roll-up across academy instances."""

import json
from datetime import datetime, timezone as dt_timezone

from django.core.management.base import BaseCommand
from django.db.models import Count


class Command(BaseCommand):
    help = "Print a JSON snapshot of this school instance for MAT aggregation"

    def handle(self, *args, **options):
        from assessments.models import AssessmentRecord
        from core.models import AcademicYear, SchoolSettings
        from students.models import ClassGroup, Student

        school = SchoolSettings.load()
        year = AcademicYear.objects.filter(is_current=True).first()
        active_students = Student.objects.filter(is_active=True)
        status_counts = {
            row["status"]: row["n"]
            for row in AssessmentRecord.objects.values("status").annotate(n=Count("id"))
        }

        payload = {
            "exported_at": datetime.now(dt_timezone.utc).isoformat(),
            "instance_slug": school.instance_slug or "",
            "organisation_name": school.organisation_name,
            "academic_year": year.name if year else None,
            "stack": {
                "uses_arbor": school.uses_arbor,
                "uses_microsoft_sso": school.uses_microsoft_sso,
                "uses_mapp": school.uses_mapp,
            },
            "pathways": [
                {"code": code, "label": label}
                for code, label in school.get_pathway_choices(enabled_only=False)
            ],
            "counts": {
                "active_students": active_students.count(),
                "classes": ClassGroup.objects.count(),
                "assessment_records": AssessmentRecord.objects.count(),
                "marks_by_status": status_counts,
            },
            "students_by_pathway": {
                row["pathway"] or "": row["n"]
                for row in active_students.values("pathway").annotate(n=Count("id"))
            },
        }
        self.stdout.write(json.dumps(payload, indent=2, sort_keys=True))
