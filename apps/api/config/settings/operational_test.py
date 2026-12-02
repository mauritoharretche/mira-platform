"""Private disposable-container verification only; not an operator activation path."""
import os
import re
from django.core.exceptions import ImproperlyConfigured
from .base import *

MIRA_OPS_DRILL_ID = os.environ.get("MIRA_OPS_DRILL_ID", "")
if (not re.fullmatch(r"[a-f0-9]{32}", MIRA_OPS_DRILL_ID)
    or DATABASES["default"]["NAME"] != "test_mira"
    or DATABASES["default"]["HOST"] != "127.0.0.1"
    or DATABASES["default"]["PORT"] != "55432"):
    raise ImproperlyConfigured("Disposable operational test identity required")
OPERATOR_HTTP_ENABLED = False
DATABASES["default"]["TEST"] = {"NAME": "test_mira"}
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
