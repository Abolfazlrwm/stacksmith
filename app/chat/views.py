"""Chat API — POST a question, get an answer grounded in your documents.

Flow:
  1. Receive {question, conversation_id?, top_k?}
  2. Resolve the owner and, for a follow-up, load the conversation and its
     recent turns (404 before any retrieval or LLM spend if it is not
     this owner's conversation)
  3. Retrieve top_k chunks for the question (RAG over pgvector)
  4. Pass context + history to the LLM adapter (OpenAI / Anthropic / Ollama)
  5. Persist the user message and the assistant answer (with citations)
  6. Return {answer, citations, conversation_id, message_id, model}

The owner comes from the X-Docubot-Owner header set by the reverse proxy
after auth; config/tenancy.py is the single place that interprets it.
"""

from __future__ import annotations

import logging
import re

from config.tenancy import ANONYMOUS_OWNER, owner_from_request
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Prefetch
from django.http import HttpRequest
from django.utils import timezone
from rag.retrieval import retrieve
from rest_framework import status
from rest_framework.exceptions import ParseError
from rest_framework.generics import ListAPIView, RetrieveDestroyAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from .llm import MAX_HISTORY_MESSAGES, HistoryTurn, LLMUnavailable, get_model
from .llm import answer as llm_answer
from .llm import get_provider as get_llm_provider
from .models import Conversation, Message
from .serializers import (
    ChatRequestSerializer,
    ChatResponseSerializer,
    ConversationDetailSerializer,
    ConversationSerializer,
)

log = logging.getLogger(__name__)

CITATION_RE = re.compile(r"\[(\d+)\]")
CONVERSATION_NOT_FOUND = {"detail": "conversation not found"}


class ChatView(APIView):
    """POST /api/chat/ — ask docubot a question."""

    def post(self, request: HttpRequest) -> Response:
        # Owner scoping — never mix users' corpora.
        owner = owner_from_request(request)

        ser = ChatRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        question = ser.validated_data["question"]
        top_k = ser.validated_data["top_k"]
        conversation_id = ser.validated_data.get("conversation_id")

        # 1. A follow-up must belong to this owner. Checked first so a bad
        #    id costs neither an embedding nor a (billed) LLM call.
        conv: Conversation | None = None
        history: list[HistoryTurn] = []
        if conversation_id:
            conv = Conversation.objects.filter(id=conversation_id, owner=owner).first()
            if conv is None:
                return Response(
                    CONVERSATION_NOT_FOUND, status=status.HTTP_404_NOT_FOUND
                )
            history = recent_history(conv)

        # 2. Retrieve the most relevant chunks for this owner's corpus.
        try:
            hits = retrieve(
                retrieval_query(question, history), owner=owner, top_k=top_k
            )
        except Exception:  # noqa: BLE001 - embedding model / database outage
            log.exception("chat: retrieval failed")
            return Response(
                {"detail": "document search is temporarily unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # 3. Ask the LLM, grounded in the retrieved passages.
        passages = [h.text for h in hits]
        try:
            llm_resp = llm_answer(question, passages, owner=owner, history=history)
        except (LLMUnavailable, NotImplementedError):
            log.exception("chat: LLM provider failed")
            return Response(
                {"detail": "the language model is unavailable; try again later"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # 4. Map [1]/[2]/... back to the actual chunks for structured citations.
        citations = _resolve_citations(llm_resp.text, hits)

        # 5. Persist the conversation turn.
        with transaction.atomic():
            if conv is None:
                conv = Conversation.objects.create(owner=owner, title=question[:80])
            else:
                # Bump updated_at (the list ordering key). auto_now only fires
                # on Conversation.save(), never when a Message is added. If
                # the conversation was deleted mid-request, report it gone.
                touched = Conversation.objects.filter(pk=conv.pk).update(
                    updated_at=timezone.now()
                )
                if not touched:
                    return Response(
                        CONVERSATION_NOT_FOUND, status=status.HTTP_404_NOT_FOUND
                    )
            Message.objects.create(
                conversation=conv,
                role=Message.Role.USER,
                content=question,
            )
            assistant_msg = Message.objects.create(
                conversation=conv,
                role=Message.Role.ASSISTANT,
                content=llm_resp.text,
                citations=citations,
                retrieved_count=len(hits),
                model=llm_resp.model,
                usage=llm_resp.usage or {},
            )

        # 6. Shape the response.
        resp_data = {
            "answer": llm_resp.text,
            "conversation_id": conv.id,
            "message_id": assistant_msg.id,
            "citations": citations,
            "retrieved_count": len(hits),
            "model": llm_resp.model,
        }
        return Response(
            ChatResponseSerializer(resp_data).data, status=status.HTTP_200_OK
        )


class ConversationListView(ListAPIView):
    """GET /api/conversations/[?limit=N] — this owner's threads, newest first."""

    serializer_class = ConversationSerializer
    DEFAULT_LIMIT = 50
    MAX_LIMIT = 200

    def get_queryset(self):
        raw = self.request.query_params.get("limit", str(self.DEFAULT_LIMIT))
        try:
            limit = int(raw)
        except ValueError:
            raise ParseError("limit must be an integer") from None
        if not 1 <= limit <= self.MAX_LIMIT:
            raise ParseError(f"limit must be between 1 and {self.MAX_LIMIT}")
        return (
            Conversation.objects.filter(owner=owner_from_request(self.request))
            .annotate(message_count=Count("messages"))
            .order_by("-updated_at", "-id")[:limit]
        )


class ConversationDetailView(RetrieveDestroyAPIView):
    """GET / DELETE /api/conversations/<id>/ — one thread with its messages."""

    serializer_class = ConversationDetailSerializer

    def get_queryset(self):
        return (
            Conversation.objects.filter(owner=owner_from_request(self.request))
            .annotate(message_count=Count("messages"))
            .prefetch_related(
                Prefetch(
                    "messages", queryset=Message.objects.order_by("created_at", "id")
                )
            )
        )

    def get_serializer_class(self):
        if self.request.method == "DELETE":
            return ConversationSerializer
        return super().get_serializer_class()


# Providers that keep data on the host. Anything else sends the question and
# retrieved excerpts (LLM) or document text (embeddings) to a third party.
_LOCAL_LLM_PROVIDERS = {"ollama", "stub"}
_LOCAL_EMBED_PROVIDERS = {"local", "stub"}


class MeView(APIView):
    """GET /api/me/ — who the app thinks you are, and where your data goes.

    The UI shows the effective owner (the proxy's identity wins over any
    client-side value) and an honest data-boundary notice when a remote LLM
    or embedding provider is configured. No secrets or URLs are exposed.
    """

    def get(self, request: HttpRequest) -> Response:
        from rag.embeddings import get_provider as get_embed_provider

        owner = owner_from_request(request)
        llm_provider = get_llm_provider()
        embed_provider = get_embed_provider()
        return Response(
            {
                "owner": owner,
                "anonymous": owner == ANONYMOUS_OWNER,
                "llm_provider": llm_provider,
                "llm_model": get_model(),
                "remote_llm": llm_provider not in _LOCAL_LLM_PROVIDERS,
                "embed_provider": embed_provider,
                "remote_embeddings": embed_provider not in _LOCAL_EMBED_PROVIDERS,
                "max_upload_bytes": settings.DOCUBOT_MAX_UPLOAD_BYTES,
            }
        )


def recent_history(conv: Conversation) -> list[HistoryTurn]:
    """The conversation's last turns, oldest first, bounded for the prompt."""
    rows = conv.messages.order_by("-created_at", "-id").values("role", "content")[
        :MAX_HISTORY_MESSAGES
    ]
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def retrieval_query(question: str, history: list[HistoryTurn]) -> str:
    """The text to embed for retrieval.

    A follow-up such as "how often does it run?" carries no topic of its
    own, so the previous user question is prepended. The LLM still sees the
    bare question plus the full bounded history.
    """
    previous = next(
        (t["content"] for t in reversed(history) if t["role"] == "user"), ""
    )
    return f"{previous}\n{question}" if previous else question


def _resolve_citations(text: str, hits) -> list[dict]:
    """Parse [1], [2], ... markers from `text` and map to actual chunks.

    Returns a deduplicated list of citation dicts, ordered by first
    appearance in the answer. If the model did not cite anything (no
    markers), we return all retrieved hits ranked by score so the UI can
    still show sources.
    """
    cited_indices: list[int] = []
    seen: set[int] = set()
    for m in CITATION_RE.finditer(text):
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(hits) and idx not in seen:
            cited_indices.append(idx)
            seen.add(idx)

    if not cited_indices:
        # No explicit citations — return all hits, sorted by score.
        ordered = sorted(range(len(hits)), key=lambda i: hits[i].score, reverse=True)
        cited_indices = ordered

    out = []
    for i in cited_indices:
        h = hits[i]
        out.append(
            {
                "chunk_id": h.chunk_id,
                "document_id": h.document_id,
                "document_title": h.document_title,
                "ordinal": h.ordinal,
                "score": round(h.score, 4),
                "snippet": h.text[:300] + ("..." if len(h.text) > 300 else ""),
            }
        )
    return out
