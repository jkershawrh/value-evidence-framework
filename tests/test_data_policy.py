"""Enforce SECURITY-DATA.md: this public repository holds synthetic fixtures only.

Scans every git-tracked text file for deployment data (internal hostnames, cluster
names, local home paths) and secrets, and requires every example to be labelled
synthetic. It checks the working tree, not history: content already committed in the
past needs a separate history review.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
THIS_FILE = Path(__file__).resolve()

DENYLIST = {
    "local home path": re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+/"),
    "OpenShift cluster hostname": re.compile(
        r"\bocpv-[a-z0-9-]+|\.apps\.[a-z0-9-]+\.[a-z0-9.-]+\.redhat\.com"
    ),
    "internal demo domain": re.compile(r"\b(?:demo\.redhat\.com|opentlc\.com)\b", re.IGNORECASE),
    "internal cluster or fleet name": re.compile(r"\b(?:infra\d{2}|rhpds)\b", re.IGNORECASE),
    "private key": re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    "kubeconfig credential": re.compile(r"\b(?:client-key-data|certificate-authority-data):"),
    "access token": re.compile(r"\b(?:ghp_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{30,})"),
}


def _tracked_files() -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [ROOT / name for name in out.decode().split("\0") if name]


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
        return None


def test_tracked_files_contain_no_deployment_data_or_secrets():
    findings = []
    for path in _tracked_files():
        if path.resolve() == THIS_FILE:
            continue
        text = _text(path)
        if text is None:
            continue
        for label, pattern in DENYLIST.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                findings.append(f"{path.relative_to(ROOT)}:{line}: {label}: {match.group(0)}")
    assert not findings, "public-repository data policy violations:\n" + "\n".join(findings)


def test_every_example_is_labelled_synthetic():
    examples = sorted((ROOT / "examples").glob("*.json"))
    assert examples
    unlabelled = [
        path.name
        for path in examples
        if not isinstance(json.loads(path.read_text()), dict)
        or not json.loads(path.read_text()).get("_synthetic")
    ]
    assert not unlabelled, f"examples must carry a top-level _synthetic label: {unlabelled}"


@pytest.mark.parametrize(
    "sample",
    [
        "uri: file:///Users/someone/runs/card.json",
        "https://svc.apps.ocpv-lab07.dal12.infra.demo.redhat.com",
        "measured on infra07",
        "-----BEGIN RSA PRIVATE KEY-----",
    ],
)
def test_denylist_catches_known_leak_shapes(sample):
    assert any(pattern.search(sample) for pattern in DENYLIST.values())
