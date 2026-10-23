import json
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.research.xkiro_provider import xkiro_provider

res = xkiro_provider.get_models()
all_models = res.get("data", [])
print(f"Total models returned: {len(all_models)}")

free_models = []
for m in all_models:
    # check access_tier or pricing
    tier = m.get("access_tier", "")
    pricing = m.get("pricing", {})
    mid = m.get("id", "")
    if tier == "free" or pricing.get("prompt") == 0:
        free_models.append(m)

print(f"Free models found ({len(free_models)}):")
for fm in free_models:
    print(f" - ID: {fm.get('id')}, Name: {fm.get('name')}, Tier: {fm.get('access_tier')}, Context: {fm.get('context_length')}")

with open("scripts/free_models_list.json", "w", encoding="utf-8") as f:
    json.dump(free_models, f, indent=2)
