import pathlib
import re

import pytest
from pydantic import ValidationError

from ai_review_ci import gates


@pytest.mark.parametrize("forbidden_field", ["remediation_code", "message"])
def test_diff_rule_rejects_authored_policy_route_prose(forbidden_field: str) -> None:
    raw: dict[str, object] = {
        "rule_id": "example-rule",
        "policy_code": "POLICY.NO_QC_SILENCING",
        "signal_keys": ("example-rule",),
        "pattern": re.compile("example"),
        "suffixes": (".py",),
        forbidden_field: "authored duplicate",
    }

    with pytest.raises(ValidationError, match=forbidden_field):
        gates.DiffRule.model_validate(raw)


def test_lexical_diff_gate_blocks_added_suppression_and_ignores_context() -> None:
    coverage_marker = "# pragma: no cov" + "er"
    diff = f"""diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1,1 +1,3 @@
 pass  {coverage_marker}
+pass  {coverage_marker}
+value = config.get("model", "fallback")
"""

    assert gates.lexical_diff_findings(diff) == ["src/app.py:2: no-coverage-pragma: POLICY.NO_QC_SILENCING"]


def test_lexical_diff_gate_keeps_text_findings_beside_non_utf8_binary_payload() -> None:
    coverage_marker = "# pragma: no cov" + "er"
    payload = (
        b"diff --git a/assets/font.woff b/assets/font.woff\n"
        b"index 1111111..2222222 100644\n"
        b"Binary files a/assets/font.woff and b/assets/font.woff differ\n"
        b"diff --git a/src/app.py b/src/app.py\n"
        b"--- a/src/app.py\n"
        b"+++ b/src/app.py\n"
        b"@@ -0,0 +1,1 @@\n" + f"+pass  {coverage_marker}\n".encode() + b"\xe0\xff\xfe vendored binary bytes\n"
    )
    diff = payload.decode("utf-8", errors="surrogateescape")

    assert gates.lexical_diff_findings(diff) == ["src/app.py:1: no-coverage-pragma: POLICY.NO_QC_SILENCING"]


def test_staged_diff_boundary_decodes_non_utf8_bytes_and_keeps_text_findings(monkeypatch, capsys) -> None:
    coverage_marker = "# pragma: no cov" + "er"
    payload = (
        b"diff --git a/assets/font.woff b/assets/font.woff\n"
        b"index 1111111..2222222 100644\n"
        b"Binary files a/assets/font.woff and b/assets/font.woff differ\n"
        b"diff --git a/src/app.py b/src/app.py\n"
        b"--- a/src/app.py\n"
        b"+++ b/src/app.py\n"
        b"@@ -0,0 +1,1 @@\n" + f"+pass  {coverage_marker}\n".encode() + b"\xe0\xff\xfe vendored binary bytes\n"
    )

    class StagedDiff:
        returncode = 0
        stdout = payload
        stderr = b""

    monkeypatch.setattr(gates.subprocess, "run", lambda *args, **kwargs: StagedDiff())

    with pytest.raises(SystemExit) as exit_info:
        gates.check_staged_bypass()

    assert exit_info.value.code == 1
    assert "src/app.py:1: no-coverage-pragma: POLICY.NO_QC_SILENCING" in capsys.readouterr().err


def test_bypass_diff_rules_block_only_added_bypass_markers() -> None:
    coverage_marker = "# pragma: no cov" + "er"
    diff = f"""diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1,1 +1,3 @@
 pass  {coverage_marker}
+pass  {coverage_marker}
+value = 1
"""

    assert gates.lexical_diff_findings(diff) == ["src/app.py:2: no-coverage-pragma: POLICY.NO_QC_SILENCING"]


def test_bypass_diff_rules_block_ts_expect_error_with_trailing_whitespace() -> None:
    marker = "@ts-expect-err" + "or"
    trailing_spaces = "   "
    diff = f"""diff --git a/src/app.ts b/src/app.ts
--- a/src/app.ts
+++ b/src/app.ts
@@ -0,0 +1,1 @@
+// {marker}{trailing_spaces}
"""

    assert gates.lexical_diff_findings(diff) == ["src/app.ts:1: no-unjustified-ts-expect-error: POLICY.NO_QC_SILENCING"]
