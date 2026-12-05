import re
from pathlib import Path

import psycopg
from langchain_ollama import OllamaEmbeddings

from app.config import settings

RUNBOOKS_DIR = Path(__file__).resolve().parents[3] / "infra" / "runbooks"


def split_markdown_by_sections(markdown_text: str, source_file: str) -> list[dict[str, str]]:
    """Splits a Markdown runbook by '##' headings while preserving the document title."""
    lines = markdown_text.strip().splitlines()
    doc_title = source_file
    for line in lines:
        if line.startswith("# "):
            doc_title = line.removeprefix("# ").strip()
            break

    # Split on level-2 headings (## ...)
    sections = re.split(r"(?m)^##\s+", markdown_text)
    chunks: list[dict[str, str]] = []

    for section in sections[1:]:
        section_lines = section.strip().splitlines()
        if not section_lines:
            continue
        section_title = section_lines[0].strip()
        body = "\n".join(section_lines[1:]).strip()
        full_content = f"Runbook: {doc_title}\nSection: {section_title}\n{body}"
        chunks.append(
            {
                "source_file": source_file,
                "section_title": f"{doc_title} — {section_title}",
                "content": full_content,
            }
        )

    return chunks


def format_pgvector(vector: list[float]) -> str:
    """Formats a Python float list into PostgreSQL's '[0.1,0.2,...]' vector literal."""
    return "[" + ",".join(f"{val:.6f}" for val in vector) + "]"


def ingest_runbooks() -> None:
    if not RUNBOOKS_DIR.exists():
        raise FileNotFoundError(f"Runbooks directory not found: {RUNBOOKS_DIR}")

    md_files = sorted(RUNBOOKS_DIR.glob("*.md"))
    if not md_files:
        print(f"No .md runbooks found in {RUNBOOKS_DIR}")
        return

    embedder = OllamaEmbeddings(
        model=settings.ollama_embed_model,
        base_url=settings.ollama_base_url,
    )

    total_chunks = 0
    with psycopg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            for md_file in md_files:
                text = md_file.read_text(encoding="utf-8")
                chunks = split_markdown_by_sections(text, md_file.name)
                if not chunks:
                    continue

                # Generate 768-dim embeddings in one batch per runbook
                vectors = embedder.embed_documents([c["content"] for c in chunks])

                # Refresh chunks idempotently for this file
                cur.execute(
                    "DELETE FROM runbook_chunks WHERE source_file = %s;",
                    (md_file.name,),
                )

                for chunk, vec in zip(chunks, vectors):
                    cur.execute(
                        """
                        INSERT INTO runbook_chunks (source_file, section_title, content, embedding)
                        VALUES (%s, %s, %s, %s::vector);
                        """,
                        (
                            chunk["source_file"],
                            chunk["section_title"],
                            chunk["content"],
                            format_pgvector(vec),
                        ),
                    )
                    total_chunks += 1

                print(f"Ingested {len(chunks)} chunks from {md_file.name}")

        conn.commit()

    print(f"\nDone! Indexed {total_chunks} total runbook chunks into PostgreSQL.")


if __name__ == "__main__":
    ingest_runbooks()