"""Errors that should be shown to the user without a stack trace."""
from __future__ import annotations


class ForgeError(RuntimeError):
    """Base class for expected failures."""


class UserError(ForgeError):
    """A problem the user can fix (missing input, missing key, unsupported file)."""


class GenerationError(ForgeError):
    """The selected generator failed."""
