"""Remove secret-looking text from command arguments.

This errs on the side of removing too much. It cannot recognise every secret: a password with no
telling name or shape next to it gets through. The same function is applied to recorded arguments
and to the agent's log, so redacted commands still match each other.

A command is read the way a shell reads it, because quotes can cut a secret into pieces: in
``--token "abc"def`` the token is ``abcdef``. Words can hold whole scripts, as in ``bash -c '...'``,
so the same is done inside them. That also makes a command and a wrapped copy of it come out alike.
Patterns then deal with what is not shell, such as JSON.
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
    r"(?:\"(?:[^\"\\]|\\.)*+\"|'[^']*+'|\\+\"[^\"]*+\")[^\s\"'&;,|<>)}]*+"
    r"|\\*[\"'].*|[^\s\"'&;,|<>)}]++",
    re.DOTALL,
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
_URL_PARAMETER = re.compile(r"([?&]([\w.-]++)=)[^&#\s\"';|<>()]*+")
_HEADER = re.compile(r"([\w-]+)(\s*:\s*(?:(?:Bearer|Basic|Digest)\s+)?)(?=\S)[^\n]*", re.IGNORECASE)
_ASSIGNMENT = re.compile(r"(-{0,2}[\w.-]+)=(.*)", re.DOTALL)

# ---- how a shell reads text
_PIECE = re.compile(
    r"(?P<between>[\s;|&<>()]++)"
    r"|(?P<plain>[^\s;|&<>()'\"\\]++)"
    r"|\$?'(?P<single>[^']*+)'"
    r"|\"(?P<double>(?:[^\"\\]|\\.)*+)\""
    r"|\\(?P<escaped>.)"
    r"|(?P<stray>.)",  # a quote that is never closed
    re.DOTALL,
)
_IN_DOUBLE = re.compile(r"\"(?:[^\"\\]|\\.)*+\"", re.DOTALL)
_ESCAPED_IN_DOUBLE = re.compile(r"\\([\"\\$`\n])")
_NEEDS_NO_QUOTES = re.compile(r"[\w@%+=:,./\[\]-]+")
_TAKES_A_SCRIPT = re.compile(r"-[a-zA-Z]{0,4}c|eval")  # bash -c, bash -lc, python -c
_URL = re.compile(r"\w+://")
_URL_LOGIN_IN_WORD = re.compile(r"(\w://)[^/?#@]*@")
_URL_PARAMETER_IN_WORD = re.compile(r"([?&]([\w.-]+)=)[^&#]*")
# Reading like a shell is slow, so only do it for text that could hold something to hide.
_WORTH_READING = re.compile(
    r"auth|key|pass|pwd|secret|token|credential|cookie|bearer|://|<<|-u|--user|--proxy-user|-p|-a",
    re.IGNORECASE,
)
_DEEPEST = 5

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
    return _redact(text, 0)


def _redact(text: str, depth: int) -> str:
    text = _PRIVATE_KEY.sub(HIDDEN, _remove_heredocs(text))
    if depth < _DEEPEST and _WORTH_READING.search(text):
        text = _redact_as_shell(text, depth)
    return _redact_by_pattern(text)


def _redact_by_pattern(text: str) -> str:
    text = _URL_LOGIN.sub(rf"\1{HIDDEN}@", text)
    text = _URL_PARAMETER.sub(
        lambda m: f"{m[1]}{HIDDEN}" if _SECRET_NAME.search(m[2]) else m[0], text
    )
    text = _SCHEME.sub(rf"\1\2{HIDDEN}", text)
    text = _KNOWN_SHAPES.sub(HIDDEN, text)
    text = _LOGIN_FLAG.sub(rf"\1{HIDDEN}", text)
    text = _PROGRAM_FLAG.sub(lambda m: f"{m[1] or m[3]}{m[2] or m[4]}{HIDDEN}", text)
    text = _hide_values(text, _NAME_THEN_VALUE)
    text = _hide_values(text, _FLAG_THEN_VALUE)
    return _LONG_WORD.sub(lambda m: HIDDEN if _looks_random(m[0]) else m[0], text)


def _redact_as_shell(text: str, depth: int) -> str:
    """Redact word by word. Words that hold nothing secret stay exactly as they were written."""
    written: list[str] = []  # words and what is between them, in turn
    meant: list[str | None] = []  # what each word says without its quotes. None for what is between
    for piece in _PIECE.finditer(text):
        kind = piece.lastgroup
        if kind == "between":
            written.append(piece[0])
            meant.append(None)
            continue
        inside = piece[kind or 0]
        if kind == "double":
            inside = _ESCAPED_IN_DOUBLE.sub(r"\1", inside)
        if written and meant[-1] is not None:
            written[-1] += piece[0]
            meant[-1] += inside
        else:
            written.append(piece[0])
            meant.append(inside)

    command: list[int] = []  # the words of one simple command
    for index in range(len(written) + 1):
        if index < len(written) and meant[index] is not None:
            command.append(index)
        elif index == len(written) or re.search(r"[;|&()\n]", written[index]):
            words = [meant[i] or "" for i in command]
            for i, old, new in zip(command, words, _redact_words(words, depth), strict=True):
                if new != old:
                    written[i] = _quote(new, written[i])
            command = []
    return "".join(written)


def _quote(word: str, was: str) -> str:
    """Write a word so that a shell reads it back, in double quotes if it was written that way."""
    if _NEEDS_NO_QUOTES.fullmatch(word):
        return word
    # Written so, a $ still means what it meant, unless it was escaped.
    if _IN_DOUBLE.fullmatch(was) and not re.search(r"\\[$`]", was):
        quoted = '"' + re.sub(r"([\"\\])", r"\\\1", word) + '"'
    else:
        quoted = "'" + word.replace("'", "'\"'\"'") + "'"
    # Scripts within scripts within scripts could otherwise grow without limit.
    return quoted if len(quoted) <= 4 * len(was) + 100 else HIDDEN


def _redact_words(words: Sequence[str], depth: int) -> list[str]:
    """Redact the words of one command, or a program's arguments."""
    result: list[str] = []
    short_flag = None
    hide_next = False
    for index, word in enumerate(words):
        before = words[index - 1] if index else ""
        attached = short_flag and word.startswith(short_flag) and word != short_flag
        follows_flag, hide_next = hide_next, False
        if follows_flag and not word.startswith("-"):
            result.append(HIDDEN)
        elif attached:
            result.append(f"{short_flag}{HIDDEN}")
        elif before in ("-u", "--user", "--proxy-user") and ":" in word:
            result.append(word.split(":")[0] + ":" + HIDDEN)
        else:
            script = bool(_TAKES_A_SCRIPT.fullmatch(before))
            result.append(_redact(word, depth + 1) if script else _redact_word(word, depth))
            flag = _FLAG_ALONE.fullmatch(word)
            named = bool(flag and _SECRET_NAME.search(flag[1]))
            hide_next = word == short_flag or named
        short_flag = short_flag or _PASSWORD_FLAGS.get(word.split("/")[-1])
    return result


def _redact_word(word: str, depth: int) -> str:
    """Redact one word that is not a script. A name at its start covers all the rest."""
    if (header := _HEADER.fullmatch(word)) and _SECRET_NAME.search(header[1]):
        return f"{header[1]}{header[2]}{HIDDEN}"
    if given := _ASSIGNMENT.fullmatch(word):
        name, value = given[1], given[2]
        if _SECRET_NAME.search(name):
            return f"{name}={HIDDEN}" if value else word
        if name in ("--user", "--proxy-user") and ":" in value:
            return f"{name}={value.split(':')[0]}:{HIDDEN}"
        return f"{name}={_redact_word(value, depth + 1)}"
    if _URL.match(word):
        word = _URL_LOGIN_IN_WORD.sub(rf"\1{HIDDEN}@", word)
        return _URL_PARAMETER_IN_WORD.sub(
            lambda m: f"{m[1]}{HIDDEN}" if _SECRET_NAME.search(m[2]) else m[0], word
        )
    # Something with a space in it may be a script, or hold one.
    return _redact(word, depth + 1) if re.search(r"\s", word) else _redact_by_pattern(word)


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
    return _redact_words(argv, 0)
