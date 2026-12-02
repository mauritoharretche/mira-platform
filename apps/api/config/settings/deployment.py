"""Pure, fail-closed contracts for future deployment; no commercial activation."""
import ipaddress
import os
import re
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured


def fail(name):
    # Names only: never reflect an invalid supplied value or a secret.
    raise ImproperlyConfigured(f"Invalid or missing deployment setting: {name}")


def configuration(environment, values=None):
    env = os.environ if values is None else values
    if environment not in {"staging", "production"} or env.get("MIRA_ENVIRONMENT") != environment:
        fail("MIRA_ENVIRONMENT")
    for forbidden in ("DEBUG", "PGSERVICE", "PGSERVICEFILE", "PGDATABASE", "PGHOST", "PGPORT", "PGOPTIONS"):
        if env.get(forbidden):
            fail(forbidden)
    if env.get("MIRA_OPERATOR_ENABLED", "0") != "0":
        fail("MIRA_OPERATOR_ENABLED")
    secret = env.get("DJANGO_SECRET_KEY", "")
    password = env.get("POSTGRES_PASSWORD", "")
    for name, value, minimum in [("DJANGO_SECRET_KEY", secret, 50), ("POSTGRES_PASSWORD", password, 32)]:
        if len(value) < minimum or len(set(value)) < 10 or any(x in value.lower() for x in ("placeholder", "change-me", "test-only", "example")):
            fail(name)
    hosts = env.get("MIRA_ALLOWED_HOSTS", "").split(",")
    host_pattern = r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?"
    if not hosts or any(not re.fullmatch(host_pattern, h) or ".." in h for h in hosts) or len(set(hosts)) != len(hosts):
        fail("MIRA_ALLOWED_HOSTS")
    try:
        origin = urlsplit(env.get("MIRA_PUBLIC_ORIGIN", ""))
        valid = (origin.scheme == "https" and origin.hostname in hosts and origin.port in (None, 443)
                 and not origin.username and not origin.password and origin.path in ("", "/")
                 and not origin.query and not origin.fragment)
    except ValueError:
        valid = False
    if not valid:
        fail("MIRA_PUBLIC_ORIGIN")
    proxy_mode = env.get("MIRA_PROXY_MODE")
    proxies = env.get("MIRA_TRUSTED_PROXY_IPS", "").split(",") if env.get("MIRA_TRUSTED_PROXY_IPS") else []
    if proxy_mode not in {"direct", "exact-ip"} or (proxy_mode == "direct" and proxies) or (proxy_mode == "exact-ip" and not proxies):
        fail("MIRA_PROXY_MODE")
    try:
        if any(ipaddress.ip_address(ip).is_unspecified or ipaddress.ip_address(ip).is_multicast for ip in proxies):
            fail("MIRA_TRUSTED_PROXY_IPS")
    except ValueError:
        fail("MIRA_TRUSTED_PROXY_IPS")
    database = env.get("POSTGRES_DB", "")
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,62}", database) or database in {"mira", "test_mira", "postgres", "template0", "template1"}:
        fail("POSTGRES_DB")
    if env.get("MIRA_EXPECTED_DATABASE") != database:
        fail("MIRA_EXPECTED_DATABASE")
    for name in ("POSTGRES_HOST", "POSTGRES_USER"):
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,253}", env.get(name, "")):
            fail(name)
    if not re.fullmatch(r"[1-9][0-9]{0,4}", env.get("POSTGRES_PORT", "")) or not 1 <= int(env["POSTGRES_PORT"]) <= 65535:
        fail("POSTGRES_PORT")
    if env.get("MIRA_DATABASE_SSLMODE") != "verify-full":
        fail("MIRA_DATABASE_SSLMODE")
    ca = env.get("MIRA_DATABASE_CA", "")
    if not ca.startswith("/") or not os.path.isfile(ca):
        fail("MIRA_DATABASE_CA")
    if env.get("MIRA_HSTS_SECONDS") != "31536000" or env.get("MIRA_LOG_LEVEL") not in {"INFO", "WARNING", "ERROR"}:
        fail("MIRA_HSTS_SECONDS/MIRA_LOG_LEVEL")
    return {"hosts": hosts, "origin": origin.geturl().rstrip("/"), "proxies": proxies,
            "database": database, "ca": ca, "log_level": env["MIRA_LOG_LEVEL"]}
