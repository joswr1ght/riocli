# YAML source

`riocli export-source` splits a package into one YAML file per challenge so changes are easy to
review, and `riocli build-source` assembles the files into the JSON export that Ranges.io imports.
YAML is the default (and so far only) `--format` of the `*-source` commands.

## Create the source

```bash
# From the live package; records its ID in riocli.packageId
riocli export-source --packageid PACKAGE_ID --output-dir package

# From an export file; riocli.packageId stays empty, so the first publish creates a new package
riocli export-source --packagefile package_export.json --output-dir package
```

`export-source` refuses to write into a non-empty directory. Commit the directory as the start of the
package history.

## Layout

```text
package/
  package.yaml               # package settings, dimensions, triggers, stories, and the group order
  groups/<group>/
    group.yaml               # group settings and the challenge order
    <challenge>.yaml         # one challenge
```

`package.yaml` begins with a `riocli` block that is not part of the package:

```yaml
riocli:
  packageId: 0b6f...         # package that publish-source replaces; empty means create a new one
  lineEndings: crlf          # crlf, lf, or mixed
groups:
- getting-started            # directory names under groups/, in package order
- web-application
```

Each `group.yaml` lists its challenge files (without `.yaml`) in order:

```yaml
name: Getting Started
orderMode: Manual
unlock:
  mode: Unlocked
challengePenalty:
  enabled: true
  freeAttempts: 1
  maximumPenalties: 5
  pointPenalty: 1
challenges:
- lab-1-find-the-config-file
- lab-1-count-the-users
```

A challenge file puts the fields authors edit most at the top:

```yaml
shortTitle: Lab 1 - Count the Users
longTitle: Lab 1 - Count the Users
difficulty: Introductory
briefing: |-
  In the **Getting Started** exercise, you signed in to the admin console ...

  How many user accounts does the console list?
answer:
  answers:
  - correct: true
    dimensions:
    - id: package_1_dimension_1
      value: 10
    state: Enabled
    value: 3
  mode: Integer
hints:
  options:
  - title: Hint 1
    content: |-
      ...
  penalty: 1
```

## Rules

- **Text.** Multi-line text is a literal block (`|-`), written as Markdown with LF line endings.
  Keep each paragraph on one line, as exports from the web editor do; a line break inside a
  paragraph can render as a hard break. Quote
  single-line values that YAML would otherwise read as another type: `'3'`, `'yes'`, `'@team'`,
  `'null'`. An `Integer` answer value must be an unquoted number.
  When an export mixes LF and CRLF, `lineEndings: mixed` keeps each string's line endings, and
  strings with CRLF are written as quoted escapes, which are harder to edit. A source exported
  before `mixed` existed may say `crlf`; export it again to fix that.
- **IDs.** Group and challenge files carry no `id` or `token`. `build-source` numbers groups
  `package_1_group_N` and challenges `package_1_group_N_challenge_M` by position, which is also what
  the service does on import, and the service generates tokens. Other IDs (dimensions, triggers,
  conditions, effects, stories) stay as written in `package.yaml`.
- **References.** Fields that name a group or challenge (`targets` in trigger conditions and
  effects, `groups` in a progressive unlock, `pointsTo`) use `ref:group:<group>` and
  `ref:challenge:<group>/<challenge>`, where the names are file and directory names. They follow
  the content when it moves. A reference to a missing file fails the build.
- **Order.** The lists in `package.yaml` and `group.yaml` set the order. A YAML file or group
  directory that no list names fails the build, so nothing is dropped by accident.

## Common changes

- **Add a challenge:** copy a similar challenge file in the same group, name it with a slug of its
  short title (`lab-2-locate-the-backup.yaml`), edit it, and add the name to the group's
  `challenges` list where it should appear.
- **Move a challenge** within a group: reorder the list. Between groups: move the file, move its
  name between the two lists, and update any `ref:challenge:` that names it.
- **Rename a file:** rename it, update the list entry, and search for `ref:challenge:<group>/<old>`.
- **Delete a challenge:** delete the file, remove its list entry, and remove or update every
  reference to it (`git grep 'ref:challenge:<group>/<name>'`).
- **Change points:** edit `answer.answers[].dimensions[].value` for the correct answers. Multiple
  choice distractors keep `0`.

## Build and compare

```bash
riocli build-source --source-dir package --output-file /tmp/package.json
riocli publish-source --source-dir package --dry-run
```

The dry run compares the build with the live package and lists changed field paths, without
answer values. Changes nobody made in the YAML (for example, someone edited the package in the
web UI) mean the live package has drifted: export it to a temporary directory with
`export-source --packageid`, compare it with the source, and bring the wanted edits into the YAML
before publishing, because a publish replaces the whole package.
