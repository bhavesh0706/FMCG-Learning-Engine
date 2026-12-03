"""Add project wizard: each Next saves to the database, so a refresh or sign-out continues where
the Super Admin stopped; "Create project" finishes it (then the Admins are told)."""
from conftest import PLAN_DATES, _unique, attach_process_file, auth, make_user

RECIPE = {"batch_kg": 100, "batch_size": "100 kg", "ingredients": [{"name": "Water", "quantity": "100", "unit": "kg", "cost_per_kg": 1}]}


def test_the_wizard_saves_every_step_and_continues_where_it_stopped(client, db):
    from app.database.models import Notification

    org, admin = make_user(db, role="client"), make_user(db, role="admin")
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Snacks ")}).json()["id"]
    pid = client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Chikki ")}).json()["id"]
    attach_process_file(client, auth(org), pid)
    client.put(f"/products/{pid}/recipe", headers=auth(org), json=RECIPE)
    # Step 1 Next: saved at once, even before the survey questions exist
    made = client.post("/org/projects", headers=auth(org), json={"project_name": "Chikki study", "category_id": cid,
                                                                  "product_id": pid, "total_target": 10, "wizard": True})
    assert made.status_code == 201, made.text
    proj = made.json()
    assert proj["setup_step"] == 2
    assert not db.query(Notification).filter_by(user_id=admin.id, kind="project_created").count(), "told when created"
    assert proj["id"] not in [p["id"] for p in client.get("/admin/projects", headers=auth(admin)).json()["projects"]]
    # back after a refresh: the project and its step are there
    assert client.get(f"/org/projects/{proj['id']}", headers=auth(org)).json()["setup_step"] == 2
    item = next(i for i in client.get("/org/setup", headers=auth(org)).json()["items"] if (i["project"] or {}).get("id") == proj["id"])
    assert item["status"] == "Project being created" and item["next"]["key"] == "create"
    # Step 2: a plan is saved as it is added; Next saves the step
    client.post(f"/org/projects/{proj['id']}/plans", headers=auth(org), json={**PLAN_DATES, "target": 10})
    assert client.put(f"/org/projects/{proj['id']}/setup", headers=auth(org), json={"step": 3}).json()["setup_step"] == 3
    state = client.get(f"/org/projects/{proj['id']}/plans", headers=auth(org)).json()
    assert not state["can_start"] and "still being created" in state["start_problem"]
    # Create project: needs 5-10 questions
    r = client.put(f"/org/projects/{proj['id']}/setup", headers=auth(org), json={"step": None})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "questions_not_ready"
    for t in ("Taste?", "Crunch?", "Sweetness?", "Pack?", "Buy again?"):
        client.post(f"/products/{pid}/questions", headers=auth(org), json={"text": t, "question_type": "rating"})
    done = client.put(f"/org/projects/{proj['id']}/setup", headers=auth(org), json={"step": None})
    assert done.status_code == 200 and done.json()["setup_step"] is None
    assert db.query(Notification).filter_by(user_id=admin.id, kind="project_created").count() == 1
    assert proj["id"] in [p["id"] for p in client.get("/admin/projects", headers=auth(admin)).json()["projects"]]


def test_the_wizard_cant_finish_without_a_survey_plan(client, db):
    org = make_user(db, role="client")
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Snacks ")}).json()["id"]
    pid = client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Mathri ")}).json()["id"]
    client.put(f"/products/{pid}/recipe", headers=auth(org), json=RECIPE)
    proj = client.post("/org/projects", headers=auth(org), json={"project_name": "Mathri study", "category_id": cid,
                                                                  "product_id": pid, "total_target": 5, "wizard": True}).json()
    r = client.put(f"/org/projects/{proj['id']}/setup", headers=auth(org), json={"step": None})
    assert r.status_code == 400 and "survey plan" in r.json()["detail"]