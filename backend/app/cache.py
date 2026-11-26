import json

from redis import Redis
from redis.exceptions import RedisError

from .config import CACHE_TTL, REDIS_URL
from .db import database

cache = Redis.from_url(REDIS_URL, socket_connect_timeout=0.3, socket_timeout=0.3)


def cached_list(resource, select_sql):
    # Read both the revision and its rows in the same MySQL snapshot.
    with database() as db:
        db.execute("SELECT revision FROM cache_revisions WHERE resource=%s", (resource,))
        key = f"openstaff:v1:{resource}:{db.fetchone()['revision']}"
        try:
            value = cache.get(key)
            if value is not None:
                return json.loads(value)
        except (RedisError, ValueError):
            pass
        db.execute(select_sql)
        rows = list(db.fetchall())
    try:
        cache.setex(key, CACHE_TTL, json.dumps(rows, ensure_ascii=False))
    except RedisError:
        pass
    return rows
