import hashlib
import json
import logging
import os
import time

from azure.core.credentials import AzureNamedKeyCredential
from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient

# Defaults below are dev/Azurite-only placeholders. In production (ENV=prod),
# AZURE_STORAGE_ENDPOINT and AZURE_STORAGE_ACCOUNT_KEY MUST be provided via environment.
_ENV = os.getenv("ENV", "dev").lower()
_DEFAULT_ENDPOINT = "http://127.0.0.1:10000/devstoreaccount1"
_DEFAULT_KEY = "Eby8vdM02xNOcqFlqUwJPLlmEAnq0iS2P8yJ2l2vEaM4uJ4yMqK0q3W5d6i7k8l9m0n="

ENDPOINT = os.getenv("AZURE_STORAGE_ENDPOINT")
ACCOUNT_KEY = os.getenv("AZURE_STORAGE_ACCOUNT_KEY")
CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "audit-snapshots")

if _ENV == "prod":
    if not ENDPOINT or not ACCOUNT_KEY:
        raise RuntimeError(
            "ENV=prod requires AZURE_STORAGE_ENDPOINT and AZURE_STORAGE_ACCOUNT_KEY (dev/Azurite defaults not allowed)"
        )
else:
    ENDPOINT = ENDPOINT or _DEFAULT_ENDPOINT
    ACCOUNT_KEY = ACCOUNT_KEY or _DEFAULT_KEY
    logger = logging.getLogger(__name__)
    if os.getenv("AZURE_STORAGE_ENDPOINT") is None or os.getenv("AZURE_STORAGE_ACCOUNT_KEY") is None:
        logger.info("Using dev/Azurite default storage endpoint/key (ENV != prod)")


def _client():
    # Derive Azurite account name from the endpoint path (e.g. "/devstoreaccount1")
    tail = ENDPOINT.rstrip("/").rsplit("/", 1)[-1] or "devstoreaccount1"
    return BlobServiceClient(account_url=ENDPOINT, credential=AzureNamedKeyCredential(tail, ACCOUNT_KEY))


def upload_snapshot(snapshot: dict) -> str:
    blob_client_service = _client()
    container_client = blob_client_service.get_container_client(CONTAINER)
    try:
        container_client.create_container()
    except ResourceExistsError:
        pass
    payload = json.dumps(snapshot, sort_keys=True, default=str)
    checksum = hashlib.sha256(payload.encode()).hexdigest()
    name = f"{int(time.time())}-{checksum[:16]}.json"
    container_client.upload_blob(
        name=name,
        data=payload,
        overwrite=True,
        metadata={"sha256": checksum},
    )
    return name
