import os


GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_API_URL = os.getenv("GITHUB_API_URL", "https://api.github.com")
WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")


LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_CONCURRENCY = int(os.getenv("LLM_CONCURRENCY", "1"))


CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.6"))
MAX_CHANGED_LINES = int(os.getenv("MAX_CHANGED_LINES", "300"))


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/prreview"
)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
