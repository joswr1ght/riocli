---
name: rangesio-package
description: Author, review, and release Ranges.io CTF packages with riocli. Use when the user wants to create, update, or review Ranges.io challenges, questions, hints, answers, groups, triggers, or debriefs; convert a package export between JSON and a YAML source directory; onboard an existing package into a new repository with a YAML-driven release workflow; set up or run a release workflow that publishes a package; or look up Ranges.io package schema, answer modes, scoring, penalties, or API behavior.
---

# Ranges.io package authoring

A Ranges.io package is a CTF game: groups of challenges, each with a briefing (the question), an
answer, optional hints, and scoring. Packages are kept under version control as a YAML source
directory and released to Ranges.io with `riocli`. You help the author draft and verify challenges,
edit the YAML, and release it.

## Onboarding an existing package

If the user has a package in Ranges.io (or an exported JSON file) but no repository with its YAML
source yet, walk them through [references/onboarding.md](references/onboarding.md):

1. Check the prerequisites.
1. Store the API key outside the repository.
1. Create and clone a private repository.
1. Export the package and convert it to YAML.
1. Add the workflows and conventions file.
1. Configure the GitHub environment and secret.
1. Prove a clean dry run before the first release.

Use the same guide when the user asks how to start, or when the current directory has no
`package.yaml`.

## Before you start

1. Read the package repository's `AGENTS.md` or `CLAUDE.md`. It records the conventions for this
   package (title format, point values, flag prefix, lab environment, release branch). They
   override the generic guidance here.
1. Confirm `riocli` is installed (`riocli help` lists `build-source`). Install the commit the
   repository's workflows pin (`RIOCLI_REF`), following the Setup section of its `AGENTS.md`;
   without one, use `uv tool install git+https://github.com/joswr1ght/riocli`.
1. Find the YAML source directory (it holds `package.yaml`). Every build validates against the
   package JSON Schema bundled with riocli; never skip validation.
1. If the package has no YAML source yet, onboard it first (see above).

Commands that call the API need an API key in `~/.rio/credentials` (see
[references/api-and-cli.md](references/api-and-cli.md)). Local commands (`export-source --packagefile`,
`build-source`, `validate-package`) need neither a key nor network access. Never print, log, or commit
an API key.

## Authoring session workflow

Work through changes as a conversation, the way an author reviews drafts with a co-author:

1. **Scope the change.** Identify which challenges are affected: new or changed lab content,
   renamed resources, retired material. List them with their file paths and say for each one
   whether it needs a new question, an edit, or no change.
1. **Gather facts from the source material.** Read the lab or course content the challenge is
   based on. When a lab environment is available, work through the steps and verify each answer
   against real output. Never invent an answer, a file name, or a command output.
1. **Draft for review before editing YAML.** Write the drafts to a review Markdown file (or show
   them in the conversation), one section per challenge: short title, long title, briefing, answer
   mode and accepted answers, each hint, penalty, and verification notes (how the answer was
   confirmed). Wait for the author's feedback and revise. Do not change the YAML source until the
   author approves the drafts.
1. **Apply the approved drafts** to the challenge YAML files, add new files to the group's
   `challenges` list, and keep verification notes out of the package (they belong in the review
   file, the commit message, or the PR description).
1. **Build and check:** `prek run --all-files` builds and validates the package, spell checks it,
   and lints the workflows (without prek, run `riocli build-source --source-dir <dir> --output-file
   <tmp>.json`). Fix every error. For a spelling error, fix the text, or add the word to
   `_typos.toml` if it is spelled on purpose (a product name or an answer); never misspell an answer
   to satisfy the checker. Then review `git diff` of the YAML so the author can see exactly what
   changed.
1. **Commit on a branch and open a pull request** (follow the repository's commit conventions). If
   the author wants to preview the effect on the live package, run `riocli publish-source
   --source-dir <dir> --dry-run`; it lists changed field paths without
   printing answers and writes nothing.
1. **Release** by the repository's release process, usually publishing a GitHub release, which
   runs the publish workflow (see [references/release.md](references/release.md)). Publish
   locally with `riocli publish-source` only when the author asks you to, because it replaces the
   live package.

## Writing challenges

Read [references/authoring.md](references/authoring.md) before drafting. The essentials:

- The briefing gives context and ends with one question the player can answer from the lab.
- Hints stop one step short of the answer. A hint can say where to look and which command to
  use, but the player still has to take the last step.
- Accept every reasonable form of a free-text answer (for example `@security-team` and `security-team`).
- Use multiple choice when the free-text answer depends on names or conventions the player has
  not been taught yet. Take the options from the real artifact, and turn on a wrong-answer penalty
  so players cannot guess through the options.
- `shortTitle` is at most 40 characters; `longTitle` at most 250.

## References

- [references/onboarding.md](references/onboarding.md): move an existing package into a new
  repository, with the release workflow, API key setup, and first dry run.
- [references/yaml-source.md](references/yaml-source.md): YAML source layout, `ref:` references,
  adding, moving, and deleting challenges.
- [references/package-format.md](references/package-format.md): package, group, and challenge
  fields, answer modes, scoring, penalties, hints, debriefs, unlocks, and triggers.
- [references/authoring.md](references/authoring.md): how to write briefings, hints, and answers
  that teach, with review checklists.
- [references/api-and-cli.md](references/api-and-cli.md): the Package API, credentials, every
  `riocli` command, and service behaviors to plan around.
- [references/release.md](references/release.md): the GitHub Actions release workflow and how to
  set it up in a package repository.
- [templates/](templates/): the publish and validate workflows, `.gitignore`, the pre-commit hooks,
  `_typos.toml`, a `.claude/settings.json` that enables this plugin, and an `AGENTS.md` starting
  point. The onboarding guide says where each one goes.
