# Package Authoring and Maintenance Plan

## Scope

This plan extends `riocli` into a repeatable workflow for maintaining Ranges.io packages.
An author exports a package, edits it locally under version control, validates it, reviews the change, and replaces the
remote package with a backup in place.
The first milestone is implemented in `riocli.py` and covered by mocked regression tests.
On November 3, 2026, it was also verified against the live service using disposable packages, including replacement and
readiness.
Four features from the API documentation were added afterward; they are described in "Added after the milestone."

The plan keeps the current conventions: a single `riocli.py` file, explicit API and print functions, `argparse`
subparsers with a dispatch chain, AWS CLI style help and errors, `--debug`, and generated-debrief synchronization.
New commands should follow the AWS CLI where it has an equivalent behavior.

## Sources

- Package API contract (`package.openapi.json`), OpenAPI 3.1.1, API version 1.0.0.
- Package document schema (`package.schema.v2.json`), JSON Schema Draft 2020-12.
- Live testing on November 3, 2026, against the disposable packages `SEC504 CTF - J01.3 Clone 1` and
  `riocli trial package 2026-11-03`.

The live testing confirmed several behaviors that the contract does not state.
These findings shape the milestone below and are recorded so later work does not rediscover them.

## Documentation access

Authors can sign in at the [Ranges.io Development page](https://ranges.io/development) to download the API documentation
and package JSON Schema.
These documents are author-supplied files, not repository contents or files distributed with `riocli`.
Locally downloaded copies can remain in the ignored `schema/` directory or another author-selected location.

Commands that perform schema validation should accept an optional `--schema-file FILE`, pointing to the downloaded
package
JSON Schema (`package.schema.v2.json`), not the OpenAPI document (`package.openapi.json`).
When omitted, look for `schema/package.schema.v2.json` beside `riocli.py`.
An explicit path takes precedence; an invalid explicit path should fail rather than fall back to another schema.
There is no bundled schema or automatic download.
Once the schema is downloaded, local validation needs neither a token nor network access.

## Observed API behavior

**Writes change content beyond the request**

The server renumbers challenge IDs by position and rewrites references to match.
It also drops some empty fields; a story actor's `"avatar": ""` was removed by a PUT that did not touch it.
A package that has been written once will not compare equal to the file that was uploaded.

**Authorization errors hide the real cause**

A PUT to an archived package and a GET of a nonexistent package ID both return `403 APIKEYFORB`, not a status-specific
or `PKGNOTFOUND` error.
The organisation-level permissions reported by the package list (`package.import`, `package.list_authored`,
`package.view_authored`, `list_files`) do not include an edit permission.
The single-package GET reports permissions scoped to that package instead: `package.edit` for a writable draft or ready
package, and an empty list for an archived package.
Checking for `package.edit` before a PUT gives a clear error where the service would return only `APIKEYFORB`.

**Readiness and import behave as documented**

`POST /package` returned `201 Created` for a new package, which started as a draft.
`PATCH /package/{packageId}/ready` changed a draft to ready, and a second call returned ready again without an error.
Replacing a ready package with PUT left it ready; replacement does not reset readiness.

**The downloaded schema matches live exports**

A full live export with 98 challenges validates against `package.schema.v2.json` with no errors before and after a
write.
Live challenge IDs are strings, matching the schema. Regression fixtures now use strings as well.

**Packages use many answer modes**

The test package contains Prefixed (39), Case sensitive (15), Acknowledged (13), Multiple choice (12), Case insensitive
(10), Regex (8), and Integer (1) challenges.
The schema allows either a single `answer` or an `answers` list, depending on the mode.

These behaviors mean that comparisons should run against a fresh export, that write failures need clearer errors than
the server provides, and that schema validation is a reliable foundation for local checks.

## First milestone

The milestone has seven items, ordered so that each builds on the one before it.
The first four are small and independently useful; the last three form the reviewed replacement workflow.

### 1. Fetch every page in `list-packages`

The package list returns 20 results per page by default. Previously, `list-packages` printed only the first page with no
indication that more exist.
Following the AWS CLI, `list-packages` should fetch every page by default.
Requesting the documented maximum of 1000 results per page keeps this to one request for most authors.

Follow `request.pagination.nextPage` until it is null, and stop if a page number repeats so a clamped response cannot
loop.
Add `--max-items` only if an author needs a shorter list; do not add `--page`.
`--order-by` and `--order-direction` were later added; see "Added after the milestone."
`list-permissions` and `get-user-identity` also call the list endpoint and should request a single result, since they
read
only the response envelope.

### 2. Add `export-package`

Add `export-package --packageid ID [--output-file FILE]`, returning only `package.export`.
This is the document that `add-package` and `update-package` accept, which makes it suitable for version control.
Without `--output-file`, write the JSON to stdout. With it, refuse to overwrite an existing file.
`get-package` stays unchanged as the way to see the full response envelope.

Factor the file reading and envelope unwrapping in `addpackage()` into a shared function so every command that reads a
local package accepts both the raw export and the API envelope.

### 3. Back up before every write

`add-debrief-hints` and `delete-debriefs` already replace the whole package, and `update-package` will as well.
Before each PUT, save the current export to `~/.rio/backups/{package-id}-{UTC timestamp}.json`.
If the backup cannot be written, raise `RiocliError` and do not send the PUT.
Print the backup path on stderr so stdout stays usable in scripts.

### 4. Handle every answer mode in generated debriefs

The previous debrief code read only `answer.answers`, so challenges that used the single `answer` field received no
debrief and no warning.
It also listed Regex answers as if they were literal flags.

Support both answer shapes, and decide per mode what the debrief shows:

- Prefixed: the reconstructed flag, as today.
- Regex: the pattern, labeled as a regex pattern so players do not mistake it for a literal answer.
- Acknowledged: no answer section, since there is nothing to submit.
- Multiple choice: only the options marked correct.
- Integer: the value, including zero.

Each mode should get a regression test using the shapes found in the live export.
This is a correction to an existing command, which is why it comes before the new validation and replacement commands.

### 5. Add `validate-package`

Add `validate-package --packagefile FILE [--schema-file FILE]` to validate a local package against the author-supplied
package
JSON Schema without a token or network access.
Add `jsonschema` to the inline script metadata, and report every failure with a dotted path matching the server's
`metadata.field.pointer` convention.
Return 1 for an invalid package and 0 for a valid one.

After the schema check, add only the semantic checks the server is known to enforce: unique group and challenge IDs, and
pointer challenges that resolve to an existing non-pointer challenge.
The server remains authoritative; the local check exists to catch errors quickly and without credentials.
Authoring warnings such as missing hints can be added later behind a `--strict` option.

Read the schema at run time from `--schema-file`, or from `schema/package.schema.v2.json` beside `riocli.py` when
omitted.
Resolve explicit relative paths against the working directory; resolve the fallback relative to the script location.
Report unreadable files, malformed JSON, and invalid or unsupported schemas through `RiocliError`.
If the fallback file is missing, raise `RiocliError` explaining both the `--schema-file` option and the Development page
download location. Never skip validation because a schema is unavailable.
Do not fetch remote references during validation; unresolved external references should produce a clear error.

### 6. Add `update-package`

Add `update-package --packageid ID --packagefile FILE [--schema-file FILE] [--dry-run]`.
The command should run in this order:

1. Validate the local file using the explicit or fallback schema and the same checks as `validate-package`.
2. Fetch the remote package. If its status is `archived`, or its permissions do not include `package.edit`, raise a
   clear error instead of sending a PUT that returns `APIKEYFORB`.
3. Show a field-path summary of the differences between the fresh remote export and the local file.
   Match list items that have unique IDs, such as groups and challenges, by ID so an insertion is reported once.
4. If there are no differences, stop without writing a backup or sending a PUT. With `--dry-run`, stop here as well.
5. Save a backup as described in item 3, then send the PUT.
6. Fetch the stored export again and report its status, since the PUT response is only a summary.

The local file should be a complete export; omitted fields are removed by the server, not preserved.
The contract documents no conditional writes, so another author's edit between the fetch and the PUT will be
overwritten.
The help text should state that limitation. Do not retry a PUT after a timeout, because the first request may have
succeeded.

A separate `diff-package` command is not needed.
Comparing two local files is covered by exporting and using `git diff`, and comparing local to remote is covered by
`update-package --dry-run`.
A schema is required for both a dry run and a real replacement, using the same lookup rules as `validate-package`.
Commands without a schema-validation step do not require downloaded documentation.

### 7. Add `mark-package-ready`

Add `mark-package-ready --packageid ID`, sending the documented PATCH with no body.
Report the returned status, treat an already-ready package as success, and pass through the service's `PKGSNAPSHOT`
error.
Import and replacement should not mark a package ready implicitly.

This command was verified live on a disposable package, including the already-ready case.

## Added after the milestone

These features come from the API documentation and were added after the milestone was complete:

- `list-packages --detail` prints each package's status, challenge, snapshot, and events-run counts, and its created
  and updated times.
- `list-packages --order-by` and `--order-direction` pass the documented `orderBy` and `orderDirection` parameters.
- `list-files` shows the file IDs that a package's `files` array references, with size, upload time, uploader, and
  checksums. It lists only the calling user's uploads, and the upload time has no timezone.
- `update-package`, `add-debrief-hints`, and `delete-debriefs` check the package's permissions for `package.edit`
  before writing a backup or sending a PUT. The check is skipped when the response has no permissions list.
- `export-yaml`, `build-yaml`, and `publish-yaml` keep a package as a YAML source directory with one file per
  challenge, rebuild it with positional IDs and `ref:` references resolved, and publish it by replacing the package in
  `riocli.packageId` or importing a new one and recording its ID.

The documentation's `GET /development/spec/package-openapi` download was not added.
Its inlined package schema is incomplete and cannot replace the downloaded `package.schema.v2.json`.

## Testing

Each item should add regression tests using the existing `unittest` and mocked-request approach.
Replace the integer challenge IDs in the current fixtures with strings, and add a fixture drawn from a real export that
includes pointer challenges, stories, parameters, and every answer mode.
Use small test-owned schemas for validation unit tests rather than committing downloaded documentation.
Cover explicit-path precedence, the script-relative fallback from another working directory, missing and invalid schema
files, and offline operation.
The default regression suite should not require author downloads. Checks against the downloaded package schema can use
an
explicit path or the ignored fallback file and should be skipped when neither is available.
Run `uv run test_riocli.py` and `flake8 riocli.py test_riocli.py` before each commit.

Live write tests should run only against a disposable package created by cloning in the web UI, with a backup taken
first.
Archived packages reject writes and cannot be used for this purpose.

## Backlog

These ideas are not designed yet and should be revisited only when an author needs them:

- `--output json` as a global option, following the AWS CLI, once a script needs structured output.
- `inspect-package` summaries and authoring warnings for `validate-package --strict`.
- Facilitator solution export, package scaffolding, parameter editing, and scoped bulk edits.
- Helping authors refresh their local documentation downloads without bundling the documents in the repository.
- The separate Event API, which documents `GET /available-packages` and requires a key entitled to it.

The contract documents no package deletion, archiving, file upload or download, or snapshot creation.
`delete-package` should stay disabled, and none of these operations should be inferred from status values or metadata.
Keeping the backlog this short leaves the first milestone focused on the export, validate, and replace workflow.
