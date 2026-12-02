# riocli

`riocli` manages Ranges.io packages from the command line, using an AWS CLI style interface.
Authors can use it to export, validate, and update packages, to add or delete debriefs, and perform other operations using the Ranges.io Package API.
Using `riocli` allows authors to keep package JSON data locally under version control, and to review changes before replacing a package on the server.

## Installation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then install `riocli` from GitHub.
The same command works on macOS, Linux, WSL, and Windows, and places `riocli` on the PATH in its own environment.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh          # macOS, Linux, WSL
uv tool install git+https://github.com/joswr1ght/riocli
```

On Windows, install uv from PowerShell with `winget install astral-sh.uv` instead.
If `riocli` is not found after installation, run `uv tool update-shell` and open a new terminal.
`pipx install git+https://github.com/joswr1ght/riocli` also works if you're still using pipx.

Upgrade with `uv tool upgrade riocli`.
Uninstall with `uv tool uninstall riocli`.

## Credentials and profiles

API commands authenticate with a Ranges.io API key.
Ranges.io issues a separate key for each workspace, so `riocli` follows the AWS CLI convention and stores each key as a named profile in one credentials file.

Ranges.io authors can download a key from the [Ranges.io Development page](https://ranges.io/development) after signing in.

### Credentials file

The credentials file is an INI file with one section per profile.
Each section header is the profile name in brackets, followed by an `api_key = value` line:

```ini
[default]
api_key = 0123...

# Second workspace
[sansworkspace]
api_key = 4567...
```

Profile names are case-sensitive; `api_key` is not, and spaces around `=` are optional.
Lines starting with `#` or `;` are comments.
A file containing only a token on its first line, with no section headers, is read as the `default` profile.

The file location depends on the platform:

- macOS, Linux, and WSL: `~/.rio/credentials`
- Windows: `%USERPROFILE%\.rio\credentials`

WSL users should use the WSL home directory, not the Windows one.
The file holds API keys, so restrict it to its owner on macOS, Linux, and WSL:

```bash
mkdir -p ~/.rio && chmod 700 ~/.rio
chmod 600 ~/.rio/credentials
```

On Windows, the file relies on the permissions of the user profile directory.

### Selecting a profile

Select a profile with the global `--profile NAME` option or the `RIO_PROFILE` environment variable.
`--profile` takes precedence over `RIO_PROFILE`, and `default` is used when neither is set.
Global options go before the command name.
`--config FILE` reads a different credentials file, and `--profile` selects a profile within it.

```bash
riocli list-profiles
riocli --profile sansworkspace list-packages
RIO_PROFILE=sansworkspace riocli list-packages
riocli --config ./credentials --profile staging list-packages
```

In PowerShell, set the variable with `$env:RIO_PROFILE = "sansworkspace"`.
`list-profiles` prints profile names without their keys and needs no API access.
An unknown profile, or a profile without an `api_key`, returns an error listing the available profiles.

## Running commands

Run commands with `riocli <command>` after installation.
In a clone of the repository, `uv run riocli.py <command>` and `./riocli.py <command>` run the script directly, using the dependencies declared in its header.
Keep those dependencies in step with `pyproject.toml`.

```bash
riocli help
riocli update-package help
riocli --debug get-package --packageid ID
```

* `--debug` writes API requests and responses to stderr.
* `list-packages` retrieves every page automatically, requesting up to 1000 packages per page.
  It lists only packages authored by the token's user; other members' packages and snapshots are excluded.
* `--detail` adds each package's status, challenge, snapshot, and events-run counts, and its created and updated times.
* `--order-by` sorts on `id`, `name`, `created_at`, or `updated_at`, and `--order-direction` is `asc` or `desc`.
* `list-permissions` and `get-user-identity` retrieve only one result to read the response metadata.

## Package authoring workflow

Export a package, edit the JSON under version control, validate it, and review the replacement before writing it.
`export-package` returns only the package itself; `get-package` retains the full API response envelope.
An export written with `--output-file` never overwrites an existing file.

```bash
riocli export-package --packageid ID --output-file package.json
riocli validate-package --packagefile package.json
riocli update-package --packageid ID --packagefile package.json --dry-run
riocli update-package --packageid ID --packagefile package.json
riocli mark-package-ready --packageid ID
```

Package files can contain a raw export or the API envelope with `package.export`.
`validate-package` reports schema errors with dotted field paths, duplicate group and challenge IDs, and pointer targets that are missing or point to another pointer.
Invalid input returns exit status 1; valid input returns 0.

### Downloading the schema

To validate a package (for example, after making local changes to the JSON) users can use the `validate-package` command.
In order to validate, you will need to download the Ranges.io Author Schema document.

Authors can sign in at the [Ranges.io Development page](https://ranges.io/development) to download the Author Schema.
Use `package.schema.v2.json`, not the OpenAPI document, `package.openapi.json`.

Without `--schema-file`, validation reads `schema/package.schema.v2.json` beside `riocli.py`, regardless of the working directory.
That fallback suits a clone of the repository; after `uv tool install`, pass `--schema-file`.
The ignored `schema/` directory can hold a local copy for development and testing.
An explicit `--schema-file FILE` takes precedence, and relative explicit paths use the working directory.
An invalid explicit path fails without falling back to another schema.

```bash
riocli validate-package --packagefile package.json \
    --schema-file /path/to/package.schema.v2.json
riocli update-package --packageid ID --packagefile package.json \
    --schema-file /path/to/package.schema.v2.json --dry-run
```

Both validation and replacement, including dry runs, require a readable, supported schema.
Commands without a schema-validation step do not require downloaded documentation.

### Replacement and backups

`update-package` replaces a remote package with a local file in these steps:

1. Validate the local file against the schema.
2. Fetch the current remote package and check its permissions for `package.edit`.
   Archived packages, and packages the key cannot edit, are rejected with that explanation instead of the service's generic `APIKEYFORB` error.
3. Print the added, removed, and changed field paths between the remote export and the local file, without answer values.
   Groups and challenges are matched by ID, so an inserted challenge appears as one addition.
4. Stop if there are no differences, or if `--dry-run` was given.
5. Save the unmodified remote export to `~/.rio/backups/{package-id}-{UTC timestamp}.json` and print the backup path on stderr.
6. Send the PUT, then retrieve the stored export and report its status.

`add-debrief-hints` and `delete-debriefs` also replace the package, and they apply the same permission check and backup first.

Keep these limits in mind when replacing a package:

- PUT replaces the entire package; fields omitted from the local file are removed, not merged with remote contents.
- The API provides no conditional writes, so edits made by another author between the GET and PUT can be overwritten.
- A backup failure prevents the PUT, and existing backups are never overwritten.
- A timed-out PUT is never retried because it may already have succeeded.
  Retrieve the stored package with `export-package` before trying again.
- The server can renumber challenge IDs, rewrite references, and remove empty fields.
  Use a fresh export as the next editing baseline instead of expecting an uploaded file to compare equal to stored content.
- If replacement succeeds but verification fails, the command reports that distinction and returns 1.

Exporting again after each replacement keeps the local file in step with what the server stores.

### YAML source

A package export is one large JSON document, which is hard to review in a pull request.
`export-yaml` splits a package into a YAML source directory with one file per challenge, and `build-yaml` assembles it again.
`publish-yaml` builds the source and sends it to the service, so a CI job can release a package from a commit or a release.

```bash
riocli export-yaml --packageid ID --output-dir package
riocli build-yaml --source-dir package --output-file package.json --schema-file package.schema.v2.json
riocli publish-yaml --source-dir package --schema-file package.schema.v2.json --dry-run
riocli publish-yaml --source-dir package --schema-file package.schema.v2.json
```

`export-yaml --packagefile FILE` reads a local export instead of the service, and refuses to write into a non-empty directory.
The source directory has this layout:

```text
package/
  package.yaml                 # package settings, dimensions, triggers, and the ordered group list
  groups/<group>/
    group.yaml                 # group settings and the ordered challenge list
    <challenge>.yaml           # one challenge: titles, briefing, answer, hints, debriefs, penalty
```

- File and directory names are slugs of the challenge and group titles.
  The `groups` list in `package.yaml` and the `challenges` list in each `group.yaml` set the order.
  To add a challenge, add its file and its name to the list; to reorder, edit the list.
  A file that no list names is an error, so a challenge cannot be left out by accident.
- Group and challenge IDs and server tokens are not stored.
  `build-yaml` assigns positional IDs, as the service does, and the service generates tokens.
- Trigger targets, progressive unlock groups, and `pointsTo` refer to groups and challenges as `ref:group:<group>` and `ref:challenge:<group>/<challenge>`.
  They follow the content when challenges move, and a reference to a missing file is an error.
- Multi-line text is written as YAML literal blocks (`|`) with LF line endings, so briefings and hints read as Markdown.
  `riocli.lineEndings` in `package.yaml` records whether the package used CRLF, and `build-yaml` restores it.
- `riocli.packageId` in `package.yaml` names the package that `publish-yaml` replaces, using the same checks, change summary, and backup as `update-package`.
  When it is empty, `publish-yaml` imports a new package and writes the new ID into `package.yaml`; commit that change.

`build-yaml` and `export-yaml --packagefile` need no credentials or network access.
Like `validate-package`, `build-yaml` and `publish-yaml` require the package JSON Schema.
Publishing never marks a package ready.

The [Claude Code plugin](#claude-code-plugin) uses these commands to author challenges and release packages.

### Other commands

```bash
riocli add-package --packagefile package.json
riocli add-debrief-hints --packageid ID
riocli delete-debriefs --packageid ID
riocli list-permissions
riocli list-files
riocli get-user-identity
```

- `add-package` imports a package without schema validation; it retains its existing structural checks.
- `add-debrief-hints` keeps one generated `Answers and Hints` debrief per challenge, preserving authored debriefs and pointer challenges.
  It supports every answer mode, labels regex patterns, and gives Acknowledged challenges no answer section.
- `delete-debriefs` removes all debriefs, including authored content.
- `list-files` shows the file IDs to use in a package's `files` array, with size, upload time, uploader, and checksums.
  It lists only files uploaded by the token's user, so a file missing from the list may still be a valid reference.
  The upload time has no timezone in the API and is printed as returned.
- `mark-package-ready` sends the readiness PATCH, reports the returned status, and succeeds for an already-ready package.
  The service rejects snapshots with `PKGSNAPSHOT`.

Import and replacement never mark a package ready implicitly.
Package deletion remains disabled because the API does not document it.

## Claude Code plugin

The `rangesio` plugin in `plugins/rangesio/` teaches [Claude Code](https://claude.com/claude-code) how to author and release Ranges.io packages with `riocli`.
Its skill covers the package format, answer modes, hints, penalties, groups and triggers, the YAML source layout, and the release workflow.
Install it from this repository's plugin marketplace:

```text
/plugin marketplace add joswr1ght/riocli
/plugin install rangesio@riocli
```

To move an existing package into the YAML workflow, ask Claude Code to "onboard my Ranges.io package into a new repository."
The skill walks through creating a private repository, storing the API key (locally in `~/.rio/credentials`, and in GitHub as the `RIO_API_KEY` environment secret), exporting the package to YAML, adding the release workflows, and confirming a clean dry run before the first release.
After that, ask it to work on the package, for example "Draft two new challenges for Lab 3."
`plugins/rangesio/skills/rangesio-package/templates/` holds the GitHub Actions workflows: one publishes the YAML source when a GitHub release is published, and one validates it on pull requests.

## Testing

Run the regression suite and style checks:

```bash
uv run test_riocli.py
flake8 riocli.py test_riocli.py
```

Tests use mocked API responses, temporary backup directories, test-owned schemas, and a synthetic package fixture modeled on export shapes.
The default suite does not require credentials or downloaded documentation.
An additional fixture check runs when the ignored fallback schema exists or `RIOCLI_TEST_SCHEMA` identifies a downloaded schema; otherwise that check is skipped.

Live write verification should use only a disposable package cloned through the web UI, with a backup taken first.
The regression suite does not perform live API requests.
