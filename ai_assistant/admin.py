from django.contrib import admin
from .models import Conversation, PolicyDocument


@admin.register(PolicyDocument)
class PolicyDocumentAdmin(admin.ModelAdmin):
    list_display = ["title", "language", "category", "updated_at"]
    list_filter = ["language", "category", "updated_at"]
    search_fields = ["title", "content"]
    ordering = ["language", "title"]


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = [
        "session_id",
        "short_user_message",
        "short_bot_response",
        "source_count",
        "created_at",
    ]
    list_filter = ["created_at"]
    search_fields = ["session_id", "user_message", "bot_response"]
    readonly_fields = [
        "session_id",
        "user_message",
        "bot_response",
        "relevant_docs",
        "created_at",
    ]
    ordering = ["-created_at"]

    @admin.display(description="User Message")
    def short_user_message(self, obj: Conversation) -> str:
        text = (obj.user_message or "").strip().replace("\n", " ")
        return text if len(text) <= 60 else f"{text[:57]}..."

    @admin.display(description="Bot Response")
    def short_bot_response(self, obj: Conversation) -> str:
        text = (obj.bot_response or "").strip().replace("\n", " ")
        return text if len(text) <= 80 else f"{text[:77]}..."

    @admin.display(description="Sources")
    def source_count(self, obj: Conversation) -> int:
        docs = obj.relevant_docs
        return len(docs) if isinstance(docs, list) else 0