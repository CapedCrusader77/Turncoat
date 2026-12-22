"""Remove secret-looking text from command arguments.

This errs on the side of removing too much. It cannot recognise every secret: a password with no
telling name or shape next to it gets through. The same function is applied to recorded arguments
and to the agent's log, so redacted commands still match each other.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

HIDDEN = "[REDACTED]"

# Every pattern here must take time in proportion to the text, whatever the text is: a recorded
# program chooses its own arguments, and could otherwise stall the recorder. Hence the possessive
# "++" and the bounded repeats.
_SECRET_NAME = re.compile(
    r"passw(?:or)?d|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential"
    r"|authorization|cookie|(?:^|[_.-])(?:auth|key|pass|pwd)$",
    re.IGNORECASE,
)
_NAME_THEN_VALUE = re.compile(r"(?<![\w.-])([\w.-]++)\\*[\"']?\s*+[=:]\s*+")
_FLAG_THEN_VALUE = re.compile(r"(?<!\S)--?([\w.-]++)\s++(?!-)")
_FLAG_ALONE = re.compile(r"--?([\w.-]+)")
_VALUE = re.compile(
    r"\"(?:[^\"\\]|\\.)*+\"|'[^']*+'|\\+\"[^\"]*+\"|\\*[\"'].*|[^\s\"'&;,|<>)}]++", re.DOTALL
)
_SCHEME_NAME = re.compile(r"(?:Bearer|Basic|Digest)\s", re.IGNORECASE)

_HEREDOC = re.compile(r"(?<!<)<<-?\s*+['\"\\]?([\w.-]++)")
_PRIVATE_KEY = re.compile(r"-----BEGIN [^-]*-----.*?(?:-----END [^-]*-----|\Z)", re.DOTALL)
_KNOWN_SHAPES = re.compile(
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|(?<!\w)(?:gh[pousr]_|github_pat_)\w{16,}+"
    r"|(?<![\w-])(?:glpat-[\w-]{16,}+|sk-[\w-]{16,}+|xox[abeprs]-[\w-]{10,}+|AIza[\w-]{30,}+)"
    r"|(?<![\w-])eyJ[\w-]{8,}+\.[\w-]{8,}+(?:\.[\w-]*+)?"
)
_LONG_WORD = re.compile(r"[\w+/=-]{32,}+")
_URL_LOGIN = re.compile(r"(\w://)[^/\s@\"']+@")
_SCHEME = re.compile(r"\b(Bearer|Basic|Digest)(\s+)(?!\[REDACTED\])[\w.~+/=-]{4,}", re.IGNORECASE)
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
    r"\b(sshpass|mysql|mysqldump|mariadb)(\s(?:[^|;&\n]{0,300}?\s)?-p\s?)(?![\s-])\S+"
    r"|\b(redis-cli)(\s(?:[^|;&\n]{0,300}?\s)?-a\s?)(?![\s-])\S+"
)


def redact_text(text: str) -> str:
    """Redact one string, such as a shell command."""
    text = _PRIVATE_KEY.sub(HIDDEN, _remove_heredocs(text))
    text = _URL_LOGIN.sub(rf"\1{HIDDEN}@", text)
    text = _SCHEME.sub(rf"\1\2{HIDDEN}", text)
    text = _KNOWN_SHAPES.sub(HIDDEN, text)
    text = _LOGIN_FLAG.sub(rf"\1{HIDDEN}", text)
    text = _PROGRAM_FLAG.sub(lambda m: f"{m[1] or m[3]}{m[2] or m[4]}{HIDDEN}", text)
    text = _hide_values(text, _NAME_THEN_VALUE)
    text = _hide_values(text, _FLAG_THEN_VALUE)
    return _LONG_WORD.sub(lambda m: HIDDEN if _looks_random(m[0]) else m[0], text)


def _remove_heredocs(text: str) -> str:
    """Drop the bodies of ``<<EOF`` blocks. They are file contents."""
    kept: list[str] = []
    waiting: list[str] = []  # the words that will end the blocks we are inside
    for line in text.split("\n"):
        if not waiting:
            kept.append(line)
            waiting = [match[1] for match in _HEREDOC.finditer(line)]
        elif re.match(rf"[ \t]*{re.escape(waiting[0])}(?!\w)", line):
            kept.append(line)
            del waiting[0]
        elif kept[-1] != "[heredoc removed]":
            kept.append("[heredoc removed]")
    return "\n".join(kept)


def _hide_values(text: str, pattern: re.Pattern[str]) -> str:
    """Hide what follows a secret-sounding name."""
    kept: list[str] = []
    done = 0
    for match in pattern.finditer(text):
        end = match.end()
        if (
            match.start() < done
            or not _SECRET_NAME.search(match[1])
            or _SCHEME_NAME.match(text, end)
        ):
            continue
        if value := _VALUE.match(text, end):
            kept += [text[done:end], HIDDEN]
            done = value.end()
    return "".join(kept) + text[done:]


def _looks_random(word: str) -> bool:
    """Long hex, or a long mix of cases and digits. Anything with a slash may be a path."""
    if "/" in word:
        return False
    if all(c in "0123456789abcdefABCDEF" for c in word):
        return True
    return (
        any(map(str.islower, word)) and any(map(str.isupper, word)) and any(map(str.isdigit, word))
    )


def redact_path(path: str) -> str:
    """Redact tokens with a recognisable shape. Paths hold many other random-looking names."""
    return _KNOWN_SHAPES.sub(HIDDEN, path)


def redact_argv(argv: Sequence[str]) -> list[str]:
    """Redact a program's arguments, including values that follow a flag as a separate argument."""
    result: list[str] = []
    program = argv[0].split("/")[-1] if argv else ""
    short_flag = _PASSWORD_FLAGS.get(program)
    hide_next = False
    for index, arg in enumerate(argv):
        attached = short_flag and arg.startswith(short_flag) and arg != short_flag
        follows_flag, hide_next = hide_next, False
        if follows_flag and not arg.startswith("-"):
            result.append(HIDDEN)
        elif attached:
            result.append(f"{short_flag}{HIDDEN}")
        elif index and argv[index - 1] in ("-u", "--user", "--proxy-user") and ":" in arg:
            result.append(arg.split(":")[0] + ":" + HIDDEN)
        else:
            result.append(redact_text(arg))
            flag = _FLAG_ALONE.fullmatch(arg)
            named = bool(flag and _SECRET_NAME.search(flag[1]))
            hide_next = arg == short_flag or named
    return result
