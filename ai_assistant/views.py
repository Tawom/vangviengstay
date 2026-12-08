import json
import traceback
from django.http import JsonResponse
from django.utils import translation
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Conversation
from .services import get_ai_response
from .weather import fetch_open_meteo_summary, is_weather_question


@csrf_exempt
@require_POST
def chat_api(request):
    user_message = ""
    session_id = "anonymous"
    current_language = translation.get_language() or "en"

    try:
        data = json.loads(request.body)
        user_message = str(data.get("message", "")).strip()
        session_id = str(data.get("session_id") or "anonymous").strip()

        if not user_message:
            return JsonResponse({"error": "Message is required"}, status=400)

        # Normalize language code (e.g., 'lo-la' -> 'lo') while keeping fallback to 'en'
        raw_lang = (
            data.get("language") or translation.get_language() or "en"
        ).strip().lower()
        current_language = raw_lang.split("-")[0] if raw_lang else "en"

        # Fetch/refresh Open-Meteo weather when the chat question asks about weather
        weather_context = (
            fetch_open_meteo_summary() if is_weather_question(user_message) else ""
        )

        # Pass language and optional live weather context to the AI response function
        bot_response, relevant_docs = get_ai_response(
            user_message,
            language=current_language,
            weather_context=weather_context,
        )

        # Enhanced sources to include category and language for frontend debugging
        sources = (
            [
                {
                    "title": doc.title,
                    "category": getattr(doc, "category", "general"),
                    "language": getattr(doc, "language", current_language),
                }
                for doc in relevant_docs
            ]
            if relevant_docs
            else []
        )

        # Save chat exchange so staff can review it in Django Admin
        try:
            Conversation.objects.create(
                session_id=session_id,
                user_message=user_message,
                bot_response=bot_response,
                relevant_docs=sources,
            )
        except Exception as log_err:
            print(f"⚠️ Failed to save Conversation: {log_err}")

        return JsonResponse({
            "response": bot_response,
            "sources": sources,
        })

    except Exception as e:
        print("❌ CRITICAL ERROR IN CHAT_API:")
        traceback.print_exc()

        error_text = f"Sorry, an error occurred. Please try again. ({e})"
        if user_message:
            try:
                Conversation.objects.create(
                    session_id=session_id,
                    user_message=user_message,
                    bot_response=error_text,
                    relevant_docs=[],
                )
            except Exception as log_err:
                print(f"⚠️ Failed to save error Conversation: {log_err}")

        return JsonResponse({
            "error": "Sorry, an error occurred. Please try again.",
            "details": str(e),
        }, status=500)