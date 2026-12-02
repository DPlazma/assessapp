from django.contrib import admin
from .models import AcademicYear, Term, AuditLog, SchoolSettings


class TermInline(admin.TabularInline):
    model = Term
    extra = 3


@admin.register(AcademicYear)
class AcademicYearAdmin(admin.ModelAdmin):
    list_display = ["name", "start_date", "end_date", "is_current"]
    list_filter = ["is_current"]
    inlines = [TermInline]


@admin.register(Term)
class TermAdmin(admin.ModelAdmin):
    list_display = ["__str__", "start_date", "end_date"]
    list_filter = ["academic_year", "name"]


@admin.register(SchoolSettings)
class SchoolSettingsAdmin(admin.ModelAdmin):
    list_display = ["organisation_name", "instance_slug", "updated_at"]

    def has_add_permission(self, request):
        return not SchoolSettings.objects.exists()


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ["timestamp", "user", "action", "object_repr", "student_id", "ip_address"]
    list_filter = ["action", "timestamp"]
    search_fields = ["user__username", "object_repr", "object_id", "details"]
    readonly_fields = [
        "timestamp", "user", "action", "object_type", "object_id",
        "object_repr", "student_id", "details", "ip_address", "user_agent",
    ]
    date_hierarchy = "timestamp"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
