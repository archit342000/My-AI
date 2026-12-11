"""A fake `AccessTokenClient` for tests: no network, unique ids and secrets, recorded calls, switchable failures."""
import itertools

from backend.auth.access_tokens import AccessTokenError, ServiceToken


class FakeAccessTokens:
    """Stands in for `access_tokens.get_client()`; patch that function to return an instance."""

    def __init__(self):
        self._counter = itertools.count(1)
        self.created = []   # (name, ServiceToken), in order
        self.deleted = []   # token ids, in order
        self.fail_create = False
        self.fail_delete = False

    def create(self, name: str) -> ServiceToken:
        """A new token with a unique id, Client ID and secret, or `AccessTokenError` when `fail_create` is set."""
        if self.fail_create:
            raise AccessTokenError("Cloudflare did not create the Access service token.")
        n = next(self._counter)
        token = ServiceToken(f"00000000-0000-4000-8000-{n:012d}", f"client-{n}.access", f"fake-secret-{n}-xyz")
        self.created.append((name, token))
        return token

    def delete(self, token_id: str) -> None:
        """Record the deleted id, or raise `AccessTokenError` when `fail_delete` is set."""
        if self.fail_delete:
            raise AccessTokenError("Cloudflare did not delete the Access service token.")
        self.deleted.append(token_id)

    def live_ids(self) -> list:
        """Ids of created tokens that were not deleted."""
        return [t.id for _, t in self.created if t.id not in self.deleted]
