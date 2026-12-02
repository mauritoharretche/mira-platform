from .deployment import configuration

_contract = configuration("production")
from .base import *  # noqa: E402,F403

DEBUG = False
OPERATOR_HTTP_ENABLED = False
ALLOWED_HOSTS = _contract["hosts"]
CSRF_TRUSTED_ORIGINS = [_contract["origin"]]
MIRA_TRUSTED_PROXY_IPS = _contract["proxies"]
MIRA_EXPECTED_DATABASE = _contract["database"]
DATABASES["default"]["OPTIONS"] = {"sslmode": "verify-full", "sslrootcert": _contract["ca"], "connect_timeout": 2}
DATABASES["default"]["CONN_MAX_AGE"] = 0
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^api/v1/health/(live|ready)/$"]
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_PROXY_SSL_HEADER = None
USE_X_FORWARDED_HOST = False
MIDDLEWARE.insert(0, "system.observability.TrustedProxyMiddleware")
STATIC_ROOT = BASE_DIR / "staticfiles"
LOGGING = {
    "version": 1, "disable_existing_loggers": True,
    "formatters": {"safe": {"()": "system.observability.SafeJSONFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "safe"}},
    "root": {"handlers": ["console"], "level": _contract["log_level"]},
    "loggers": {"mira": {"handlers": ["console"], "level": _contract["log_level"], "propagate": False},
                "django": {"handlers": ["console"], "level": "WARNING", "propagate": False}},
}
