"""
The SSRF check for provider addresses, shared by everything that calls a model provider (chat routing now, test and refresh later).

Follows `docs/standards/security.md`: only http(s), no embedded credentials, and every address the host resolves to must be
a global unicast address. There is no opt-out. Errors are fixed sentences that name neither the address nor its parts.
"""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from backend import config
from backend.error_handling import ProviderError

NOT_ALLOWED = "The provider address is not allowed."
UNREACHABLE = "The provider address could not be resolved. Check the address or try again later."


def _not_allowed() -> ProviderError:
    return ProviderError(NOT_ALLOWED, retryable=False)


def _unwrap(address):
    """The IPv4 address hidden inside an IPv4-mapped, 6to4 or NAT64 IPv6 address, else the address itself."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return address.ipv4_mapped
        if address.sixtofour is not None:
            return address.sixtofour
        if address in ipaddress.ip_network("64:ff9b::/96"):
            return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address


def _is_public(address) -> bool:
    for candidate in (address, _unwrap(address)):
        if not candidate.is_global or candidate.is_multicast or candidate.is_unspecified:
            return False
    return True


async def check_provider_url(url: str) -> None:
    """
    Raise a `ProviderError` unless `url` is an http(s) address whose host resolves only to public addresses.

    A malformed or forbidden address is not retryable (stored configuration never fixes itself); a resolver failure or
    timeout is.
    """
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # reading the port validates it; a bad one raises ValueError
        if parts.scheme not in ("http", "https") or not host or parts.username is not None or parts.password is not None:
            raise _not_allowed()
        try:
            literals = [ipaddress.ip_address(host)]
        except ValueError:
            literals = None
        if literals is None:
            host.encode("idna")
    except ProviderError:
        raise
    except (ValueError, UnicodeError):
        raise _not_allowed() from None

    if literals is not None:
        addresses = literals
    else:
        loop = asyncio.get_running_loop()
        try:
            infos = await asyncio.wait_for(loop.getaddrinfo(host, None, type=socket.SOCK_STREAM),
                                           config.PROVIDER_URL_CHECK_TIMEOUT_SECONDS)
        except (OSError, asyncio.TimeoutError):
            raise ProviderError(UNREACHABLE, retryable=True) from None
        except (ValueError, UnicodeError):
            raise _not_allowed() from None
        try:
            addresses = [ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos]
        except ValueError:
            raise _not_allowed() from None
    if not addresses or not all(_is_public(a) for a in addresses):
        raise _not_allowed()
