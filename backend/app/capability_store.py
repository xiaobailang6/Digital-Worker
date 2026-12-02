import hashlib
import json

from .config import CHAT, COLLECTION, EMBED, MILVUS, OLLAMA


QA = "skill.knowledge.ask"
ORDER_REVIEW = "skill.order.review"
ORDER_SUMMARY = "tool.order.issue_summary"
SEARCH = "search.knowledge"
CHAT_KEY = "model.ollama-chat"
EMBED_KEY = "model.ollama-embedding"
BUILTINS = (
    (QA, "引用问答", "技能", "LangGraph", "ask", 1),
    (ORDER_REVIEW, "订单与面单校验", "技能", "LangGraph", "order_review", 1),
    (ORDER_SUMMARY, "订单异常统计", "工具", "OpenStaff", "order_summary", 0),
    ("skill.document.parse", "本地文档解析", "技能", "MinerU / Docling", "parse", 0),
    (SEARCH, "知识片段召回", "搜索", "Milvus", "search", 0),
    (CHAT_KEY, CHAT, "模型", "Ollama", "generate", 1),
    (EMBED_KEY, EMBED, "模型", "Ollama", "embed", 0),
)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def sync_registered_models(db):
    db.execute("""
        SELECT m.id,m.model_id,m.name,m.enabled,p.id AS provider_id,p.name AS provider,
               p.protocol,p.base_url,p.enabled AS provider_enabled
        FROM registered_models m JOIN model_providers p ON p.id=m.provider_id FOR SHARE
    """)
    for row in db.fetchall():
        key = f"model.registered.{row['id']}"
        version = fingerprint([row[k] for k in ("provider_id", "protocol", "base_url", "model_id")])[:16]
        db.execute("UPDATE capability_versions SET status='archived' WHERE cap_key=%s AND status='active' AND version<>%s", (key, version))
        status = "active" if row["enabled"] and row["provider_enabled"] else "disabled"
        db.execute("""
            INSERT INTO capability_versions(cap_key,version,kind,name,provider,action,risk,adapter,settings,status)
            VALUES(%s,%s,'模型',%s,%s,'generate',1,'admin','{}',%s) AS incoming
            ON DUPLICATE KEY UPDATE name=incoming.name,provider=incoming.provider,status=incoming.status
        """, (key, version, row["name"], row["provider"], status))


def initialize_catalog(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS agent_risk_limits (
            agent_id BIGINT PRIMARY KEY, max_risk TINYINT NOT NULL,
            FOREIGN KEY (agent_id) REFERENCES agents(id)
        ) ENGINE=InnoDB
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS capability_versions (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            cap_key VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            version VARCHAR(80) NOT NULL, kind VARCHAR(12) NOT NULL, name VARCHAR(120) NOT NULL,
            provider VARCHAR(180) NOT NULL, action VARCHAR(64) NOT NULL, risk TINYINT NOT NULL,
            adapter VARCHAR(32) NOT NULL, settings JSON NOT NULL,
            status VARCHAR(12) NOT NULL, base_id BIGINT,
            UNIQUE (cap_key,version), INDEX (status,kind)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS capability_grants (
            id BIGINT PRIMARY KEY AUTO_INCREMENT, agent_id BIGINT, cap_id BIGINT NOT NULL,
            resource VARCHAR(255) COLLATE utf8mb4_0900_bin,
            FOREIGN KEY (agent_id) REFERENCES agents(id),
            FOREIGN KEY (cap_id) REFERENCES capability_versions(id), INDEX(cap_id,agent_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS capability_calls (
            id BIGINT AUTO_INCREMENT PRIMARY KEY, agent_id BIGINT NOT NULL,
            cap_id BIGINT, cap_key VARCHAR(128) NOT NULL, run_id BIGINT,
            status VARCHAR(16) NOT NULL, reason VARCHAR(255), request_data JSON,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, INDEX(status,created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    db.execute("UPDATE capability_calls SET status='interrupted',reason='执行中断，请核实结果' WHERE status='running'")
    for key, name, kind, provider, action, risk in BUILTINS:
        version = "1"
        if kind == "模型":
            version = fingerprint([OLLAMA, name])[:16]
        elif key == SEARCH:
            version = fingerprint([MILVUS, COLLECTION])[:16]
        adapter = {"parse": "admin", "order_review": "order_review", "order_summary": "order_review"}.get(action, "knowledge")
        db.execute("UPDATE capability_versions SET status='archived' WHERE cap_key=%s AND version<>%s AND status='active'", (key, version))
        db.execute("""
            INSERT INTO capability_versions(cap_key,version,kind,name,provider,action,risk,adapter,settings,status)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'{}','active') AS incoming
            ON DUPLICATE KEY UPDATE status='active'
        """, (key, version, kind, name, provider, action, risk, adapter))
