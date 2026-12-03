"""AWS S3. The course key may only upload under rag-demo/ (no list, no delete, no ACL)."""
import uuid
from functools import lru_cache

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from .config import env, s3_owner
from .errors import AppError


@lru_cache
def _client():
    return boto3.client(
        "s3",
        aws_access_key_id=env("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=env("AWS_SECRET_ACCESS_KEY"),
        region_name=env("S3_REGION"),
    )


def upload(data: bytes, ext: str, mime: str) -> str:
    """Stores the file and returns its public URL."""
    key = f"rag-demo/{s3_owner()}/{uuid.uuid4().hex}.{ext}"
    try:
        _client().put_object(Bucket=env("S3_BUCKET"), Key=key, Body=data, ContentType=mime)
    except (ClientError, BotoCoreError) as exc:
        code = exc.response["Error"]["Code"] if isinstance(exc, ClientError) else type(exc).__name__
        print(f"s3 error: {code}")
        raise AppError("The file could not be stored. Please try again.", 502) from None
    return f"https://{env('S3_BUCKET')}.s3.{env('S3_REGION')}.amazonaws.com/{key}"
