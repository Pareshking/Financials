"""X322: an archive file vaulted empty or cut short is downloaded again only on an explicit request.

SOFTTECH's INTEGRATED_FILING_INDAS_1753180 was vaulted as 0 bytes: the archive host itself answers 200 with
content-length 0 (checked 2026-11-19, references X322), so PoliteFetcher had nothing to retry. Once the archive
serves the full file, `fetch-results URL --refetch` downloads it again; the old blob and ledger line stay.
"""

from financials.fetch.http import PoliteFetcher, Response
from financials.fetch.jobs import Jobs
from financials.vault import Vault

URL = "https://nsearchives.nseindia.com/corporate/xbrl/INTEGRATED_FILING_INDAS_1753180_04112026084409_WEB.xml"
EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


class Seq:
    def __init__(self, *bodies: bytes) -> None:
        self.bodies, self.calls = list(bodies), 0

    def get(self, url, headers, timeout):
        self.calls += 1
        body = self.bodies.pop(0)  # served with its own length (0 for the empty file, as observed); X362 checks it
        return Response(200, body, {"content-length": str(len(body))})


def test_vaulted_file_is_not_downloaded_again_unless_refetch_is_asked(tmp_path):
    t = Seq(b"", b"<xbrl/>")
    jobs = Jobs(PoliteFetcher(t, sleep=lambda s: None), Vault(tmp_path / "vault"), tmp_path / "staging")
    assert jobs._get(URL) == b""
    assert jobs.vault.last_fetch(URL)["sha256"] == EMPTY_SHA
    assert jobs._get(URL) == b"" and t.calls == 1  # the ledger is the checkpoint: no silent re-download
    assert jobs.warnings == []

    assert jobs._get(URL, refetch=True) == b"<xbrl/>" and t.calls == 2
    assert jobs.warnings and "X322" in jobs.warnings[0]
    last = jobs.vault.last_fetch(URL)
    assert last["sha256"] != EMPTY_SHA
    lines = (tmp_path / "vault" / "url_index.jsonl").read_text().splitlines()
    assert len(lines) == 2  # both answers ledgered, in order
    assert jobs.vault.exists(f"e3/{EMPTY_SHA}.xml")  # the empty blob stays (append-only)
    assert jobs._get(URL) == b"<xbrl/>" and t.calls == 2  # the new blob is now the checkpoint


def test_x366_an_event_file_served_empty_is_refetched_on_request_and_staged_again(tmp_path):
    """X366: REG30_PARA_B_1252_WebXMLFile_20261211_152412906.xml was vaulted as 0 bytes on 2026-12-11 (PARSE_ERROR);
    the archive later served 7,354 bytes. `fetch-events --url U --refetch` stages the new answer as a new filing,
    keeping the RSS pubDate passed in; the empty blob and its filing stay."""
    from datetime import datetime
    from pathlib import Path

    import pytest

    url = "https://nsearchives.nseindia.com/corporate/xbrl/REG30_PARA_B_1252_WebXMLFile_20261211_152412906.xml"
    body = Path("tests/fixtures/events/REG30_PARA_B_490_WebXMLFile_20261113_204423166.xml").read_bytes()
    t = Seq(b"", body)
    jobs = Jobs(PoliteFetcher(t, sleep=lambda s: None), Vault(tmp_path / "vault"), tmp_path / "staging")
    ts = datetime(2026, 12, 11, 9, 54, 12)
    first = jobs.reg30_event(url, ts)
    again = jobs.reg30_event(url, ts)  # no re-download without the request
    assert t.calls == 1 and first == again
    second = jobs.reg30_event(url, ts, refetch=True)
    assert t.calls == 2 and second != first  # new bytes: a new filing (invariant 2)
    assert jobs.vault.exists(f"e3/{EMPTY_SHA}.xml")
    with pytest.raises(ValueError):
        jobs.reg30_event(URL)  # a results file is not an event file
