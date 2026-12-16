# Package format

The package export is a JSON document validated by `package.schema.v2.json` (JSON Schema draft
2020-12), which riocli bundles. This is a working summary; the schema is authoritative. Look up a
field in it with, for example,
`curl -fsSL https://ranges.io/schema/package.schema.v2.json | jq '."$defs".challenge'`.

## Package

| Field | Notes |
| --- | --- |
| `name` | Required, 1-100 characters. Shown to event organizers. |
| `scoringMode` | Required. Only `Infinite`. |
| `groups` | Required. Ordered list of groups. |
| `dimensions` | Scoring dimensions. One has `isPrimary: true`, usually `Points` with unit `pts`. Answers award values per dimension ID. |
| `triggers` | Rules that react to player progress (see below). |
| `stories` | Chat-style stories unlocked by triggers. Actor avatars are server references that resolve only inside the package that owns them. |
| `challengeHintsRevealMode` | `Allow hint reveals` or `Do not allow hint reveals`. |
| `primaryDimensionDisplayMode` | `Max` shows the challenge's maximum points; `Hidden` hides them. |
| `scoreRankingMode` | `Primary only` or `All dimensions`. |
| `parameters` | Name/value pairs, names alphanumeric plus `_`, not starting with `RIO_`. |
| `files` | Package files by file ID (`riocli list-files`). The export does not carry file contents. |
| `notes` | Author notes, up to 20,000 characters. Not shown to players. |
| `token` | Server-generated. Omit it; the YAML source never stores it. |

## Group

| Field | Notes |
| --- | --- |
| `name` | Required, 1-100 characters. |
| `intro` | Required (can be empty). Markdown shown above the group's challenges. |
| `orderMode` | `Manual` (any order), `Sequential` (one at a time, in order), or `Random`. |
| `unlock` | `{mode: Unlocked}`, `{mode: Locked}` (opened by a `GROUP_UNLOCK` trigger effect), `{mode: Progressive, groups: [...], percentage: 1-100, inclusionMode: Any or All}` (opens after that percentage of the named groups is solved; `previous_group` names the preceding group), or `{mode: Timed, days, hours, minutes}`. |
| `challengePenalty` | Default wrong-answer penalty for the group's challenges (see Penalties). |
| `challengeAttemptLimit` | `{enabled: false}` or `{enabled: true, maximumAttempts: N}`. |

## Challenge

| Field | Notes |
| --- | --- |
| `shortTitle` | Required, 1-40 characters. The challenge list shows it. |
| `longTitle` | Required, 1-250 characters. The challenge page shows it. |
| `difficulty` | `Introductory`, `Easy`, `Medium`, `Hard`, or `Extreme`. |
| `briefing` | Markdown, up to 20,000 characters. The question. |
| `answer` | Answer mode and accepted answers (see below). |
| `hints` | `{options: [{title, content}], penalty: N}`. `penalty` is the number of points each hint costs. |
| `debriefs` | Markdown shown after an answer (see below). |
| `penalty` | Per-challenge wrong-answer penalty, overriding the group's. `null` uses the group's. |
| `attemptLimit` | Per-challenge attempt limit, or `null`. |
| `externalReference` | One URL (up to 100 characters), rendered as a link on the challenge. |
| `files` | Challenge files by file ID. |
| `tags`, `customTags` | Labels. |
| `notes` | Author notes, not shown to players. |
| `primaryDimensionDisplayMode` | Usually `Package default`. |
| `pointsTo` | Makes this a pointer to another challenge; a pointer has no answer of its own. |

Markdown in briefings, hints, and debriefs renders as on the web: fenced code blocks, inline code,
bold, lists, links, and images from HTTPS URLs (images cannot be embedded). `{{ RIO_* }}`
expansion variables are interpolated, for example `{{ RIO_CHALLENGE_POINTS }}` or
`{{ RIO_PLAYER_NAME }}`.

## Answers

```yaml
answer:
  mode: Case insensitive
  answers:
  - correct: true
    state: Enabled
    value: security-team
    dimensions:
    - id: package_1_dimension_1
      value: 10
  - correct: true
    state: Enabled
    value: '@security-team'
    dimensions:
    - id: package_1_dimension_1
      value: 10
```

Each entry in `answers` is one accepted (or, with `correct: false`, recognized but wrong) value.
`dimensions` gives the points each dimension awards; an incorrect answer cannot award positive
points. Older exports use `points` instead of `dimensions`, or a single `answer` value instead of
the `answers` list.

| Mode | Value and behavior |
| --- | --- |
| `Case sensitive` | Exact string match. |
| `Case insensitive` | String match ignoring case. Prefer it for names a player types. |
| `API case sensitive` | Case-sensitive match whose differences from `Case sensitive` are not documented. Use `Case sensitive` unless the author asks for it. |
| `Integer` | A number. The value must be a JSON number (`3`, not `'3'`). |
| `Prefixed` | A flag. `prefix: CTF` with value `0b5c...` accepts `CTF{0b5c...}`. Use for secrets the player finds verbatim. |
| `Regex` | The value is a regular expression. Add `validation: {pattern, message, tip}` to check input format before grading. |
| `Multiple choice` | Every option is an `answers` entry; the correct one has `correct: true` and the points, distractors `correct: false` and `0`. `random: true` shuffles the options; `false` keeps file order. |
| `Date time` | A date and time value. |
| `IPv4` | An IPv4 address. |
| `Acknowledged` | No answer; the player clicks a button labeled with `text`. Use for instructions. |

## Penalties

A penalty subtracts points for wrong answers:

```yaml
penalty:
  enabled: true
  freeAttempts: 0        # wrong answers allowed before penalties start
  maximumPenalties: 5    # cap on penalties, or null for no cap
  pointPenalty: 1        # points lost per penalized wrong answer
```

Groups set the default (`challengePenalty`); a challenge's `penalty` overrides it. Multiple choice
challenges need `freeAttempts: 0` so players cannot try every option without cost. Hints cost
`hints.penalty` points each.

## Debriefs

```yaml
debriefs:
- title: Debrief
  activationMode: Any correct answer     # or All answers, Any incorrect answer, Specific answers
  content: |-
    Markdown shown once the debrief activates.
```

`Specific answers` requires `activatingAnswers`, a list of answer values as strings (an `Integer`
answer `3` is listed as `'3'`). `riocli add-debrief-hints` generates an "Answers and Hints" debrief
for every challenge, and `riocli delete-debriefs` removes all debriefs.

## Triggers

```yaml
triggers:
- id: package_1_trigger_1
  trigger_name: networking-complete
  enabled: true
  activation_mode: All                   # All or Any of the conditions
  activation_limit: null
  achievement: null
  conditions:
  - id: package_1_trigger_1_condition_1
    type: GROUPS                         # GROUPS, CHALLENGES, POINTS, TRIGGERS
    targets:
    - ref:group:networking
    activation_percentage: 100
    activation_type: All
  effects:
  - id: package_1_trigger_1_effect_1
    type: GROUP_UNLOCK                   # GROUP_UNLOCK, STORY_UNLOCK, NOTIFICATION, BANNER_NOTIFICATION, ...
    run_for: Scorer
    targets:
    - ref:group:advanced-networking
```

`CHALLENGES` conditions take `attempt_status` (`Correct answer`, `Incorrect answer`, or
`Specific answer`). `POINTS` conditions take `threshold`. A locked group stays locked until a
`GROUP_UNLOCK` effect opens it, so a new locked group needs a trigger.
