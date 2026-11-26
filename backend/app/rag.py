import hashlib
import json
import os
from pathlib import Path
from threading import Lock

import httpx
from fastapi import HTTPException

from .config import COLLECTION, EMBED, MILVUS, OLLAMA
from .db import advance_revision, database
from .parsers import parse_document

index_lock = Lock()


def milvus(action, payload):
    token = os.getenv("MILVUS_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = httpx.post(f"{MILVUS}/v2/vectordb/{action}", json=payload, headers=headers, timeout=30)
    response.raise_for_status()
    body = response.json()
    if body["code"] not in (0, 200):
        raise HTTPException(502, f"Milvus {action} 失败（{body['code']}）")
    return body.get("data")


def embeddings(texts):
    response = httpx.post(f"{OLLAMA}/api/embed", json={"model": EMBED, "input": texts,
                          "truncate": False}, timeout=120)
    response.raise_for_status()
    vectors = response.json()["embeddings"]
    if len(vectors) != len(texts) or any(len(vector) != 1024 for vector in vectors):
        raise HTTPException(502, "bge-m3 应为每个片段返回一个 1024 维向量。")
    return vectors


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ingest(source: str, data: bytes):
    with index_lock:
        with database() as db:
            db.execute("SELECT * FROM documents WHERE source=%s", (source,))
            old = db.fetchone()
        file_hash = digest(data)
        if old and old["file_hash"] == file_hash:
            return {"status": "跳过", "chunks": old["chunks"]}
        text, parser = parse_document(Path(source).suffix.lower(), data)
        text = text.strip()
        if not text:
            raise HTTPException(422, "未解析到正文。")
        version = digest(source.encode() + b"\x00" + text.encode())
        if old and version == old["version"]:
            with database() as db:
                db.execute("UPDATE documents SET file_hash=%s WHERE source=%s", (file_hash, source))
            return {"status": "复用索引", "chunks": old["chunks"]}

        chunks = []
        for start in range(0, len(text), 700):
            chunks.append(text[start:start + 800])
            if start + 800 >= len(text):
                break
        if COLLECTION not in (milvus("collections/list", {}) or []):
            milvus("collections/create", {"collectionName": COLLECTION, "dimension": 1024,
                                          "metricType": "COSINE", "autoID": False})
        for start in range(0, len(chunks), 24):
            batch = chunks[start:start + 24]
            vectors = embeddings(batch)
            rows = []
            for i, (chunk, vector) in enumerate(zip(batch, vectors), start):
                key = int(digest(f"{version}/{i}".encode())[:15], 16)
                rows.append({"id": key, "source": source, "version": version, "ordinal": i + 1,
                             "text": chunk, "vector": vector})
            milvus("entities/upsert", {"collectionName": COLLECTION, "data": rows})
        with database() as db:
            db.execute("""
                INSERT INTO documents (source,file_hash,version,chunks,parser) VALUES (%s,%s,%s,%s,%s) AS incoming
                ON DUPLICATE KEY UPDATE file_hash=incoming.file_hash, version=incoming.version,
                                        chunks=incoming.chunks, parser=incoming.parser
            """, (source, file_hash, version, len(chunks), parser))
            advance_revision(db, "documents")
        return {"status": "已入库", "chunks": len(chunks)}


def search(question: str, top_k: int, source: str | None = None, *, embed=embeddings):
    with database() as db:
        if source is None:
            db.execute("SELECT version FROM documents")
        else:
            db.execute("SELECT version FROM documents WHERE source=%s", (source,))
        versions = [row["version"] for row in db.fetchall()]
    if source is not None and not versions:
        raise HTTPException(404, "所选文档不存在。")
    if not versions:
        return []
    results = milvus("entities/search", {"collectionName": COLLECTION, "data": embed([question]),
                     "filter": "version in " + json.dumps(versions), "limit": top_k,
                     "outputFields": ["source", "version", "ordinal", "text"],
                     "consistencyLevel": "Strong"})
    return [{"source": row["source"], "version": row["version"], "ordinal": row["ordinal"],
             "text": row["text"], "score": row["distance"]} for row in results]
