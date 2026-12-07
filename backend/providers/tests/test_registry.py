"""The registry as the model-list contract: entries, routing ids, collisions and the one-time llama.cpp seed."""
import json
import os
from unittest.mock import patch

import pytest

from backend.providers import registry

REAL_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "..", "inference_proxy", "config.json")


@pytest.fixture
def real_config():
    with open(REAL_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def logged():
    with patch("backend.providers.registry.log_event") as mock:
        yield mock


def _llamacpp(db, models=None):
    provider = db.create_provider("llamacpp", "llamacpp", "http://proxy:5001")
    for model_id, window, caps in models or []:
        db.upsert_provider_model(provider["id"], model_id, window, caps)
    return provider


def test_routing_id_is_bare_for_llamacpp_and_prefixed_otherwise(provider_db):
    llama = _llamacpp(provider_db)
    openai = provider_db.create_provider("OpenAI", "openai", "https://api.openai.com")
    assert registry.routing_id(llama, "Qwen/x") == "Qwen/x"
    assert registry.routing_id(openai, "gpt-5") == "OpenAI/gpt-5"


def test_entry_shape_and_capability_normalisation(provider_db):
    llama = _llamacpp(provider_db, [("a", None, {"vision": True}), ("emb", 512, {"embedding": True, "tools": False})])
    by_id = {e["id"]: e for e in registry.list_model_entries({"a": "loaded"})}
    assert by_id["a"] == {
        "id": "a", "object": "model", "provider": {"id": llama["id"], "name": "llamacpp", "kind": "llamacpp"},
        "model": "a", "context_window": None,
        "capabilities": {"vision": True, "tools": False, "thinking": False}, "status": {"value": "loaded"},
    }
    assert by_id["emb"]["capabilities"] == {"vision": False, "tools": False, "thinking": False, "embedding": True}
    assert by_id["emb"]["context_window"] == 512


def test_disabled_providers_and_models_are_not_listed_and_order_is_llamacpp_first(provider_db):
    _llamacpp(provider_db, [("z", 1, {}), ("b", 1, {})])
    zed = provider_db.create_provider("Zed", "openai", "https://z.test")
    provider_db.upsert_provider_model(zed["id"], "m", 5, {})
    alpha = provider_db.create_provider("alpha", "anthropic", "https://a.test")
    provider_db.upsert_provider_model(alpha["id"], "off", 5, {}, enabled=False)
    provider_db.upsert_provider_model(alpha["id"], "on", 5, {})
    off = provider_db.create_provider("off", "openai", "https://o.test", enabled=False)
    provider_db.upsert_provider_model(off["id"], "x", 5, {})
    entries = registry.list_model_entries({"b": "loading"})
    assert [e["id"] for e in entries] == ["b", "z", "alpha/on", "Zed/m"]
    assert [e["status"]["value"] for e in entries] == ["loading", "unloaded", "available", "available"]


def test_live_status_none_gives_unloaded(provider_db):
    _llamacpp(provider_db, [("a", 1, {})])
    assert registry.list_model_entries(None)[0]["status"]["value"] == "unloaded"


def test_live_only_model_is_listed_bare_with_metadata_from_the_config(provider_db):
    llama = _llamacpp(provider_db, [("reg", 10, {})])
    config = {"model_metadata": {"new/gguf": {"context_window": 4096, "capabilities": {"vision": True, "tools": "yes"}}}}
    entries = registry.list_model_entries({"reg": "loaded", "new/gguf": "unloaded", "other": "loaded"}, config)
    by_id = {e["id"]: e for e in entries}
    assert [e["id"] for e in entries] == ["new/gguf", "other", "reg"]
    assert by_id["new/gguf"]["provider"] == {"id": llama["id"], "name": "llamacpp", "kind": "llamacpp"}
    assert by_id["new/gguf"]["model"] == "new/gguf"
    assert by_id["new/gguf"]["context_window"] == 4096
    assert by_id["new/gguf"]["capabilities"] == {"vision": True, "tools": False, "thinking": False}
    assert by_id["new/gguf"]["status"] == {"value": "unloaded"}
    assert by_id["other"]["context_window"] is None
    assert by_id["other"]["capabilities"] == {"vision": False, "tools": False, "thinking": False}
    assert by_id["other"]["status"] == {"value": "loaded"}


def test_live_only_metadata_with_a_bad_window_gives_null(provider_db):
    _llamacpp(provider_db)
    for bad in (0, -1, True, "4096", 1.5):
        entry = registry.list_model_entries({"m": "loaded"}, {"model_metadata": {"m": {"context_window": bad}}})[0]
        assert entry["context_window"] is None


def test_registry_row_shadows_the_live_one_even_when_disabled(provider_db):
    _llamacpp(provider_db, [("edited", 777, {"vision": True})])
    llama = provider_db.get_provider_by_name("llamacpp")
    provider_db.upsert_provider_model(llama["id"], "hidden", 9, {}, enabled=False)
    config = {"model_metadata": {"edited": {"context_window": 1}, "hidden": {"context_window": 1}}}
    entries = registry.list_model_entries({"edited": "loaded", "hidden": "loaded"}, config)
    assert [(e["id"], e["context_window"], e["capabilities"]["vision"]) for e in entries] == [("edited", 777, True)]


def test_live_only_models_are_not_listed_without_an_enabled_llamacpp_provider(provider_db):
    assert registry.list_model_entries({"x": "loaded"}) == []
    llama = _llamacpp(provider_db)
    provider_db.update_provider(llama["id"], enabled=False)
    assert registry.list_model_entries({"x": "loaded"}) == []


def test_live_only_id_equal_to_a_registered_other_provider_id_is_skipped(provider_db):
    _llamacpp(provider_db)
    qwen = provider_db.create_provider("Qwen", "openai", "https://q.test")
    provider_db.upsert_provider_model(qwen["id"], "x", 5, {})
    entries = registry.list_model_entries({"Qwen/x": "loaded"})
    assert [(e["id"], e["provider"]["name"]) for e in entries] == [("Qwen/x", "Qwen")]


def test_live_server_down_lists_only_the_registry(provider_db):
    _llamacpp(provider_db, [("reg", 1, {})])
    entries = registry.list_model_entries(None, {"model_metadata": {"ghost": {"context_window": 1}}})
    assert [(e["id"], e["status"]["value"]) for e in entries] == [("reg", "unloaded")]


def test_resolve_routing_id_is_an_exact_lookup(provider_db):
    llama = _llamacpp(provider_db, [("Qwen/x", 1, {})])
    openai = provider_db.create_provider("OpenAI", "openai", "https://o.test")
    provider_db.upsert_provider_model(openai["id"], "gpt", 1, {})
    provider_db.upsert_provider_model(openai["id"], "off", 1, {}, enabled=False)
    provider, model = registry.resolve_routing_id("Qwen/x")
    assert provider["id"] == llama["id"] and model["model_id"] == "Qwen/x"
    assert registry.resolve_routing_id("OpenAI/gpt")[0]["id"] == openai["id"]
    assert registry.resolve_routing_id("gpt") is None           # bare id of a non-llamacpp model
    assert registry.resolve_routing_id("OpenAI/off") is None    # disabled
    assert registry.resolve_routing_id("openai/gpt") is None    # no case folding
    assert registry.resolve_routing_id("OpenAI/gpt ") is None
    assert registry.resolve_routing_id(None) is None


def test_routing_conflict_finds_a_prefixed_id_equal_to_a_bare_id(provider_db):
    _llamacpp(provider_db, [("Qwen/x", 1, {})])
    assert registry.routing_conflict("Qwen", "openai", ["x"]) == "Qwen/x"
    assert registry.routing_conflict("Qwen", "openai", ["y"]) is None
    other = provider_db.create_provider("Qwen", "openai", "https://q.test")
    provider_db.upsert_provider_model(other["id"], "z", 1, {})
    assert registry.routing_conflict("Qwen", "openai", ["z"], exclude_provider_id=other["id"]) is None
    assert registry.routing_conflict("x", "llamacpp", ["Qwen/z"]) == "Qwen/z"
    assert registry.routing_conflict("p", "openai", []) is None


def test_duplicate_routing_id_is_skipped_and_logged(provider_db, logged):
    _llamacpp(provider_db, [("Qwen/x", 1, {})])
    qwen = provider_db.create_provider("Qwen", "openai", "https://q.test")
    provider_db.upsert_provider_model(qwen["id"], "x", 1, {})
    entries = registry.list_model_entries({})
    assert [e["provider"]["kind"] for e in entries] == ["llamacpp"]
    assert logged.call_args.args[0] == "model_list_duplicate_id"


# ---- seeding ---------------------------------------------------------------------------------------------------------

def _models(db):
    llama = db.get_provider_by_name("llamacpp")
    return {m["model_id"]: m for m in db.list_provider_models(llama["id"])}


def test_seed_creates_the_provider_and_models_from_the_real_config(provider_db, real_config):
    registry.seed_llamacpp_provider(real_config)
    llama = provider_db.get_provider_by_name("llamacpp")
    assert llama["kind"] == "llamacpp" and llama["enabled"] and not llama["has_key"]
    models = _models(provider_db)
    general = real_config["general"]
    expected = {real_config["research"]["main"], *general.values(), real_config["embedding"]}
    assert set(models) == expected
    for model_id, model in models.items():
        window = real_config["model_metadata"].get(model_id, {}).get("context_window")
        assert model["context_window"] == window
    assert models[general["vision"]]["capabilities"]["vision"] is True
    assert models[general["vision_small"]]["capabilities"]["vision"] is True
    assert models[general["coder"]]["capabilities"] == {"vision": False, "tools": True, "thinking": False}
    assert models[real_config["embedding"]]["capabilities"]["embedding"] is True
    assert models[real_config["embedding"]]["capabilities"]["tools"] is False
    assert models[real_config["embedding"]]["context_window"] is None
    assert provider_db.setting_exists(registry.SEEDED_SETTING)


def test_seed_reads_research_vision_with_get(provider_db):
    registry.seed_llamacpp_provider({"research": {"main": "m", "vision": "v"}, "general": {"text": "m"}, "embedding": "e"})
    models = _models(provider_db)
    assert models["v"]["capabilities"]["vision"] is True and models["m"]["capabilities"]["vision"] is False
    assert set(models) == {"m", "v", "e"}


def test_seed_is_once_only_and_survives_admin_edits_and_deletions(provider_db, real_config):
    registry.seed_llamacpp_provider(real_config)
    llama = provider_db.get_provider_by_name("llamacpp")
    models = _models(provider_db)
    first, second = sorted(models)[:2]
    provider_db.update_provider_model(llama["id"], first, context_window=123)
    provider_db.delete_provider_model(llama["id"], second)
    registry.seed_llamacpp_provider(real_config)
    after = _models(provider_db)
    assert second not in after and after[first]["context_window"] == 123
    for model_id in list(after):
        provider_db.delete_provider_model(llama["id"], model_id)
    registry.seed_llamacpp_provider(real_config)
    assert _models(provider_db) == {}
    provider_db.delete_provider(llama["id"])
    registry.seed_llamacpp_provider(real_config)
    assert provider_db.list_providers() == []


def test_seed_read_error_aborts_with_nothing_written(provider_db, real_config):
    with patch.object(provider_db, "setting_exists", side_effect=RuntimeError("db down")):
        with pytest.raises(RuntimeError):
            registry.seed_llamacpp_provider(real_config)
    assert provider_db.list_providers() == []
    assert not provider_db.setting_exists(registry.SEEDED_SETTING)


def test_seed_after_a_crash_before_the_marker_completes_without_overwriting_edits(provider_db, real_config):
    llama = _llamacpp(provider_db)
    main = real_config["research"]["main"]
    provider_db.upsert_provider_model(llama["id"], main, 5, {"thinking": True})
    registry.seed_llamacpp_provider(real_config)
    models = _models(provider_db)
    assert models[main]["context_window"] == 5 and models[main]["capabilities"] == {"thinking": True}
    assert len(models) == len({main, *real_config["general"].values(), real_config["embedding"]})
    assert provider_db.setting_exists(registry.SEEDED_SETTING)


def test_seed_skips_an_id_that_collides_with_another_providers_routing_id(provider_db, logged):
    qwen = provider_db.create_provider("Qwen", "openai", "https://q.test")
    provider_db.upsert_provider_model(qwen["id"], "x", 1, {})
    registry.seed_llamacpp_provider({"research": {"main": "Qwen/x"}, "general": {"text": "ok"}, "embedding": "e"})
    assert set(_models(provider_db)) == {"ok", "e"}
    assert "llamacpp_seed_model_skipped" in [c.args[0] for c in logged.call_args_list]


def test_seed_does_not_touch_a_provider_named_llamacpp_of_another_kind(provider_db, real_config, logged):
    other = provider_db.create_provider("llamacpp", "openai", "https://o.test")
    registry.seed_llamacpp_provider(real_config)
    assert provider_db.list_provider_models(other["id"]) == []
    assert not provider_db.setting_exists(registry.SEEDED_SETTING)
    assert logged.call_args.args[0] == "llamacpp_seed_skipped"


def test_seed_handles_a_duplicate_name_race(provider_db, real_config):
    winner = _llamacpp(provider_db)
    real_list = provider_db.list_providers

    def stale_list(*args, **kwargs):  # the first look finds nothing, as when another worker has not inserted yet
        stale_list.calls += 1
        return [] if stale_list.calls == 1 else real_list(*args, **kwargs)
    stale_list.calls = 0
    with patch.object(provider_db, "list_providers", side_effect=stale_list), \
         patch.object(provider_db, "get_provider_by_name", side_effect=[None, winner]):
        registry.seed_llamacpp_provider(real_config)
    assert len(provider_db.list_providers()) == 1
    assert set(_models(provider_db))


def test_seed_race_with_a_non_llamacpp_winner_logs_and_stops(provider_db, real_config, logged):
    other = provider_db.create_provider("llamacpp", "openai", "https://o.test")
    with patch.object(provider_db, "get_provider_by_name", side_effect=[None, other]):
        registry.seed_llamacpp_provider(real_config)
    assert not provider_db.setting_exists(registry.SEEDED_SETTING)
    assert logged.call_args.args[0] == "llamacpp_seed_skipped"


def test_live_only_id_skipped_for_a_duplicate_routing_id_is_logged(provider_db, logged):
    _llamacpp(provider_db)
    qwen = provider_db.create_provider("Qwen", "openai", "https://q.test")
    provider_db.upsert_provider_model(qwen["id"], "x", 1, {})
    registry.list_model_entries({"Qwen/x": "loaded"})
    assert logged.call_args.args[0] == "model_list_duplicate_id" and logged.call_args.args[1]["live_only"] is True


def test_has_enabled_llamacpp(provider_db):
    assert registry.has_enabled_llamacpp() is False
    llama = _llamacpp(provider_db)
    assert registry.has_enabled_llamacpp() is True
    provider_db.update_provider(llama["id"], enabled=False)
    assert registry.has_enabled_llamacpp() is False


def test_seed_race_logs_the_error_detail_shape(provider_db, real_config, logged):
    other = provider_db.create_provider("llamacpp", "openai", "https://o.test")
    with patch.object(provider_db, "get_provider_by_name", side_effect=[None, other]), \
         patch.object(provider_db, "create_provider", side_effect=ValueError("provider name already in use")):
        registry.seed_llamacpp_provider(real_config)
    assert logged.call_args.args[1]["error_detail"] == "ValueError: provider name already in use"
