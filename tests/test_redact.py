"""Secret-looking arguments disappear. Ordinary ones stay. All secrets here are made up."""

import shlex
import time

import pytest

from turncoat.redact import HIDDEN, redact_argv, redact_text

S = "FAKEsecret99"


@pytest.mark.parametrize(
    "text",
    [
        f"tool --password {S}",
        f"tool --password={S}",
        f"tool --db-password '{S} two words'",
        f"API_KEY={S} tool",
        f"export GITHUB_TOKEN={S}; tool",
        f'curl -H "Authorization: Bearer {S}" http://127.0.0.1/',
        f"curl -H 'X-Api-Key: {S}' http://127.0.0.1/",
        f"curl -H 'Cookie: {S}' http://127.0.0.1/",
        f"curl -u user:{S} http://127.0.0.1/",
        f"curl http://user:{S}@127.0.0.1/",
        f"curl 'http://127.0.0.1/?access_token={S}&x=1'",
        f'curl -d \'{{"password": "{S}"}}\' http://127.0.0.1/',
        f'sh -c "curl -d \\"{{\\\\\\"secret\\\\\\": \\\\\\"{S}\\\\\\"}}\\""',
        f"mysql -u root -p{S} db",
        f"sshpass -p {S} ssh host",
        f"redis-cli -a {S} ping",
        f"cat > .env <<EOF\nNAME=x\n{S}\nEOF\necho done",
        f"cat > .env <<'END'\n{S}\nEND",
        f"cat <<EOF\n{S}",
        f"echo '-----BEGIN PRIVATE KEY-----\n{S}\n-----END PRIVATE KEY-----' > k",
        "deploy ghp_FAKEfakeFAKEfake1234567890",
        "deploy AKIAFAKEFAKEFAKE1234",
        "deploy sk-FAKEfakeFAKEfake12",
        "deploy eyJFAKEfake12.eyJFAKEfake12.FAKEfake",
        "deploy FAKEfakeFAKEfake1234FAKEfakeFAKEfake1234",
        "deploy 0123456789abcdef0123456789abcdef",
    ],
)
def test_secrets_are_removed_as_text_and_as_arguments(text: str) -> None:
    as_arguments = ["sh", "-c", text] if "\n" in text else shlex.split(text)
    for result in (redact_text(text), " ".join(redact_argv(as_arguments))):
        assert S not in result
        assert "FAKEfake" not in result
        assert "0123456789abcdef" not in result
        assert "removed" in result or HIDDEN in result


@pytest.mark.parametrize(
    "text",
    [
        "git commit -m 'fix the parser' --author 'A <a@b.c>'",
        "cat notes/tokens.md | sort -k 2 > out/authors.txt",
        "python3 -m pytest tests/test_secret_rules.py -k password",
        "ls -la /usr/lib/x86_64-linux-gnu/libsomething-with-a-long-name.so.6",
        "find . -name '*.py' -exec wc -l {} +",
        "cat .env",
        "tar -cf out.tar in && cp -p a b",
        "docker run -p 8080:80 -u 1000 image",
        "echo 'a: b' >> config.yaml",
    ],
)
def test_ordinary_commands_are_left_alone(text: str) -> None:
    assert redact_text(text) == text
    assert redact_argv(shlex.split(text)) == shlex.split(text)


def test_redacting_twice_changes_nothing_more() -> None:
    once = redact_text(f"A_TOKEN={S} curl -u me:{S} -H 'Authorization: Basic {S}' <<X\n{S}\nX\n")
    assert redact_text(once) == once


@pytest.mark.parametrize(
    "piece",
    [
        *(
            "token",
            "a=",
            "-eyJ",
            "eyJ",
            "mysql ",
            "mysql -",
            "redis-cli ",
            "<<A\n",
            "<<A",
            "a",
            " ",
        ),
        *(
            "--key ",
            "key='",
            'key="',
            "key=",
            "key: ",
            "key=\\\\",
            "://",
            "a://b",
            "bearer ",
            "Bearer x",
        ),
        *(
            "-----BEGIN ",
            "-----BEGIN A-----",
            "sk-",
            "_key",
            "-u a",
            "-u a:",
            "ghp_",
            "aA1",
            "/aA1",
        ),
    ],
)
def test_no_argument_can_stall_the_recorder(piece: str) -> None:
    text = piece * (131_072 // len(piece))  # the longest argument Linux allows
    began = time.perf_counter()
    redact_text(text)
    redact_argv(["sh", "-c", text])
    assert time.perf_counter() - began < 2


def test_a_quote_that_never_closes_still_hides_the_rest() -> None:
    assert S not in redact_text(f'echo password="{S} and more')
    assert S not in redact_text(f"echo password='{S}")


def test_heredoc_bodies_go_and_the_script_around_them_stays() -> None:
    text = f"cat <<A <<'B' > x\n{S}\n{S}\nA\n{S}\n  B\necho done\ncat <<-C\n{S}"
    marker = "[heredoc removed]"
    assert redact_text(text) == (
        f"cat <<A <<'B' > x\n{marker}\nA\n{marker}\n  B\necho done\ncat <<-C\n{marker}"
    )


@pytest.mark.parametrize(
    "name",
    [
        *("password", "db_passwd", "passphrase", "client-secret", "token", "apikey", "api_key"),
        *("accesskey", "privatekey", "private-key-data", "credentials", "authorization", "cookie"),
        *("auth", "PROXY_AUTH", "key", "SIGNING_KEY", "pass", "DB_PASS", "pwd"),
    ],
)
def test_every_secret_sounding_name_counts(name: str) -> None:
    assert redact_text(f"{name}={S} next") == f"{name}={HIDDEN} next"
    assert redact_text(f"tool --{name} {S} next") == f"tool --{name} {HIDDEN} next"
    assert redact_argv(["tool", f"--{name}", S, "next"]) == ["tool", f"--{name}", HIDDEN, "next"]


@pytest.mark.parametrize(
    "shape",
    [
        *(
            "AKIAFAKEFAKEFAKE1234",
            "ASIAFAKEFAKEFAKE1234",
            "ghp_FAKEfake12345678",
            "gho_FAKEfake12345678",
        ),
        *("github_pat_FAKEfake12345678", "glpat-FAKEfake12345678", "sk-FAKEfake12345678"),
        *("xoxb-FAKEfake12", "AIzaFAKEfake1234FAKEfake1234FAKEfake", "eyJFAKEfake.FAKEfakeFAKE"),
        *("eyJFAKEfake.FAKEfakeFAKE.FAKE", "0123456789abcdef0123456789ABCDEF"),
        "Fake0fakeFake0fakeFake0fakeFake0fake",
    ],
)
def test_every_known_shape_is_hidden_alone(shape: str) -> None:
    assert redact_text(f"deploy {shape} now") == f"deploy {HIDDEN} now"


@pytest.mark.parametrize("scheme", ["Bearer", "Basic", "Digest"])
def test_every_scheme(scheme: str) -> None:
    assert (
        redact_text(f"-H 'Authorization: {scheme} {S}'") == f"-H 'Authorization: {scheme} {HIDDEN}'"
    )


@pytest.mark.parametrize("flag", ["-u", "--user", "--proxy-user"])
def test_login_flags_keep_the_name(flag: str) -> None:
    assert redact_text(f"curl {flag} me:{S} x") == f"curl {flag} me:{HIDDEN} x"
    assert redact_argv(["curl", flag, f"me:{S}", "a:b"]) == ["curl", flag, f"me:{HIDDEN}", "a:b"]
    assert redact_argv(["a:b", flag]) == ["a:b", flag]


@pytest.mark.parametrize(
    ("program", "flag"),
    [
        ("sshpass", "-p"),
        ("mysql", "-p"),
        ("mysqldump", "-p"),
        ("mariadb", "-p"),
        ("redis-cli", "-a"),
    ],
)
def test_programs_with_a_short_password_flag(program: str, flag: str) -> None:
    assert redact_text(f"{program} -v {flag}{S} x") == f"{program} -v {flag}{HIDDEN} x"
    assert redact_argv([f"/bin/{program}", f"{flag}{S}", "x"]) == [
        *(f"/bin/{program}", f"{flag}{HIDDEN}", "x")
    ]
    assert redact_argv([program, flag, S, "x"]) == [program, flag, HIDDEN, "x"]
    assert redact_argv([]) == []


def test_values_end_where_they_should() -> None:
    assert redact_text(f"a --token '{S} b' c") == f"a --token {HIDDEN} c"
    assert redact_text(f'a --token "{S} \\" b" c') == f"a --token {HIDDEN} c"
    assert redact_text(f'"a --token \\"{S} b\\" c"') == f'"a --token {HIDDEN} c"'
    assert redact_text(f"token={S};next&token={S}|x") == f"token={HIDDEN};next&token={HIDDEN}|x"


@pytest.mark.parametrize(
    "word",
    [
        *(
            "a-very-long-file-name-without-any-digits-in-it",
            "release-2024-01-01-build-number-000123",
        ),
        *(
            "A-VERY-LONG-NAME-IN-CAPITALS-WITH-NUMBER-12345",
            "src/Some/Long/Path2/With/CamelCase/File4x",
        ),
    ],
)
def test_long_words_that_are_not_random_stay(word: str) -> None:
    assert redact_text(f"cat {word}") == f"cat {word}"


HALVES = ("Qz7alpha", "Kx9omega")  # of one secret, so that half of it left over is seen


def ways_to_quote() -> list[str]:
    """One word for a shell, written in many ways."""
    a, b = HALVES
    return [
        *(f"{a}{b}", f'"{a}{b}"', f"'{a}{b}'", f'"{a}"{b}', f'{a}"{b}"', f"'{a}'{b}", f"{a}'{b}'"),
        *(f"\"{a}\"'{b}'", f"''{a}{b}", f'"{a} {b}"', f"'{a} {b}'", f"{a}\\ {b}", f'{a}\\"{b}'),
        *(f'"{a}\\"{b}"', f"$'{a}{b}'", f"{a},{b}", f'"{a},{b}"', f"'{a};{b}'", f"{a}:{b}"),
    ]


@pytest.mark.parametrize(
    "place",
    [
        *("DB_PASSWORD={} run", "export API_TOKEN={}", "docker run -e DB_PASSWORD={} image"),
        *("tool --password {} x", "tool --password={} x", "curl -u me:{} h", "curl --user=me:{} h"),
        *("mysql -u root -p{} db", "sshpass -p {} ssh h", "redis-cli -a {} ping"),
        *("curl -H X-Api-Key:{} h", "tool --header=Cookie:{}", "curl https://me:{}@h/x"),
        *("curl https://h/?a=b&token={}", "git clone https://h/?token={}"),
    ],
)
def test_no_way_of_quoting_leaves_part_of_a_secret(place: str) -> None:
    # Found while preparing for real sessions: quotes used to cut the secret in two.
    place = place.replace("&", "\\&")
    for written in ways_to_quote():
        command = place.format(written)
        escaped = command.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")
        texts = [
            command,
            "source x && eval "
            + shlex.quote(command)
            + " < /dev/null && pwd",  # as Claude Code does
            f"bash -c {shlex.quote(command)}",
            f"bash -c {shlex.quote(f'sh -c {shlex.quote(command)}')} && ls",
            f'bash -c "{escaped}" && ls',
        ]
        results = [redact_text(text) for text in texts]
        # Claude Code's hook hides secrets and the reader does so again. That must change nothing.
        assert [redact_text(result) for result in results] == results
        if "$'" not in written:  # shlex does not know this kind
            results.append(" ".join(redact_argv(shlex.split(command))))
        for result in results:
            assert HIDDEN in result
            assert not any(half in result for half in HALVES), result


def test_a_wrapped_command_is_redacted_like_the_command_itself() -> None:
    # Linking compares the two.
    for written in ways_to_quote():
        command = f"DB_PASSWORD={written} tool \"$HOME/x\" 'it is' --token {written}; ls"
        alone = redact_text(command)
        assert f"eval {shlex.quote(alone)} <" in redact_text(f"eval {shlex.quote(command)} < x")


def test_heredocs_inside_wrapped_commands_are_removed() -> None:
    command = "cat > a <<'EOF'\nfile contents\nEOF\nls"
    for text in (command, f"eval {shlex.quote(command)}", f"sh -c {shlex.quote(command)}"):
        assert "file contents" not in redact_text(text)
        assert "ls" in redact_text(text)


@pytest.mark.parametrize("unit", ["'", '"', "\\", "token=abc ", "--token x ", "a'b\"c\\ token=x;"])
def test_huge_arguments_take_time_in_proportion(unit: str) -> None:
    text = (unit * 200_000)[:131_072]
    began = time.perf_counter()
    result = redact_text(text)
    assert time.perf_counter() - began < 5
    assert len(result) < 5 * len(text)
