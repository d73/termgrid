# TermGrid review · 17 December 2026

Reviewed through 361fbb0 on Windows. Reviewed 5e8b989. Ruff, ESLint and Pyright passed. Node passed 59 tests. Python ran 452 with 31 skips and no failures using the CI httpx2 pin. Dedicated opt-in Windows jobs and long soak were not run.

## 1. Layout and architecture

- **Pre-existing · TermGrid · backend/jsonc.py:85,152.** Generic decoding accepts values the writer cannot encode. Validate representability in Document so every layout consumer sees the path and position. Fixed for numeric overflow by Codex and surrogate escapes in this review.

## 2. Repetition and reuse

- **Nit · TermGrid · backend/jsonc.py:95,101.** Numeric and string failures need consistent diagnostics. Both now use Document.error with the original token offset.

## 3. Object-oriented design

- **Nit · TermGrid · backend/pane_connections.py:35,55.** A full queue detaches a subscriber during broadcast. Preserve tuple iteration and owner release when changing queue policy. Existing code handles this.

## 4. Overall quality

- **Pre-existing · TermGrid · tests/test_jsonc_numbers.py:7.** A lone surrogate could pass loading and fail much later on UTF-8 output. Added controls for malformed keys, values and a valid pair.

## 5. Risk checks

- **Pre-existing · TermGrid · backend/jsonc.py:97.** Nonfinite exponents and unencodable escapes must not enter configuration. Verified both boundaries. Keep UTF-8 checks in the shared loader.

## 6. Bugs, legacy paths and coverage

- **Pre-existing · TermGrid · .github/workflows/windows.yml:25.** The runtime environment lacks the CI-only httpx2 dependency. Install its CI pin in an isolated test directory. Existing docs/README.md and two new operator documents remain outside the review branch.

## 7. Prioritized hardening

- **Pre-existing · TermGrid · backend/jsonc.py:101.** Keep malformed Unicode and nonfinite numbers in Windows CI. Invalid settings can otherwise fail only during a later save.
