# Work and Income Knowledge Assistant

A prototype retrieval-augmented generation (RAG) system that answers natural language questions about New Zealand's Work and Income Manuals and Procedures (MAP).

The system retrieves relevant policy information and uses a large language model to generate grounded responses with source citations.

**[Try the application](https://work-and-income-knowledge-assistant.streamlit.app/)**

## How it works

1. Scrape publicly available policy documents from the Work and Income website.
2. Clean and chunk documents while retaining metadata and source URLs.
3. Generate vector embeddings using an embedding model deployed through Microsoft Foundry.
4. Upload document chunks, embeddings and metadata to Azure AI Search.
5. Embed user questions and retrieve relevant chunks using vector similarity search.
6. Augment the LLM prompt with retrieved content and generate an answer with source citations.

## Technologies

- Python
- Microsoft Foundry
- Azure OpenAI
- Azure AI Search (HNSW vector search)
- Streamlit

## Future improvements

- Hybrid search and reranking
- Retrieval and response quality evaluation
- Automated knowledge refresh
- Comparison with Foundry IQ

## Disclaimer

This is an independent learning project using publicly available information. It is not affiliated with the Ministry of Social Development. AI-generated responses should be verified against the original policy documentation.
