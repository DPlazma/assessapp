"""
Import / upsert students from CSV when Arbor is not used.

Expected columns (header row):
    first_name, last_name, upn, year_group, class_name, pathway, phase

pathway should be one of PREP, EXP, FUT, HOR (codes, not display labels).
phase is optional (1 or 2).

Usage:
    python manage.py import_students_csv path/to/students.csv
    python manage.py import_students_csv path/to/students.csv --dry-run
"""
import csv

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Import students from CSV (non-Arbor / CSV-only tier)"

    def add_arguments(self, parser):
        parser.add_argument("csv_file", type=str)
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Parse and report without writing",
        )

    def handle(self, *args, **options):
        from core.models import AcademicYear, SchoolSettings
        from students.models import ClassGroup, Student

        path = options["csv_file"]
        dry = options["dry_run"]
        school = SchoolSettings.load()
        valid_pw = {c for c, _ in school.get_pathway_choices(enabled_only=False)}
        year = AcademicYear.objects.filter(is_current=True).first()

        try:
            f = open(path, newline="", encoding="utf-8-sig")
        except OSError as exc:
            raise CommandError(str(exc)) from exc

        created = updated = skipped = 0
        with f:
            reader = csv.DictReader(f)
            required = {"first_name", "last_name"}
            if not reader.fieldnames or not required.issubset(
                {h.strip().lower() for h in reader.fieldnames}
            ):
                raise CommandError(
                    "CSV must include at least first_name and last_name columns."
                )
            # Normalise keys
            for raw in reader:
                row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
                first = row.get("first_name")
                last = row.get("last_name")
                if not first or not last:
                    skipped += 1
                    continue
                upn = row.get("upn") or None
                pathway = (row.get("pathway") or "").upper()
                if pathway and pathway not in valid_pw:
                    self.stderr.write(f"Unknown pathway {pathway!r} for {first} {last}; blanking")
                    pathway = ""
                phase_raw = row.get("phase") or ""
                phase = int(phase_raw) if phase_raw.isdigit() else None
                year_group = row.get("year_group")
                yg = int(year_group) if year_group and year_group.isdigit() else None
                class_name = row.get("class_name") or row.get("class") or ""

                class_group = None
                if class_name:
                    cg_defaults = {"pathway": pathway or "", "phase": phase}
                    if year:
                        cg_defaults["academic_year"] = year
                    if not dry:
                        class_group, _ = ClassGroup.objects.get_or_create(
                            name=class_name,
                            defaults=cg_defaults,
                        )
                        if pathway and class_group.pathway != pathway:
                            class_group.pathway = pathway
                            if phase:
                                class_group.phase = phase
                            class_group.save()

                defaults = {
                    "first_name": first,
                    "last_name": last,
                    "year_group": yg,
                    "pathway": pathway or "PREP",
                    "is_active": True,
                }
                if phase:
                    defaults["phase"] = phase
                if class_group:
                    defaults["class_group"] = class_group

                if dry:
                    created += 1
                    continue

                if upn:
                    obj, was_created = Student.objects.update_or_create(
                        upn=upn, defaults=defaults
                    )
                else:
                    obj = Student.objects.filter(
                        first_name__iexact=first, last_name__iexact=last, is_active=True
                    ).first()
                    if obj:
                        for k, v in defaults.items():
                            setattr(obj, k, v)
                        obj.save()
                        was_created = False
                    else:
                        obj = Student.objects.create(**defaults)
                        was_created = True
                if was_created:
                    created += 1
                else:
                    updated += 1

        verb = "Would import" if dry else "Imported"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb}: {created} created, {updated} updated, {skipped} skipped"
            )
        )
