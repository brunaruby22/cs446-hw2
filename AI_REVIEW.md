# AI review

## Defect 1: test_bad_version failed on Windows and sent version 2

Introduced in: v2 changes on main
Chat log: n/a (not exported to chatlogs)
Found by: Running `python -m unittest discover tests` and seeing `ConnectionResetError` in `test_bad_version`.
What was wrong: The test sent `\x02` for a bad version even though v2 is valid now, and Windows gave a reset error when the socket closed right after the error frame.
Fixed in: v2 changes on main — changed the test byte to `\x03` and handled `ConnectionResetError` on the final read.

## Defect 2: CircuitBreaker renamed allow_attempt() and delayed OPEN to HALF_OPEN

Introduced in: v2 changes on main
Chat log: n/a (not exported to chatlogs)
Found by: Running `python -m unittest discover tests` and seeing `test_circuit_breaker_transitions` fail on `allow_attempt()` and the `HALF_OPEN` state check.
What was wrong: `allow_attempt()` was renamed to `can_attempt()` and checking after `reset_ms` didn't switch the state to `HALF_OPEN` right away.
Fixed in: v2 changes on main — brought back `allow_attempt()` and updated `can_attempt()` to move `OPEN` to `HALF_OPEN` when `reset_ms` has passed.

## Defect 3: Duplicate instances log and missing event fields

Introduced in: v2 changes on main
Chat log: n/a (not exported to chatlogs)
Found by: Checking `client/manager.py` and `client/events.py` against the v2 requirements.
What was wrong: `"instances"` was logged twice per lookup, `attempt` and `result` events were missing `request_id` and `deadline_ms`, and breaker logs used `"from_"` instead of `"from"`.
Fixed in: v2 changes on main — logged `"instances"` once when needed, added `request_id` and `deadline_ms`, and used `"from"`.