"""AWS adapters. Each one matches an interface the backend defines in web/backend/core/."""
from .redis_cache import RedisCache
from .s3_storage import S3Storage

__all__ = ["RedisCache", "S3Storage"]
