"""
The production image installs cloud/requirements.lock. Every requirement of the app, server,
cloud adapters and data layer must be pinned there, at a version its requirements file allows.
"""
import re
import sys
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent
FILES = ["web/requirements.txt", "server/requirements.txt", "cloud/requirements.txt"]


def requirements():
    for name in FILES:
        for line in (ROOT / name).read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line and not line.startswith("-"):
                yield name, Requirement(line)
    pyproject = (ROOT / "alpaca/pyproject.toml").read_text()
    deps = re.search(r"^dependencies = \[(.*?)\]", pyproject, re.S | re.M).group(1)
    for dep in re.findall(r'"([^"]+)"', deps):
        yield "alpaca/pyproject.toml", Requirement(dep)


def pinned():
    pins = {}
    for line in (ROOT / "cloud/requirements.lock").read_text().splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;]+)", line)
        if m:
            pins[re.sub(r"[-_.]+", "-", m.group(1)).lower()] = m.group(2)
    return pins


def test_every_requirement_is_pinned_at_an_allowed_version():
    pins = pinned()
    problems = []
    for source, req in requirements():
        key = re.sub(r"[-_.]+", "-", req.name).lower()
        if key not in pins:
            problems.append(f"{req.name} ({source}) isn't in cloud/requirements.lock")
        elif not req.specifier.contains(pins[key], prereleases=True):
            problems.append(f"{req.name}=={pins[key]} doesn't satisfy {req} ({source})")
    assert not problems, "\n".join(problems)


def test_alpaca_py_is_pinned_to_a_tested_minor_version():
    """The rate limiter wraps alpaca-py internals: a new minor version must be tested first."""
    req = next(r for _, r in requirements() if r.name == "alpaca-py")
    assert any(s.operator == "<" for s in req.specifier)


def test_the_image_and_local_python_agree():
    version = (ROOT / ".python-version").read_text().strip()
    assert version == "3.15"
    assert f"FROM python:{version}-slim" in (ROOT / "cloud/docker/Dockerfile").read_text()
    assert f"--python-version {version}" in (ROOT / "cloud/requirements.lock").read_text()
    assert f"python{version}" in (ROOT / "server/run.sh").read_text()
    assert sys.version_info >= (3, 9)
