"""ENTSO-E File Library (FMS): monthly CSV extracts for the historical download.

Why: the REST API is unstable for long ranges (HTTP 599/400 outages, dropped points and
days). The File Library serves one CSV per dataset and month for all of Europe; we keep
only the DE-LU rows. Credentials come from .env (ENTSOE_USER, ENTSOE_PASSWORD) and are
never printed or logged.

Run with ``uv run python -m eupl.data.fms`` (part of ``make data``).
"""

from __future__ import annotations

import io
import logging
import time
import zipfile

import pandas as pd
import requests

from eupl.config import Config, get_secret, load_config
from eupl.logging_setup import setup_logging

log = logging.getLogger("eupl.data.fms")

TOKEN_URL = "https://keycloak.tp.entsoe.eu/realms/tp/protocol/openid-connect/token"
FMS_URL = "https://fms.tp.entsoe.eu"

# Short series name -> File Library folder under /TP_export/
FOLDERS = {
    "prices": "EnergyPrices_12.1.D_r3.1",
    "load_forecast": "DayAheadTotalLoadForecast_6.1.B_r3",
    "load_actual": "ActualTotalLoad_6.1.A_r3",
    "wind_solar_forecast": "GenerationForecastsForWindAndSolar_14.1.D_r3",
    "generation": "AggregatedGenerationPerType_16.1.B_C_r3",
}


class FmsClient:
    """Minimal File Library client: login, list a folder, download files in batches.

    Parameters
    ----------
    user, password : str
        Transparency Platform login.
    min_interval : float
        Seconds between requests; 0.7 s keeps us below the 100 requests/minute limit.
    """

    def __init__(self, user: str, password: str, min_interval: float = 0.7):
        self._login = {"username": user, "password": password}
        self._token, self._expires, self._last = "", 0.0, 0.0
        self.min_interval = min_interval

    def _auth(self) -> dict[str, str]:
        # Tokens live 900 s; get a new one a minute early rather than fail mid-batch.
        if time.time() > self._expires - 60:
            r = requests.post(
                TOKEN_URL,
                data={"client_id": "tp-fms-public", "grant_type": "password", **self._login},
                timeout=60,
            )
            r.raise_for_status()  # the error text holds only the URL, never the password
            j = r.json()
            self._token, self._expires = j["access_token"], time.time() + j["expires_in"]
        return {"Authorization": f"Bearer {self._token}"}

    def _post(self, endpoint: str, body: dict, tries: int = 4) -> requests.Response:
        for attempt in range(1, tries + 1):
            time.sleep(max(0.0, self._last + self.min_interval - time.time()))  # rate limit
            self._last = time.time()
            try:
                r = requests.post(
                    f"{FMS_URL}/{endpoint}", json=body, headers=self._auth(), timeout=600
                )
                if r.status_code < 500:
                    r.raise_for_status()
                    return r
                err = f"HTTP {r.status_code}"
            except requests.ConnectionError as exc:
                err = type(exc).__name__
            log.warning("FMS %s attempt %d/%d failed: %s", endpoint, attempt, tries, err)
            time.sleep(30 * attempt)
        raise RuntimeError(f"FMS {endpoint} failed {tries} times")

    def list_files(self, folder: str) -> pd.DataFrame:
        """Return name, fileId, size and lastUpdatedTimestamp of every file in a folder."""
        items, page = [], 0
        while True:
            j = self._post("listFolder", {
                "path": f"/TP_export/{folder}/",
                "sorterList": [{"key": "periodCovered.from", "ascending": True}],
                "pageInfo": {"pageIndex": page, "pageSize": 500},
            }).json()  # fmt: skip
            items += j["contentItemList"]
            if len(items) >= j["pageInfo"]["total"]:
                return pd.DataFrame(items)[["name", "fileId", "size", "lastUpdatedTimestamp"]]
            page += 1

    def download(self, file_ids: list[str]) -> dict[str, bytes]:
        """Download files in one request (returned as a zip); return {file name: CSV bytes}."""
        r = self._post("downloadFileContent", {
            "fileIdList": file_ids, "topLevelFolder": "TP_export", "downloadAsZip": True,
        })  # fmt: skip
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            return {name: z.read(name) for name in z.namelist()}


def batches(files: pd.DataFrame, max_files: int = 100, max_mb: float = 60) -> list[list[str]]:
    """Group file ids so each request has at most ``max_files`` files and ``max_mb`` zipped MB.

    The size cap matters for generation per type (up to 11 MB per month): 100 of those in
    one zip would be a single response of several hundred MB.
    """
    out, cur, size = [], [], 0.0
    for fid, mb in zip(files["fileId"], files["size"] / 1e6, strict=True):
        if cur and (len(cur) == max_files or size + mb > max_mb):
            out.append(cur)
            cur, size = [], 0.0
        cur.append(fid)
        size += mb
    return out + ([cur] if cur else [])


def de_lu_rows(csv: bytes, eic: str) -> pd.DataFrame:
    """Keep the DE-LU rows of one monthly CSV (tab-separated, all European areas)."""
    df = pd.read_csv(io.BytesIO(csv), sep="\t", encoding="utf-8-sig", low_memory=False)
    return df[df["AreaCode"] == eic].reset_index(drop=True)


def sync(cfg: Config, client: FmsClient, series: list[str], first_month: str) -> None:
    """Bring data/raw/entsoe_fms/<series>/ up to date with the File Library.

    A month is (re)downloaded only if it is new or its ``lastUpdatedTimestamp`` changed
    since the last sync (ENTSO-E revises past months). ``manifest.csv`` records what we hold.
    ``first_month`` ("YYYY_MM") is the month before the configured start: files are in UTC,
    so the first local hour of 1 January (23:00 UTC on 31 December) is in December's file.
    """
    eic = cfg["market"]["eic"]
    for name in series:
        folder = cfg.path("raw") / "entsoe_fms" / name
        folder.mkdir(parents=True, exist_ok=True)
        manifest_path = folder / "manifest.csv"
        held = pd.read_csv(manifest_path) if manifest_path.exists() else pd.DataFrame(
            columns=["name", "lastUpdatedTimestamp"])  # fmt: skip
        files = client.list_files(FOLDERS[name])
        files = files[files["name"].str[:7] >= first_month]
        known = dict(zip(held["name"], held["lastUpdatedTimestamp"], strict=True))
        todo = files[files["name"].map(known) != files["lastUpdatedTimestamp"]]
        log.info(
            "%s: %d files from %s, %d new or updated", name, len(files), first_month, len(todo)
        )
        stamp = dict(zip(files["name"], files["lastUpdatedTimestamp"], strict=True))
        for ids in batches(todo):
            t0 = time.perf_counter()
            for fname, csv in client.download(ids).items():
                rows = de_lu_rows(csv, eic)
                rows.to_parquet(folder / f"{fname[:7]}.parquet")  # "2026_11"
                known[fname] = stamp[fname]
                log.info("  %s: %d DE-LU rows", fname, len(rows))
            # Save progress after every batch, so a failure does not force a full re-download.
            pd.DataFrame(list(known.items()), columns=["name", "lastUpdatedTimestamp"]).to_csv(
                manifest_path, index=False
            )
            log.info("  batch of %d files in %.1f s", len(ids), time.perf_counter() - t0)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point: sync all File Library series from the configured start."""
    cfg = load_config()
    setup_logging(cfg.path("logs"), "fms")
    names = argv or list(FOLDERS)
    client = FmsClient(get_secret("ENTSOE_USER"), get_secret("ENTSOE_PASSWORD"))
    t0 = time.perf_counter()
    log.info("start: series=%s", names)
    first = (pd.Timestamp(cfg["period"]["start"]) - pd.DateOffset(months=1)).strftime("%Y_%m")
    sync(cfg, client, names, first)
    log.info("end: %.1f s", time.perf_counter() - t0)
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
