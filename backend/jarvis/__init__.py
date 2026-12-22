"""J.A.R.V.I.S. backend package."""
from .app import create_app, VERSION

__all__ = ["create_app", "VERSION"]
__version__ = VERSION
