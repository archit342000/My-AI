import pytest

from backend.user_data import credentials as cr


@pytest.mark.parametrize("name", [
    "token", "secret", "password", "passwd", "pwd", "authorization", "bearer", "cookie", "credential", "credentials", "apikey",
    "header", "headers", "env", "apiKey", "api-key", "api_key", "X-Api-Key", "private_key", "access.key", "auth_token",
    "Authorization", "token_limit", "default_env", "secrets", "apiKeys", "PGPASSWORD", "accesstoken",
])
def test_credential_names_are_detected(name):
    assert cr.is_credential_name(name) is True


@pytest.mark.parametrize("name", ["max_tokens", "author", "theme", "ui.color", "tokenizer_name", "key", "monkey", "", "a b"])
def test_names_that_are_not_credentials(name):
    assert cr.is_credential_name(name) is False


@pytest.mark.parametrize("name", ["key", "auth", "sig", "signature", "X-Api-Key", "token"])
def test_strict_names_add_bare_key_auth_and_sig(name):
    assert cr.is_credential_name(name, strict=True) is True


def test_non_string_names_are_not_credentials():
    assert cr.is_credential_name(5) is False and cr.is_credential_name(None, strict=True) is False


@pytest.mark.parametrize("url", [
    "https://u:p@host/", "https://u@host/", "https://h/?api_key=x", "https://h/?token=x", "https://h/?key=x", "https://h/?sig=x",
    "https://h/#access_token=x", "https://h/?%61pi_key=x", "https://h/?API_KEY=x", "https://h/?a=1;token=x",
])
def test_urls_with_credentials(url):
    assert cr.url_has_credentials(url) is True


@pytest.mark.parametrize("url", ["https://h/sse", "https://h:8443/a/b?lang=en&page=2", "http://localhost:8000/sse#top"])
def test_clean_urls(url):
    assert cr.url_has_credentials(url) is False


def test_an_unparsable_url_raises_value_error():
    with pytest.raises(ValueError):
        cr.url_has_credentials("http://[::1")


@pytest.mark.parametrize("args", [
    ["--api-key=abc"], ["--api-key", "abc"], ["--key=abc"], ["--token abc"], ["-y --api-key=abc"], ['"--token"'], ["--token"],
    ["Authorization: Bearer x"], ["Bearer x"], ["-H", "X-Api-Key: abc"], ["TOKEN=abc"], ["-y --token", "zq-SECRET-91"],
    ["--password", "zq correct horse zq-SECRET-92"], ["https://h/sse?token=abc"], ["https://u:p@h/"], ["X-Api-Key:abc"],
    ["--proxy=http://user:pw@proxy:3128"], ["HTTPS_PROXY=http://user:pw@host:3128"], ["--sse-url=https://h.example/sse?api_key=abc"],
    ["X-API-Key:https://example.com"], ["API_KEY=https://example.com"], ["--api-keys=abc"], ["PGPASSWORD=x"], ["ACCESSTOKEN=x"], ["--db-password=x"], ["GITHUB_SECRETS=abc"],
    ["MYSQL_PWD=x"], ["--pwd", "x"], ["DJANGOSECRETKEY=x"], ["AWSSECRETACCESSKEY=x"], ["PGPASSWORDS=x"], ["PRIVATEKEY=x"], ["PASSKEY=x"],
])
def test_args_with_credentials(args):
    assert cr.args_have_credentials(args) is True


@pytest.mark.parametrize("args", [[], ["-y", "@scope/pkg"], ["--port", "8080"], ["Content-Type: application/json"], ["a=b"],
                                  ["https://h/sse?lang=en"], ["--max-tokens=5"],
                                  ["--sse-url=https://h.example/sse?lang=en"], ["PROXY=http://proxy:3128"],
                                  ["NODE_ENV=production"], ["-e", "NODE_ENV=production"], ["--env-file=.env"], ["PWD=/srv/app"]])
def test_clean_args(args):
    assert cr.args_have_credentials(args) is False


def test_command_and_args_are_one_stream():
    assert cr.scan_tokens("npx srv --api-key=abc", []) is True
    assert cr.scan_tokens("npx srv --token x", []) is True
    assert cr.scan_tokens("/usr/bin/node", []) is False
    assert cr.scan_tokens("/usr/bin/env node", ["server.js"]) is False
    assert cr.scan_tokens("npx srv --token", ["zq-SECRET-95"]) is True
    assert cr.scan_tokens("npx", ["-y", "pkg"]) is False


def test_non_string_elements_are_skipped():
    assert cr.scan_tokens(None, [1, {"token": "x"}, "-y"]) is False
    assert cr.scan_tokens(7, ["--token"]) is True
