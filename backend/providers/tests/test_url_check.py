"""The provider address SSRF check: schemes, credentials, every resolved address, embedded IPv4 forms, resolver failures."""
import asyncio
import socket
from unittest.mock import patch

import pytest

from backend.error_handling import ProviderError
from backend.providers import url_check
from backend.providers.url_check import check_provider_url


def _resolver(*addresses):
    async def getaddrinfo(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in addresses]
    return getaddrinfo


async def _check(url, *addresses):
    loop = asyncio.get_running_loop()
    with patch.object(loop, "getaddrinfo", _resolver(*addresses)):
        await check_provider_url(url)


@pytest.mark.anyio
async def test_public_ipv4_and_ipv6_pass():
    await _check("https://api.example.com/v1", "93.184.216.34")
    await _check("https://api.example.com/v1", "2606:2800:220:1:248:1893:25c8:1946")


@pytest.mark.parametrize("address", ["10.1.2.3", "127.0.0.1", "::1", "169.254.169.254", "224.0.0.1", "0.0.0.0", "192.168.0.5",
                                     "::ffff:10.0.0.1", "64:ff9b::a9fe:a9fe", "2002:7f00:1::"])
@pytest.mark.anyio
async def test_non_public_addresses_fail(address):
    with pytest.raises(ProviderError) as info:
        await _check("https://api.example.com/v1", address)
    assert info.value.retryable is False
    assert info.value.message == url_check.NOT_ALLOWED


@pytest.mark.anyio
async def test_a_mixed_answer_fails():
    with pytest.raises(ProviderError):
        await _check("https://api.example.com/v1", "93.184.216.34", "10.0.0.1")


@pytest.mark.anyio
async def test_ip_literals_are_judged_without_resolving():
    await check_provider_url("https://93.184.216.34/v1")
    with pytest.raises(ProviderError):
        await check_provider_url("http://127.0.0.1:8080/v1")
    with pytest.raises(ProviderError):
        await check_provider_url("http://[::1]/v1")


@pytest.mark.parametrize("url", ["ftp://api.example.com", "https://user:pw@api.example.com/v1", "https://:pw@api.example.com",
                                 "https:///v1", "not a url", "https://api.example.com:notaport/v1", "file:///etc/passwd", ""])
@pytest.mark.anyio
async def test_bad_schemes_credentials_and_malformed_urls_fail_without_echo(url):
    with pytest.raises(ProviderError) as info:
        await _check(url, "93.184.216.34")
    assert info.value.retryable is False
    assert "pw" not in info.value.message and "example" not in info.value.message


@pytest.mark.anyio
async def test_resolver_failure_and_timeout_are_retryable():
    loop = asyncio.get_running_loop()

    async def failing(host, port, **kwargs):
        raise socket.gaierror("name or service not known")

    with patch.object(loop, "getaddrinfo", failing):
        with pytest.raises(ProviderError) as info:
            await check_provider_url("https://api.example.com")
    assert info.value.retryable is True

    async def hanging(host, port, **kwargs):
        await asyncio.sleep(5)

    with patch.object(loop, "getaddrinfo", hanging), patch("backend.config.PROVIDER_URL_CHECK_TIMEOUT_SECONDS", 0.01):
        with pytest.raises(ProviderError) as info:
            await check_provider_url("https://api.example.com")
    assert info.value.retryable is True


@pytest.mark.anyio
async def test_a_unicode_error_from_the_resolver_is_not_retryable():
    loop = asyncio.get_running_loop()

    async def bad(host, port, **kwargs):
        raise UnicodeError("label too long")

    with patch.object(loop, "getaddrinfo", bad):
        with pytest.raises(ProviderError) as info:
            await check_provider_url("https://api.example.com")
    assert info.value.retryable is False


@pytest.mark.anyio
async def test_error_text_contains_neither_the_url_nor_credentials():
    with pytest.raises(ProviderError) as info:
        await _check("https://user:hunter2@internal.example.com/v1", "10.0.0.1")
    text = info.value.message + info.value.detail
    assert "hunter2" not in text and "internal.example.com" not in text
