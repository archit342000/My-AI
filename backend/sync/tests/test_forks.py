"""Tests for `backend/sync/forks.py`: one test per row of the decision table of `docs/sync.md`, "Push", "Per block"."""
from backend.database.uuid7 import new_uuid7
from backend.sync import forks
from backend.sync.push_parse import Block, parse_push
from backend.sync.tests.push_helpers import at, block, msg, push

HEAD, M1 = new_uuid7(), new_uuid7()


def parsed(**kw):
    """The parsed first block of a push built from `block(**kw)`."""
    return parse_push(push(block(**kw))).blocks[0]


def state(**kw):
    base = {"exists": True, "owner_is_caller": True, "deleted": False, "id_collision": False, "history_rev": 1, "head_uuid": HEAD,
            "messages": {}, "live_known": set(), "elsewhere_chat": {}, "parent_in_chat": True, "turn_busy": False}
    base.update(kw)
    return base


def plan(state_kw=None, **kw):
    return forks.plan_block(parsed(**kw), state(**(state_kw or {})))


def based(head=HEAD, rev=1):
    return {"head_uuid": head, "history_rev": rev}


def test_rejected_block_stays_rejected():
    p = forks.plan_block(Block(uuid="x", rejection="invalid_uuid"), state())
    assert (p.outcome, p.code) == (forks.REJECTED, "invalid_uuid")


def test_unknown_chat_is_created_even_with_parent_and_base_set():
    p = plan({"exists": False, "owner_is_caller": False}, messages=[msg()], parent_uuid=M1, base=based(),
             meta={"title": at("T", 1)})
    assert p.outcome == forks.CREATED and len(p.new_messages) == 1 and p.meta == {"title": ("T", 1)}


def test_unknown_chat_with_an_elsewhere_message_creates_nothing():
    m = msg()
    p = plan({"exists": False, "owner_is_caller": False, "messages": {m["uuid"]: "elsewhere"}, "elsewhere_chat": {m["uuid"]: "C2"}},
             messages=[m])
    assert (p.outcome, p.moved_to) == (forks.EXISTS_ELSEWHERE, "C2")


def test_foreign_message_chat_owner_and_id_collision_are_uuid_conflict():
    m = msg()
    assert plan({"messages": {m["uuid"]: "foreign"}}, messages=[m]).code == "uuid_conflict"
    assert plan({"owner_is_caller": False}, messages=[msg()]).code == "uuid_conflict"
    assert plan({"exists": False, "id_collision": True}, messages=[msg()]).code == "uuid_conflict"


def test_tombstoned_chat_is_chat_deleted_and_a_bad_parent_is_still_rejected_first():
    assert plan({"deleted": True}, messages=[msg()], parent_uuid=M1).outcome == forks.CHAT_DELETED  # its message rows are kept
    assert plan({"deleted": True, "parent_in_chat": False}, messages=[msg()], parent_uuid=M1).code == "invalid_request"


def test_elsewhere_message_names_the_chat_holding_it():
    m = msg()
    p = plan({"messages": {m["uuid"]: "elsewhere"}, "elsewhere_chat": {m["uuid"]: "C2"}}, messages=[msg(), m])
    assert (p.outcome, p.moved_to) == (forks.EXISTS_ELSEWHERE, "C2")


def test_parent_not_in_the_chat_is_rejected():
    assert plan({"parent_in_chat": False}, messages=[msg()], parent_uuid=M1).code == "invalid_request"
    assert plan({"parent_in_chat": False}, messages=[msg()], parent_uuid=None).outcome == forks.FORKED  # null parent needs no check


def test_no_new_messages_is_an_update_with_tombstones_and_meta_and_no_base_check():
    p = plan(tombstones=[M1], meta={"title": at("T", 1)})
    assert p.outcome == forks.UPDATE and p.tombstones == [M1] and p.meta == {"title": ("T", 1)}
    known = msg()
    assert plan({"messages": {known["uuid"]: "known"}}, messages=[known]).outcome == forks.UPDATE


def test_clean_append_on_the_current_head():
    p = plan(messages=[msg()], base=based(), parent_uuid=HEAD)
    assert p.outcome == forks.APPENDED and not p.truncate


def test_empty_chat_append_has_a_null_head_on_both_sides():
    p = plan({"head_uuid": None}, messages=[msg()], base=based(head=None))
    assert p.outcome == forks.APPENDED and not p.truncate


def test_stale_head_stale_history_rev_and_null_base_fork():
    assert plan(messages=[msg()], base=based(head=M1), parent_uuid=M1).outcome == forks.FORKED
    assert plan(messages=[msg()], base=based(rev=0), parent_uuid=HEAD).outcome == forks.FORKED
    assert plan(messages=[msg()], base=None, parent_uuid=HEAD).outcome == forks.FORKED


def test_a_busy_turn_forks_even_with_a_matching_base():
    p = plan({"turn_busy": True}, messages=[msg()], base=based(), parent_uuid=HEAD)
    assert p.outcome == forks.FORKED and p.attach_uuid == HEAD


def test_known_resend_appends_only_the_new_messages_when_the_head_is_the_last_known():
    known, new = msg(), msg()
    p = plan({"messages": {known["uuid"]: "known"}, "live_known": {known["uuid"]}, "head_uuid": known["uuid"], "history_rev": 7}, messages=[known, new],
             base=based(rev=1), parent_uuid=known["uuid"])
    assert p.outcome == forks.APPENDED and [m["uuid"] for m in p.new_messages] == [new["uuid"]] and p.known_uuids == (known["uuid"],)


def test_known_resend_after_a_newer_server_message_forks_at_the_last_known():
    k1, k2, new = msg(), msg(), msg()
    p = plan({"messages": {k1["uuid"]: "known", k2["uuid"]: "known"}, "live_known": {k1["uuid"], k2["uuid"]}, "head_uuid": new_uuid7()}, messages=[k1, k2, new], parent_uuid=k1["uuid"])
    assert p.outcome == forks.FORKED and p.attach_uuid == k2["uuid"] and [m["uuid"] for m in p.new_messages] == [new["uuid"]]


def test_known_messages_after_new_ones_are_rejected():
    known, new = msg(), msg()
    p = plan({"messages": {known["uuid"]: "known"}}, messages=[new, known])
    assert p.code == "invalid_request"


def test_parent_earlier_than_the_head_is_a_truncating_append():
    p = plan(messages=[msg()], base=based(), parent_uuid=M1)
    assert p.outcome == forks.APPENDED and p.truncate and p.parent_uuid == M1


def test_parent_null_with_a_live_head_truncates_everything():
    assert plan(messages=[msg()], base=based(), parent_uuid=None).truncate is True


def test_fork_attaches_at_the_parent_and_excludes_its_tombstones():
    p = plan(messages=[msg()], base=based(head=M1), parent_uuid=M1, tombstones=[HEAD], meta={"title": at("T", 1)})
    assert (p.outcome, p.attach_uuid, p.exclude) == (forks.FORKED, M1, (HEAD,)) and p.meta == {"title": ("T", 1)}


def test_fork_at_chat_start_has_no_attach_point():
    p = plan(messages=[msg()], base=based(head=M1), parent_uuid=None)
    assert p.outcome == forks.FORKED and p.attach_uuid is None


def test_known_resend_is_clean_when_the_last_known_message_was_tombstoned_but_the_head_is_the_last_live_known():
    a, b, c = msg(), msg(), msg()
    p = plan({"messages": {a["uuid"]: "known", b["uuid"]: "known"}, "live_known": {a["uuid"]}, "head_uuid": a["uuid"]}, messages=[a, b, c])
    assert p.outcome == forks.APPENDED and [m["uuid"] for m in p.new_messages] == [c["uuid"]]


def test_known_resend_forks_when_no_known_message_is_live():
    a, c = msg(), msg()
    p = plan({"messages": {a["uuid"]: "known"}, "live_known": set(), "head_uuid": new_uuid7()}, messages=[a, c])
    assert p.outcome == forks.FORKED and p.attach_uuid == a["uuid"]


def test_validation_comes_before_the_elsewhere_classification():
    m = msg()
    s = {"messages": {m["uuid"]: "elsewhere"}, "elsewhere_chat": {m["uuid"]: "C2"}, "parent_in_chat": False}
    assert plan(s, messages=[m], parent_uuid=M1).code == "invalid_request"
    known = msg()
    new = msg()
    both = {"messages": {m["uuid"]: "elsewhere", known["uuid"]: "known"}, "elsewhere_chat": {m["uuid"]: "C2"}}
    assert plan(both, messages=[new, known]).code == "invalid_request"  # a known message after a new one
    assert plan(both, messages=[m, known]).outcome == forks.EXISTS_ELSEWHERE  # an elsewhere message is not "new"


def test_a_tombstoned_chat_answers_chat_deleted_before_exists_elsewhere():
    m = msg()
    p = plan({"deleted": True, "messages": {m["uuid"]: "elsewhere"}, "elsewhere_chat": {m["uuid"]: "C2"}}, messages=[m])
    assert p.outcome == forks.CHAT_DELETED
