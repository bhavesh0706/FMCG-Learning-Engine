"""Recipe standards fill a recipe row in: Usage % of the batch and Cost per KG per ingredient."""
from types import SimpleNamespace as R

from app.services.recipe_tools import check_rule, costing, recipe_presets


def rule(**kw):
    base = dict(id=1, name="Rule", is_active=1, product_id=None, category_id=None, applies_to_all=0, ingredient=None,
                min_value=None, max_value=None, unit=None)
    base.update(kw)
    return R(**base)


def test_presets_take_the_product_rule_over_the_category_and_convert_the_price_to_per_kg():
    rules = [
        rule(kind="ingredient_share", ingredient="Milk", min_value=60, max_value=60, category_id=3),
        rule(kind="ingredient_share", ingredient="Milk", min_value=65, max_value=65, product_id=7),
        rule(kind="ingredient_share", ingredient="Sugar", min_value=7, max_value=10, applies_to_all=1),
        rule(kind="ingredient_cost_per_kg", ingredient="Cardamom", max_value=2.5, unit="g", product_id=7),
        rule(kind="ingredient_share", ingredient="Salt", min_value=2, max_value=2, product_id=99),  # another product
    ]
    by = {p["ingredient"]: p for p in recipe_presets(rules, 3, 7)}
    assert by["Milk"]["usage_pct"] == 65
    assert by["Sugar"]["usage_pct"] == 8.5  # an older range: its middle
    assert by["Cardamom"]["cost_per_kg"] == 2500  # 2.5 per g = 2,500 per kg
    assert "Salt" not in by


def test_an_exact_usage_share_is_met_by_the_quantity_filled_in_from_it():
    recipe = {"ingredients": [{"name": "Milk", "quantity": "66.667", "unit": "kg"},
                              {"name": "Mango", "quantity": "33.333", "unit": "kg"}]}
    r = check_rule(rule(kind="ingredient_share", ingredient="Milk", min_value=66.667, max_value=66.667), costing(recipe))
    assert r["passed"]
    off = check_rule(rule(kind="ingredient_share", ingredient="Milk", min_value=70, max_value=70), costing(recipe))
    assert not off["passed"]


def test_balancing_keeps_the_batch_and_never_moves_an_exact_share():
    from app.services.recipe_economics import balance_batch
    recipe = {"batch_qty": 100, "batch_unit": "kg", "ingredients": [
        {"name": "Flour", "quantity": "65", "unit": "kg"}, {"name": "Oil", "quantity": "30", "unit": "kg"},
        {"name": "Salt", "quantity": "5", "unit": "kg"}]}
    exact = [rule(kind="ingredient_share", ingredient="Flour", min_value=65, max_value=65, product_id=7)]
    bal = balance_batch(recipe, {"salt": 6}, exact, 3, 7)  # +1 kg salt
    assert bal["items"] == [{"ingredient": "Oil", "from_kg": 30, "to_kg": 29}] and bal["short_kg"] == 0
    free = balance_batch(recipe, {"salt": 6}, [], 3, 7)
    assert free["items"][0]["ingredient"] == "Flour" and free["items"][0]["to_kg"] == 64
