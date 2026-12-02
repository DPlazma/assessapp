from django.contrib import admin

from writer.models import ReportTemplate, StudentReport


@admin.register(ReportTemplate)
class ReportTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "pathway", "is_active", "updated_at")
    list_filter = ("pathway", "is_active")
    search_fields = ("name", "description")


@admin.register(StudentReport)
class StudentReportAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "student",
        "academic_year",
        "status",
        "updated_at",
    )
    list_filter = ("status", "academic_year")
    search_fields = (
        "title",
        "student__first_name",
        "student__last_name",
    )
    raw_id_fields = ("student", "template", "created_by", "updated_by")
    filter_horizontal = ("authors",)
