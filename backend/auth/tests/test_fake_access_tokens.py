import pytest

from backend.auth.access_tokens import AccessTokenError
from backend.auth.tests.fake_access_tokens import FakeAccessTokens


def test_the_fake_hands_out_unique_tokens_and_records_deletes():
    fake = FakeAccessTokens()
    a, b = fake.create("a"), fake.create("b")
    assert len({a.id, b.id}) == 2 and len({a.client_id, b.client_id}) == 2 and a.client_secret != b.client_secret
    fake.delete(a.id)
    assert [name for name, _ in fake.created] == ["a", "b"] and fake.deleted == [a.id] and fake.live_ids() == [b.id]


def test_the_fake_fails_on_request():
    fake = FakeAccessTokens()
    fake.fail_create = fake.fail_delete = True
    with pytest.raises(AccessTokenError):
        fake.create("a")
    with pytest.raises(AccessTokenError):
        fake.delete("x")
    assert fake.created == [] and fake.deleted == []
