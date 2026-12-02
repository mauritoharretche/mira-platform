"""Explicit private WSGI startup; no migrations, access log payloads or proxy trust."""
import os

if os.environ.get("DJANGO_SETTINGS_MODULE") not in {"config.settings.staging", "config.settings.production", "config.settings.operational_test"}:
    raise RuntimeError("Explicit operational settings required")
bind = "127.0.0.1:8000"
workers = 2
worker_class = "sync"
threads = 1
timeout = 15
graceful_timeout = 20
keepalive = 2
max_requests = 1000
max_requests_jitter = 100
limit_request_line = 4094
limit_request_fields = 50
limit_request_field_size = 8190
accesslog = None
errorlog = "-"
loglevel = "warning"
forwarded_allow_ips = ""
secure_scheme_headers = {}
proxy_protocol = False
worker_tmp_dir = "/tmp"
preload_app = True
