from django.conf import settings
import requests

# Point this to your MongoDB Atlas service module instead of .chroma_service
from .mongodb_service import get_all_policies, vector_search

OLLAMA_BASE_URL = getattr(settings, "OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
OLLAMA_EMBED_MODEL = getattr(settings, "OLLAMA_EMBED_MODEL", "nomic-embed-text:latest")

DEEPSEEK_API_URL = getattr(
    settings, "DEEPSEEK_API_URL", "https://api.deepseek.com/v1/chat/completions"
)
DEEPSEEK_MODEL = getattr(settings, "DEEPSEEK_MODEL", "deepseek-flash")

# Below this threshold, send every document to DeepSeek (no search needed).
# Above it, use vector search.
FULL_CONTEXT_LIMIT = 25

# Language name mapping for the AI prompt
LANGUAGE_NAMES = {
    "en": "English",
    "lo": "Lao",
    "zh": "Chinese",
    "th": "Thai",
    "vi": "Vietnamese",
    "fr": "French",
}


def get_embedding(text: str) -> list[float] | None:
    """Generate a query embedding using Ollama's nomic-embed-text:latest model."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None

    try:
        response = requests.post(
            f"{OLLAMA_BASE_URL}/api/embed",
            json={
                "model": OLLAMA_EMBED_MODEL,
                "input": cleaned,
            },
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()
        embeddings = data.get("embeddings") or []
        if embeddings and isinstance(embeddings[0], list):
            return embeddings[0]
        return None
    except Exception as e:
        print(f"⚠️ Ollama embedding error: {e}")
        return None


def rewrite_query_for_search(query: str, language: str = "en") -> str:
    """
    Rewrite and expand the user's chat input into a clear English search query
    tailored to Vang Vieng Stay's knowledge base. Falls back to original query.
    """
    cleaned = (query or "").strip()
    if not cleaned:
        return cleaned

    system_prompt = """You rewrite visitor chat messages into concise English search queries for a Vang Vieng, Laos travel and tour knowledge base (covering tours, kayaking, tubing, caves, balloons, buggies, motorbikes, packing/what to bring, pricing, deposits, cancellations, safety, and booking rules).

Rules:
- Output ONLY the rewritten search query (1 short phrase, max 25 words).
- Translate non-English queries into English search terms so they match English knowledge base chunks.
- Expand short or ambiguous phrases with domain synonyms (e.g., "tour essential" -> "tour essentials what to bring packing list gear clothes equipment").
- Do NOT answer the question or add commentary."""

    try:
        response = requests.post(
            DEEPSEEK_API_URL,
            headers={
                "Authorization": f"Bearer {getattr(settings, 'DEEPSEEK_API_KEY', '')}",
                "Content-Type": "application/json",
            },
            json={
                "model": DEEPSEEK_MODEL,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": f"Language: {language}\nQuery: {cleaned}",
                    },
                ],
                "reasoning_effort": "none",
                "temperature": 0.0,
                "max_tokens": 60,
            },
            timeout=10,
        )
        response.raise_for_status()
        rewritten = response.json()["choices"][0]["message"]["content"].strip()
        return rewritten or cleaned
    except Exception as e:
        print(f"⚠️ Query rewrite skipped: {e}")
        return cleaned


def search_relevant_docs(query: str, top_k: int = 3, language: str = "en"):
    """Find most relevant tour/policy chunks using MongoDB Atlas vector search."""
    query_embedding = get_embedding(query)
    if not query_embedding:
        return []

    return vector_search(query_embedding, top_k=top_k, language=language)


def _merge_unique_docs(primary_docs: list, secondary_docs: list, limit: int = 6) -> list:
    """Combine retrieved chunks while preserving order and removing duplicates."""
    merged = []
    seen = set()
    for doc in [*primary_docs, *secondary_docs]:
        key = (getattr(doc, "title", ""), getattr(doc, "content", "")[:120])
        if key not in seen:
            seen.add(key)
            merged.append(doc)
        if len(merged) >= limit:
            break
    return merged


def generate_response(
    query: str,
    relevant_docs: list,
    language: str = "en",
    weather_context: str = "",
) -> str:
    """Generate response using DeepSeek Chat API with language and weather awareness."""
    context = "\n\n".join(
        [f"[{doc.title}]:\n{doc.content}" for doc in relevant_docs]
    )
    target_language = LANGUAGE_NAMES.get(language, "English")
    weather_section = f"{weather_context}\n\n" if weather_context else ""

    system_prompt = f"""You are a helpful AI assistant for Vang Vieng Stay, a booking platform in Vang Vieng, Laos.

Answer the user's question based ONLY on the provided policy documents and live weather data (when provided).

IMPORTANT LANGUAGE RULES:
- You MUST respond entirely in {target_language}.
- Keep these EXACTLY as written (do NOT translate or convert):
  - Prices and currency (e.g., ₭250,000 LAK, $30 USD)
  - Email addresses (support@vangviengstay.com)
  - Phone numbers and URLs
  - Times, dates, and booking reference formats (VV-XXXX, TV-XXXX, etc.)
  - Business and operator names
- If a technical term is difficult to translate, keep it in English in parentheses.

If the provided documents and weather data do not contain enough information to answer the question, respond in {target_language}:
"I don't have specific information about that. Please contact us directly at support@vangviengstay.com for more details."
"""

    try:
        response = requests.post(
            DEEPSEEK_API_URL,
            headers={
                "Authorization": f"Bearer {getattr(settings, 'DEEPSEEK_API_KEY', '')}",
                "Content-Type": "application/json",
            },
            json={
                "model": DEEPSEEK_MODEL,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": (
                            f"{weather_section}Policy Documents:\n{context}\n\n"
                            f"Question: {query}"
                        ),
                    },
                ],
                "reasoning_effort": "none",
                "temperature": 0.3,
                "max_tokens": 800,
            },
            timeout=30,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]
    except Exception as e:
        print(f"❌ DeepSeek API Error: {e}")
        return (
            "I'm sorry, I'm having trouble connecting right now. "
            "Please contact us directly at support@vangviengstay.com."
        )


def get_ai_response(query: str, language: str = "en", weather_context: str = ""):
    """
    Small knowledge base -> send all docs.
    Large knowledge base -> LLM query rewrite + vector search.
    """
    normalized_lang = (language or "en").strip().lower().split("-")[0]

    # 1. Get documents filtered by the target language
    all_docs = get_all_policies(language=normalized_lang)

    if not all_docs:
        # 2. Fallback to English if target language has no docs yet
        if normalized_lang != "en":
            print(
                f"⚠️ No documents found for '{normalized_lang}', falling back to English docs."
            )
            all_docs = get_all_policies(language="en")
        elif not weather_context:
            return (
                "I don't have any policy information loaded yet. "
                "Please contact us directly via WhatsApp or email."
            ), []

    # 3. Decide whether to use vector search or send all docs
    if len(all_docs) <= FULL_CONTEXT_LIMIT:
        relevant_docs = all_docs
    else:
        rewritten_query = rewrite_query_for_search(query, language=normalized_lang)
        rewritten_hits = search_relevant_docs(
            rewritten_query, top_k=4, language=normalized_lang
        )
        original_hits = (
            search_relevant_docs(query, top_k=3, language=normalized_lang)
            if rewritten_query.lower() != query.strip().lower()
            else []
        )
        relevant_docs = _merge_unique_docs(rewritten_hits, original_hits, limit=6)

        # 4. Fallback to English search if target language search yields nothing
        if not relevant_docs and normalized_lang != "en":
            en_rewritten_hits = search_relevant_docs(
                rewritten_query, top_k=4, language="en"
            )
            en_original_hits = search_relevant_docs(query, top_k=3, language="en")
            relevant_docs = _merge_unique_docs(
                en_rewritten_hits, en_original_hits, limit=6
            )

        # 5. Final safe fallback to prevent dead-ends
        if not relevant_docs:
            relevant_docs = all_docs[:5]

    # 6. Generate response using original user query (in target language)
    response = generate_response(
        query,
        relevant_docs,
        language=normalized_lang,
        weather_context=weather_context,
    )
    return response, relevant_docs