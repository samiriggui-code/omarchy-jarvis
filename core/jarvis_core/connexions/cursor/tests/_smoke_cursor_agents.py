"""Smoke — client Cursor Cloud Agents (mock, pas de réseau)."""
from __future__ import annotations

import os
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def check(label: str, cond: bool, detail: str = "") -> None:
    suffix = f" — {detail}" if detail else ""
    print(f"  [{'OK' if cond else 'FAIL'}] {label}{suffix}")
    if not cond:
        raise SystemExit(1)


def test_payload_mapping() -> None:
    from jarvis_core.connexions.cursor.client import build_create_payload, resolve_repo_url

    os.environ.pop("JARVIS_CURSOR_REPO_URL", None)
    p = build_create_payload(
        prompt="Ajoute le niveau L3",
        repo_url="https://github.com/org/jarvis-os-linux",
        read_only=False,
    )
    check("mode agent when writable", p.get("mode") == "agent")
    check("autoCreatePR always false", p.get("autoCreatePR") is False)
    check("workOnCurrentBranch false", p.get("workOnCurrentBranch") is False)
    check("prompt text", p["prompt"]["text"] == "Ajoute le niveau L3")
    check("repo url", p["repos"][0]["url"].endswith("jarvis-os-linux"))

    p_ro = build_create_payload(
        prompt="lis seulement",
        repo_url="https://github.com/org/repo",
        read_only=True,
    )
    check("mode plan when read_only", p_ro.get("mode") == "plan")

    os.environ["JARVIS_CURSOR_REPO_URL"] = "https://github.com/alex/jarvis"
    try:
        url = resolve_repo_url(workspace_id="jarvis-main", repo_name="x", local_path=None)
        check("env repo url wins", url == "https://github.com/alex/jarvis")
    finally:
        os.environ.pop("JARVIS_CURSOR_REPO_URL", None)

    url2 = resolve_repo_url(workspace_id="jarvis-main", repo_name="acme/jarvis", local_path=None)
    check("org/repo shorthand", url2 == "https://github.com/acme/jarvis")
    url3 = resolve_repo_url(workspace_id="jarvis-main", repo_name="jarvis-main", local_path="C:/x")
    check("no invent from local_path", url3 == "")


def main() -> int:
    print("=== smoke Cursor Cloud Agents (Phase 2) ===")
    test_payload_mapping()
    # test_claim_vs_observations et test_dispatch_prefers_cloud_when_keyed testaient l'ancien dev_agent et le routeur,
    # sortis du paquet le 17/11 (core/archives/ancien-monde/, copie complète du test à côté).
    print("=== ALL PASS ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
