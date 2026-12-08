"""Stands in for indoor 5G gateways, which this prototype does not have.

Usage: uv run python scripts/simulate_gateways.py [--url http://127.0.0.1:8000]

Each round, trolleys are heard in their own department and each delivery moves one zone
along its route. A delivery the app already calls stalled stays in a corridor.
Every report is flagged simulated. Stock is never changed. Stop with Ctrl-C.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load_config  # noqa: E402


def call(url: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode() if body else None,
        headers={"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def positions(state: dict, gateway_of: dict, steps: dict) -> dict:
    """{gateway: [assets]} for this round. steps counts rounds per delivery."""
    heard: dict[str, list] = {}
    for ward in state["trolleys"]:
        heard.setdefault(gateway_of[ward], []).append(f"trolley:{ward}")
    for t in state["transfers"]:
        if t["status"] not in ("picked", "in_transit"):
            continue
        route = [gateway_of[t["source"]], "GW-CORR-A", "GW-CORR-B", gateway_of[t["destination"]]]
        if t["status"] == "picked":
            place = route[0]
        elif t["stalled"]:
            place = "GW-CORR-B"
        else:
            steps[t["id"]] = min(steps.get(t["id"], 0) + 1, len(route) - 1)
            place = route[steps[t["id"]]]
        heard.setdefault(place, []).append(f"transfer:{t['id']}")
    return heard


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--every", type=float, default=10, help="seconds between rounds")
    parser.add_argument("--once", action="store_true", help="send one round and stop")
    args = parser.parse_args()
    gateway_of = {g["location"]: key for key, g in load_config().gateways.items()
                  if "location" in g}
    steps: dict = {}
    while True:
        try:
            heard = positions(call(args.url + "/api/state"), gateway_of, steps)
            for gateway, assets in heard.items():
                call(args.url + "/api/gateway/reports",
                     {"gateway": gateway, "assets": assets, "simulated": True})
            print(time.strftime("%H:%M:%S"), "reported",
                  ", ".join(f"{a} @ {g}" for g, assets in heard.items() for a in assets))
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            print("could not report:", error)  # a delivery may have arrived between calls
        if args.once:
            return
        time.sleep(args.every)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
