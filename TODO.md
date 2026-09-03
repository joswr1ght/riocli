# Known Issues

Found while scripting Ranges.io package round-trip tests against the API, September 3, 2026.
Listed in the order worth fixing.

## `--config` is parsed but never used

`_parse_process()` builds the `-c/--config` argument and defaults it to
`~/.rio/credentials`, then calls `readcredentials()` with no argument at line 646.
`readcredentials()` falls back to the same default whenever its parameter is empty, so
`args.config` is discarded and a credentials file passed on the command line is silently
ignored. Anyone holding tokens for more than one Ranges.io account gets the wrong one with
no indication that the flag did nothing.

    token = readcredentials(args.config)

## `deletepackage()` drops into the debugger

Lines 229 and 230 leave an `import pdb` and a `pdb.set_trace()` in the function body,
before the return. The `delete-package` subparser is commented out and the API did not
support the operation as of the note in the source, so nothing reaches this today. It
becomes an interactive debugger in a command line tool the moment the subparser is
uncommented. Worth removing now rather than rediscovering later.

## HTTP status is never checked

No call site inspects `response.status_code` or calls `raise_for_status()`. A 401 from an
expired token or a 500 from the platform is handed to `json.loads()` and surfaces as a
`KeyError` on a missing `packages` or `request` key, or as a decode error, depending on
what the server returned. The failure is real but the message points at the wrong thing.

A single helper that checks the status and reports the endpoint, the code, and the response
body would cover every command, since all seven share the same three request shapes.

## Every command exits zero

`_parse_process()` prints the server response and returns. `add-package` prints an error
body and still exits 0, so a failed upload is indistinguishable from a successful one to
anything calling the tool from a script or a CI job. Returning a non-zero status on an
error response would make the tool composable.

## Note on API behavior

Two behaviors confirmed by experiment, relevant because `add-debrief-hints` and
`delete-debriefs` both read a package, mutate it, and PUT the whole thing back.

`PUT /package/{uuid}` replaces package contents wholesale rather than merging, so the
read-modify-write pattern those commands use is the correct one. Anything dropped from the
JSON is dropped from the package.

The server reassigns challenge ids by position on write, discarding authored values, and
rewrites trigger and group-unlock references to match. A package whose challenge ids are
already contiguous and positional round-trips unchanged; one with gaps comes back
renumbered, with its cross-references still pointing at the intended content.
