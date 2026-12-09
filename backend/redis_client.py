import os
import redis
import logging
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger("unimart.redis")

# Redis connection is created lazily by redis-py. Do not ping during module
# import: a transient startup outage must not permanently set this client to
# None for the lifetime of the process. The first real operation will connect
# and retry according to the configured socket limits.
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
redis_client = redis.from_url(
    REDIS_URL,
    decode_responses=True,
    health_check_interval=30,
    socket_connect_timeout=5,
    socket_timeout=5,
)
logger.info("Redis client configured")
