import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "13306"))
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "openstaff")
MYSQL_USER = os.getenv("MYSQL_USER", "openstaff")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:16379/0")
CACHE_TTL = int(os.getenv("OPENSTAFF_CACHE_TTL", "60"))
if CACHE_TTL < 1:
    raise ValueError("OPENSTAFF_CACHE_TTL 必须为正整数")
MILVUS = os.getenv("MILVUS_URI", "http://127.0.0.1:19531").rstrip("/")
COLLECTION = os.getenv("OPENSTAFF_COLLECTION", "openstaff_local_bgem3_v1")
OLLAMA = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
EMBED = "bge-m3"
CHAT = os.getenv("OLLAMA_CHAT_MODEL", "qwen2.5:7b")
