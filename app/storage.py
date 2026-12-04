import hashlib
import json
import os
import time
from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient

ENDPOINT = os.getenv("AZURE_STORAGE_ENDPOINT", "http://127.0.0.1:10000/devstoreaccount1")
ACCOUNT_KEY = os.getenv(
    "AZURE_STORAGE_ACCOUNT_KEY",
    "Eby8vdM02xNOcqFlqUwJPLlmEAnq0iS2P8yJ2l2vEaM4uJ4yMqK0q3W5d6i7k8l9m0n=",
)
CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "audit-snapshots")


def _client():
    return BlobServiceClient(account_url=ENDPOINT, credential=ACCOUNT_KEY)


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
