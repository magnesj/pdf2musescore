"""A thing for a person to check in the finished score."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Flag:
    part: str
    measure: int
    reason: str
