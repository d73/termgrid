# TermGrid personal configuration migration

> **Archived internal runbook.** For current configuration rules, see the [configuration reference](../readme-config.md).

Use the [pilot spec](config-storage.md) and [five-file allowlist](../config-migration-manifest.json). The live app root is `C:\Users\DL\Documents\Github\TermGrid` and the archive root is `C:\Users\DL\Documents\Github\global-config`. Rehearse in separate disposable app and archive repositories. Installing the live files requires operator approval.

| TermGrid source | Final app-relative path | Archive-relative path |
|---|---|---|
| `dchatroom.jsonc` | `config/layouts/dchatroom.jsonc` | `termgrid/config/layouts/dchatroom.jsonc` |
| `config/layouts/derek.jsonc` | Same | `termgrid/config/layouts/derek.jsonc` |
| `config/dChatroom/config.jsonc` | Same | `termgrid/config/dChatroom/config.jsonc` |
| `config/agentchattr.config.jsonc` | Same | `termgrid/config/agentchattr.config.jsonc` |
| `start-ai-dchatroom.bat` | `config/launchers/start-ai-dchatroom.bat` | `termgrid/config/launchers/start-ai-dchatroom.bat` |

All five sources are tracked at the pilot base. Three files already occupy their final locations. Rebase the catalog selectors in both layouts while preserving comments and stable IDs. Keep the two catalogs' executable values intact. The shipped startup layout, shared default catalog, example, generic launchers and five shared instruction masters stay tracked. The generated `config/layouts/default.local.jsonc` is excluded from this archive. A later snapshot of that file needs individual review and an exact-path archive ignore exception.

After untracking, `git clean -X` and `git clean -x` can delete the ignored personal files. Use the verified archive restore for personal configuration recovery and keep the operator's backups.

## Legacy inputs

| Path | Strict JSON and production JSONC parser | Disposition |
|---|---|---|
| `data/settings.json` | Both rejected the observed content. | Preserve the original. Preferences are unresolved. |
| `data/panes.json` | Both accepted a list of 22 historical panes. | Preserve the original. Do not import pane commands or runtime state. |
| `data/generic/settings.json` | Both accepted an object with preference and workspace-selection fields. | Historical generic profile. Do not promote its selections to either personal profile. |
| `data/generic/panes.json` | Both accepted a list of four historical panes. | Preserve the original. Do not import pane commands or runtime state. |

The production startup reader uses the selected layout and ignores these sidecars. No other profile copies of the two sidecars were found during inventory. Recheck before cutover. Carry forward only an operator choice that is demonstrably for the selected profile, missing from the current layout, and accepted by the production validator. Keep malformed files, unrecognized fields and disagreeing values for recovery.

## Archive and restore gates

1. Record the app revision, original file hashes, tracking state and final paths. Record archive HEAD, remotes and Git status without printing file contents. The observed archive was unborn, had no remote or root ignore file, and contained local directories. Preserve those directories. If HEAD or the index changes unexpectedly, stop affecting that repository until the operator reviews the change.
2. Commit only the root `.gitignore` in the disposable archive before staging any payload. Copy the four `archiveIgnore` entries from the manifest. Use `git check-ignore --no-index -- <path>` on example credentials in both repos and on all personal, shared and shipped paths in TermGrid. Check that the five manifest outputs are eligible for the archive.
3. Prepare the five final files outside both indexes. Preserve bytes on unchanged files and edit only the approved path values in moved files. Exclude reparse points and escaping paths. Write through temporary siblings and verify bytes before installation. An identical destination is safe on retry. A different existing destination, changed source revision or parse failure blocks that path. Retain both versions and skip untracking.
4. Screen every proposed output and each referenced input before staging. Inspect credentials in batch assignments, environment fields, `pathPrepend`, inline arguments, and values following `--config` or `-c`, including nested files and wrappers. Record only the affected path when a credential or unresolved input blocks it. Keep real credentials in ignored files. Verify the consumer before proceeding.
5. Recheck source hashes, archive HEAD and both indexes. For each exact, screened manifest path, confirm `git check-ignore --no-index -- <path>` exits 1 and the destination is an ordinary file. Stage that path's raw bytes with `git hash-object -w --no-filters -- <path>` followed by `git update-index --add --cacheinfo "100644,<blob-id>,<path>"`. The index command bypasses ignores, so the preceding ignore check and exact allowlist are mandatory. This preserves reviewed CRLF bytes even with `core.autocrlf=true` and does not change Git settings. Verify the index contains exactly those paths, then commit locally. Read the blobs from the commit with a byte-oriented command or Git API and compare the changed path set and exact bytes to the approved outputs.
6. In a separate clean checkout of the combined candidate, restore only those verified blobs to their final paths. Stop on disagreeing existing files and retain their bytes. Run production `python -m backend.launch_entry --config <layout> --validate` on both personal layouts and on their supported legacy aliases. Keep diagnostics and launch captures local. In the dChatroom profile, compare launcher order, browser destination, hook, all 13 resolved panes and the 11 managed instruction destinations. Compare ordered arguments, effective working directories, environment, path prepend, role, model, effort and permission flags. Normalize only the disposable app root. Launch no live sessions during the comparison.
7. Only after recording the archive commit, exact path/byte check and fresh restore result, rehearse `git rm --cached -- <source>` for each of the five source paths in the disposable pre-migration index. These commands leave the originals on disk. Before installing the verified final files, move the reviewed originals to a rollback directory retaining their exact app-relative paths. For approved live cutover, use `C:\Users\DL\Documents\Github\TermGrid\data\migration-rollback\<UTC timestamp>\`, already covered by the app's `data/` ignore rule, and record the expanded path. Reject reparse points and existing unrelated contents. Compare source and rollback hashes. For a retry, accept an already moved original only when the rollback copy matches and the old source is absent or contains the verified final bytes at a same-path destination. Preserve any intervening edit and stop. Verify that only the five index entries were removed, all final working copies match approved bytes, and both root aliases select their final layouts from this same checkout. An identical archived snapshot needs no retry commit. If any archive or restore gate fails, retain all tracking and source files.

## Launcher review and release

The proposed launcher edit changes only the selected layout argument from the app-root `dchatroom.jsonc` to `config/layouts/dchatroom.jsonc` with the same absolute app-root base. The instruction hook changes from `--config ./dchatroom.jsonc` to `--config ./config/layouts/dchatroom.jsonc`. Rebased catalog selectors must still select the same catalogs. Present the verified launcher path diff to Claude and Derek. Any additional effective difference blocks cutover.

Before live cutover, retain the pre-cutover revision and approved backups. Recheck the reviewed live source hashes, including the live newline encoding of `config/dChatroom/config.jsonc`, and repeat the credential screen on the exact bytes to be staged. If cutover fails, preserve the source, verified archive commit and backups. Validate rollback files in a disposable checkout before asking the operator to restore the previous layout and launcher. Record both real Git revisions and the live profile, panes and deployment result after the approved restart.
