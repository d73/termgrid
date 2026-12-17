# Seven-pass review of 411f0d1

## 1. Layout
- Pre-existing · backend/launch_entry.py:69 and backend/launcher.py:286. Running the launcher as a module reimports the entry point. Both imports are deferred. Keep startup in launch_entry when retiring the compatibility entry. No startup edit here.

## 2. Reuse
- Nit · backend/jsonc.py:92 and 152. Numeric policy differs between decoder and writer. An overflowing exponent reads as infinity but fails on save. Enforce finite numbers in the shared reader.

## 3. Object design
- Pre-existing · backend/panes.py:59,232,348. Pane owns process start, I/O and shutdown. Replacement during shutdown requires generation checks. Keep ownership checks together before moving any teardown logic.

## 4. Quality
- Important · backend/jsonc.py:95. Raw decoding can also leak an integer conversion ValueError without the config path. Map conversion failures to the existing source diagnostic.

## 5. Risk
- Important · backend/jsonc.py:97. Reject overflow before config can reach persistence. Retain precise JSON syntax errors. Fixed and covered without changing valid finite numbers or the stored format.

## 6. Bugs and coverage
- Pre-existing · tests/test_jsonc_numbers.py:7. Add overflow, excessive integer and finite control cases. Local docs/README.md links both new design files. Reviewed together and left out of this branch. The five newer tracking commits affect browser tests only.

## 7. Hardening
- Important · backend/jsonc.py:97. Fixed numeric overflow and conversion diagnostics. Keep Windows CI on Python 3.12 and 3.13. Local 3.13 unittest ran 451 with 40 skips and no failures. Node passed 59. Pyright, Ruff and ESLint passed with the runtime interpreter. Used the system test interpreter for unittest because the runtime lacks httpx2. Optional browser, soak and elevated desktop checks remain outside this run.

### Combined verification
- Pre-existing · backend/jsonc.py:102. Codex2 added rejection of unpaired surrogate escapes in keys and values. Reran Python discovery on 73ea85e with 452 tests, 40 skipped and no failures. Static checks passed. Retain the valid paired escape control.
