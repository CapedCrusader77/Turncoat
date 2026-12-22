"""Remove secret-looking text from command arguments.

This errs on the side of removing too much. It cannot recognise every secret: a password with no
telling name or shape next to it gets through. The same function is applied to recorded arguments
and to the agent's log, so redacted commands still match each other.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

HIDDEN = "[REDACTED]"

_NAME = (
    r"(?:[\w.-]*(?:passw(?:or)?d|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key"
    r"|credential|authorization|cookie)[\w.-]*|[\w.-]*[_-](?:auth|key|pass|pwd)|auth|pass|pwd)"
)
_QUOTED = r"\"(?:[^\"\\]|\\.)*\"|'[^']*'"
_VALUE = rf"(?:{_QUOTED}|\\+\"[^\"]*\"|[^\s\"'&;,|<>)}}]+)"

_HEREDOC = re.compile(
    r"((?<!<)<<-?\s*(['\"\\]?)([\w.-]+)['\"]?[^\n]*\n)(.*?)(^[ \t]*\3(?!\w)|\Z)",
    re.DOTALL | re.MULTILINE,
)
_PRIVATE_KEY = re.compile(r"-----BEGIN [^-]*-----.*?(?:-----END [^-]*-----|\Z)", re.DOTALL)
_KNOWN_SHAPES = re.compile(
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bgh[pousr]_\w{16,}|\bgithub_pat_\w{16,}|\bglpat-[\w-]{16,}"
    r"|\bsk-[\w-]{16,}|\bxox[abeprs]-[\w-]{10,}|\bAIza[\w-]{30,}"
    r"|\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?"
)
_RANDOM_LOOKING = re.compile(
    r"(?<![\w/+-])(?:[0-9a-fA-F]{32,}"
    r"|(?=[\w+=-]*[a-z])(?=[\w+=-]*[A-Z])(?=[\w+=-]*\d)[\w+=-]{32,})(?![\w/+-])"
)
_URL_LOGIN = re.compile(r"(\w://)[^/\s@\"']+@")
_SCHEME = re.compile(r"\b(Bearer|Basic|Digest)(\s+)(?!\[REDACTED\])[\w.~+/=-]{4,}", re.IGNORECASE)
_ASSIGNMENT = re.compile(
    rf"(?<![\w.-])({_NAME}\\*[\"']?\s*(?:=|:)\s*)(?!(?:Bearer|Basic|Digest)\s|\[REDACTED\])({_VALUE})",
    re.IGNORECASE,
)
_FLAG = re.compile(rf"(?<!\S)(--?{_NAME}\s+)(?![-\s])({_VALUE})", re.IGNORECASE)
_FLAG_ALONE = re.compile(rf"--?{_NAME}", re.IGNORECASE)
_LOGIN_FLAG = re.compile(r"(?<!\S)((?:-u|--user|--proxy-user)[\s=]+[\"']?[^\s:\"']+:)[^\s\"']+")

# Programs whose short password flag has no telling name.
_PASSWORD_FLAGS = {
    "sshpass": "-p",
    "mysql": "-p",
    "mysqldump": "-p",
    "mariadb": "-p",
    "redis-cli": "-a",
}
_PROGRAM_FLAG = re.compile(
    r"\b(sshpass|mysql|mysqldump|mariadb)(\s(?:[^|;&\n]*?\s)?-p\s?)(?![\s-])\S+"
    r"|\b(redis-cli)(\s(?:[^|;&\n]*?\s)?-a\s?)(?![\s-])\S+"
)


def redact_text(text: str) -> str:
    """Redact one string, such as a shell command."""
    text = _HEREDOC.sub(lambda m: f"{m[1]}[heredoc removed]\n{m[5]}", text)
    text = _PRIVATE_KEY.sub(HIDDEN, text)
    text = _URL_LOGIN.sub(rf"\1{HIDDEN}@", text)
    text = _SCHEME.sub(rf"\1\2{HIDDEN}", text)
    text = _KNOWN_SHAPES.sub(HIDDEN, text)
    text = _LOGIN_FLAG.sub(rf"\1{HIDDEN}", text)
    text = _PROGRAM_FLAG.sub(lambda m: f"{m[1] or m[3]}{m[2] or m[4]}{HIDDEN}", text)
    text = _ASSIGNMENT.sub(rf"\1{HIDDEN}", text)
    text = _FLAG.sub(rf"\1{HIDDEN}", text)
    return _RANDOM_LOOKING.sub(HIDDEN, text)


def redact_argv(argv: Sequence[str]) -> list[str]:
    """Redact a program's arguments, including values that follow a flag as a separate argument."""
    result: list[str] = []
    program = argv[0].rsplit("/", 1)[-1] if argv else ""
    short_flag = _PASSWORD_FLAGS.get(program)
    hide_next = False
    for index, arg in enumerate(argv):
        if hide_next and not arg.startswith("-"):
            result.append(HIDDEN)
            hide_next = False
            continue
        hide_next = index > 0 and (arg == short_flag or bool(_FLAG_ALONE.fullmatch(arg)))
        if short_flag and index > 0 and arg.startswith(short_flag) and arg != short_flag:
            result.append(short_flag + HIDDEN)
        elif index > 0 and argv[index - 1] in ("-u", "--user", "--proxy-user") and ":" in arg:
            result.append(arg.split(":", 1)[0] + ":" + HIDDEN)
        else:
            result.append(redact_text(arg))
    return result
