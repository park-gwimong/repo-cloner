"""HTTPS client for the provider APIs: one host, no redirects, a few retries."""

from __future__ import annotations

import base64
import json
import socket
import ssl
import sys
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler
from urllib.request import Request
from urllib.request import build_opener

from .base import ClonerError, required


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Api:
    def __init__(self, base: str, source: dict):
        self.base = base.rstrip("/")
        self.headers = {"Accept": "application/json", "User-Agent": "project-repo-cloner"}
        self.opener = build_opener(NoRedirect())
        if "tokenEnv" in source or "usernameEnv" in source:
            raise ClonerError("Use token and username directly in the JSON source; environment references are no longer supported")
        if "username" in source and "token" not in source:
            raise ClonerError("username requires token in the JSON source")
        for key in ("token", "username"):
            if key in source:
                value = required(source, key)
                if any(ord(char) < 32 or ord(char) == 127 for char in value):
                    raise ClonerError(f"Invalid control character in setting: {key}")
        if "token" in source:
            token = source["token"]
            if "username" in source:
                username = source["username"]
                if ":" in username:
                    raise ClonerError("username must not contain a colon")
                encoded = base64.b64encode(f"{username}:{token}".encode()).decode()
                self.headers["Authorization"] = f"Basic {encoded}"
            else:
                self.headers["Authorization"] = f"Bearer {token}"

    def get(self, url: str):
        parsed, origin = urlsplit(url), urlsplit(self.base)
        if (parsed.scheme != "https" or parsed.netloc != origin.netloc
                or parsed.username or parsed.password):
            raise ClonerError("API URL must use HTTPS and the configured API host")
        for attempt in range(1, 4):
            try:
                with self.opener.open(Request(url, headers=self.headers), timeout=60) as response:
                    return json.load(response)
            except HTTPError as exc:
                code = exc.code
                exc.close()
                if code not in {502, 503, 504}:
                    raise ClonerError(
                        f"API HTTP {code}: check credentials, permissions, URL and rate limit"
                    ) from None
                detail = f"API HTTP {code}: server temporarily unavailable"
            except (URLError, TimeoutError, ConnectionError, ssl.SSLError, HTTPException) as exc:
                reason = exc.reason if isinstance(exc, URLError) else exc
                if isinstance(reason, ssl.SSLError):
                    raise ClonerError(
                        "API TLS verification/handshake failed: check Python certificate trust and HTTPS proxy settings"
                    ) from None
                if isinstance(reason, TimeoutError):
                    detail = "API request timed out (60s socket timeout)"
                elif isinstance(reason, socket.gaierror):
                    detail = "API DNS lookup failed: check network, VPN and DNS settings"
                elif isinstance(reason, HTTPException):
                    detail = "API connection ended before a complete response was received"
                else:
                    detail = "API connection failed: check network, VPN, firewall and proxy settings"
            except ValueError:
                raise ClonerError(
                    "API returned invalid JSON: check service availability and proxy/login interception"
                ) from None
            if attempt == 3:
                raise ClonerError(f"{detail}; failed after 3 attempts") from None
            print(f"{detail}; retrying ({attempt + 1}/3)...", file=sys.stderr, flush=True)
            time.sleep(attempt)
