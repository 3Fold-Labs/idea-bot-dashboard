"""Remove local filesystem paths from text."""
from __future__ import annotations

import re

_STOP = r"[^\s)\]>\"'`,;]"

PATH_RE = re.compile(
    r"file:/+" + _STOP + r"*"
    r"|(?<![\w/.:])(?:~(?=/)|/Users|/home|/private|/var|/tmp|/Volumes|/workspace|/mnt|/srv|/etc|/opt|/Library|/System|/Applications)(?:/" + _STOP + r"*)?"
    r"|\b[A-Za-z]:[\\/]" + _STOP + r"*"
    r"|(?:\\\\[?.,]?\\?|\\\\)[\w.$-]+(?:\\+" + _STOP + r"*)?"
    r"|(?<![:\w])//[\w.$-]+/" + _STOP + r"*"
    r"|(?<![\w/])\.{1,2}/" + _STOP + r"+"
    r"|\b[\w.-]+-files/" + _STOP + r"*"
    r"|\b(?![A-Z][A-Z0-9_]*\.(?:md|txt)\b(?![./\\]))[\w.-]+\.(?:md|mdx|txt|csv|json|ya?ml|log|db|sqlite|env|pem)\b(?!\.)"
)

WIN_EXT_RE = re.compile(r"(?i)//[?.]/[A-Za-z]:[\\/]" + _STOP + r"*")


def scrub_local_paths(text: str, replacement: str = "") -> str:
    t = WIN_EXT_RE.sub(replacement, text or "")
    return PATH_RE.sub(replacement, t)


def strip_local_paths(text: str) -> str:
    return scrub_local_paths(text, "")
