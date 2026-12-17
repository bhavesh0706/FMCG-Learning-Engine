"""A category or product can't be added twice by changing only its spaces or letter case."""

from conftest import _unique, auth, make_user


def test_names_differing_only_in_spaces_are_refused(client, db):
    org = make_user(db, role="client")
    tag = _unique("").strip()
    name = f"Sauces & Condiments {tag}"
    made = client.post("/categories", headers=auth(org), json={"name": name})
    assert made.status_code == 201, made.text
    again = client.post("/categories", headers=auth(org), json={"name": f"sauces &condiments{tag}"})
    assert again.status_code == 409 and "already exists" in again.json()["detail"]

    cid = made.json()["id"]
    p = client.post("/products", headers=auth(org), json={"category_id": cid, "name": "Hot Shito Pepper Sauce", "sku": f"SHT-{tag}"})
    assert p.status_code == 201, p.text
    same = client.post("/products", headers=auth(org), json={"category_id": cid, "name": "hot  shito pepper sauce"})
    assert same.status_code == 409 and "already exists" in same.json()["detail"]
    code = client.post("/products", headers=auth(org), json={"category_id": cid, "name": "Mild Shito", "sku": f"sht-{tag.lower()}"})
    assert code.status_code == 409 and "already used" in code.json()["detail"]


def test_a_product_cant_share_its_category_name(client, db):
    org = make_user(db, role="client")
    tag = _unique("").strip()
    cat = client.post("/categories", headers=auth(org), json={"name": f"Butter milk {tag}"})
    assert cat.status_code == 201, cat.text
    cid = cat.json()["id"]
    same = client.post("/products", headers=auth(org), json={"category_id": cid, "name": f"butter  MILK {tag}"})
    assert same.status_code == 409 and "same name as its category" in same.json()["detail"]
    ok = client.post("/products", headers=auth(org), json={"category_id": cid, "name": f"Masala Chaas {tag}"})
    assert ok.status_code == 201, ok.text
    renamed = client.put(f"/products/{ok.json()['id']}", headers=auth(org), json={"name": f"Butter Milk {tag}"})
    assert renamed.status_code == 409
    cat_renamed = client.put(f"/categories/{cid}", headers=auth(org), json={"name": f"Masala chaas {tag}"})
    assert cat_renamed.status_code == 409 and "same name as its product" in cat_renamed.json()["detail"]
