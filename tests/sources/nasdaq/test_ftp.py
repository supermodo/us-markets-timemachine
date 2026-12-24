"""Retry behaviour of the FTP listing, driven through the public listers.

Network is replaced by a scripted stand-in for ftplib.FTP.
"""

from ftplib import error_perm, error_temp

import pytest

from timemachine.sources.nasdaq import ftp
from timemachine.sources.nasdaq.config import MIRRORED_ARCHIVES
from timemachine.sources.nasdaq.discovery import SymDirEntry, ftp_list_symdir
from timemachine.sources.nasdaq.mirror import ftp_list_archive

LINE = "11-02-26  08:00PM   100 shorthalts20261102.txt"


class ScriptedFTP:
    """Each connection plays the next outcome: lines to list, or an error to raise."""

    def __init__(self, outcomes: list):
        self.outcomes = outcomes
        self.connections = 0

    def __call__(self, _host: str, timeout: float) -> "ScriptedFTP":
        self.connections += 1
        self.current = self.outcomes.pop(0)
        return self

    def __enter__(self) -> "ScriptedFTP":
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def login(self) -> None:
        pass

    def cwd(self, _directory: str) -> None:
        pass

    def retrlines(self, _cmd: str, callback) -> None:
        lines, error = self.current
        for line in lines:
            callback(line)
        if error is not None:
            raise error


class StalledFTP:
    """Every connection times out until the simulated clock passes `stall_seconds`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, stall_seconds: float, cost: int = 1):
        self.now = 0.0
        self.stall_seconds = stall_seconds
        self.cost = cost  # timeouts burned per failed attempt
        monkeypatch.setattr(ftp, "FTP", self)
        monkeypatch.setattr(ftp.time, "sleep", self._advance)

    def _advance(self, seconds: float) -> None:
        self.now += seconds

    def __call__(self, _host: str, timeout: float) -> ScriptedFTP:
        if self.now < self.stall_seconds:
            self._advance(timeout * self.cost)
            raise TimeoutError("timed out")
        return ScriptedFTP([([LINE], None)])(_host, timeout)


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    recorded: list[float] = []
    monkeypatch.setattr(ftp.time, "sleep", recorded.append)
    return recorded


def _script(monkeypatch: pytest.MonkeyPatch, *outcomes) -> ScriptedFTP:
    scripted = ScriptedFTP(list(outcomes))
    monkeypatch.setattr(ftp, "FTP", scripted)
    return scripted


def test_archive_listing_recovers_from_a_single_timeout(monkeypatch, sleeps):
    scripted = _script(monkeypatch, ([], TimeoutError("timed out")), ([LINE], None))

    assert ftp_list_archive("shorthalts") == ["shorthalts20261102.txt"]
    assert scripted.connections == 2
    assert len(sleeps) == 1


def test_symdir_listing_recovers_from_a_single_timeout(monkeypatch, sleeps):
    line = "11-02-26  08:00PM   <DIR>   shorthalts"
    _script(monkeypatch, ([], TimeoutError("timed out")), ([line], None))

    assert ftp_list_symdir() == [SymDirEntry(name="shorthalts", is_directory=True)]


def test_lines_from_an_interrupted_attempt_are_not_kept(monkeypatch, sleeps):
    other = "11-03-26  08:00PM   100 shorthalts20261103.txt"
    _script(monkeypatch, ([LINE], TimeoutError("timed out")), ([LINE, other], None))

    assert ftp_list_archive("shorthalts") == [
        "shorthalts20261102.txt",
        "shorthalts20261103.txt",
    ]


def test_temporary_ftp_reply_is_retried(monkeypatch, sleeps):
    _script(monkeypatch, ([], error_temp("421 service not available")), ([LINE], None))

    assert ftp_list_archive("shorthalts") == ["shorthalts20261102.txt"]


def test_exhausted_attempts_raise_the_last_error(monkeypatch, sleeps):
    earlier = [([], TimeoutError("earlier"))] * (ftp.MAX_ATTEMPTS - 1)
    scripted = _script(monkeypatch, *earlier, ([], TimeoutError("timed out")))

    with pytest.raises(TimeoutError, match="timed out"):
        ftp_list_archive("shorthalts")
    assert scripted.connections == ftp.MAX_ATTEMPTS
    assert len(sleeps) == ftp.MAX_ATTEMPTS - 1


def test_listing_outlasts_a_stall_of_several_minutes(monkeypatch):
    # Longer than the worst stall seen so far (the 2026-11-14 run took 198s).
    StalledFTP(monkeypatch, stall_seconds=240)

    assert ftp_list_archive("shorthalts") == ["shorthalts20261102.txt"]


def test_dead_server_leaves_the_job_time_to_finish(monkeypatch):
    # A stalled data channel costs two timeouts: the read, then the QUIT on close.
    server = StalledFTP(monkeypatch, stall_seconds=float("inf"), cost=2)

    with pytest.raises(TimeoutError):
        ftp_list_archive("shorthalts")

    # Every listing of a run failing must stay well inside daily.yml's 60-minute
    # limit; a killed job writes no manifest.
    listings = len(MIRRORED_ARCHIVES) + 1  # + discovery
    assert server.now * listings < 40 * 60


def test_permanent_ftp_reply_is_not_retried(monkeypatch, sleeps):
    scripted = _script(monkeypatch, ([], error_perm("550 no such directory")), ([LINE], None))

    with pytest.raises(error_perm):
        ftp_list_archive("shorthalts")
    assert scripted.connections == 1
    assert sleeps == []
