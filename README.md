# Padres Game Notifier

GitHub Actions workflow that polls the free MLB Stats API and sends push notifications to your phone whenever the San Diego Padres score, hit home runs, change the lead, or finish a game. No PC required, no paid services.

**Stack:** Python · [MLB Stats API](https://statsapi.mlb.com) (free, no key) · [ntfy.sh](https://ntfy.sh) (free push)

---

## Setup (one-time, ~5 minutes)

### 1. Make the repo public

GitHub cron schedules only run on public repos (or paid plans). Make sure this repo is **public** under Settings → General.

### 2. Pick a topic name

Your ntfy topic is both the channel name and the "password" — anyone who knows it can subscribe. Make it something random, e.g. `padres-abc123xyz`.

### 3. Add the `NTFY_TOPIC` secret

1. Go to your repo → **Settings → Secrets and variables → Actions → New repository secret**
2. Name: `NTFY_TOPIC`
3. Value: your topic name from step 2

### 4. Install ntfy and subscribe

| Platform | Link |
|----------|------|
| Android | [Google Play](https://play.google.com/store/apps/details?id=io.heckel.ntfy) or F-Droid |
| iOS | [App Store](https://apps.apple.com/us/app/ntfy/id1625396347) |
| Browser | `https://ntfy.sh/<your-topic>` |

Open the app → **Add subscription** → enter your topic name.

### 5. Enable Actions

Go to the **Actions** tab and click **Enable** if prompted.

### 6. Test with workflow_dispatch

Actions → **Padres Game Notifier** → **Run workflow**

This triggers the tracker immediately. Run it while a game is live to confirm notifications arrive on your phone before relying on the schedule.

---

## Notifications

| Event | Example message | Priority |
|-------|-----------------|----------|
| First pitch | `⚾ First pitch! SD vs STL · Petco Park` | default |
| Score change | `SD 3-2 STL · Bot 5` | default |
| Lead change | `Lead change! SD 4-3 STL · Top 7` | **high** |
| Home run | `💣 HR – Jake Cronenworth · SD 3-2 STL · Bot 5` | **high** |
| Final | `Final: SD 5, STL 3 · SD wins! 🎉` | **high** |

---

## How it works

1. **Schedule:** The workflow triggers every 20 minutes between 11 AM and 2 AM Eastern (15:00–05:59 UTC), covering day games through late west-coast finishes.

2. **Game detection:** `tracker.py` calls the MLB Stats API for today's (and tomorrow's, for late-night ET) Padres schedule. If no game is `Live` or starting within 20 minutes, the script exits in seconds.

3. **Polling loop:** When a game is found, the script polls every 25 seconds:
   - Linescore for run totals → score-change notification
   - Play-by-play for completed home-run events
   - Game status for first pitch and Final

4. **Concurrency:** Only one tracker runs at a time (`group: padres-tracker`). New triggers queue behind the running job — they can't fire duplicate notifications mid-game.

5. **Self-limiting:** The tracker exits on `Final` or after 5h30m, safely under GitHub's 6-hour job cap.

---

## Cost

| Resource | Usage |
|----------|-------|
| GitHub Actions minutes | ~350 min/game; unlimited on public repos |
| MLB Stats API | Free, no key |
| ntfy.sh | Free tier (no account needed) |

---

## Files

```
tracker.py                        # the notifier script
.github/workflows/tracker.yml    # scheduled workflow
```
