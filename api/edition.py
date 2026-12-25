"""Which LoaderFlow product this process is.

The build decides capability: the Tauri shell compiles Pro surfaces in or out
and passes LOADERFLOW_PRO_BUILD down to this sidecar. The signed license
decides entitlement separately (see cli/license_manager.py); this module only
reports what the binary can do.
"""
import os

PRO_BUILD = os.environ.get("LOADERFLOW_PRO_BUILD", "0") == "1"

# Observer portal mount gate. Deferred to a later major release: in 2.0.0 the
# observer router is NOT mounted in api.main, and the frontend hides its UI on
# this flag (exposed via /api/system/edition). Flip to True AND mount the router
# in api.main together when reviving the feature.
OBSERVER_ENABLED = False


def _detect_edition() -> str:
    return "PRO" if PRO_BUILD else "CORE"


APP_EDITION = _detect_edition()
APP_VERSION = "2.0.0"
# Compatibility alias for the frontend's `is_studio` field until the UI is
# fully renamed to `is_pro`.
_IS_STUDIO = PRO_BUILD
