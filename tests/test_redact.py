"""Secret-looking arguments disappear. Ordinary ones stay. All secrets here are made up."""

import shlex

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
