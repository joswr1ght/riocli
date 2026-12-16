# PACKAGE NAME CTF package

This repository is the source of the Ranges.io package for COURSE. Authoring and releases use the
`rangesio-package` skill from the riocli plugin; this file records the conventions for this package.

## Setup

Check these at the start of a session, and fix whatever is missing before changing the package.
Tell the user what you installed.

1. **riocli**, at the commit the workflows pin, so local builds match the pull request check:

    ```bash
    ref=$(sed -n 's/^  RIOCLI_REF: //p' .github/workflows/validate-rangesio-package.yml)
    uv tool install --reinstall "git+https://github.com/joswr1ght/riocli@${ref}"
    ```

    `riocli help` must list `build-source`. Reinstall after a pull request changes `RIOCLI_REF`.
1. **The `rangesio` plugin.** `.claude/settings.json` adds the riocli marketplace and enables
   `rangesio@riocli`; Claude Code offers to install it when the user trusts this folder. If the
   `rangesio-package` skill is not available, run
   `claude plugin marketplace add joswr1ght/riocli` and
   `claude plugin install rangesio@riocli --scope project`, then ask the user to restart Claude Code.
1. **Git hooks.** Run `prek install` (or `pre-commit install`) so each commit builds and validates
   the package, spell checks it, and lints the workflows. If neither is installed, suggest `uv tool install prek`.
1. **API key**, only for local dry runs (`publish-source --dry-run`). Releases use the
   `RIO_API_KEY` secret in GitHub instead. The user writes `~/.rio/credentials` themselves (see the
   skill's `references/api-and-cli.md`); never ask for the key in the conversation, and never read,
   print, or commit it. `riocli list-packages` confirms it works.

## Layout

- `package/`: YAML source (`riocli export-source` layout). `package/package.yaml` holds
  `riocli.packageId`, the package that releases replace.
- `.github/workflows/publish-rangesio-package.yml`: publishes the package when a GitHub release is
  published.
- `drafts/`: review files for challenge drafts and verification notes (not part of the package).

## Commands

```bash
riocli build-source --source-dir package --output-file /tmp/package.json
riocli publish-source --source-dir package --dry-run
prek run --all-files
```

## Conventions

- Titles: `Lab X.Y - Topic`, at most 40 characters for `shortTitle`.
- Groups: describe each group, its unlock rule, and the trigger that opens it.
- Points by difficulty: Introductory 10, Easy 10, Medium 25, Hard 50, Extreme 100.
- Flags: `Prefixed` with prefix `FLAG`.
- Wrong-answer penalty: group default; multiple choice uses `freeAttempts: 0`.
- Source material: where the labs live and which version this package tracks.
- Verification environment: how to get a lab environment to verify answers.

## Releases

- Branch from `main`, open a pull request, and merge after review.
- Publish a GitHub release to update the live package. Tags are `v<course version>.<release>`:
  `vM01.01`, then `vM01.02` for a fix, and `vN01.01` for the next course version.
- A new course version gets a new package: empty `riocli.packageId` and a new `name`.
