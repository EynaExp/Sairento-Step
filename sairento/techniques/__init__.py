"""Technique package: built-in Linux and Windows persistence modules."""

from .linux import LINUX_TECHNIQUES
from .windows import WINDOWS_TECHNIQUES


def all_techniques():
    return list(LINUX_TECHNIQUES) + list(WINDOWS_TECHNIQUES)
