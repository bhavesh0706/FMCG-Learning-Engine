"""Survey locations are the Admin's: the Super Admin's plan has no cities; the Admin assigns each survey
person a city in the team, and the survey person may survey only there."""

from conftest import PLAN_DATES, _unique, attach_process_file, auth, day, make_user, survey_end


def _project(client, org):
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Snacks ")}).json()["id"]
    pid = client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Masala Peanuts ")}).json()["id"]
    client.put(f"/products/{pid}/recipe", headers=auth(org), json={"batch_size": "100 kg", "ingredients": [{"name": "Peanuts", "quantity": "100", "unit": "kg"}]})
    attach_process_file(client, auth(org), pid)
    for t in ("Taste?", "Spice?", "Crunch?", "Price?", "Buy again?"):
        client.post(f"/products/{pid}/questions", headers=auth(org), json={"text": t, "question_type": "rating"})
    return pid, client.post("/org/projects", headers=auth(org), json={"project_name": "Study", "category_id": cid, "product_id": pid,
                                                                       "total_target": 10}).json()["id"]


def test_the_admin_assigns_cities_and_the_super_admins_edits_keep_them(client, db, admin):
    org = make_user(db, role="client")
    pid, prj = _project(client, org)
    # the Super Admin's plan: responses, dates, audience; no cities
    plan = client.post(f"/org/projects/{prj}/plans", headers=auth(org), json={**PLAN_DATES, "target": 10}).json()["plans"][0]
    assert plan["cities"] == []
    # the Super Admin kicks off; only then does the Admin allocate the team
    assert client.post(f"/org/projects/{prj}/start", headers=auth(org), json={"due_date": survey_end(client, auth(org), prj)}).status_code == 200
    # the Admin assigns two survey persons to two cities
    a, b = make_user(db, name=_unique("Ishaan ")), make_user(db, name=_unique("Suresh "))
    r = client.put(f"/admin/action-plans/{plan['id']}/members", headers=auth(admin), json={"members": [
        {"user_id": a.id, "cities": ["Greater Noida"], "target": 6}, {"user_id": b.id, "cities": ["Chhindwara"], "target": 4}]})
    assert r.status_code == 200, r.text
    view = next(p for p in client.get(f"/org/projects/{prj}/plans", headers=auth(org)).json()["plans"] if p["id"] == plan["id"])
    assert set(view["cities"]) == {"Greater Noida", "Chhindwara"}, "the plan shows where the Admin sent its team"
    assert {m["name"]: m["cities"] for m in view["members"]} == {a.name: ["Greater Noida"], b.name: ["Chhindwara"]}
    # the Super Admin edits the plan (no cities sent): the Admin's cities are kept
    e = client.put(f"/action-plans/{plan['id']}", headers=auth(org), json={**PLAN_DATES, "target": 10, "notes": "Only modern trade stores"})
    assert e.status_code == 200, e.text
    view = next(p for p in client.get(f"/org/projects/{prj}/plans", headers=auth(org)).json()["plans"] if p["id"] == plan["id"])
    assert {m["name"]: m["cities"] for m in view["members"]} == {a.name: ["Greater Noida"], b.name: ["Chhindwara"]}
    # collecting: each survey person may survey only in the Admin's city for them
    resp = client.post("/surveys/respondents", headers=auth(a), json={"name": "Priya", "consent_given": True, "city": "Chhindwara"})
    if resp.status_code in (200, 201):
        made = client.post("/surveys/responses", headers=auth(a), json={"product_id": pid, "respondent_id": resp.json()["id"]})
        assert made.status_code == 403 and "Greater Noida" in made.json()["detail"], made.text

def test_plans_with_the_same_dates_and_audience_cant_share_a_city(client, db, admin):
    org = make_user(db, role="client")
    pid, prj = _project(client, org)
    slot = {"start_date": day(10), "end_date": day(20), "audience": "external"}
    one = client.post(f"/org/projects/{prj}/plans", headers=auth(org), json={**PLAN_DATES, "target": 5, **slot}).json()["plans"][0]
    two = client.post(f"/org/projects/{prj}/plans", headers=auth(org), json={**PLAN_DATES, "target": 5, **slot}).json()["plans"][-1]
    assert one["id"] != two["id"]
    # teams are allocated after kick-off
    assert client.post(f"/org/projects/{prj}/start", headers=auth(org), json={"due_date": survey_end(client, auth(org), prj)}).status_code == 200
    a, b = make_user(db, name=_unique("Aryan ")), make_user(db, name=_unique("Suresh "))
    ok = client.put(f"/admin/action-plans/{one['id']}/members", headers=auth(admin),
                    json={"members": [{"user_id": a.id, "cities": ["Agra"], "target": 5}]})
    assert ok.status_code == 200, ok.text
    clash = client.put(f"/admin/action-plans/{two['id']}/members", headers=auth(admin),
                       json={"members": [{"user_id": b.id, "cities": ["agra", "Pune"], "target": 5}]})
    assert clash.status_code == 409 and "Agra" in clash.json()["detail"] and "same dates and audience" in clash.json()["detail"]
    # another city is fine
    assert client.put(f"/admin/action-plans/{two['id']}/members", headers=auth(admin),
                      json={"members": [{"user_id": b.id, "cities": ["Pune"], "target": 5}]}).status_code == 200
    # a different audience may survey the same city (the audience changes only while no team is allocated) ...
    client.put(f"/admin/action-plans/{two['id']}/members", headers=auth(admin), json={"members": []})
    assert client.put(f"/action-plans/{two['id']}", headers=auth(org),
                      json={**PLAN_DATES, "target": 5, **slot, "audience": "internal"}).status_code == 200
    assert client.put(f"/admin/action-plans/{two['id']}/members", headers=auth(admin),
                      json={"members": [{"user_id": b.id, "cities": ["Agra"], "target": 5}]}).status_code == 200
    # ... and once its team is allocated, the audience can't be changed back
    back = client.put(f"/action-plans/{two['id']}", headers=auth(org), json={**PLAN_DATES, "target": 5, **slot})
    assert back.status_code == 409 and "audience, start date and end date" in back.json()["detail"]