# Writing challenges

A challenge rewards a player for doing and understanding the work, not for searching the
briefing. These rules come from reviewing CTF packages with course authors. The package
repository's `AGENTS.md` can add to them or override them.

## Briefing

- Start with context: the exercise or scenario the challenge builds on and what the player has
  already done. Name the system, repository, file, or tool to work with.
- End with exactly one question. If a challenge needs two answers, make two challenges.
- Say what form the answer takes when it is not obvious: "Enter the number of ...", "Enter the
  file name, without the path", "Submit the flag".
- Do not put the answer, or a value that leads straight to it, in the briefing.
- Keep the briefing about the question. Recovery steps (an expired token, a job to re-run, a
  service to restart) go in the first hint.
- Ask about something the exercise does not spell out: a value in a file the player worked with,
  a setting next to the one they changed, the consequence of a step. A question whose answer is
  printed in the lab instructions only tests reading.
- When the course offers parallel paths (for example, an AWS and an Azure version of a lab),
  either write one challenge per path or say how a player who took the other path gets the data,
  for example: "If you completed the Azure version, clone the repository and run the scanner
  yourself."
- Use the course's names for things exactly (repository paths, product names, labels) and check
  them against the current material, since courses rename things between versions.

## Hints

- Order hints from least to most help. A typical pair: the first hint says where to look and
  handles any recovery steps; the second names the command or approach.
- **Stop one step short of the answer.** The last hint can give the command to run or the line
  to look at, but never the output, the value, or the option to pick. The player still takes the
  final step.
- Every hint must still be true for the current environment. A hint with a wrong command costs
  the player points and trust.
- Each hint costs `hints.penalty` points, so every hint should be worth its cost.

## Answers

- Verify every answer in a real environment and record how: the command, the output, the date,
  and the environment version. Keep verification notes out of the package (a review file, a commit
  message, or the PR description).
- Accept every reasonable form: with and without a leading `@` or `/`, with and without a file
  extension (`scan.sh` and `scan`), singular and plural if both are natural. Use `Case
  insensitive` for typed names unless case is the point.
- Use `Integer` for counts. Count from the environment as the player will see it, including
  anything earlier steps create.
- Use `Prefixed` for flags and secrets the player finds verbatim, so a partial copy does not score.
- Use `Multiple choice` when a free-text answer would depend on names or conventions the player
  has not been taught yet, or has too many spellings to list. Take every option from the real
  artifact (resource types in the file, values from the output), so a distractor is plausible
  rather than silly. Set `random: true` and a challenge `penalty` with `freeAttempts: 0` so the
  options cannot be tried one by one for free. Four options is typical.
- Points follow the package's convention for each difficulty; check the neighboring challenges
  before choosing a value.

## Titles

- `shortTitle` is at most 40 characters. Follow the package's prefix convention (for example
  `Lab 1.3 - ...`) so the challenge list reads in course order.
- `longTitle` can repeat the short title or expand it.
- Name the YAML file with a slug of the short title.

## Review checklist

Before asking the author to approve a draft:

- [ ] The briefing ends with one question, and the answer is not in the briefing.
- [ ] Every name, path, and command matches the current course material.
- [ ] The answer was verified in an environment, and the notes say how.
- [ ] Every reasonable form of the answer is accepted.
- [ ] Hints go from least to most help, and the last hint stops one step short.
- [ ] Multiple choice options come from the real artifact, and wrong answers cost points.
- [ ] `shortTitle` fits in 40 characters and follows the title convention.
- [ ] The difficulty and points match neighboring challenges.

## Draft format

Present each draft so the author can review it in one pass:

```markdown
### Lab 2 - Locate the Backup (new, after "Lab 2 - Restore Access")

**Short title:** Lab 2 - Locate the Backup
**Difficulty / points:** Easy / 10
**Briefing:**
> In the **Restoring Access** exercise, you ... Which storage bucket holds the nightly backup?

**Answer:** Case insensitive: `example-backup-nightly`, `s3://example-backup-nightly`
**Hint 1:** If your session expired, ...
**Hint 2:** List the buckets with `aws s3 ls` and look for ...
**Verified:** 2026-12-01 on a fresh environment, `aws s3 ls` output ...
```
