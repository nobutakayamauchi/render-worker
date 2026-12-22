# Ultimate Loop Executor

**Automatic intake and execution remain paused.** The [workflow](.github/workflows/ultimate-loop-intake.yml) has no token permissions and skips its only job. No request is sent to an executor.

## Offline review

From a trusted checkout, pass one previously saved GitHub event payload as UTF-8 JSON on standard input (64 KiB maximum). Supply the expected event type and issue number separately. These examples use the synthetic HIKARI case, issue 42.

```sh
python3 -I -S -B offline/intake.py issues 42 < opened.json
python3 -I -S -B offline/intake.py issue_comment 42 < created.json
python3 -I -S -B -m unittest discover -s offline -p test_intake.py
```

Only a newly opened issue or newly created comment on an open issue in this repository is eligible. The sender and relevant author must match and be users. Edits, reopens, PRs and manual dispatch stay out of scope. Only the relevant body's first line is compared with the exact text `/goal ultimate loop` (LF, CRLF or end of text).

The [checker](offline/intake.py) prints only `REVIEW_ONLY` for a match, `NO_MATCH` otherwise (both exit 0), or `INVALID_OR_UNSUPPORTED` (exit 2). It does not fetch, store or forward content. A saved event can be forged or stale. Neither output nor exit status authenticates a sender, grants permission, queues work or proves execution. Keep the result for human review only.
