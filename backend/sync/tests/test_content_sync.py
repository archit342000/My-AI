"""Skills, personas and memories end to end: web CRUD, device push and pull over a real temporary database and the real blueprints."""
import json
from unittest.mock import patch

import pytest
from flask import Flask

from backend.chat.router import personas_bp, skills_bp
from backend.database import sync_log
from backend.database.db_layer import make_connection
from backend.database.uuid7 import new_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query
from backend.sync import sync_bp
from backend.sync.tests.push_helpers import at, push as push_body
from backend.tools.preferences import add_user_preference
from backend.tools.router import tools_bp

A = {"id": "user-a", "email": "a@x.io", "role": "user"}
B = {"id": "user-b", "email": "b@x.io", "role": "user"}
NOW = sync_log.now_ms()


@pytest.fixture
def db():
    with migrated_db() as wrapper, patch("backend.sync.pull.db", wrapper), patch("backend.sync.push.db", wrapper), \
            patch("backend.chat.router.db", wrapper), patch("backend.database.db", wrapper), patch("backend.tools.preferences.db", wrapper):
        yield wrapper


@pytest.fixture
def app(login_as, db):
    flask_app = Flask(__name__)
    flask_app.register_blueprint(sync_bp, url_prefix="/api/sync")
    flask_app.register_blueprint(skills_bp, url_prefix="/api")
    flask_app.register_blueprint(personas_bp, url_prefix="/api")
    flask_app.register_blueprint(tools_bp, url_prefix="/api/tools")
    login_as(flask_app, A)
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


def pull(client, **args):
    return client.get("/api/sync/pull", query_string=args).get_json()


def changes(client, entity, **args):
    return {c["uuid"]: c for c in pull(client, **args)["changes"] if c["entity"] == entity}


def device_push(client, **entities):
    out = client.post("/api/sync/push", json=push_body(entities=entities))
    assert out.status_code == 200, out.get_json()
    return out.get_json()["entities"]


def web_skill(client, name="web-skill", **kw):
    return client.post("/api/skills", json={"name": name, "description": "d", "instructions": "i", **kw}).get_json()["skill"]


def uuid_of(table, row_id):
    return query(f"SELECT uuid FROM {table} WHERE id = ?", (row_id,))[0]["uuid"]


def fields(**kw):
    return {name: at(value, NOW) for name, value in kw.items()}


# --- (a) web writes are pulled -----------------------------------------------------------------------------------------------------

def test_web_writes_appear_in_pull_with_uuid_rev_and_wire_fields_and_another_user_sees_none(client, login_as, app):
    skill = web_skill(client)
    persona = client.post("/api/personas", json={"name": "Aria", "content": "c", "is_default": 1, "research_mode": 1}).get_json()["persona"]
    pref = client.post("/api/tools/preferences", json={"content": "Likes tea", "tag": "food"}).get_json()["id"]
    got = {(c["entity"], c["uuid"]): c for c in pull(client)["changes"]}
    s = got[("skill", uuid_of("skills", skill["id"]))]
    assert (s["name"], s["description"], s["instructions"], s["rev"], s["deleted_at"]) == ("web-skill", "d", "i", 1, None)
    p = got[("persona", uuid_of("personas", persona["id"]))]
    assert (p["name"], p["is_default"], p["research_mode"], p["git_mode"], p["code_execution_mode"]) == ("Aria", True, True, False, True)
    m = got[("memory", uuid_of("memories", pref))]
    assert (m["content"], m["tag"], m["rev"]) == ("Likes tea", "food", 1)
    for wire_object in (s, p, m):
        assert not {"field_ts", "user_id", "id"} & set(wire_object)
    login_as(app, B)
    assert pull(client)["changes"] == []


# --- (b) device writes are pulled and listed on the web ---------------------------------------------------------------------------

def test_a_device_push_creates_each_entity_and_the_web_lists_and_pull_show_it(client):
    s, p, m = new_uuid7(), new_uuid7(), new_uuid7()
    out = device_push(client, skills=[{"uuid": s, "fields": fields(name="code-review", description="Reviews", instructions="Be kind")}],
                      personas=[{"uuid": p, "fields": fields(name="Aria", content="You are Aria", is_default=True)}],
                      memories=[{"uuid": m, "fields": fields(content="Likes tea", tag="food")}])
    assert [out[k][0]["outcome"] for k in ("skills", "personas", "memories")] == ["accepted"] * 3
    assert changes(client, "skill")[s]["instructions"] == "Be kind"
    assert changes(client, "persona")[p]["is_default"] is True
    assert changes(client, "memory")[m]["tag"] == "food"
    assert [x["name"] for x in client.get("/api/skills").get_json()["skills"]] == ["code-review"]
    assert [x["name"] for x in client.get("/api/personas").get_json()["personas"]] == ["Aria"]
    assert [x["content"] for x in client.get("/api/tools/preferences").get_json()["preferences"]] == ["Likes tea"]
    assert client.get("/api/personas").get_json()["personas"][0]["id"] == p  # the web addresses it by id, equal to the uuid


def test_the_web_skill_list_orders_a_device_skill_by_timestamp(client):
    web_skill(client, "old-one")
    conn = make_connection()
    conn.execute("UPDATE skills SET timestamp = timestamp - 100")  # the web row is older, without waiting
    conn.commit()
    conn.close()
    device_push(client, skills=[{"uuid": new_uuid7(), "fields": fields(name="device-one", description="d")}])
    names = [x["name"] for x in client.get("/api/skills").get_json()["skills"]]
    assert set(names) == {"old-one", "device-one"}
    assert names[0] == "device-one"  # created later, so newer in `timestamp DESC`


# --- (c) last-writer-wins between web and device -----------------------------------------------------------------------------------

def test_a_web_edit_after_a_device_push_bumps_rev_and_beats_the_devices_older_at(client):
    ref = new_uuid7()
    device_push(client, skills=[{"uuid": ref, "fields": fields(name="from-device", description="d")}])
    client.put(f"/api/skills/{ref}", json={"name": "from-web", "description": "d", "instructions": "i"})
    got = changes(client, "skill")[ref]
    assert (got["name"], got["rev"]) == ("from-web", 2)
    out = device_push(client, skills=[{"uuid": ref, "fields": {"name": at("older", NOW - 10)}}])
    assert out["skills"][0]["rev"] == 2 and changes(client, "skill")[ref]["name"] == "from-web"
    later = device_push(client, skills=[{"uuid": ref, "fields": {"name": at("newer", sync_log.now_ms() + 60000)}}])
    assert later["skills"][0]["rev"] == 3 and changes(client, "skill")[ref]["name"] == "newer"


# --- (d) deletes ------------------------------------------------------------------------------------------------------------------

def test_web_delete_and_push_delete_both_pull_as_tombstones_and_leave_every_web_read(client, db):
    web = web_skill(client)
    dev = new_uuid7()
    persona = new_uuid7()
    device_push(client, skills=[{"uuid": dev, "fields": fields(name="dev-skill", description="d")}],
                personas=[{"uuid": persona, "fields": fields(name="Aria", content="c", is_default=True)}])
    assert client.delete(f"/api/skills/{web['id']}").status_code == 200
    out = device_push(client, skills=[{"uuid": dev, "delete": {"at": 1}}], personas=[{"uuid": persona, "delete": {"at": 1}}])
    assert [out["skills"][0]["outcome"], out["personas"][0]["outcome"]] == ["tombstoned", "tombstoned"]
    got = changes(client, "skill")
    assert got[uuid_of("skills", web["id"])]["deleted_at"] is not None and got[dev]["deleted_at"] is not None
    assert client.get("/api/skills").get_json()["skills"] == [] and client.get("/api/personas").get_json()["personas"] == []
    user = A["id"]
    assert db.get_skill_by_name("dev-skill", user) is None and db.get_default_persona(user) is None
    # a name of a tombstoned skill is reusable from both sides
    assert client.post("/api/skills", json={"name": "dev-skill", "description": "d", "instructions": "i"}).status_code == 201
    assert device_push(client, skills=[{"uuid": new_uuid7(), "fields": fields(name="web-skill", description="d")}])["skills"][0]["outcome"] == "accepted"


# --- (e) Android-shaped skills ---------------------------------------------------------------------------------------------------

def test_an_android_shaped_skill_round_trips_and_a_bundle_field_is_rejected(client):
    ref = new_uuid7()
    body = "---\nname: code-review\n---\n# Steps\n1. Read the diff\n"
    out = device_push(client, skills=[{"uuid": ref, "fields": fields(name="code-review", description="Reviews code", instructions=body)}])
    assert out["skills"][0]["outcome"] == "accepted"
    got = changes(client, "skill")[ref]
    assert (got["name"], got["description"], got["instructions"]) == ("code-review", "Reviews code", body)
    bundled = device_push(client, skills=[{"uuid": new_uuid7(), "fields": {**fields(name="x", description="d"), "files": at([{"path": "a.py"}], NOW)}}])
    assert bundled["skills"][0] == {"ref": bundled["skills"][0]["ref"], "outcome": "rejected", "code": "invalid_request"}


# --- (f) the web path and the push path agree -------------------------------------------------------------------------------------

def test_the_same_field_change_via_web_and_via_push_gives_the_same_rev_stamped_keys_and_log_rows(client, db):
    web = web_skill(client, "agree-web")
    web_ref = uuid_of("skills", web["id"])
    push_ref = new_uuid7()
    device_push(client, skills=[{"uuid": push_ref, "fields": fields(name="agree-push", description="d", instructions="i")}])
    client.put(f"/api/skills/{web['id']}", json={"name": "agree-web", "description": "changed", "instructions": "i"})
    device_push(client, skills=[{"uuid": push_ref, "fields": {"description": at("changed", sync_log.now_ms() + 1000)}}])
    web_row = query("SELECT rev, field_ts FROM skills WHERE uuid = ?", (web_ref,))[0]
    push_row = query("SELECT rev, field_ts FROM skills WHERE uuid = ?", (push_ref,))[0]
    assert web_row["rev"] == push_row["rev"] == 2
    assert set(json.loads(web_row["field_ts"])) == set(json.loads(push_row["field_ts"])) == {"name", "description", "instructions"}
    assert [r["rev"] for r in log_rows("skill", web_ref)] == [r["rev"] for r in log_rows("skill", push_ref)] == [1, 2]


def test_the_same_default_switch_via_web_and_via_push_clears_the_sibling_alike(client, db, login_as, app):
    w1 = client.post("/api/personas", json={"name": "One", "content": "c", "is_default": 1}).get_json()["persona"]
    w2 = client.post("/api/personas", json={"name": "Two", "content": "c"}).get_json()["persona"]
    client.put(f"/api/personas/{w2['id']}", json={"name": "Two", "content": "c", "is_default": 1})
    login_as(app, B)  # the push runs for another user so the two switches do not clear each other's defaults
    p1, p2 = new_uuid7(), new_uuid7()
    device_push(client, personas=[{"uuid": p1, "fields": fields(name="Three", content="c", is_default=True)}, {"uuid": p2, "fields": fields(name="Four", content="c")}])
    device_push(client, personas=[{"uuid": p2, "fields": {"is_default": at(True, sync_log.now_ms() + 1000)}}])

    def state(first, second):
        a, b = (query("SELECT rev, is_default, field_ts FROM personas WHERE id = ?", (i,))[0] for i in (first, second))
        return (a["rev"], a["is_default"], "is_default" in json.loads(a["field_ts"]), b["rev"], b["is_default"])

    assert state(w1["id"], w2["id"]) == state(p1, p2) == (2, 0, True, 2, 1)
    assert [r["rev"] for r in log_rows("persona", uuid_of("personas", w1["id"]))] == [r["rev"] for r in log_rows("persona", p1)] == [1, 2]


# --- (g) paging ------------------------------------------------------------------------------------------------------------------

def test_pulling_in_pages_delivers_each_row_once_with_its_latest_rev(client):
    refs = [new_uuid7() for _ in range(3)]
    device_push(client, memories=[{"uuid": r, "fields": fields(content=f"m{i}", tag="t")} for i, r in enumerate(refs)])
    device_push(client, memories=[{"uuid": refs[0], "fields": {"tag": at("u", sync_log.now_ms() + 1000)}}])
    seen, cursor = [], "0"
    while True:
        page = pull(client, cursor=cursor, limit=1)
        seen += [(c["uuid"], c["rev"]) for c in page["changes"]]
        if not page["has_more"]:
            break
        cursor = page["next_cursor"]
    assert sorted(seen) == sorted([(refs[0], 2), (refs[1], 1), (refs[2], 1)])


# --- (h) a memory added by the model tool -----------------------------------------------------------------------------------------

def test_a_memory_added_by_the_model_tool_is_pulled_with_its_tag_and_content(client):
    add_user_preference("Prefers metric units", "units", user_id=A["id"])
    [memory] = [c for c in pull(client)["changes"] if c["entity"] == "memory"]
    assert (memory["content"], memory["tag"], memory["rev"]) == ("Prefers metric units", "units", 1)
