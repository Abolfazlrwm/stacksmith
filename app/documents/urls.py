"""Documents URL routes."""

from django.urls import path

from .views import DocumentDetailView, DocumentListCreateView, DocumentReindexView

app_name = "documents"

urlpatterns = [
    path("documents/", DocumentListCreateView.as_view(), name="list-create"),
    path("documents/<int:pk>/", DocumentDetailView.as_view(), name="detail"),
    path(
        "documents/<int:pk>/reindex/",
        DocumentReindexView.as_view(),
        name="reindex",
    ),
]
