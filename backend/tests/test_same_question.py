"""A survey question can't be added twice: same question (spaces and case ignored), answer type,
report use and Required setting."""

from conftest import _unique, auth, make_user


def _product(client, org):
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Cat ")}).json()["id"]
    return client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Tea ")}).json()["id"]


def test_the_same_question_is_refused(client, db):
    org = make_user(db, role="client")
    pid = _product(client, org)
    url = f"/products/{pid}/questions"
    q = {"text": "Did you like the packaging of product?", "question_type": "yes_no", "required": True}
    first = client.post(url, headers=auth(org), json=q)
    assert first.status_code == 201, first.text

    again = client.post(url, headers=auth(org), json={**q, "text": "did you like the  packaging of product ?"})
    assert again.status_code == 409 and "already question 1" in again.text

    # A different setting is a different question.
    assert client.post(url, headers=auth(org), json={**q, "required": False}).status_code == 201

    # Editing a question into a copy of another is refused too.
    other = client.post(url, headers=auth(org), json={"text": "Is it easily accessible?", "question_type": "yes_no"}).json()
    r = client.put(f"/questions/{other['id']}", headers=auth(org), json={"text": q["text"]})
    assert r.status_code == 409
    # Saving a question unchanged is fine.
    assert client.put(f"/questions/{first.json()['id']}", headers=auth(org), json={"text": q["text"]}).status_code == 200
