"""Kg <-> litre conversion through each ingredient's density (Master > Ingredient)."""

from app.services import units
from app.services.recipe_tools import batch_check, costing


def _recipe():
    return {
        "batch_qty": 10000, "batch_unit": "L", "batch_size": "10,000 litre batch",
        "ingredients": [
            {"name": "Water", "quantity": "6000", "unit": "L", "cost_per_kg": 25},
            {"name": "Lemon", "quantity": "2060", "unit": "kg", "cost_per_kg": 50},
            {"name": "Sweetener", "quantity": "2000", "unit": "kg", "cost_per_kg": 70},
        ],
    }


def test_kg_ingredients_count_in_litres_with_their_density(monkeypatch):
    dens = {"lemon": 1.03}
    monkeypatch.setattr(units.DENSITY, "get", lambda name: dens.get(str(name).strip().lower(), 1.0))
    check = batch_check(_recipe())
    # 6000 L + 2060 kg / 1.03 (= 2000 L) + 2000 kg / 1 (= 2000 L) = 10000 L
    assert check["unit"] == "L"
    assert check["total_kg"] == 10000
    assert check["ok"]
    assert "Ingredients total 10000 L: within the 10000 L batch" in check["message"]


def test_costing_shares_follow_the_batch_unit(monkeypatch):
    monkeypatch.setattr(units.DENSITY, "get", lambda name: 1.03 if str(name).lower() == "lemon" else 1.0)
    c = costing(_recipe())
    rows = {r["name"]: r for r in c["ingredients"]}
    assert rows["Water"]["usage_pct"] == 60
    assert rows["Lemon"]["usage_pct"] == 20
    assert c["batch_unit"] == "L"
    # Cost per litre of the batch: (6000*25 + 2060*50 + 2000*70) / 10000
    assert c["cost_per_kg"] == round((150000 + 103000 + 140000) / 10000, 2)


def test_a_batch_in_kg_is_unchanged_without_densities(monkeypatch):
    monkeypatch.setattr(units.DENSITY, "get", lambda name: 1.0)
    r = {"batch_qty": 100, "batch_unit": "kg",
         "ingredients": [{"name": "Flour", "quantity": "60", "unit": "kg"}, {"name": "Milk", "quantity": "40", "unit": "L"}]}
    check = batch_check(r)
    assert check["unit"] == "kg" and check["total_kg"] == 100 and check["ok"]
