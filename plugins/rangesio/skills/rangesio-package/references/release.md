# Releasing a package

A package repository publishes its YAML source to Ranges.io from GitHub Actions, using
[templates/publish-rangesio-package.yml](../templates/publish-rangesio-package.yml):

- **Publishing a GitHub release** builds the source at the release tag, validates it, and runs
  `riocli publish-source`:
  - If `riocli.packageId` in `package.yaml` is set, it replaces that package. The log lists the
    changed field paths (never answer values), and the run uploads a backup of the previous
    package as an artifact.
  - If `riocli.packageId` is empty, it creates a new package (status `draft`) and opens a pull
    request that records the new ID. Later releases stop until it is merged.
- **Running the workflow manually** (`workflow_dispatch`) performs a dry run: it builds,
  validates, and lists the changes against the live package without writing anything.
- Neither path marks the package ready. Run `riocli mark-package-ready --packageid ID` when the
  package should become schedulable.

## Set up a package repository

[onboarding.md](onboarding.md) walks through the whole setup for an existing package. In short:

1. Create the YAML source (`riocli export-source`, see [yaml-source.md](yaml-source.md)) and commit
   it. Keep the repository private: it holds every answer. riocli bundles the package JSON Schema,
   so the repository needs no copy of it.
1. Copy `templates/publish-rangesio-package.yml` and `templates/validate-rangesio-package.yml` to
   `.github/workflows/`. Set `SOURCE_DIR` if the source lives elsewhere, and set
   `RIOCLI_REF` to a full riocli commit SHA that includes `publish-source`
   (`git ls-remote https://github.com/joswr1ght/riocli refs/heads/main`).
1. Create a `rangesio` environment (Settings, Environments) and add the API key as the
   environment secret `RIO_API_KEY`:

    ```bash
    gh secret set RIO_API_KEY --env rangesio < /path/to/keyfile
    ```

    Add required reviewers to the environment if releases need approval before they reach the
    live package.
1. Allow the workflow to open pull requests: Settings, Actions, General, "Allow GitHub Actions to
   create and approve pull requests". Without it, a new package is still created and its ID is
   pushed on a `rangesio/package-id-<tag>` branch, but you open the pull request yourself.
1. Run the workflow manually once to confirm the dry run works.
1. Protect the default branch: require a pull request and the **Build and validate** check from
   the validate workflow. A pull request opened by the workflow token (the one that records a new
   package ID) does not trigger other workflows, so its check never runs. Close and reopen that
   pull request to run the check, or merge it with an admin bypass.

## Release

```bash
git switch main && git pull
gh workflow run publish-rangesio-package.yml          # optional dry run
gh release create vM01.02 --title vM01.02 --notes "Lab 1 challenges rewritten"
gh run watch "$(gh run list --workflow publish-rangesio-package.yml --limit 1 --json databaseId -q '.[0].databaseId')"
```

Use the repository's tag convention, recorded in its `AGENTS.md`. Tying tags to the
courseware version reads well: `vM01.01` for the first release of the M01 course's package, then
`vM01.02` for a fix, and `vN01.01` for the next course version. After the run, check the summary: "No differences found"
means the package already matched, and a list of `Changed:`, `Added:`, and `Removed:` paths shows
what was replaced.

## Start a new course version

A new version (for example, the next course release) gets its own package so events already
scheduled on the old one are untouched:

1. Branch the source and change `name` in `package.yaml`.
1. Set `riocli.packageId` to `''`.
1. Make the content changes, merge, and publish a release. The workflow creates the package and
   opens the pull request with its ID.

## Recover

- A release that creates a package first uploads a `rangesio-publish-started.txt` asset, and a
  rerun stops if it exists. Check the run logs and `riocli list-packages` before deleting the asset
  to retry. If the package was created, record its ID in the source and publish a new release.
- A failed publish leaves the live package unchanged unless the log says the PUT was sent. If it
  says the package was replaced but verification failed, export the package before trying again.
- To roll back, publish a release from the previous tag, or restore a backup with
  `riocli update-package --packageid ID --packagefile <backup>.json`. Each release run uploads the
  package it replaced as the `rangesio-backup-<run id>` artifact, kept for 90 days:
  `gh run download <run id> --repo ORG/NAME --name rangesio-backup-<run id>`. The artifact holds
  every answer, so anyone who can read the repository can download it.
- If the web UI was used to edit the live package, those edits are overwritten by the next
  publish. Export the live package first and bring the edits into the YAML (see
  [yaml-source.md](yaml-source.md)).
