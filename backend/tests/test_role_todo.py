"""Dashboards for the other roles, like the Super Admin's "Complete your setup":
the Admin sees the projects whose survey plans still need a team, and a survey person sees the
projects assigned to them (collecting now) with how many responses they still have to take."""
from conftest import PLAN_DATES, _unique, attach_process_file, auth, make_user

RECIPE = {"batch_kg": 100, "batch_size": "100 kg", "ingredients": [{"name": "Water", "quantity": "100", "unit": "kg", "cost_per_kg": 1}]}


def _project(client, org, target=6):
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Drinks ")}).json()["id"]
    pid = client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Lassi ")}).json()["id"]
    attach_process_file(client, auth(org), pid)
    client.put(f"/products/{pid}/recipe", headers=auth(org), json=RECIPE)
    for t in ("Taste?", "Sweetness?", "Colour?", "Pack?", "Buy again?"):
        client.post(f"/products/{pid}/questions", headers=auth(org), json={"text": t, "question_type": "rating"})
    proj = client.post("/org/projects", headers=auth(org), json={"project_name": "Lassi study", "category_id": cid,
                                                                  "product_id": pid, "total_target": target}).json()["id"]
    return cid, pid, proj


def test_the_admin_sees_projects_whose_plans_need_a_team(client, db):
    org, admin = make_user(db, role="client"), make_user(db, role="admin")
    person = make_user(db)
    _, pid, proj = _project(client, org)
    assert all(i["project"]["id"] != proj for i in client.get("/admin/projects/team-todo", headers=auth(admin)).json()["items"]), \
        "no plans yet: nothing to allocate"
    plans = client.post(f"/org/projects/{proj}/plans", headers=auth(org), json={**PLAN_DATES, "target": 4}).json()["plans"]
    plans = client.post(f"/org/projects/{proj}/plans", headers=auth(org), json={**PLAN_DATES, "target": 2}).json()["plans"]
    # not kicked off yet: the Admin can't allocate, so it isn't on the list (and allocating is refused)
    assert all(i["project"]["id"] != proj for i in client.get("/admin/projects/team-todo", headers=auth(admin)).json()["items"])
    early = client.put(f"/admin/action-plans/{plans[0]['id']}/members", headers=auth(admin), json={"members": [{"user_id": person.id, "target": 4}]})
    assert early.status_code == 409 and "kicked off" in early.json()["detail"]
    assert client.post(f"/org/projects/{proj}/start", headers=auth(org), json={}).status_code == 200
    item = next(i for i in client.get("/admin/projects/team-todo", headers=auth(admin)).json()["items"] if i["project"]["id"] == proj)
    assert item["total"] == 2 and item["done"] == 0 and item["kicked_off"] and item["status"] == "Collecting · team needed"
    assert item["next"]["plan_id"] == plans[0]["id"] and "no survey person allocated" in item["next"]["detail"]
    assert item["end_date"] == PLAN_DATES["end_date"]
    # one plan staffed: one of two steps done
    client.put(f"/admin/action-plans/{plans[0]['id']}/members", headers=auth(admin), json={"members": [{"user_id": person.id, "target": 4}]})
    item = next(i for i in client.get("/admin/projects/team-todo", headers=auth(admin)).json()["items"] if i["project"]["id"] == proj)
    assert item["done"] == 1 and item["steps"][0]["done"] and not item["steps"][1]["done"]
    # every plan staffed: off the list; only the Admin opens it
    client.put(f"/admin/action-plans/{plans[1]['id']}/members", headers=auth(admin), json={"members": [{"user_id": person.id, "target": 2}]})
    assert all(i["project"]["id"] != proj for i in client.get("/admin/projects/team-todo", headers=auth(admin)).json()["items"])
    assert client.get("/admin/projects/team-todo", headers=auth(org)).status_code == 403


def test_a_survey_person_sees_the_projects_assigned_to_them(client, db):
    org, admin = make_user(db, role="client"), make_user(db, role="admin")
    person = make_user(db)
    cid, pid, proj = _project(client, org, target=5)
    plan = client.post(f"/org/projects/{proj}/plans", headers=auth(org), json={**PLAN_DATES, "target": 5}).json()["plans"][0]
    assert not [p for p in client.get("/my/action-plans", headers=auth(person)).json()["plans"] if p["product_id"] == pid], \
        "not kicked off yet: nothing to take"
    assert client.post(f"/org/projects/{proj}/start", headers=auth(org), json={}).status_code == 200
    client.put(f"/admin/action-plans/{plan['id']}/members", headers=auth(admin), json={"members": [{"user_id": person.id, "target": 5}]})
    mine = next(p for p in client.get("/my/action-plans", headers=auth(person)).json()["plans"] if p["product_id"] == pid)
    assert mine["project"] == {"id": proj, "code": mine["project"]["code"], "name": "Lassi study"}
    assert mine["project"]["code"].startswith("PRJ-") and mine["category_id"] == cid
    assert mine["my_target"] == 5 and mine["my_done"] == 0 and mine["due_date"] == PLAN_DATES["end_date"]