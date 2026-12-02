# Onboarding an existing package

Move a package that is maintained in the Ranges.io web UI (or as exported JSON) into a repository
where the YAML source is the master copy and a GitHub release publishes it. Walk the user through
these steps in order. Confirm each step worked before you start the next. Ask before creating
anything on GitHub.

The result:

```text
<repo>/
  package/                                   # YAML source (export-source)
  AGENTS.md, CLAUDE.md                       # this package's conventions
  .github/workflows/publish-rangesio-package.yml   # release -> publish; manual run -> dry run
  .github/workflows/validate-rangesio-package.yml  # pull request -> build and validate
  .pre-commit-config.yaml, _typos.toml, .gitignore, .claude/settings.json
```

## 1. Prerequisites

Check each one, and help the user fix whatever is missing:

- `gh auth status` succeeds, and the account can create repositories in the target organization.
- `uv` is installed. Install `riocli` with `uv tool install git+https://github.com/joswr1ght/riocli`
  and confirm that `riocli help` lists `export-source`.
- The user has downloaded an **API key** for the workspace that owns the package, after signing in
  at <https://ranges.io/development>. riocli bundles the package JSON Schema, so no schema download
  is needed.
- `prek` (or `pre-commit`) for the repository hooks: `uv tool install prek`.

## 2. Store the API key outside the repository

The API key never goes into a repository file, a commit, a command argument, or the conversation.
It lives in two places:

| Where | Used by | How |
| --- | --- | --- |
| `~/.rio/credentials` on the author's machine | local `riocli` (exports, dry runs) | INI profile, `chmod 600` |
| GitHub environment secret `RIO_API_KEY` on the `rangesio` environment | the publish workflow | `gh secret set` (step 6) |

Have the user create the credentials file themselves in their own terminal, so the key never
passes through you:

```bash
mkdir -p ~/.rio && chmod 700 ~/.rio
${EDITOR:-nano} ~/.rio/credentials     # add:  [default]  then  api_key = <key>
chmod 600 ~/.rio/credentials
```

Use a named profile (`[sansworkspace]`) when the user has more than one workspace, and pass
`--profile NAME` to every API command after that. Then confirm the key works and find the package:

```bash
riocli list-packages --detail
```

Write down the package ID (a UUID). `list-packages` shows only packages the key's user authored.
If the package is missing, ask the user for its ID from the web UI URL.

## 3. Create and clone the repository

Ask for the organization and repository name. The repository must be **private**, because it
holds every answer.

```bash
gh repo create ORG/NAME --private --clone --description "Ranges.io package source for ..."
cd NAME
```

## 4. Pull the package and convert it to YAML

```bash
mkdir -p ~/.rio/backups
riocli export-package --packageid ID --output-file ~/.rio/backups/ID-onboarding.json
riocli export-source --packageid ID --output-dir package
riocli build-source --source-dir package --output-file /tmp/package.json
```

- The JSON export is the restore point from before the repository existed. Keep it outside the
  repository: it is a full copy of the answers. The `.gitignore` template also keeps `package.json`
  and `package_export*.json` out of the repository root.
- `export-source --packageid` records the ID in `riocli.packageId`, so releases replace this package.
- `build-source` must pass. If it fails on schema errors that the live package already has, show the
  errors to the user. Fix them in the YAML (that is usually the right fix), or stop and ask.
- Spot-check a few challenge files with the user: briefings and hints should read as Markdown
  blocks, and the triggers in `package.yaml` should name `ref:group:` and `ref:challenge:` files.

## 5. Add the release workflow and repository files

Copy the templates from this skill's `templates/` directory:

| Template | Destination | Edit |
| --- | --- | --- |
| `publish-rangesio-package.yml` | `.github/workflows/publish-rangesio-package.yml` | `RIOCLI_REF` |
| `validate-rangesio-package.yml` | `.github/workflows/validate-rangesio-package.yml` | `RIOCLI_REF` |
| `gitignore` | `.gitignore` | |
| `pre-commit-config.yaml` | `.pre-commit-config.yaml` | |
| `typos.toml` | `_typos.toml` | Words spelled on purpose |
| `claude-settings.json` | `.claude/settings.json` | |
| `AGENTS.template.md` | `AGENTS.md`, plus a `CLAUDE.md` containing `@AGENTS.md` | Fill in from the package |

- Set `RIOCLI_REF` in both workflows to the full commit SHA of the riocli version you installed:
  `git ls-remote https://github.com/joswr1ght/riocli refs/heads/main`.
- If `package/` lives elsewhere, change `SOURCE_DIR` in the publish workflow and the paths in
  `.pre-commit-config.yaml`.
- Fill in `AGENTS.md` from the package itself: list the groups and their unlock triggers, the title
  convention, the points per difficulty, the flag prefix, and the penalty settings. Find them in
  the YAML. Ask the user where the course material lives and how to get an environment for
  verifying answers.
- Run `prek install` (or `pre-commit install`) so every commit builds and validates the package,
  spell checks it, and lints the workflows. Then run `prek run --all-files`. Spelling errors that
  are already in the live package show up here: fix real typos in the YAML (each fix changes what
  players see on the next release), and add words spelled on purpose (product names, abbreviations,
  answers) to `_typos.toml`.

Commit and push. A new, empty repository has no branch protection yet, so the first push can go to
`main`:

```bash
git add -A
git commit -m "Import the Ranges.io package as YAML source"
git push -u origin main
```

## 6. Configure GitHub

```bash
# Environment that holds the API key (add required reviewers in Settings if releases need approval)
gh api -X PUT repos/ORG/NAME/environments/rangesio

# Let the publish workflow open the pull request that records a new package ID
gh api -X PUT repos/ORG/NAME/actions/permissions/workflow \
  -f default_workflow_permissions=read -F can_approve_pull_request_reviews=true
```

The user sets the secret themselves in their own terminal, so the key never passes through you.
`gh secret set` prompts for the value:

```bash
gh secret set RIO_API_KEY --env rangesio --repo ORG/NAME
```

Afterward, confirm the secret exists without reading it:
`gh secret list --env rangesio --repo ORG/NAME`.

Recommend protecting `main` (require pull requests and the validate check) now that the import is
pushed.

## 7. Prove the round trip before the first release

Run the publish workflow manually. A manual run is always a dry run:

```bash
gh workflow run publish-rangesio-package.yml --repo ORG/NAME
gh run watch --repo ORG/NAME "$(gh run list --repo ORG/NAME --workflow publish-rangesio-package.yml --limit 1 --json databaseId -q '.[0].databaseId')"
```

The run summary must say **No differences found**. That proves the YAML rebuilds the live package
exactly, ignoring the tokens the server generates. If it lists changes, run the same comparison
locally with `riocli publish-source --source-dir package --dry-run`, find the cause, and fix it before anyone publishes. Do not publish a release until the
dry run is clean.

## 8. First change and release

Walk the user through one small change with the normal authoring workflow (see `SKILL.md`):
branch, edit a challenge, `build-source`, open a pull request, and merge. Then publish a release:

```bash
gh release create vM01.01 --repo ORG/NAME --title vM01.01 --notes "..."
```

Check that the run summary lists only the expected `Changed:` paths. Confirm the change in the
Ranges.io web UI.

## Notes

- **Edit only in the YAML from now on.** A later publish overwrites edits made in the web UI. If
  someone must edit in the UI, bring the change into the YAML before the next release.
- **Stories and avatars.** Avatar references resolve only inside the package that owns them.
  Publishing over the same package keeps them working. A new package (empty `packageId`) needs the
  avatars uploaded again through the UI, and the new references copied into `package.yaml`.
- **Files.** Package and challenge `files` are references to uploaded files (`riocli list-files`).
  The export does not carry their contents.
- **Starting from a JSON file instead of a live package:** run `riocli export-source --packagefile
  FILE --output-dir package`. `riocli.packageId` stays empty, so the first release creates a new
  package and opens a pull request that records its ID.
