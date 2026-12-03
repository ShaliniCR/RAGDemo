"""Fails if anything that looks like a real key is in a file git would commit."""
import re
import subprocess

from app.config import ROOT

SECRET = re.compile(
    r"sk-ant-[\w-]{20,}|AKIA[0-9A-Z]{16}|AQ\.[\w-]{30,}|AIza[\w-]{30,}|mongodb(\+srv)?://[^\s:/]+:[^\s@]+@")


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="ignore").stdout


def test_no_secret_in_any_committable_file():
    for name in git("ls-files", "-co", "--exclude-standard").splitlines():
        path = ROOT / name
        if path.is_file():
            assert not SECRET.search(path.read_text(encoding="utf-8", errors="ignore")), f"secret in {name}"


def test_no_secret_in_git_history():
    assert not SECRET.search(git("log", "--all", "-p"))


def test_env_file_is_ignored():
    files = git("ls-files", "-co", "--exclude-standard").splitlines()
    assert "backend/.env" not in files and "backend/.env.example" in files
