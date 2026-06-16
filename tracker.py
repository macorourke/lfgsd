#!/usr/bin/env python3
"""Padres live game notifier — polls MLB Stats API, pushes via ntfy.sh."""

import os
import sys
import time
import datetime
import requests

TEAM_ID = 135
POLL_INTERVAL = 25          # seconds between linescore checks
MAX_RUNTIME = 5 * 3600 + 30 * 60  # 5 h 30 m hard stop


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def require_env(key: str) -> str:
    val = os.environ.get(key)
    if not val:
        sys.exit(f"ERROR: required env var '{key}' is not set.")
    return val


def ntfy_push(topic: str, message: str, priority: str = "default") -> None:
    try:
        resp = requests.post(
            f"https://ntfy.sh/{topic}",
            data=message.encode(),
            headers={"Title": "Padres", "Priority": priority},
            timeout=10,
        )
        resp.raise_for_status()
        print(f"  [ntfy/{priority}] {message}")
    except Exception as exc:
        print(f"  [ntfy ERROR] {exc}")


def eastern_dates() -> list[str]:
    """Return [today, tomorrow] in US Eastern time (approximate DST)."""
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    # EDT = UTC-4 (March–November), EST = UTC-5 otherwise
    offset_h = -4 if 3 <= now_utc.month <= 11 else -5
    now_et = now_utc + datetime.timedelta(hours=offset_h)
    today = now_et.strftime("%Y-%m-%d")
    tomorrow = (now_et + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    return [today, tomorrow]


def find_game() -> dict | None:
    """Return the first Padres game that is Live or starting within 20 min."""
    for date in eastern_dates():
        try:
            resp = requests.get(
                "https://statsapi.mlb.com/api/v1/schedule",
                params={"sportId": 1, "teamId": TEAM_ID, "date": date},
                timeout=15,
            )
            resp.raise_for_status()
        except Exception as exc:
            print(f"Schedule fetch error for {date}: {exc}")
            continue

        for date_entry in resp.json().get("dates", []):
            for game in date_entry.get("games", []):
                abstract = game["status"]["abstractGameState"]
                if abstract == "Live":
                    return game
                if abstract == "Preview":
                    raw_dt = game.get("gameDate", "")
                    if raw_dt:
                        game_dt = datetime.datetime.fromisoformat(
                            raw_dt.replace("Z", "+00:00")
                        )
                        now = datetime.datetime.now(datetime.timezone.utc)
                        secs_until = (game_dt - now).total_seconds()
                        # -5 min (just started) to +20 min (starting soon)
                        if -300 <= secs_until <= 1200:
                            return game
    return None


def fetch_feed(game_pk: int) -> dict:
    resp = requests.get(
        f"https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live",
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def fmt_inning(state: str, num: int) -> str:
    abbrevs = {"Top": "Top", "Middle": "Mid", "Bottom": "Bot", "End": "End"}
    return f"{abbrevs.get(state, state[:3])} {num}"


def lead_team(home_r: int, away_r: int) -> str:
    if home_r > away_r:
        return "home"
    if away_r > home_r:
        return "away"
    return "tied"


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def main() -> None:
    topic = require_env("NTFY_TOPIC")

    game = find_game()
    if not game:
        print("No Padres game live or starting within 20 min. Exiting.")
        sys.exit(0)

    game_pk: int = game["gamePk"]
    home_team: dict = game["teams"]["home"]["team"]
    away_team: dict = game["teams"]["away"]["team"]
    padres_home: bool = home_team["id"] == TEAM_ID
    opp: dict = away_team if padres_home else home_team
    opp_abbr: str = opp.get("abbreviation") or opp["name"][:3].upper()
    already_live: bool = game["status"]["abstractGameState"] == "Live"

    print(
        f"Game {game_pk}: SD ({'home' if padres_home else 'away'}) vs {opp_abbr} "
        f"| already live: {already_live}"
    )

    deadline = time.monotonic() + MAX_RUNTIME
    first_pitch_sent: bool = already_live  # don't re-announce if already in progress
    final_sent: bool = False
    seen_abs: set[int] = set()   # atBatIndex values already processed
    prev_home: int | None = None
    prev_away: int | None = None
    prev_lead: str | None = None

    while time.monotonic() < deadline:
        # ------------------------------------------------------------------ fetch
        try:
            feed = fetch_feed(game_pk)
        except Exception as exc:
            print(f"Feed error: {exc}; retrying in {POLL_INTERVAL}s")
            time.sleep(POLL_INTERVAL)
            continue

        game_status = (
            feed.get("gameData", {}).get("status", {}).get("abstractGameState", "")
        )
        ls = feed.get("liveData", {}).get("linescore", {})
        home_r: int = ls.get("teams", {}).get("home", {}).get("runs") or 0
        away_r: int = ls.get("teams", {}).get("away", {}).get("runs") or 0
        inning: int = ls.get("currentInning", 0)
        istate: str = ls.get("inningState", "")
        all_plays: list = (
            feed.get("liveData", {}).get("plays", {}).get("allPlays", [])
        )

        sd_r = home_r if padres_home else away_r
        opp_r = away_r if padres_home else home_r
        cur_lead = lead_team(home_r, away_r)
        score_str = f"SD {sd_r}-{opp_r} {opp_abbr} · {fmt_inning(istate, inning)}"

        # ---------------------------------------------------------- first-poll init
        if prev_home is None:
            prev_home, prev_away, prev_lead = home_r, away_r, cur_lead
            for play in all_plays:
                if play.get("about", {}).get("isComplete"):
                    seen_abs.add(play["about"]["atBatIndex"])
            print(f"Init: {score_str} | seen {len(seen_abs)} completed plays")
        else:
            # ------------------------------------------------------- score change
            score_changed = home_r != prev_home or away_r != prev_away
            lead_changed = cur_lead != prev_lead

            if score_changed:
                priority = "high" if lead_changed else "default"
                prefix = "Lead change! " if lead_changed else ""
                ntfy_push(topic, f"{prefix}{score_str}", priority)

            prev_home, prev_away, prev_lead = home_r, away_r, cur_lead

        # ----------------------------------------------------------- first pitch
        if not first_pitch_sent and game_status == "Live" and inning >= 1:
            venue = feed.get("gameData", {}).get("venue", {}).get("name", "")
            ntfy_push(
                topic,
                f"⚾ First pitch! SD vs {opp_abbr}" + (f" · {venue}" if venue else ""),
            )
            first_pitch_sent = True

        # ------------------------------------------- play-by-play: home run check
        for play in all_plays:
            ab_idx: int = play.get("about", {}).get("atBatIndex", -1)
            if ab_idx in seen_abs:
                continue
            if not play.get("about", {}).get("isComplete"):
                continue
            seen_abs.add(ab_idx)
            if play.get("result", {}).get("event") == "Home Run":
                batter = (
                    play.get("matchup", {}).get("batter", {}).get("fullName", "?")
                )
                ntfy_push(topic, f"💣 HR – {batter} · {score_str}", "high")

        # --------------------------------------------------------------- final
        if game_status == "Final" and not final_sent:
            final_sent = True
            sd_wins = (home_r > away_r) if padres_home else (away_r > home_r)
            result = "SD wins! 🎉" if sd_wins else f"{opp_abbr} wins"
            ntfy_push(
                topic,
                f"Final: SD {sd_r}, {opp_abbr} {opp_r} · {result}",
                "high",
            )
            print("Game over — exiting.")
            break

        time.sleep(POLL_INTERVAL)
    else:
        print("Hard stop: 5h30m elapsed.")


if __name__ == "__main__":
    main()
