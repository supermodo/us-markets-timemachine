---
bump: patch
section: Fixed
scope: ["src/timemachine/sources/nasdaq/ftp.py", "tests/sources/nasdaq/test_ftp.py"]
---

NASDAQ FTP directory listings now keep retrying for about five minutes instead of about a minute and a half, so a server stall lasting a few minutes no longer fails the daily run or opens an anomaly issue. A listing that still fails after that is recorded as `missing`, as before.
