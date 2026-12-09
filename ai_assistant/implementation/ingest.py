import hashlib
from pathlib import Path
import shutil
from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

load_dotenv(override=True)

# .../ai_assistant/implementation/ingest.py
# parents[1] -> .../ai_assistant
# parents[2] -> project root (Mac repo root or /home/deploy/vangviengstay)
APP_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = Path(__file__).resolve().parents[2]

KB_EN_DIR = APP_DIR / "knowledge_base" / "en"
PERSIST_DIR = PROJECT_ROOT / "chroma_db"
COLLECTION_NAME = "tour_kb_en"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
PRIORITY_FOLDERS = ("critical", "helpful", "important")


def get_embeddings(model_name: str = EMBEDDING_MODEL) -> HuggingFaceEmbeddings:
    """Create the embedding model used for both ingestion and retrieval."""
    return HuggingFaceEmbeddings(
        model_name=model_name,
        encode_kwargs={"normalize_embeddings": True},
    )


def load_tour_documents(kb_dir: Path = KB_EN_DIR) -> list[Document]:
    """Load .txt tour files from critical, helpful, and important subfolders with metadata."""
    documents: list[Document] = []
    for priority in PRIORITY_FOLDERS:
        folder = kb_dir / priority
        if not folder.exists():
            continue
        for file_path in sorted(folder.rglob("*.txt")):
            text = file_path.read_text(encoding="utf-8")
            documents.append(
                Document(
                    page_content=text,
                    metadata={
                        "source": str(file_path),
                        "language": "en",
                        "priority": priority,
                        "doc_type": file_path.stem,
                    },
                )
            )
    return documents


def chunk_tour_documents(
    documents: list[Document],
    chunk_size: int = 800,
    chunk_overlap: int = 150,
) -> list[Document]:
    """Split tour documents into overlapping chunks while preserving metadata."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks = splitter.split_documents(documents)
    for idx, chunk in enumerate(chunks):
        chunk.metadata["chunk_index"] = idx
    return chunks


def _build_chunk_ids(chunks: list[Document]) -> list[str]:
    """Generate deterministic IDs so re-ingestion upserts rather than duplicating chunks."""
    ids = []
    for chunk in chunks:
        raw_key = (
            f"{chunk.metadata.get('priority', '')}:"
            f"{chunk.metadata.get('source', '')}:"
            f"{chunk.metadata.get('chunk_index', '')}:"
            f"{chunk.page_content}"
        )
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]
        ids.append(digest)
    return ids


def persist_to_chroma(
    chunks: list[Document],
    persist_dir: Path = PERSIST_DIR,
    collection_name: str = COLLECTION_NAME,
    reset: bool = False,
) -> Chroma:
    """Persist document chunks into a local Chroma vector store."""
    if reset and persist_dir.exists():
        shutil.rmtree(persist_dir)

    embeddings = get_embeddings()
    vectorstore = Chroma(
        collection_name=collection_name,
        embedding_function=embeddings,
        persist_directory=str(persist_dir),
    )

    if chunks:
        chunk_ids = _build_chunk_ids(chunks)
        vectorstore.add_documents(documents=chunks, ids=chunk_ids)

    return vectorstore


def ingest_tour_kb(reset: bool = False) -> Chroma:
    """Run the full load -> chunk -> persist pipeline for knowledge_base/en."""
    raw_docs = load_tour_documents()
    chunks = chunk_tour_documents(raw_docs)
    return persist_to_chroma(chunks, reset=reset)


if __name__ == "__main__":
    db = ingest_tour_kb(reset=True)
    count = db._collection.count()
    print(f"Persisted {count} chunks to '{PERSIST_DIR}' (collection='{COLLECTION_NAME}').")