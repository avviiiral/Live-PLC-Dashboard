# Pyright/Pylance Phase 2 — resolution report

**Branch:** `feat/Test-Resolve`  
**Base commit:** `302b574fbd8f8c376307ec43aeffb64da86aa187`  
**Status:** Partial source correction committed; full Phase 2 not validated.

## Baseline supplied for this phase

- Reported diagnostics after Phase 1: **608**
- Phase 1 resolved: **132**
- Phase 1 newly introduced: **4**

| Diagnostic | Count |
|---|---:|
| reportAttributeAccessIssue | 522 |
| reportArgumentType | 46 |
| reportGeneralTypeIssues | 28 |
| reportIncompatibleMethodOverride | 4 |
| reportAssignmentType | 2 |
| reportOperatorIssue | 2 |
| reportOptionalContextManager | 2 |
| reportCallIssue | 1 |
| reportReturnType | 1 |
| **Total** | **608** |

These are the supplied baseline counts, not a fresh analyzer run.

## Source corrections in this commit

1. **Reverse relation manager import**
   - Replaced the unsupported/internal Django descriptor import with `django_stubs_ext.db.models.manager.RelatedManager`.
   - This is the documented import path for explicit reverse-relation annotations with Pyright. Pyright does not run the django-stubs mypy plugin, so reverse relations need explicit types.
2. **`UserProfile.objects`**
   - Added `objects: models.Manager["UserProfile"]` inside the model's `TYPE_CHECKING` block.
   - This gives Pyright a concrete generic manager type without replacing the ORM manager, assigning `Any`, or changing runtime model behavior.

The changes target the four newly reported diagnostics: three accesses to `UserProfile.objects` and the unknown `RelatedManager` import symbol. The source edits are reasoned from the diagnostics and package typing guidance; their diagnostic effect has **not** been confirmed by a new Pyright run.

## Toolchain and configuration findings

The branch's `backend/requirements-dev.txt` pins:

- `django-stubs==6.1.3`
- `django-stubs-ext==6.1.3`
- `djangorestframework-stubs==3.18.2`
- `pyright==1.1.414`

The branch's `backend/requirements.txt` declares `Django>=5.2,<5.3` and `djangorestframework>=3.16,<4.0`; it does not pin their resolved versions. django-stubs 6.1.3 lists Django 5.2 as partially supported and Python 3.11–3.15 as supported. djangorestframework-stubs 3.18.2 requires Python 3.11 or newer and is intended for DRF 3.18.x.

The repository tree has no root or backend `pyrightconfig.json`, no `pyproject.toml`, and no `.vscode/settings.json` at the inspected paths. No config was added because the selected local interpreter, venv location, and VS Code workspace configuration cannot be determined from the branch alone.

**Not established:** actual installed Python, Django, DRF, django-stubs, django-stubs-ext, Pyright, or mypy versions on the developer machine; selected VS Code interpreter; actual Pyright execution environment. The package pins in a requirements file are not proof that those packages are installed.

## Validation status

| Check | Result |
|---|---|
| Pyright / Pylance | **Not run** — no local project checkout or project virtual environment is available in this execution context |
| Targeted Django tests | **Not run** |
| Full `python manage.py test` | **Not run** |
| `python manage.py check` | **Not run** |
| `python manage.py makemigrations --check --dry-run` | **Not run** |
| `git apply --check pylance_fixes_phase2.patch` | **Not run** — patch was generated from the exact branch source via the Git data API; no local Git worktree is available |

## Diagnostic disposition

- **Resolved and verified:** 0 (no analyzer was executed).
- **Source-level fixes made for reported new diagnostics:** 4 diagnostic sites (one import-symbol issue and three `UserProfile.objects` accesses); verification pending.
- **Remaining diagnostics:** unknown; the 608 baseline is not a post-change count.
- **New diagnostics after this commit:** unknown; a post-change analyzer run is required.
- **Unverified:** every other diagnostic in the 608 baseline, all tests, migrations, configuration behavior, and exact locally installed tool versions.

This report deliberately does not claim that the 608 diagnostics have been resolved. Complete Phase 2 requires running Pyright and the requested Django validation commands in the repository's actual Windows virtual environment, then iterating from the fresh JSON output.
