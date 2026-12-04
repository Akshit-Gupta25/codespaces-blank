"""Use the operating system certificate store for Python TLS connections.

This does not disable certificate verification or defeat SSL inspection. On
managed Windows devices, the organization's trusted root CA must be installed
in the Windows certificate store for inspected TLS connections to validate.
"""
from __future__ import annotations

import logging
from app.config import settings

logger = logging.getLogger("aura.tls")
_enabled = settings.truststore_enabled
active = False
if _enabled:
    try:
        import truststore
        truststore.inject_into_ssl()
        active = True
        logger.info("System certificate store integration enabled through truststore")
    except Exception:
        # Fail closed with normal TLS verification; never disable verification
        # as a workaround if truststore initialization fails.
        logger.exception("Could not initialize truststore; default TLS verification remains enabled")
