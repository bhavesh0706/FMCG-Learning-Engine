"""Survey plans get a PLAN-### code numbered within their project: each project starts at PLAN-001."""

from conftest import PLAN_DATES, _unique, auth, make_user


def _project(client, org):
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Dairy ")}).json()["id"]
    pid = client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Buttermilk ")}).json()["id"]
    client.put(f"/products/{pid}/recipe", headers=auth(org), json={"batch_size": "100 kg", "ingredients": [{"name": "Curd", "quantity": "100", "unit": "kg"}]})
    for t in ("Taste?", "Salt?", "Thickness?", "Price?", "Buy again?"):
        client.post(f"/products/{pid}/questions", headers=auth(org), json={"text": t, "question_type": "rating"})
    return client.post("/org/projects", headers=auth(org), json={"project_name": _unique("Taste test "), "category_id": cid,
                                                                  "product_id": pid, "total_target": 30}).json()["id"]


def _add(client, org, prj, _label=None):
    """Adds a plan without a name (as the screens do): its name is its code."""
    before = {p["id"] for p in client.get(f"/org/projects/{prj}/plans", headers=auth(org)).json()["plans"]}
    r = client.post(f"/org/projects/{prj}/plans", headers=auth(org), json={**PLAN_DATES, "target": 5, "cities": []})
    assert r.status_code in (200, 201), r.text
    plan = next(p for p in r.json()["plans"] if p["id"] not in before)
    assert plan["name"] == plan["code"], "the plan's name is its code"
    return plan


def test_each_project_numbers_its_plans_from_pla001(client, db):
    org = make_user(db, role="client")
    first = _project(client, org)
    assert _add(client, org, first, "Noida team")["code"] == "PLAN-001"
    b = _add(client, org, first, "Delhi team")
    assert b["code"] == "PLAN-002"
    second = _project(client, org)
    assert _add(client, org, second, "Pune team")["code"] == "PLAN-001", "a new project starts again at PLAN-001"
    # a deleted plan's number is given again within its project
    assert client.delete(f"/action-plans/{b['id']}", headers=auth(org)).status_code == 200
    assert _add(client, org, first, "Gurgaon team")["code"] == "PLAN-002"
    codes = [p["code"] for p in client.get(f"/org/projects/{first}/plans", headers=auth(org)).json()["plans"]]
    assert sorted(codes) == ["PLAN-001", "PLAN-002"]

def test_plans_coded_pla001_before_become_plan_001(client, db):
    """Plans made before the PLAN-001 form keep their number; a name that was the code follows it,
    a name someone typed stays. New plans continue after the existing numbers."""
    from sqlalchemy import text

    from app.database.database import engine
    from app.database.migrations import plan_codes

    org = make_user(db, role="client")
    prj = _project(client, org)
    a = _add(client, org, prj)
    b = _add(client, org, prj)
    with engine.begin() as conn:  # as saved by the earlier version
        conn.execute(text("UPDATE action_plans SET plan_code = 'PLA001', name = 'PLA001' WHERE record_no = :r"), {"r": a["id"]})
        conn.execute(text("UPDATE action_plans SET plan_code = 'PLA002', name = 'North team' WHERE record_no = :r"), {"r": b["id"]})
    plan_codes()
    plan_codes()  # safe to repeat
    plans = {p["id"]: p for p in client.get(f"/org/projects/{prj}/plans", headers=auth(org)).json()["plans"]}
    assert (plans[a["id"]]["code"], plans[a["id"]]["name"]) == ("PLAN-001", "PLAN-001")
    assert (plans[b["id"]]["code"], plans[b["id"]]["name"]) == ("PLAN-002", "North team")
    assert _add(client, org, prj)["code"] == "PLAN-003"
