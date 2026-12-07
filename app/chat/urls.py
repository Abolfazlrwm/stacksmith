"""Chat URL routes."""

from django.urls import path

from .views import ChatView, ConversationDetailView, ConversationListView, MeView

app_name = "chat"

urlpatterns = [
    path("chat/", ChatView.as_view(), name="chat"),
    path("conversations/", ConversationListView.as_view(), name="conversations"),
    path(
        "conversations/<int:pk>/",
        ConversationDetailView.as_view(),
        name="conversation-detail",
    ),
    path("me/", MeView.as_view(), name="me"),
]
