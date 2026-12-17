# Convergence 1 (run 343c0e23, at 55abb08)

| Requirement | Status | Evidence |
| --- | --- | --- |
| FR-001 | met | `_public_recipe_selector_violations`; T001 cases green |
| FR-002 | gap | `_hook_defect` accepts any file in `repo-hooks`; FR-002 requires the path to end in `repo-hooks/NAME`. Tasks T007, T008. |
| FR-003 | met | `_exemption`; T005 cases green |
| FR-004 | met | `test_doctor_cli_prints_the_exemption_and_exits_zero` |
| FR-005 | met | `FindingSurface`, `InstallationState`, `exemption`; schema has `hooks` and `exempt` |
| FR-006 | met | README doctor section, three sentences |
| SC-004 | met | the parametrized test over the six profiles in `tests/test_doctor.py` passes |

Failures at base that are outside this work: #578 (`tests/test_doctor.py`), #579 (six cases in `tests/test_install.py`).
