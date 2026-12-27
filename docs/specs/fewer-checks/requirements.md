# Fewer checks — Requirements

**Status:** Approved
**Last Updated:** 2026-12-26

## Problem Statement

A review of 388 merged pull requests with 41 run records counted what each check of a ship run did. Mutation
tests, import rules and the second reviewer ran in none of them. The test list check ran in one and found
nothing. Nobody chose the `strict` profile. These checks still cost every reader: nine settings, a third
column in every table, and three stages in each picture.

## Goals

- **G1** The harness holds only checks that runs use.
- **G2** One dial, the effort level, says how careful a run is.
- **G3** Nothing that worked before breaks for a repository that upgrades.

## Out of Scope

- Exploratory QA, the diff review, the tester, the critic, and the test, read-only and proof gates. They stay.
- Skills that no pull request shows in use. A run on a person's own computer may use them, and the review
  could not see those.

## Acceptance Criteria

- **FC-1** The mutation gate, the boundary gate, the second-opinion review, `gate-tests.py listed`, and the
  `strict` profile with its two-agent tests are gone from the scripts, the skills, the standards and the docs.
- **FC-2** These settings are gone from the schema: `commands.mutate`, `pipeline.mutate`, `pipeline.profile`,
  `boundaries`, `review.secondOpinion` (`command`, `name`, `timeout`), `test.suiteList`, `test.suiteExclude`.
- **FC-3** Given a config that still has them, then every script works as if they were not there.
- **FC-4** Given `pipeline.profile` is `strict` or `fast` and `pipeline.effort` is not set, then
  `effort.py start` prints one note that names the effort level to set. It prints none when the effort is set.
- **FC-5** Given a pull request body from an older version, with the profile `strict` or with stages that no
  longer exist, then `ledger.py check` reads it and checks it as `standard`.
- **FC-6** `/sdd:codify` puts a rule in a lint rule or a test where it used an import rule.
- **FC-7** `gate-readiness.py` reports and never refuses: it exits 0, or 2 for a setup problem.
- **FC-8** A person who asks for `--profile strict` gets a usage error (exit 2) that lists `fast` and `standard`.
