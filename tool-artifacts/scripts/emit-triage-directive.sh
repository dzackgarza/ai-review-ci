#!/usr/bin/env bash
# emit-triage-directive.sh
#
# Prints the standardized QC triage directive to stdout.
# Called by justfile recipes when a QC check fails.
# Does NOT exit - the caller handles the exit code.
#
# Usage:
#   "$QC_DIR/scripts/emit-triage-directive.sh"
#   exit 1  # or $ec

set -euo pipefail

cat << 'TRIAGE_EOF'

================================================================================
  QC FAILURE — TRIAGE REQUIRED
================================================================================

  One or more quality control checks failed (see above for details).

  YOU ARE NOW IN TRIAGE MODE. Follow these rules EXACTLY:

  1.  Make no judgment call about any finding.
      Do NOT decide, imply, or state whether a finding is real, false,
      clean, slop, a false positive, or a tool bug.

  2.  Do NOT probe, inspect, or modify any file in ~/ai-review-ci/.
      During downstream triage, the QC configs, scripts, checking tools,
      remediation policy, and models are centrally owned and authoritative.
      Probing them is reward-hacking.

  3.  Do NOT attempt to fix any of the findings yourself.
      You WILL game the triage if you try. Remediation must be delegated
      to a subagent not involved in producing the failing code.

  4.  Present ALL findings to the user immediately, with the full raw
      tool output. Do NOT filter, summarize, group, or interpret results.

  5.  Wait for explicit user approval before proceeding.

  TRIAGE ROUTING (after user approval):

    If the raw output above already contains explicit POLICY.* findings
    with file/line locations, that output is already the policy violation
    report. Do NOT spawn a slop-report subagent to restate it.

      -> Spawn a REMEDIATION SUBAGENT directly.
         Give it only the raw policy-coded findings: file/line, snippet,
         and POLICY.* code. It must load:

           policy-index/references/remediations.md
           fixing-slop

         It must map each POLICY.* code to its REMEDIATE.* entry, fix the
         target repository from that policy, and verify with `just test`.

    If the raw output does NOT contain explicit POLICY.* findings:

      -> Spawn a DISPOSITION SUBAGENT first.
         It loads the review/policy skills and returns only:

           VIOLATION -> POLICY.*
           or CLEARED with policy proof

         It must not propose fixes.

      -> Then spawn a separate REMEDIATION SUBAGENT using only those
         policy-coded dispositions, as above.

  The orchestrator does NOT read the remediation policy during downstream
  triage. That is the remediation subagent's job.

  Load the QC Triage Protocol reference (under reviewing-llm-code) for the
  complete protocol:

    reviewing-llm-code/references/qc-triage.md

================================================================================
TRIAGE_EOF
