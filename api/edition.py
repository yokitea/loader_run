"""Which LoaderFlow edition this process is.

There is one product now -- LoaderFlow Studio -- but the value is still read in
several places (the API title and version, the UI's `isStudio` flag), so it is
computed once here rather than three times with three chances to disagree.
"""

def _detect_edition() -> str:
    """Studio, always: there is one LoaderFlow product.

    Kept as a function because the value is read in several places and the
    environment variable is still what the Tauri shell passes down.
    """
    return 'STUDIO'

APP_EDITION = _detect_edition()
APP_VERSION = "1.1.0-Studio-Alpha" if APP_EDITION == "STUDIO" else "1.1.0"
_IS_STUDIO = APP_EDITION == "STUDIO"
