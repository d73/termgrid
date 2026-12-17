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
