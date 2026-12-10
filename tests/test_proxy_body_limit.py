"""The proxy must not cap uploads below the application's own limit.

`nginx/nginx.conf` set no `client_max_body_size`, so it sat on nginx's 1 MB
default while `Settings.max_upload_bytes` and `web/lib/documents.ts`'s
MAX_UPLOAD_BYTES both allowed 10 MiB. A 7.2 MB PDF was rejected by the proxy
with a bare 413 before the body reached Next or the API -- the API log showed
no request at all, and the person saw the frontend's generic "something went
wrong" with nothing about size.

Two layers disagreeing about a limit is invisible until someone uploads a file
in the gap, so these tests pin the relationship rather than either number.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from openlaw.config import get_settings

_NGINX_CONF = (Path(__file__).resolve().parents[1] / "nginx" / "nginx.conf").read_text(
    encoding="utf-8"
)

_SUFFIXES = {"k": 1024, "m": 1024 * 1024, "g": 1024 * 1024 * 1024}


def _client_max_body_bytes() -> int:
    match = re.search(
        r"^\s*client_max_body_size\s+(\d+)([kmgKMG]?)\s*;", _NGINX_CONF, re.MULTILINE
    )
    assert match, (
        "nginx/nginx.conf sets no client_max_body_size, so it falls back to "
        "nginx's 1 MB default and silently overrides the application's upload cap"
    )
    return int(match.group(1)) * _SUFFIXES.get(match.group(2).lower(), 1)


def test_the_proxy_allows_more_than_the_application_accepts() -> None:
    """Strictly greater, not equal.

    A file at exactly the application's limit arrives wrapped in multipart
    boundaries and part headers, so a proxy capped at exactly that number
    rejects a file the application considers legal -- and rejects it with a
    bare 413 instead of the application's own message, which names the limit.
    """
    app_limit = get_settings().max_upload_bytes

    assert _client_max_body_bytes() > app_limit, (
        f"proxy caps bodies at {_client_max_body_bytes():,} bytes but the "
        f"application accepts {app_limit:,}; uploads in that gap die at the "
        "proxy with no usable error"
    )


def test_the_proxy_limit_is_not_unbounded() -> None:
    # `client_max_body_size 0` disables the check entirely, which would let a
    # single request stream until it exhausted disk or memory.
    assert _client_max_body_bytes() > 0


@pytest.mark.parametrize("value,expected", [("1m", 1048576), ("512k", 524288), ("2g", 2147483648)])
def test_size_suffixes_are_read_the_way_nginx_reads_them(value: str, expected: int) -> None:
    # nginx's k/m/g are binary multiples, so the comparison above is only
    # meaningful if this parser agrees with it.
    number, suffix = re.fullmatch(r"(\d+)([kmg])", value).groups()
    assert int(number) * _SUFFIXES[suffix] == expected
