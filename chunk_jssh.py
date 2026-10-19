
import re
import shutil
import hashlib
from pathlib import Path

# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

INPUT_DIR = Path("docs/scraped_pages/map")
OUTPUT_DIR = Path("docs/map_chunks")

MIN_INDEX_WORDS = 45
MAX_CHUNK_WORDS = 2000


# ---------------------------------------------------------
# CLEAN TEXT
# ---------------------------------------------------------

def clean_text(text):
    """Remove excessive blank lines while preserving Markdown."""
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------
# PARSE FRONT MATTER
# ---------------------------------------------------------

def parse_front_matter(text):
    """Extract simple YAML-style metadata."""

    metadata = {}

    if not text.startswith("---"):
        return metadata, text

    parts = text.split("---", 2)

    if len(parts) < 3:
        return metadata, text

    for line in parts[1].strip().splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            metadata[key.strip()] = value.strip()

    return metadata, parts[2].strip()


# ---------------------------------------------------------
# SKIP UNHELPFUL INDEX PAGES
# ---------------------------------------------------------

def should_skip_document(filepath, content):
    """Skip navigation-only index pages."""

    if filepath.name.lower() == "list-of-amendments.md":
        return True

    if filepath.name.lower() != "index.md":
        return False

    # Keep pages containing Markdown tables
    if re.search(r"(?m)^\|.+\|\s*$", content):
        return False

    prose_lines = [
        line.strip()
        for line in content.splitlines()
        if line.strip()
        and not line.lstrip().startswith(
            ("#", "- ", "* ", "|")
        )
    ]

    word_count = sum(
        len(line.split()) for line in prose_lines
    )

    return word_count < MIN_INDEX_WORDS


# ---------------------------------------------------------
# COUNT WORDS
# ---------------------------------------------------------

def count_words(text):
    return len(text.split())


# ---------------------------------------------------------
# SPLIT LONG DOCUMENTS
# ---------------------------------------------------------

def split_long_document(content):
    """
    Split long pages at blank-line boundaries.

    Keep Markdown table blocks intact.
    Keep headings with the content that follows them.
    """

    blocks = re.split(r"\n\s*\n", content)

    # Attach standalone headings to their following block
    grouped_blocks = []
    pending_headings = []

    for block in blocks:
        block = block.strip()

        if not block:
            continue

        if re.fullmatch(r"#{1,6}\s+.+", block):
            pending_headings.append(block)
            continue

        if pending_headings:
            block = "\n\n".join(pending_headings + [block])
            pending_headings = []

        grouped_blocks.append(block)

    if pending_headings:
        grouped_blocks.append("\n\n".join(pending_headings))

    chunks = []
    current_blocks = []
    current_words = 0

    for block in grouped_blocks:

        block_words = count_words(block)

        # Save the current chunk before exceeding the limit
        if (
            current_blocks
            and current_words + block_words > MAX_CHUNK_WORDS
        ):
            chunks.append(
                clean_text("\n\n".join(current_blocks))
            )

            current_blocks = []
            current_words = 0

        current_blocks.append(block)
        current_words += block_words

    if current_blocks:
        chunks.append(
            clean_text("\n\n".join(current_blocks))
        )

    return chunks


# ---------------------------------------------------------
# CHUNK DOCUMENT
# ---------------------------------------------------------

def chunk_document(filepath):
    """
    Keep one chunk per URL unless the page is unusually long.
    """

    text = filepath.read_text(encoding="utf-8")

    metadata, content = parse_front_matter(text)

    content = clean_text(content)

    if should_skip_document(filepath, content):
        return metadata, [], True

    if not content:
        return metadata, [], False

    # Most pages: keep the entire page together
    if count_words(content) <= MAX_CHUNK_WORDS:
        return metadata, [content], False

    # Only split unusually long pages
    chunks = split_long_document(content)

    return metadata, chunks, False


# ---------------------------------------------------------
# GENERATE UNIQUE CHUNK ID
# ---------------------------------------------------------

def make_chunk_id(filepath, chunk_number):
    """Stable, globally unique ID based on source file."""

    relative_path = filepath.relative_to(INPUT_DIR)

    document_key = str(relative_path).replace("\\", "/")

    document_hash = hashlib.sha256(
        document_key.encode("utf-8")
    ).hexdigest()[:16]

    return f"{document_hash}_{chunk_number:03d}"


# ---------------------------------------------------------
# MAIN
# ---------------------------------------------------------

def main():

    if not INPUT_DIR.exists():
        raise FileNotFoundError(
            f"Input directory not found: {INPUT_DIR}"
        )

    # Remove old generated chunks to avoid stale files.
    # Do not put manually maintained files in OUTPUT_DIR.
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    files = sorted(INPUT_DIR.rglob("*.md"))

    print(f"Found {len(files)} Markdown documents.\n")

    total_chunks = 0
    skipped = []
    long_documents = []

    for i, filepath in enumerate(files, start=1):

        metadata, chunks, was_skipped = chunk_document(filepath)

        relative_path = filepath.relative_to(INPUT_DIR)

        if was_skipped:
            skipped.append(str(relative_path))
            print(f"[{i}/{len(files)}] SKIPPED: {relative_path}")
            continue

        if not chunks:
            continue

        if len(chunks) > 1:
            long_documents.append(str(relative_path))

        output_path = (
            OUTPUT_DIR
            / relative_path.parent
            / f"{filepath.stem}_chunks.md"
        )

        output_path.parent.mkdir(
            parents=True, exist_ok=True
        )

        with open(output_path, "w", encoding="utf-8") as f:

            for chunk_number, chunk in enumerate(chunks, start=1):

                chunk_id = make_chunk_id(
                    filepath, chunk_number
                )

                section = (
                    "Full page"
                    if len(chunks) == 1
                    else f"Part {chunk_number}"
                )

                f.write("---\n")
                f.write(f"chunk_id: {chunk_id}\n")
                f.write(f"title: {metadata.get('title', '')}\n")
                f.write(
                    f"source: {metadata.get('source', 'Work and Income Map')}\n"
                )
                f.write(f"url: {metadata.get('url', '')}\n")
                f.write(f"section: {section}\n")
                f.write("---\n\n")

                f.write(chunk)
                f.write("\n\n")

                total_chunks += 1

                if count_words(chunk) > MAX_CHUNK_WORDS:
                    print(
                        f"WARNING: Oversized block in {relative_path}: "
                        f"{count_words(chunk)} words"
                    )

        print(
            f"[{i}/{len(files)}] "
            f"{relative_path} -> {len(chunks)} chunks"
        )

    # Save reports
    (OUTPUT_DIR / "_skipped_indexes.txt").write_text(
        "\n".join(skipped),
        encoding="utf-8"
    )

    (OUTPUT_DIR / "_long_documents.txt").write_text(
        "\n".join(long_documents),
        encoding="utf-8"
    )

    print("\n--------------------------------")
    print("Chunking complete.")
    print(f"Documents found: {len(files)}")
    print(f"Documents skipped: {len(skipped)}")
    print(f"Long documents split: {len(long_documents)}")
    print(f"Total chunks: {total_chunks}")
    print(f"Output: {OUTPUT_DIR}")
    print("--------------------------------")


if __name__ == "__main__":
    main()
