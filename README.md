# riocli

`riocli` manages Ranges.io packages from the command line, using an AWS CLI style interface.
All application code lives in `riocli.py`.

## Running commands

Run commands with `uv run riocli.py <command>` or `./riocli.py <command>`.
Both forms use `uv` to resolve the dependencies declared in the script.
API commands read the token from the first line of `~/.rio/credentials`, or from the file supplied with `--config`.
Local validation needs neither credentials nor network access.

```bash
./riocli.py help
./riocli.py update-package help
./riocli.py --config credentials list-packages
./riocli.py --debug get-package --packageid ID
```

`--debug` writes API requests and responses to stderr.
`list-packages` retrieves every page automatically, requesting up to 1000 packages per page.
It lists only packages authored by the token's user; other members' packages and snapshots are excluded.
`--detail` adds each package's status, challenge, snapshot, and events-run counts, and its created and updated times.
`--order-by` sorts on `id`, `name`, `created_at`, or `updated_at`, and `--order-direction` is `asc` or `desc`.
`list-permissions` and `get-user-identity` retrieve only one result to read the response metadata.

## Package authoring workflow

Export a package, edit the JSON under version control, validate it, and review the replacement before writing it.
`export-package` returns only the export document; `get-package` retains the full API response envelope.
An export written with `--output-file` never overwrites an existing file.

```bash
./riocli.py export-package --packageid ID --output-file package.json
./riocli.py validate-package --packagefile package.json
./riocli.py update-package --packageid ID --packagefile package.json --dry-run
./riocli.py update-package --packageid ID --packagefile package.json
./riocli.py mark-package-ready --packageid ID
```

Package files can contain a raw export or the API envelope with `package.export`.
`validate-package` reports schema errors with dotted field paths, duplicate group and challenge IDs, and pointer targets
that are missing or point to another pointer.
Invalid input returns exit status 1; valid input returns 0.

### Downloading the schema

Authors can sign in at the [Ranges.io Development page](https://ranges.io/development) to download the package JSON Schema.
Use `package.schema.v2.json`, not the OpenAPI document, `package.openapi.json`.
The downloaded documentation is not distributed with this repository.

By default, validation reads `schema/package.schema.v2.json` beside `riocli.py`, regardless of the working directory.
The ignored `schema/` directory can hold a local copy for development and testing.
An explicit `--schema-file FILE` takes precedence, and relative explicit paths use the working directory.
An invalid explicit path fails without falling back to another schema.

```bash
./riocli.py validate-package --packagefile package.json --schema-file /path/to/package.schema.v2.json
./riocli.py update-package --packageid ID --packagefile package.json --schema-file /path/to/package.schema.v2.json --dry-run
```

Both validation and replacement, including dry runs, require a readable, supported schema.
Validation never downloads schemas or external references.
Commands without a schema-validation step do not require downloaded documentation.

### Replacement and backups

`update-package` validates the local file, fetches the current remote export, and prints added, removed, and changed field
paths without displaying answer values.
Lists of objects with unique IDs, such as groups and challenges, are compared by ID, so an inserted challenge appears as
one addition rather than a change to every later challenge.
`--dry-run` stops after this comparison and writes neither a backup nor a replacement.
When there are no differences, nothing is written.

Before any PUT, including `add-debrief-hints` and `delete-debriefs`, the package's permissions are checked for
`package.edit`.
Archived packages, and packages the key cannot edit, are rejected with that explanation instead of the service's generic
`APIKEYFORB` error.

Every PUT, including `add-debrief-hints` and `delete-debriefs`, first saves the unmodified remote export to
`~/.rio/backups/{package-id}-{UTC timestamp}.json`.
The backup path is printed on stderr.
A backup failure prevents the PUT, and existing backups are never overwritten.

PUT replaces the entire package. Fields omitted from the local file are removed, not merged with remote contents.
The API provides no conditional writes, so edits made by another author between the GET and PUT can be overwritten.
A timed-out PUT is never retried because it may already have succeeded.
Retrieve the stored package with `export-package` before deciding whether to try again.

After replacement, `update-package` retrieves the stored export and reports its status.
The server can renumber challenge IDs, rewrite references, and remove empty fields.
Use a fresh export as the next editing baseline instead of expecting an uploaded file to compare equal to stored content.
If replacement succeeds but verification fails, the command reports that distinction and returns 1.

### Other commands

```bash
./riocli.py add-package --packagefile package.json
./riocli.py add-debrief-hints --packageid ID
./riocli.py delete-debriefs --packageid ID
./riocli.py list-permissions
./riocli.py list-files
./riocli.py get-user-identity
```

`list-files` shows the file IDs to use in a package's `files` array, with size, upload time, uploader, and checksums.
It lists only files uploaded by the token's user.
A file missing from the list may still be a valid package reference.
The upload time has no timezone in the API and is printed as returned.

`add-package` imports a package without schema validation; it retains its existing structural checks.
`add-debrief-hints` synchronizes generated answers-and-hints debriefs while preserving authored debriefs and pointer
challenges.
It supports scalar and list answers across all answer modes, labels regex patterns, and retains integer zero.
Acknowledged challenges do not receive an answer section.
`delete-debriefs` removes all debriefs, including authored content.

Import and replacement do not mark packages ready implicitly.
`mark-package-ready` sends the readiness PATCH, reports the returned status, and succeeds for an already-ready package.
The service rejects snapshots with `PKGSNAPSHOT`.
Package deletion remains disabled because it is not documented by the API.

## Testing

Run the regression suite and style checks:

```bash
uv run test_riocli.py
flake8 riocli.py test_riocli.py
```

Tests use mocked API responses, temporary backup directories, test-owned schemas, and a synthetic package fixture modeled
on export shapes.
The default suite does not require credentials or downloaded documentation.
An additional fixture check runs when the ignored fallback schema exists or `RIOCLI_TEST_SCHEMA` identifies a downloaded
schema; otherwise that check is skipped.

Live write verification should use only a disposable package cloned through the web UI, with a backup taken first.
The regression suite does not perform live API requests.
