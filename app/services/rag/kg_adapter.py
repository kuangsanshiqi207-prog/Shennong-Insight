"""Read local KG snapshots. No Neo4j connection or inference of missing edges."""
import json
from pathlib import Path

from app.services.kg.protocol import KGService


def load_table(folder, filename, key, primary):
    data = json.loads((Path(folder) / (filename + ".json")).read_text(encoding="utf-8-sig"))
    rows = data.get(key)
    if (data.get("type") != filename or not isinstance(rows, list)
            or data.get("count") != len(rows)):
        raise ValueError(f"Invalid {filename} snapshot")
    table = {}
    for row in rows:
        uid = row.get(primary)
        if not isinstance(uid, str) or not uid.strip() or uid in table or not row.get("name"):
            raise ValueError(f"Invalid or duplicate {primary}: {uid}")
        table[uid] = row
    return table


class SnapshotKG(KGService):
    def __init__(self, folder):
        self.herbs = load_table(folder, "herb_table", "herbs", "herb_id")
        self.formulas = load_table(folder, "formula_herb_list", "formulas", "formula_id")
        for herb in self.herbs.values():
            links = herb.get("related_formulas") or []
            if herb.get("related_formula_count", len(links)) != len(links):
                raise ValueError(f"Incomplete formula links for {herb['herb_id']}")
            if any(not x.get("formula_id") for x in links):
                raise ValueError("Missing formula_id")

    async def get_card(self, herb_id):
        row = self.herbs.get(herb_id)
        if not row:
            return None
        return {k: v for k, v in row.items() if k != "related_formulas"}

    async def get_formulas(self, herb_id, top_k=5):
        if top_k < 1:
            raise ValueError("top_k must be positive")
        result = []
        seen = set()
        for link in self.herbs.get(herb_id, {}).get("related_formulas") or []:
            uid = link["formula_id"]
            row = self.formulas.get(uid)
            if not row or uid in seen or row.get("name") != link.get("name"):
                continue
            # Require a reverse edge too. Partial exports can omit formulas.
            if not any(x.get("herb_id") == herb_id for x in row.get("herb_list") or []):
                continue
            seen.add(uid)
            result.append(row.copy())
            if len(result) == top_k:
                break
        return result

    async def check_taboo(self, herb_ids):
        # A per-formula flag is not evidence of an interaction between two herbs.
        raise NotImplementedError("Missing pairwise rule_text and source")
