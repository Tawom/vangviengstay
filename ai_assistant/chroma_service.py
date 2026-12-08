from dataclasses import dataclass
from pathlib import Path
import chromadb
from django.conf import settings
from langchain_huggingface import HuggingFaceEmbeddings
import requests

CHROMA_PERSIST_DIR = str(
    getattr(settings, "CHROMA_PERSIST_DIR", Path(settings.BASE_DIR) / "chroma_db")
)
CHROMA_COLLECTION_NAME = getattr(
    settings, "CHROMA_COLLECTION_NAME", "tour_kb_en"
)
EMBEDDING_MODEL = getattr(
    settings, "CHROMA_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
)

# Language name mapping for the AI prompt
LANGUAGE_NAMES = {
    "en": "English",
    "lo": "Lao",
    "zh": "Chinese",
    "th": "Thai",
    "vi": "Vietnamese",
    "fr": "French",
}

# Below this threshold, send every document to DeepSeek (no search needed).
# Above it, use vector search.
FULL_CONTEXT_LIMIT = 25

_embeddings_model: HuggingFaceEmbeddings | None = None


@dataclass
class PolicyDoc:
    """Lightweight document wrapper matching the [.title, .content] interface."""

    title: str
    content: str
    language: str = "en"
    metadata: dict | None = None


def get_embeddings_model() -> HuggingFaceEmbeddings:
    """Lazily initialize the LangChain HuggingFaceEmbeddings model."""
    global _embeddings_model
    if _embeddings_model is None:
        _embeddings_model = HuggingFaceEmbeddings(
            model_name=EMBEDDING_MODEL,
            encode_kwargs={"normalize_embeddings": True},
        )
    return _embeddings_model


def get_chroma_collection():
    """Return the persistent Chroma collection for policy/tour documents."""
    client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    return client.get_or_create_collection(name=CHROMA_COLLECTION_NAME)


def get_embedding(text: str) -> list[float] | None:
    """Get embedding using LangChain HuggingFaceEmbeddings."""
    try:
        return get_embeddings_model().embed_query(text)
    except Exception as e:
        print(f"⚠️ LangChain embedding error: {e}")
        return None


def _records_to_policy_docs(results: dict, default_language: str = "en") -> list[PolicyDoc]:
    """Convert Chroma query/get result arrays into PolicyDoc objects."""
    ids = results.get("ids") or []
    documents = results.get("documents") or []
    metadatas = results.get("metadatas") or []

    # Chroma query() returns nested lists (one per query embedding); get() returns flat lists
    if documents and isinstance(documents[0], list):
        doc_list = documents[0]
        meta_list = metadatas[0] if metadatas and isinstance(metadatas[0], list) else [{}] * len(doc_list)
        id_list = ids[0] if ids and isinstance(ids[0], list) else [f"doc_{i}" for i in range(len(doc_list))]
    else:
        doc_list = documents
        meta_list = metadatas if metadatas else [{}] * len(doc_list)
        id_list = ids if ids else [f"doc_{i}" for i in range(len(doc_list))]

    policy_docs: list[PolicyDoc] = []
    for idx, content in enumerate(doc_list):
        if content is None:
            continue
        meta = meta_list[idx] if idx < len(meta_list) and isinstance(meta_list[idx], dict) else {}
        title = (
            meta.get("title")
            or meta.get("doc_type")
            or meta.get("priority")
            or meta.get("source")
            or str(id_list[idx])
        )
        policy_docs.append(
            PolicyDoc(
                title=str(title),
                content=str(content),
                language=str(meta.get("language") or default_language),
                metadata=meta,
            )
        )
    return policy_docs


def get_all_policies(language: str = "en") -> list[PolicyDoc]:
    """Retrieve all policy documents from Chroma filtered by language."""
    try:
        collection = get_chroma_collection()
        results = collection.get(
            where={"language": language},
            include=["documents", "metadatas"],
        )
        return _records_to_policy_docs(results, default_language=language)
    except Exception as e:
        print(f"⚠️ Chroma get_all_policies error: {e}")
        return []


def vector_search(
    query_embedding: list[float], top_k: int = 3, language: str = "en"
) -> list[PolicyDoc]:
    """Search Chroma using a precomputed embedding vector and language filter."""
    try:
        collection = get_chroma_collection()
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=top_k,
            where={"language": language},
            include=["documents", "metadatas"],
        )
        return _records_to_policy_docs(results, default_language=language)
    except Exception as e:
        print(f"⚠️ Chroma vector_search error: {e}")
        return []


def search_relevant_docs(query: str, top_k: int = 3, language: str = "en") -> list[PolicyDoc]:
    """Find most relevant policy documents using Chroma vector search."""
    query_embedding = get_embedding(query)
    if not query_embedding:
        return []

    return vector_search(query_embedding, top_k=top_k, language=language)


def generate_response(query: str, relevant_docs: list[PolicyDoc], language: str = "en") -> str:
    """Generate response using DeepSeek Chat API with language awareness."""
    context = "\n\n".join([f"[{doc.title}]:\n{doc.content}" for doc in relevant_docs])
    target_language = LANGUAGE_NAMES.get(language, "English")

    system_prompt = f"""You are a helpful AI assistant for Vang Vieng Stay, a booking platform in Vang Vieng, Laos.

Answer the user's question based ONLY on the provided policy documents.

IMPORTANT LANGUAGE RULES:
- You MUST respond entirely in {target_language}.
- Keep these EXACTLY as written (do NOT translate or convert):
  - Prices and currency (e.g., ₭250,000 LAK, $30 USD)
  - Email addresses (support@vangviengstay.com)
  - Phone numbers and URLs
  - Times, dates, and booking reference formats (VV-XXXX, TV-XXXX, etc.)
  - Business and operator names
- If a technical term is difficult to translate, keep it in English in parentheses.

If the provided documents do not contain enough information to answer the question, respond in {target_language}:
"I don't have specific information about that. Please contact us directly at support@vangviengstay.com for more details."
"""

    try:
        response = requests.post(
            "https://api.deepseek.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.DEEPSEEK_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": "deepseek-flash",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": f"Policy Documents:\n{context}\n\nQuestion: {query}",
                    },
                ],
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


def get_ai_response(query: str, language: str = "en"):
    """
    Small knowledge base -> send all docs.
    Large knowledge base -> vector search using LangChain HuggingFaceEmbeddings.
    """
    # 1. Get documents filtered by the target language
    all_docs = get_all_policies(language=language)

    if not all_docs:
        # 2. Fallback to English if target language has no docs yet
        if language != "en":
            print(f"⚠️ No documents found for '{language}', falling back to English docs.")
            all_docs = get_all_policies(language="en")
        else:
            return (
                "I don't have any policy information loaded yet. "
                "Please contact us directly via WhatsApp or email."
            ), []

    # 3. Decide whether to use vector search or send all docs
    if len(all_docs) <= FULL_CONTEXT_LIMIT:
        relevant_docs = all_docs
    else:
        relevant_docs = search_relevant_docs(query, top_k=4, language=language)

        # 4. Fallback to English search if target language search yields nothing
        if not relevant_docs and language != "en":
            relevant_docs = search_relevant_docs(query, top_k=4, language="en")

        # 5. Final safe fallback to prevent dead-ends
        if not relevant_docs:
            relevant_docs = all_docs[:4]

    # 6. Generate response (AI will still respond in target language even if context is English)
    response = generate_response(query, relevant_docs, language=language)
    return response, relevant_docs