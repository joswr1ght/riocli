# PACKAGE NAME CTF package

This repository is the source of the Ranges.io package for COURSE. Authoring and releases use the
`rangesio-package` skill from the riocli plugin; this file records the conventions for this package.

## Layout

- `package/`: YAML source (`riocli export-yaml` layout). `package/package.yaml` holds
  `riocli.packageId`, the package that releases replace.
- `package.schema.v2.json`: the Ranges.io package JSON Schema, downloaded from
  <https://ranges.io/development>.
- `.github/workflows/publish-rangesio-package.yml`: publishes the package when a GitHub release is
  published.
- `drafts/`: review files for challenge drafts and verification notes (not part of the package).

## Commands

```bash
riocli build-yaml --source-dir package --output-file /tmp/package.json --schema-file package.schema.v2.json
riocli publish-yaml --source-dir package --schema-file package.schema.v2.json --dry-run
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
