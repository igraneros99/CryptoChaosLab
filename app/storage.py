import hashlib
import json
import os
import time

from azure.core.credentials import AzureNamedKeyCredential
from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient

ENDPOINT = os.getenv("AZURE_STORAGE_ENDPOINT", "http://127.0.0.1:10000/devstoreaccount1")
ACCOUNT_KEY = os.getenv(
    "AZURE_STORAGE_ACCOUNT_KEY",
    "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==",
)
CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "audit-snapshots")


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
