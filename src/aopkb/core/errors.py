"""Errors shared across modules."""

from __future__ import annotations


class AopkbError(Exception):
    """Base error with a Portuguese message for people."""


class ContractError(AopkbError):
    """A value does not fit its declared type or a blueprint is incoherent."""


class Refused(AopkbError):
    """An act refused by role, authority level or separation of duties (exit 3)."""

    def __init__(self, message: str, reason: str = "recusado") -> None:
        super().__init__(message)
        self.reason = reason
