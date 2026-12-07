"""
File storage on AWS S3 (STORAGE_URL=s3://bucket/prefix).

Same interface as backend/core/storage.py's LocalStorage: read_text / write_text.
Shared by every server copy and kept across deploys. Credentials come from the
server's IAM role. Needs `pip install boto3` (listed in cloud/requirements.txt).
"""
from __future__ import annotations

import time
from typing import Optional
from urllib.parse import urlparse


class S3Storage:
    def __init__(self, bucket: str, prefix: str = "", client=None):
        if client is None:
            import boto3  # only needed when STORAGE_URL is s3://
            client = boto3.client("s3")
        self.s3 = client
        self.bucket, self.prefix = bucket, prefix.strip("/")

    @classmethod
    def from_url(cls, url: str, client=None) -> "S3Storage":
        """s3://bucket/some/prefix -> S3Storage("bucket", "some/prefix")"""
        parsed = urlparse(url)
        return cls(parsed.netloc, parsed.path, client=client)

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def read_text(self, key: str, max_age: Optional[float] = None) -> Optional[str]:
        try:
            obj = self.s3.get_object(Bucket=self.bucket, Key=self._key(key))
        except self.s3.exceptions.NoSuchKey:
            return None
        if max_age is not None and time.time() - obj["LastModified"].timestamp() > max_age:
            return None
        return obj["Body"].read().decode()

    def write_text(self, key: str, text: str) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=self._key(key), Body=text.encode())
