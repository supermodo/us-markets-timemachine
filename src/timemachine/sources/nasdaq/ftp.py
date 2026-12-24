"""Anonymous FTP directory listing for NASDAQ's SymbolDirectory tree.

FTP is the only way to enumerate these directories: HTTPS LIST returns 403
from nasdaqtrader.com.
"""

import time
from ftplib import FTP, all_errors, error_perm

FTP_HOST = "ftp.nasdaqtrader.com"
FTP_BASE_DIR = "/SymbolDirectory"

# The server stalls for minutes at a time (the 2026-11-14 run needed 198s, and
# on 2026-12-19 three attempts over ~95s all timed out), so the HTTPS fetcher's
# short backoff is not enough here. This spreads attempts over ~5 minutes, while
# a dead server still fails every listing of a run within the job's time limit.
MAX_ATTEMPTS = 6
BACKOFF_BASE = 5.0  # 5s, 10s, 20s, 40s, 80s


def list_directory(directory: str = FTP_BASE_DIR, *, timeout: float = 30.0) -> list[str]:
    """Return the non-blank raw LIST lines for `directory`.

    A failed listing turns the whole run red and opens an issue, so transient
    errors are retried for long enough to outlast a stall. Permanent replies
    (error_perm, e.g. 550) would only fail again and are raised at once.
    """
    for attempt in range(MAX_ATTEMPTS):
        # Fresh per attempt: an interrupted LIST leaves a partial directory.
        lines: list[str] = []
        try:
            with FTP(FTP_HOST, timeout=timeout) as conn:
                conn.login()  # anonymous
                conn.cwd(directory)
                conn.retrlines("LIST", lines.append)
            break
        except error_perm:
            raise
        except all_errors:
            if attempt + 1 == MAX_ATTEMPTS:
                raise
            time.sleep(BACKOFF_BASE * (2**attempt))
    return [line for line in lines if line.strip()]
