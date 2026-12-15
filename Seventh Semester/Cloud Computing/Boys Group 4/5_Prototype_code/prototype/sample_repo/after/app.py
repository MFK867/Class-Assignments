# Same application AFTER remediation: the key is read from a secrets service at run time.
import os
import requests

SERVICE_API_KEY = os.environ["SERVICE_API_KEY"]   # injected from the secrets manager, rotated regularly
DB_HOST = "db.internal.example"


def fetch(ref):
    return requests.get(f"https://api.example/v1/records/{ref}", headers={"x-api-key": SERVICE_API_KEY}).json()
