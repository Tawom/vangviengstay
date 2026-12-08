from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
from typing import Iterator
from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_deepseek import ChatDeepSeek
from pydantic import BaseModel, Field

from implementation.answer import RETRIEVAL_K, answer_question, fetch_context

load_dotenv(override=True)

BASE_DIR = Path(__file__).resolve().parent.parent
TESTS_PATH = BASE_DIR / "evaluation" / "tests.jsonl"
JUDGE_MODEL = "deepseek-flash"


@dataclass
class TourEvalTest:
    question: str
    reference_answer: str
    keywords: list[str]
    category: str = "general"
    expected_doc_types: list[str] | None = None


@dataclass
class RetrievalEvalResult:
    mrr: float
    ndcg: float
    keyword_coverage: float
    retrieved_doc_types: list[str]


class AnswerJudgeSchema(BaseModel):
    feedback: str = Field(description="Brief explanation of the scores")
    accuracy: float = Field(ge=1.0, le=5.0, description="Factual accuracy score from 1 to 5")
    completeness: float = Field(ge=1.0, le=5.0, description="Completeness score from 1 to 5")
    relevance: float = Field(ge=1.0, le=5.0, description="Relevance score from 1 to 5")


@dataclass
class AnswerEvalResult:
    accuracy: float
    completeness: float
    relevance: float
    feedback: str
    generated_answer: str


def load_eval_tests(tests_path: Path = TESTS_PATH) -> list[TourEvalTest]:
    """Load evaluation test items from evaluation/tests.jsonl."""
    if not tests_path.exists():
        return []

    tests: list[TourEvalTest] = []
    with tests_path.open("r", encoding="utf-8") as handle:
        for line_num, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            data = json.loads(line)
            if "question" not in data:
                raise ValueError(f"Missing 'question' in {tests_path} line {line_num}")
            tests.append(
                TourEvalTest(
                    question=str(data["question"]),
                    reference_answer=str(data.get("reference_answer", "")),
                    keywords=[str(k) for k in data.get("keywords", [])],
                    category=str(data.get("category") or "general"),
                    expected_doc_types=[str(d) for d in data["expected_doc_types"]]
                    if data.get("expected_doc_types")
                    else None,
                )
            )
    return tests


def _is_doc_relevant(doc: Document, test: TourEvalTest) -> bool:
    """Check if a retrieved chunk matches expected doc_types or expected keywords."""
    doc_type = str(doc.metadata.get("doc_type", "")).lower()
    content_lower = doc.page_content.lower()

    if test.expected_doc_types:
        expected_set = {d.lower() for d in test.expected_doc_types}
        if doc_type in expected_set:
            return True

    if test.keywords:
        return any(kw.lower() in content_lower for kw in test.keywords)

    return bool(doc.page_content.strip())


def _compute_mrr(docs: list[Document], test: TourEvalTest) -> float:
    """Compute Reciprocal Rank of the first relevant chunk (1/rank, or 0.0)."""
    for rank, doc in enumerate(docs, start=1):
        if _is_doc_relevant(doc, test):
            return 1.0 / rank
    return 0.0


def _compute_ndcg(docs: list[Document], test: TourEvalTest) -> float:
    """Compute binary nDCG@k over retrieved chunks."""
    if not docs:
        return 0.0

    rels = [1.0 if _is_doc_relevant(doc, test) else 0.0 for doc in docs]
    dcg = sum(
        rel / math.log2(idx + 1)
        for idx, rel in enumerate(rels, start=1)
        if rel > 0
    )

    relevant_count = int(sum(rels))
    if relevant_count == 0:
        return 0.0

    ideal_rels = [1.0] * relevant_count + [0.0] * (len(docs) - relevant_count)
    idcg = sum(
        rel / math.log2(idx + 1)
        for idx, rel in enumerate(ideal_rels, start=1)
        if rel > 0
    )
    return dcg / idcg if idcg > 0 else 0.0


def _compute_keyword_coverage(docs: list[Document], test: TourEvalTest) -> float:
    """Compute percentage (0-100) of expected keywords found across retrieved chunks."""
    if not test.keywords:
        return 100.0
    combined_text = "\n".join(doc.page_content.lower() for doc in docs)
    matched = sum(1 for kw in test.keywords if kw.lower() in combined_text)
    return (matched / len(test.keywords)) * 100.0


def evaluate_retrieval(test: TourEvalTest, k: int = RETRIEVAL_K) -> RetrievalEvalResult:
    """Evaluate retrieval quality for a single tour test question."""
    docs = fetch_context(question=test.question, k=k)
    return RetrievalEvalResult(
        mrr=_compute_mrr(docs, test),
        ndcg=_compute_ndcg(docs, test),
        keyword_coverage=_compute_keyword_coverage(docs, test),
        retrieved_doc_types=[str(d.metadata.get("doc_type", "unknown")) for d in docs],
    )


def _get_judge_llm() -> ChatDeepSeek:
    """Create a DeepSeek judge model configured for structured JSON output."""
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set in environment or .env.")
    return ChatDeepSeek(
        model=JUDGE_MODEL,
        api_key=api_key,
        temperature=0.0,
        model_kwargs={"response_format": {"type": "json_object"}},
    )


def evaluate_answer(test: TourEvalTest, k: int = RETRIEVAL_K) -> AnswerEvalResult:
    """Generate an answer via implementation/answer.py and score it with DeepSeek."""
    generated_answer, context_docs = answer_question(question=test.question, k=k)
    context_summary = "\n\n".join(
        f"[{doc.metadata.get('priority', 'unknown')}/{doc.metadata.get('doc_type', 'unknown')}] "
        f"{doc.page_content.strip()}"
        for doc in context_docs
    )

    judge_llm = _get_judge_llm()
    prompt = f"""You are an evaluation judge for a tour assistant RAG system.
Score the generated answer on a scale from 1.0 to 5.0 for:
- accuracy: factual agreement with the reference answer and retrieved context (no invented facts).
- completeness: covers the key points and applicable critical tour policies.
- relevance: directly addresses the traveler's question without off-topic fluff.

Question:
{test.question}

Reference Answer:
{test.reference_answer}

Retrieved Context:
{context_summary}

Generated Answer:
{generated_answer}

Respond ONLY with a valid JSON object matching this exact schema:
{{"feedback": "short string", "accuracy": 4.5, "completeness": 4.5, "relevance": 4.5}}
"""
    response = judge_llm.invoke(prompt)
    raw_content = response.content if isinstance(response.content, str) else str(response.content)
    parsed = AnswerJudgeSchema.model_validate_json(raw_content)

    return AnswerEvalResult(
        accuracy=parsed.accuracy,
        completeness=parsed.completeness,
        relevance=parsed.relevance,
        feedback=parsed.feedback,
        generated_answer=generated_answer,
    )


def evaluate_all_retrieval(
    tests_path: Path = TESTS_PATH,
    k: int = RETRIEVAL_K,
) -> Iterator[tuple[TourEvalTest, RetrievalEvalResult, float]]:
    """Yield (test, RetrievalEvalResult, progress) for every test in tests.jsonl."""
    tests = load_eval_tests(tests_path)
    total = len(tests)
    for idx, test in enumerate(tests, start=1):
        result = evaluate_retrieval(test, k=k)
        yield test, result, idx / total


def evaluate_all_answers(
    tests_path: Path = TESTS_PATH,
    k: int = RETRIEVAL_K,
) -> Iterator[tuple[TourEvalTest, AnswerEvalResult, float]]:
    """Yield (test, AnswerEvalResult, progress) for every test in tests.jsonl."""
    tests = load_eval_tests(tests_path)
    total = len(tests)
    for idx, test in enumerate(tests, start=1):
        result = evaluate_answer(test, k=k)
        yield test, result, idx / total