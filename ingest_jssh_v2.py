
import os
import re
from pathlib import Path

import tiktoken
from dotenv import load_dotenv
from openai import AzureOpenAI

from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

load_dotenv()

SEARCH_ENDPOINT = os.environ["AZURE_SEARCH_ENDPOINT"]
SEARCH_KEY = os.environ["AZURE_SEARCH_KEY"]

INDEX_NAME = "map-policy-v2"

EMBEDDING_DEPLOYMENT = os.environ[
    "AZURE_FOUNDRY_EMBEDDING_MODEL"
]

INPUT_DIR = Path("docs/map_chunks")

BATCH_SIZE = 50

VECTOR_DIMENSIONS = 1536
MAX_EMBEDDING_TOKENS = 8192

# Set False after checking the document counts.

DRY_RUN = False


# ---------------------------------------------------------
# AZURE OPENAI
# ---------------------------------------------------------

client = AzureOpenAI(
    api_key=os.environ["AZURE_FOUNDRY_API_KEY"],
    azure_endpoint=os.environ["AZURE_FOUNDRY_ENDPOINT"],
    api_version="2024-10-21",
)


# ---------------------------------------------------------
# AZURE AI SEARCH
# ---------------------------------------------------------

credential = AzureKeyCredential(SEARCH_KEY)

index_client = SearchIndexClient(
    endpoint=SEARCH_ENDPOINT,
    credential=credential,
)

# Verify the index already exists.
# Do not recreate or modify its schema.

index = index_client.get_index(INDEX_NAME)

vector_field = next(
    (field for field in index.fields
     if field.name == "content_vector"),
    None,
)

if (
    vector_field is None
    or vector_field.vector_search_dimensions
    != VECTOR_DIMENSIONS
):
    raise ValueError(
        "Index vector configuration does not match."
    )

search_client = SearchClient(
    endpoint=SEARCH_ENDPOINT,
    index_name=INDEX_NAME,
    credential=credential,
)


# ---------------------------------------------------------
# PARSE CHUNK METADATA
# ---------------------------------------------------------

def parse_chunk_block(front_matter, content):
    """Convert one Markdown chunk into an Azure document."""

    metadata = {}

    for line in front_matter.splitlines():
        if ":" not in line:
            continue

        key, value = line.split(":", 1)
        metadata[key.strip()] = value.strip()

    content = content.strip()
    chunk_id = metadata.get("chunk_id", "")

    if not content or not chunk_id:
        raise ValueError(
            "Chunk has missing content or chunk_id."
        )

    return {
        "id": chunk_id,
        "content": content,
        "title": metadata.get("title", ""),
        "source": metadata.get("source", ""),
        "url": metadata.get("url", ""),
        "section": metadata.get("section", ""),
    }


# ---------------------------------------------------------
# LOAD ALL CHUNKS RECURSIVELY
# ---------------------------------------------------------

def load_chunks():

    files = sorted(INPUT_DIR.rglob("*_chunks.md"))

    if not files:
        raise FileNotFoundError(
            f"No chunk files found in {INPUT_DIR}"
        )

    print(f"Found {len(files)} chunk files.")

    documents = []
    seen_ids = set()

    # Match YAML delimiters on their own lines.
    # The chunker writes:
    # ---
    # metadata
    # ---
    # content
    # ---
    # metadata
    # ---
    # content
    delimiter = re.compile(r"(?m)^---[ \t]*$")

    for filepath in files:

        text = filepath.read_text(encoding="utf-8")

        parts = delimiter.split(text)

        # The first part should be empty because the
        # file starts with a YAML delimiter.
        if parts[0].strip():
            raise ValueError(
                f"Unexpected text before metadata: {filepath}"
            )

        parts = parts[1:]

        if len(parts) % 2 != 0:
            raise ValueError(
                f"Malformed chunk boundaries: {filepath}"
            )

        for i in range(0, len(parts), 2):

            document = parse_chunk_block(
                parts[i],
                parts[i + 1],
            )

            if document["id"] in seen_ids:
                raise ValueError(
                    f"Duplicate ID: {document['id']}"
                )

            seen_ids.add(document["id"])
            documents.append(document)

    return documents


# ---------------------------------------------------------
# VALIDATE EMBEDDING TOKEN LENGTHS
# ---------------------------------------------------------

encoding = tiktoken.get_encoding("cl100k_base")


def validate_documents(documents):

    total_tokens = 0
    longest = 0

    for document in documents:

        # This is an estimate using the tokenizer family
        # used by text-embedding-3-small.
        token_count = len(
            encoding.encode(document["content"])
        )

        total_tokens += token_count
        longest = max(longest, token_count)

        if token_count > MAX_EMBEDDING_TOKENS:
            raise ValueError(
                f"Chunk {document['id']} contains "
                f"{token_count} tokens. "
                "Split this chunk before embedding."
            )

    print(f"Validated documents: {len(documents)}")
    print(f"Approximate total tokens: {total_tokens:,}")
    print(f"Largest chunk: {longest:,} tokens")


# ---------------------------------------------------------
# LOAD AND CHECK DOCUMENTS
# ---------------------------------------------------------

documents = load_chunks()

validate_documents(documents)

print(f"\nIndex: {INDEX_NAME}")
print(f"Documents to index: {len(documents)}")

if DRY_RUN:
    print("\nDRY RUN: No embeddings or uploads performed.")
    print("Set DRY_RUN = False to begin ingestion.")
    raise SystemExit(0)


# ---------------------------------------------------------
# GENERATE EMBEDDINGS AND UPLOAD
# ---------------------------------------------------------

uploaded_count = 0
failed_count = 0

for i in range(0, len(documents), BATCH_SIZE):

    batch = documents[i:i + BATCH_SIZE]

    texts = [
        document["content"]
        for document in batch
    ]

    # Generate embeddings
    response = client.embeddings.create(
        model=EMBEDDING_DEPLOYMENT,
        input=texts,
    )

    if len(response.data) != len(batch):
        raise RuntimeError(
            "Embedding response count mismatch."
        )

    # Match embeddings to inputs using response indices.
    for item in response.data:

        vector = item.embedding

        if len(vector) != VECTOR_DIMENSIONS:
            raise ValueError(
                "Incorrect embedding dimensions."
            )

        batch[item.index]["content_vector"] = vector

    # Upload this batch immediately
    results = search_client.upload_documents(
        documents=batch
    )

    for result in results:
        if result.succeeded:
            uploaded_count += 1
        else:
            failed_count += 1
            print(
                f"FAILED: {result.key} "
                f"{result.error_message}"
            )

    completed = min(
        i + BATCH_SIZE,
        len(documents)
    )

    print(
        f"[{completed}/{len(documents)}] processed | "
        f"Uploaded: {uploaded_count} | "
        f"Failed: {failed_count}"
    )


# ---------------------------------------------------------
# FINISHED
# ---------------------------------------------------------

print("\n--------------------------------")
print("MAP ingestion complete.")
print(f"Documents loaded: {len(documents)}")
print(f"Uploaded successfully: {uploaded_count}")
print(f"Failed uploads: {failed_count}")
print(f"Index: {INDEX_NAME}")
print("--------------------------------")
