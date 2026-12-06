# Phase releases

All Python tools run via `python -m`, so the Python Scripts directory requires no PATH setup.

1. Fetch origin, update main with a fast-forward and create the named phase branch from it. P-1 uses the first commit on main.
2. Run Ruff and the full test suite. Tick the current README phase, stage the intended changes and inspect the staged diff and status. Keep local credentials and market data out of Git.
3. Run `python scripts/verify.py --phase PHASE_ID`, the phase acceptance command, then `python -m pytest -q`. Fix failures and repeat before committing.
4. Commit once with `PHASE_ID: short title (N tests passing)`. Enable the tracked hook using `git config core.hooksPath .githooks`.
5. Push the phase branch with upstream tracking. Confirm the tracking status and remote-tracking commit. The owner handles the initial push of main.
6. Open a pull request, wait for green CI on both supported Python versions, then have the owner merge and tag the release.
