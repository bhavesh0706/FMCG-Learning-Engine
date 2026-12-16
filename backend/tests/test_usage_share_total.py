"""The Usage % rules of one product can't add up to more than 100% of the batch."""

from conftest import _unique, auth, make_user


def _rule(client, org, pid, ingredient, pct, **extra):
    return client.post("/recipe-standards", headers=auth(org), json={
        "name": _unique(f"{ingredient} share "), "kind": "ingredient_share", "ingredient": ingredient,
        "max_value": pct, "product_id": pid, **extra})


def test_usage_percent_rules_of_a_product_stay_at_or_below_100(client, db):
    org = make_user(db, role="client")
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Cookies ")}).json()["id"]
    pid = client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Choco Cookie ")}).json()["id"]

    assert _rule(client, org, pid, "Cocoa", 20).status_code == 201
    assert _rule(client, org, pid, "Wheat flour", 30).status_code == 201
    sugar = _rule(client, org, pid, "Sugar", 40)
    assert sugar.status_code == 201
    # 20 + 30 + 40 = 90: only 10% is left
    over = _rule(client, org, pid, "Vegetable oil", 40)
    assert over.status_code == 409
    assert "can't go above 100%" in over.json()["detail"] and "10%" in over.json()["detail"]
    assert _rule(client, org, pid, "Vegetable oil", 10).status_code == 201  # exactly 100% is fine

    # Raising an existing rule past 100% is refused too; an inactive rule doesn't count
    sid = sugar.json()["id"]
    body = {"name": sugar.json()["name"], "kind": "ingredient_share", "ingredient": "Sugar", "max_value": 45, "product_id": pid}
    assert client.put(f"/recipe-standards/{sid}", headers=auth(org), json=body).status_code == 409
    assert client.put(f"/recipe-standards/{sid}", headers=auth(org), json={**body, "is_active": False}).status_code == 200
