from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.year_utils import get_active_year, year_classes_qs
from students.models import ClassGroup
from .models import ClassCover, ClassAssignment


@login_required
def cover_class(request):
    """Self-service class cover — one-tap to start covering a class."""
    today = timezone.now().date()
    user = request.user
    active_year = get_active_year(request)

    # Current active covers (this academic year only)
    active_covers = ClassCover.objects.filter(
        user=user, start_date__lte=today, end_date__gte=today,
    ).select_related("class_group")
    if active_year:
        active_covers = active_covers.filter(class_group__academic_year=active_year)

    # Classes not already assigned or covered (active year only)
    assigned_qs = ClassAssignment.objects.filter(user=user)
    if active_year:
        assigned_qs = assigned_qs.filter(class_group__academic_year=active_year)
    assigned_ids = assigned_qs.values_list("class_group_id", flat=True)
    covered_ids = active_covers.values_list("class_group_id", flat=True)
    available_classes = year_classes_qs(request).exclude(
        pk__in=list(assigned_ids) + list(covered_ids)
    )

    if request.method == "POST":
        class_id = request.POST.get("class_id")
        end_date = request.POST.get("end_date", "")

        if class_id:
            class_group = get_object_or_404(ClassGroup, pk=class_id)
            if active_year and class_group.academic_year_id != active_year.pk:
                messages.error(request, "That class is not in the selected academic year.")
                return redirect("staff:cover_class")
            cover_end = today  # Default: expires end of today
            if end_date:
                from datetime import date as date_type
                try:
                    parts = end_date.split("-")
                    cover_end = date_type(int(parts[0]), int(parts[1]), int(parts[2]))
                except (ValueError, IndexError):
                    cover_end = today

            ClassCover.objects.create(
                user=user,
                class_group=class_group,
                start_date=today,
                end_date=cover_end,
            )
            messages.success(request, f"You are now covering {class_group.name}.")
            return redirect("staff:cover_class")

    context = {
        "active_covers": active_covers,
        "available_classes": available_classes,
    }
    return render(request, "staff/cover_class.html", context)


@login_required
@require_POST
def end_cover(request, cover_id):
    """End a cover early."""
    cover = get_object_or_404(ClassCover, pk=cover_id, user=request.user)
    today = timezone.now().date()
    cover.end_date = today
    cover.save()
    messages.success(request, f"Cover for {cover.class_group.name} ended.")
    return redirect("staff:cover_class")
