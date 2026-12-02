from django.urls import path

from writer import views

app_name = "writer"

urlpatterns = [
    path("", views.draft_list, name="draft_list"),
    path("new/", views.draft_new, name="draft_new"),
    path("<int:pk>/", views.draft_edit, name="draft_edit"),
    path("<int:pk>/pdf/", views.draft_pdf, name="draft_pdf"),
    path("<int:pk>/submit/", views.draft_submit, name="draft_submit"),
    path("<int:pk>/approve/", views.draft_approve, name="draft_approve"),
    path("<int:pk>/return/", views.draft_return, name="draft_return"),
    path("templates/", views.template_list, name="template_list"),
    path("templates/new/", views.template_edit, name="template_new"),
    path("templates/<int:pk>/", views.template_edit, name="template_edit"),
    path(
        "templates/<int:pk>/duplicate/",
        views.template_duplicate,
        name="template_duplicate",
    ),
]
