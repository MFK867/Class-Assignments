"""Gate 3: human approval. A named reviewer moves a model from Pending to Approved.

Only Approved models are loaded by serve.py, so nothing reaches production
without this step. The approval is recorded in the model card for audit.
"""
import argparse
import datetime
import json

ap = argparse.ArgumentParser()
ap.add_argument("model_version")
ap.add_argument("--reviewer", required=True)
ap.add_argument("--reject", action="store_true")
a = ap.parse_args()

path = f"registry/{a.model_version}/model_card.json"
card = json.load(open(path))
if card["status"] != "Pending" and not a.reject:
    raise SystemExit(f"{a.model_version} is {card['status']}; only Pending models can be approved")
card["status"] = "Rejected" if a.reject else "Approved"
card["approval"] = {"reviewer": a.reviewer, "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
json.dump(card, open(path, "w"), indent=2)
print(f"{a.model_version} -> {card['status']} by {a.reviewer}")
