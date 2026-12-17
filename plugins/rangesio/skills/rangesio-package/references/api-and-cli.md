# Package API and riocli

## Installing riocli

```bash
uv tool install git+https://github.com/joswr1ght/riocli          # released code
uv tool install --reinstall --no-cache /path/to/riocli            # a local checkout
```

A local checkout must use `--reinstall --no-cache`. Without them, uv reuses its cached build of
the same version number, and the installed `riocli` silently runs older code. `riocli --version`
prints the installed release, but two builds of the same release print the same version, so after a
local install also run `riocli help` and look for the commands you expect.

## Credentials

Ranges.io issues one API key per workspace on the Development page (<https://ranges.io/development>),
where authors also download the OpenAPI document. `riocli` bundles the package JSON Schema
(`package.schema.v2.json`, published at <https://ranges.io/schema/package.schema.v2.json>) and
validates against it unless `--schema-file` names another copy. A newer riocli release refreshes
the bundled copy. `riocli` reads keys from an INI file, one profile per workspace:

```ini
# ~/.rio/credentials (chmod 600)
[default]
api_key = ...
```

Select a profile with `riocli --profile NAME` or `RIO_PROFILE=NAME`. `riocli --config FILE` reads
another file. Never print, log, or commit a key. If the user keeps the key in a `.env` file, write
it to a credentials file with `umask 077` rather than passing it on a command line.

## API

Base URL `https://ranges.io/api/v1`, header `Authorization: Bearer <key>`.

| Operation | riocli command |
| --- | --- |
| `GET /package` (packages the key's user authored; snapshots excluded) | `list-packages [--detail]` |
| `GET /package/{id}` (summary, permissions, and the full `export`) | `get-package`, `export-package`, `export-source --packageid` |
| `POST /package` (import a new package, created as `draft`) | `add-package`, `publish-source` with an empty `riocli.packageId` |
| `PUT /package/{id}` (replace the whole package) | `update-package`, `publish-source`, `add-debrief-hints`, `delete-debriefs` |
| `PATCH /package/{id}/ready` (make a draft schedulable) | `mark-package-ready` |
| `GET /files` (file IDs the key's user uploaded) | `list-files` |

There is no API to delete, archive, snapshot, or version a package, or to upload files. A new
course version is a new package: create it with `publish-source` (empty `packageId`) or
`add-package`, and keep publishing to it.

Errors are `{"errors": [{"code", "detail", "metadata": {"field": {"pointer"}}}]}`; validation
errors point at the field, for example `groups.0.challenges.2.id`. `riocli` prints them.

## riocli commands

```bash
riocli list-packages --detail                                  # IDs, status, counts
riocli export-package --packageid ID --output-file pkg.json    # never overwrites
riocli validate-package --packagefile pkg.json
riocli update-package --packageid ID --packagefile pkg.json [--dry-run]
riocli add-package --packagefile pkg.json
riocli mark-package-ready --packageid ID
riocli export-source (--packageid ID | --packagefile FILE) --output-dir DIR
riocli build-source --source-dir DIR [--output-file FILE]
riocli publish-source --source-dir DIR [--dry-run]
riocli <command> help
```

`validate-package`, `update-package`, `build-source`, and `publish-source` validate against the
bundled schema; add `--schema-file FILE` only to use another copy. The `*-source` commands take
`--format`; `yaml` is the default and the only format so far.

`--debug` (before the command) prints each request and response to stderr; it includes package
content and answers, so do not paste it into shared places.

## Service behavior to plan around

- **Replacement is wholesale.** A PUT replaces the entire package; anything the file omits is
  removed. Always publish a complete package (the YAML build is one).
- **No conditional writes.** An edit made in the web UI between the GET and the PUT is
  overwritten. Run a dry run first and look for changes nobody made in the YAML.
- **Backups.** `update-package` and `publish-source` save the current export to
  `~/.rio/backups/<id>-<timestamp>.json` before every PUT. Restore one with `update-package
  --packagefile <backup>`.
- **IDs are positional.** The server renumbers groups and challenges by position and rewrites
  references to match. The YAML build already uses positional IDs, so a fresh export matches it.
- **Tokens are generated.** A package without `token` fields is accepted, and the server creates
  them.
- **Readiness.** A new package starts as `draft`. Replacing a `ready` package keeps it `ready`.
  Neither import nor replacement marks a package ready; that is a separate, deliberate step.
- **Archived packages** cannot be replaced. The service reports this, and a nonexistent package
  ID, as `403 APIKEYFORB`; `riocli` checks the package's `package.edit` permission first and
  explains the cause.
- **Timeouts.** Never retry a PUT or POST that timed out; it may have succeeded. Export the package
  (or list packages, after a POST) to check before trying again.
- **The web editor writes CRLF.** Text edited in the UI comes back with `\r\n` line endings.
  `riocli.lineEndings` in `package.yaml` keeps builds consistent with that.
- **The web UI cannot import over an existing package.** Use `publish-source` or `update-package`.
