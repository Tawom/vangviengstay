import os
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_deepseek import ChatDeepSeek

from implementation.ingest import (
    COLLECTION_NAME,
    PERSIST_DIR,
    PRIORITY_FOLDERS,
    get_embeddings,
)
load_dotenv(override=True)

LLM_MODEL = "deepseek-flash"
RETRIEVAL_K = 6

PRIORITY_RANK: dict[str, int] = {
    "critical": 0,
    "important": 1,
    "helpful": 2,
}

SYSTEM_PROMPT = """You are a helpful, accurate travel assistant for a tour booking and itinerary app.
Use ONLY the provided tour knowledge base context to answer the traveler's question.

Rules:
- Always highlight `critical` rules (such as cancellations, safety requirements, deposits, age/fitness limits, or entry rules) when they apply to the question.
- Combine `important` and `helpful` details (such as itineraries, inclusions, pricing, and tips) clearly and concisely.
- Do not invent tour dates, prices, routes, or policies that are not in the context.
- If the context does not contain enough information to answer, say clearly what is missing instead of guessing.

Context:
{context}
"""


def get_vectorstore(
    persist_dir: Path = PERSIST_DIR,
    collection_name: str = COLLECTION_NAME,
) -> Chroma:
    """Open the persisted Chroma vector store using the exact ingestion embedding model."""
    return Chroma(
        collection_name=collection_name,
        embedding_function=get_embeddings(),
        persist_directory=str(persist_dir),
    )


def _format_history_for_query(
    question: str,
    history: list[dict[str, str]] | list[tuple[str, str]] | None = None,
) -> str:
    """Include recent user turns so follow-up questions retrieve relevant tour context."""
    if not history:
        return question

    recent_user_turns: list[str] = []
    for item in history[-4:]:
        if isinstance(item, dict):
            if item.get("role") == "user" and item.get("content"):
                recent_user_turns.append(str(item["content"]).strip())
        elif isinstance(item, (list, tuple)) and len(item) >= 1 and item[0]:
            recent_user_turns.append(str(item[0]).strip())

    recent_user_turns.append(question.strip())
    return "\n".join(recent_user_turns)


def _sort_by_priority(docs: list[Document]) -> list[Document]:
    """Order retrieved documents so critical tour policies appear first."""
    return sorted(
        docs,
        key=lambda doc: PRIORITY_RANK.get(str(doc.metadata.get("priority", "")).lower(), 99),
    )


def fetch_context(
    question: str,
    k: int = RETRIEVAL_K,
    priority: str | None = None,
    history: list[dict[str, str]] | list[tuple[str, str]] | None = None,
) -> list[Document]:
    """Retrieve matching tour chunks from Chroma, optionally filtered by priority."""
    if priority is not None and priority not in PRIORITY_FOLDERS:
        raise ValueError(f"Invalid priority '{priority}'. Expected one of {PRIORITY_FOLDERS}.")

    vectorstore = get_vectorstore()
    search_kwargs: dict[str, Any] = {"k": k}
    if priority is not None:
        search_kwargs["filter"] = {"priority": priority}

    query_text = _format_history_for_query(question, history)
    docs = vectorstore.similarity_search(query_text, **search_kwargs)
    return _sort_by_priority(docs)


def _format_context_block(docs: list[Document]) -> str:
    """Format retrieved chunks with priority and source metadata for the prompt."""
    if not docs:
        return "No matching tour documents found."

    blocks: list[str] = []
    for idx, doc in enumerate(docs, start=1):
        prio = str(doc.metadata.get("priority", "unknown")).upper()
        doc_type = doc.metadata.get("doc_type", "unknown")
        source = Path(str(doc.metadata.get("source", ""))).name or doc_type
        blocks.append(
            f"[Chunk {idx} | Priority: {prio} | Doc: {doc_type} | File: {source}]\n{doc.page_content.strip()}"
        )
    return "\n\n---\n\n".join(blocks)


def _build_messages(
    question: str,
    context_docs: list[Document],
    history: list[dict[str, str]] | list[tuple[str, str]] | None = None,
) -> list[BaseMessage]:
    """Build system, prior conversation, and current user messages for ChatDeepSeek."""
    context_text = _format_context_block(context_docs)
    messages: list[BaseMessage] = [
        SystemMessage(content=SYSTEM_PROMPT.format(context=context_text))
    ]

    if history:
        for item in history:
            if isinstance(item, dict):
                role = item.get("role")
                content = item.get("content")
                if not content:
                    continue
                if role == "user":
                    messages.append(HumanMessage(content=str(content)))
                elif role == "assistant":
                    messages.append(AIMessage(content=str(content)))
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                user_msg, assistant_msg = item
                if user_msg:
                    messages.append(HumanMessage(content=str(user_msg)))
                if assistant_msg:
                    messages.append(AIMessage(content=str(assistant_msg)))

    messages.append(HumanMessage(content=question))
    return messages


def get_llm(model: str = LLM_MODEL, temperature: float = 0.2) -> ChatDeepSeek:
    """Instantiate ChatDeepSeek using DEEPSEEK_API_KEY."""
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set. Add it to your .env file or environment.")
    return ChatDeepSeek(
        model=model,
        api_key=api_key,
        temperature=temperature,
    )


def answer_question(
    question: str,
    history: list[dict[str, str]] | list[tuple[str, str]] | None = None,
    k: int = RETRIEVAL_K,
    priority: str | None = None,
) -> tuple[str, list[Document]]:
    """Answer a tour question using retrieved Chroma context and return (answer, docs)."""
    docs = fetch_context(question=question, k=k, priority=priority, history=history)
    llm = get_llm()
    messages = _build_messages(question=question, context_docs=docs, history=history)
    response = llm.invoke(messages)
    answer_text = response.content if isinstance(response.content, str) else str(response.content)
    return answer_text, docs


if __name__ == "__main__":
    sample_question = "What are the cancellation rules and key highlights of the tour?"
    reply, retrieved = answer_question(sample_question)
    print(f"Retrieved {len(retrieved)} chunks:")
    for d in retrieved:
        print(f" - [{d.metadata.get('priority')}] {d.metadata.get('doc_type')}")
    print("\nAnswer:\n", reply)