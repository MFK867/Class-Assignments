# Sample application as committed BEFORE the incident (all values are fake test data).
import requests

SERVICE_API_KEY = "svc_live_9Fq2LmX8aTzR4vBn7KdQ"   # hard-coded key: this is the leak
DB_HOST = "db.internal.example"


def fetch(ref):
    return requests.get(f"https://api.example/v1/records/{ref}", headers={"x-api-key": SERVICE_API_KEY}).json()
