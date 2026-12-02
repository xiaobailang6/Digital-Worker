from contextlib import contextmanager
from uuid import uuid4

import pymysql
from pymysql.cursors import DictCursor

from . import config
from .capability_store import initialize_catalog, sync_registered_models


@contextmanager
def database():
    connection = pymysql.connect(
        host=config.MYSQL_HOST, port=config.MYSQL_PORT, user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD, database=config.MYSQL_DATABASE,
        charset="utf8mb4", cursorclass=DictCursor, connect_timeout=5,
    )
    try:
        with connection.cursor() as cursor:
            yield cursor
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize():
    with database() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS agents (
                id BIGINT PRIMARY KEY AUTO_INCREMENT,
                name VARCHAR(60) NOT NULL, role VARCHAR(120) NOT NULL, owner VARCHAR(60) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                source VARCHAR(255) COLLATE utf8mb4_0900_bin PRIMARY KEY,
                file_hash CHAR(64) NOT NULL, version CHAR(64) NOT NULL,
                chunks INT NOT NULL, parser VARCHAR(32) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS cache_revisions (
                resource VARCHAR(32) PRIMARY KEY, revision CHAR(32) NOT NULL
            ) ENGINE=InnoDB
        """)
        db.executemany("INSERT IGNORE INTO cache_revisions (resource, revision) VALUES (%s, %s)",
                       [(name, uuid4().hex) for name in ("agent_directory", "documents")])
        db.execute("""
            CREATE TABLE IF NOT EXISTS agent_profiles (
                agent_id BIGINT PRIMARY KEY,
                instructions TEXT NOT NULL,
                status VARCHAR(12) NOT NULL,
                version INT NOT NULL,
                FOREIGN KEY (agent_id) REFERENCES agents(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS employee_notes (
                agent_id BIGINT PRIMARY KEY,
                notes TEXT NOT NULL,
                version INT NOT NULL,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                FOREIGN KEY (agent_id) REFERENCES agents(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS agent_order_profiles (
                agent_id BIGINT PRIMARY KEY,
                creation_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
                FOREIGN KEY (agent_id) REFERENCES agents(id)
            ) ENGINE=InnoDB
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS knowledge_runs (
                id BIGINT PRIMARY KEY AUTO_INCREMENT,
                agent_id BIGINT NOT NULL,
                agent_name VARCHAR(60) NOT NULL,
                profile_version INT NOT NULL,
                model VARCHAR(255) NOT NULL,
                question VARCHAR(2000) NOT NULL,
                source VARCHAR(255),
                run_type VARCHAR(16),
                status VARCHAR(12) NOT NULL,
                result JSON,
                error VARCHAR(255),
                elapsed_ms INT,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (agent_id) REFERENCES agents(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        db.execute("SHOW COLUMNS FROM knowledge_runs WHERE Field='run_type'")
        if db.fetchone() is None:
            db.execute("ALTER TABLE knowledge_runs ADD COLUMN run_type VARCHAR(16)")
        # v1 stored the order workflow's rule version and generated title even on failed runs.
        db.execute("""
            UPDATE knowledge_runs
            SET run_type=CASE
                WHEN model='订单校验规则 v1' AND question LIKE '订单与面单校验 · % 条' AND source IS NULL
                THEN 'order_review' ELSE 'knowledge' END
            WHERE run_type IS NULL
        """)
        db.execute("""
            UPDATE knowledge_runs SET status='failed', error='服务重启，任务已中断。'
            WHERE status='running'
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS model_providers (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(80) NOT NULL UNIQUE,
                protocol VARCHAR(24) NOT NULL,
                base_url VARCHAR(512) NOT NULL,
                chat_token_field VARCHAR(24) NOT NULL,
                api_key_ciphertext BLOB,
                enabled BOOLEAN NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS registered_models (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                provider_id BIGINT NOT NULL,
                model_id VARCHAR(200) COLLATE utf8mb4_0900_bin NOT NULL,
                name VARCHAR(100) NOT NULL,
                enabled BOOLEAN NOT NULL,
                UNIQUE (provider_id, model_id),
                FOREIGN KEY (provider_id) REFERENCES model_providers(id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        initialize_catalog(db)
        sync_registered_models(db)


def advance_revision(db, resource):
    db.execute("UPDATE cache_revisions SET revision=%s WHERE resource=%s", (uuid4().hex, resource))
