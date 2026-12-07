from prometheus_client import Counter, Histogram

DOCUMENTS_INGESTED = Counter(
    "documind_documents_ingested_total",
    "Documents processed by the ingestion worker",
    ["status"],
)
CHUNKS_INGESTED = Counter(
    "documind_chunks_ingested_total",
    "Chunks written to the vector store",
)
INGESTION_DURATION = Histogram(
    "documind_ingestion_seconds",
    "End-to-end document ingestion duration",
    buckets=(0.5, 1, 2, 5, 10, 30, 60, 120, 300),
)

RETRIEVAL_DURATION = Histogram(
    "documind_retrieval_seconds",
    "Hybrid retrieval duration",
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10),
)
RETRIEVAL_CACHE = Counter(
    "documind_retrieval_cache_total",
    "Retrieval cache outcomes",
    ["result"],
)

CHAT_FIRST_TOKEN = Histogram(
    "documind_chat_first_token_seconds",
    "Time to first generated token",
    buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10, 30),
)
CHAT_COMPLETION = Histogram(
    "documind_chat_completion_seconds",
    "Full answer generation duration",
    buckets=(0.5, 1, 2, 5, 10, 30, 60, 120),
)
CHAT_ABSTENTIONS = Counter(
    "documind_chat_abstentions_total",
    "Chat requests answered without the LLM because retrieval was empty",
)

RATE_LIMITED = Counter(
    "documind_rate_limited_total",
    "Requests rejected by the sliding-window limiter",
    ["scope"],
)
