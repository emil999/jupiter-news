"""Collect one private seven-day snapshot per pilot Reel and report category rankings."""
import json
import math
import os
import statistics
import sys
import urllib.error
import urllib.request
import urllib.parse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from instagram_publish import graph_base
from instagram_reel import MSK, START, series_for

LAST_SLOT = START + timedelta(weeks=4) - timedelta(days=1)
# The last 7-day observation may arrive the morning after its scheduled date.
FINAL_FROM = datetime.combine(LAST_SLOT + timedelta(days=9), datetime.min.time(), timezone.utc)
EXPECTED = Counter(series_for(START + timedelta(days=i)) for i in range((LAST_SLOT - START).days + 1))
SERIES = tuple(EXPECTED)
METRICS = ("ig_reels_avg_watch_time", "reach", "saved", "shares")
PUBLICATIONS = Path("reels/publications.json")
REVIEW = Path("reels/pilot-review.json")
UTC = timezone.utc


def timestamp(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Publication timestamp must include its time zone")
    return stamp.astimezone(UTC)


def graph_get(path, params, token):
    url = graph_base() + path + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def metric_value(media_id, metric, token):
    if not str(media_id).isascii() or not str(media_id).isdigit():
        raise ValueError("Invalid Instagram media ID")
    rows = graph_get(f"{media_id}/insights", {"metric": metric}, token).get("data", [])
    for row in rows:
        if row.get("name") == metric and row.get("values"):
            value = row["values"][0].get("value")
            if type(value) in (float, int) and math.isfinite(value) and value >= 0:
                return value
    return None


def graph_issue(error):
    if not isinstance(error, urllib.error.HTTPError):
        return "transport_or_response_error"
    try:
        detail = json.load(error).get("error", {})
        code = detail.get("code")
        subcode = detail.get("error_subcode")
    except (OSError, ValueError, AttributeError):
        code = subcode = None
    # Never include the response body, request URL or a free-form error in the public log.
    code = code if type(code) is int else None
    if error.code == 401 or code == 190:
        kind = "invalid_access_token"
    elif error.code == 403 or code in (10, 200):
        kind = "permission_denied"
    elif error.code == 429 or code in (4, 17, 32, 613):
        kind = "rate_limited"
    elif error.code == 400 and code == 100:
        kind = "object_inaccessible" if subcode == 33 else "invalid_request"
    else:
        kind = "request_rejected"
    extra = f", subcode {subcode}" if type(subcode) is int else ""
    return f"{kind} (HTTP {error.code}, Meta {code}{extra})"


def observe(media_id, token):
    values, issues = {}, []
    for name in METRICS:
        try:
            value = metric_value(media_id, name, token)
        except (OSError, ValueError) as error:
            reason = graph_issue(error)
            print(f"::warning::Instagram Insights {name}: {reason}")
            issues.append(reason)
            if reason.startswith(("invalid_access_token", "permission_denied", "rate_limited", "object_inaccessible")):
                break
            continue
        if value is not None:
            values[name] = value
        else:
            print(f"::warning::Instagram returned no numeric value for {name}.")
            issues.append("metric_unavailable: " + name)
    return values, sorted(set(issues))


def due(pub, now):
    return timedelta(days=7) <= now - timestamp(pub["published_at"]) < timedelta(days=8)


def account_media(user, token, cutoff):
    """Fetch the account timeline through the oldest due Reel. Never follow a returned URL."""
    params = {"fields": "id,media_product_type,permalink,timestamp", "limit": 100}
    media = {}
    for _ in range(5):
        page = graph_get(f"{user}/media", params, token)
        rows = page["data"]
        for row in rows:
            media[row["id"]] = row
        paging = page.get("paging", {})
        if not paging.get("next") or (rows and max(timestamp(r["timestamp"]) for r in rows) < cutoff):
            return media
        params["after"] = paging["cursors"]["after"]
        if not params["after"]:
            break
    raise ValueError("Incomplete media timeline")


def verify_access(pubs, token, now):
    """A working control rules out account-wide failures before isolating a single object."""
    user = os.environ.get("IG_USER_ID", "").strip()
    if not user or not token:
        print("::error::Missing IG_USER_ID or IG_ACCESS_TOKEN.")
        return None
    try:
        media = account_media(user, token, now - timedelta(days=8))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"::error::Listing Instagram media failed: {graph_issue(error)}")
        return None
    known = {p["media_id"] for p in pubs.values()}
    control = next((key for key, row in media.items() if row.get("media_product_type") == "REELS"
                    and (key in known or not known)), None)
    if not control:
        print("::error::No matching Reel in the Instagram account. Check IG_USER_ID and media access.")
        return None
    values, _ = observe(control, token)
    if len(values) != len(METRICS):
        print("::error::Insights control failed. Check the warnings above.")
        return None
    print("Instagram Reel Insights: control confirmed access to all four metrics.")
    return media


def read_observation(slug, pub, token, controls):
    """Keep an inaccessible release separate from failed authentication or metric requests."""
    ident = pub["media_id"]
    print(f"Checking {slug} (slot {pub['publish_on']}, published {pub['published_at']}).")
    values, reasons = observe(ident, token)
    if values or len(reasons) != 1 or not reasons[0].startswith("object_inaccessible "):
        return values, reasons
    # Require Meta 100/33 on both endpoints. A generic 100 can be a bad metric.
    try:
        graph_get(ident, {"fields": "id"}, token)
    except (OSError, ValueError) as error:
        issue = graph_issue(error)
        if not issue.startswith("object_inaccessible "):
            print(f"::error::{slug}: direct media lookup failed: {issue}")
            return {}, [issue]
    else:
        print(f"::error::{slug}: media is readable, but Instagram rejected its Insights requests.")
        return {}, reasons
    media = controls()
    if media is None:
        return {}, reasons
    if ident in media:
        print(f"::error::{slug}: media is still listed in the account but cannot be read by ID.")
        return {}, reasons
    if pub.get("permalink") and any(row.get("permalink") == pub["permalink"] for row in media.values()):
        print(f"::error::{slug}: permalink belongs to a different media ID. Check the publication record.")
        return {}, ["media_id_mismatch"]
    print(f"::warning::{slug}: media unavailable by ID (Meta 100/33) and absent from the account feed. "
          "Excluded from coverage, not counted as zero. Will check again within the observation window.")
    return {}, ["media_unavailable"]


def kpis(values):
    result = {}
    if "ig_reels_avg_watch_time" in values:
        result["avg_watch_time"] = values["ig_reels_avg_watch_time"]
    if values.get("reach", 0) > 0:
        for metric, key in (("saved", "saves_per_1000_reached"), ("shares", "shares_per_1000_reached")):
            if metric in values:
                result[key] = 1000 * values[metric] / values["reach"]
    return result


def review(pubs, snapshots, issues, expected=EXPECTED):
    by_series = Counter(pub["series"] for pub in pubs.values())
    rankings = {}
    for metric in ("avg_watch_time", "saves_per_1000_reached", "shares_per_1000_reached"):
        groups = {series: [] for series in SERIES}
        for slug, pub in pubs.items():
            snapshot = snapshots.get(slug, {})
            if snapshot.get("media_id") == pub["media_id"]:
                metrics = kpis(snapshot["values"])
                if metric in metrics:
                    groups[pub["series"]].append(metrics[metric])
        counts = {series: len(values) for series, values in groups.items()}
        leaders = []
        if all(counts.values()):
            scores = {series: statistics.median(values) for series, values in groups.items()}
            leaders = [series for series, score in scores.items() if score == max(scores.values())]
        rankings[metric] = {"coverage": counts, "leaders": leaders}
    complete = all(r["coverage"] == expected for r in rankings.values())
    return {"status": "complete" if complete else "partial", "expected_per_series": dict(expected),
            "published": {series: by_series[series] for series in SERIES},
            "method": "Median per Reel by series; lifetime counters sampled at age 168 to under 192 hours. A missing metric or zero reach is excluded from that KPI. All three series need data to name a leader.",
            "missing_data_reasons": sorted({reason for reasons in issues.values() for reason in reasons}),
            "metrics": rankings}


WEEKLY = Path("reels/weekly-review.json")


TRIAL_START = date(2026, 12, 20)
TRIAL = {(TRIAL_START + timedelta(days=n)).isoformat(): (55 if n % 2 == 0 else 30)
         for n in range(14)}
TRIAL_REPORT = TRIAL_START + timedelta(days=21)


def duration_review(publications, snapshots):
    """Compare only planned, confirmed publications observed at the same age."""
    expected = {str(k): v for k, v in Counter(TRIAL.values()).items()}
    buckets = {key: {seconds: [] for seconds in expected}
               for key in ("avg_watch_time", "saves_per_1000_reached", "shares_per_1000_reached")}
    cohort = {k: v for k, v in publications.items() if v.get("publish_on") in TRIAL}
    dates = Counter(v["publish_on"] for v in cohort.values())
    media = Counter(v.get("media_id") for v in cohort.values())
    counts = dict.fromkeys(expected, 0)
    for slug, pub in cohort.items():
        day, ident = pub["publish_on"], pub.get("media_id")
        if not ident or dates[day] != 1 or media[ident] != 1 or pub.get("duration") != TRIAL[day]:
            continue
        published = timestamp(pub["published_at"])
        if published.astimezone(MSK).date().isoformat() != day or pub.get("series") != series_for(date.fromisoformat(day)):
            continue
        seconds = str(TRIAL[day])
        counts[seconds] += 1
        snap = snapshots.get(slug, {})
        if snap.get("media_id") != ident or not snap.get("observed_at"):
            continue
        age = timestamp(snap["observed_at"]) - published
        if not timedelta(days=7) <= age < timedelta(days=8):
            continue
        for key, value in kpis(snap.get("values", {})).items():
            buckets[key][seconds].append(value)
    metrics = {}
    for key, groups in buckets.items():
        coverage = {k: len(v) for k, v in groups.items()}
        leaders = []
        if coverage == expected:
            medians = {k: statistics.median(v) for k, v in groups.items()}
            leaders = [k for k, v in medians.items() if v == max(medians.values())]
        metrics[key] = {"coverage": coverage, "leaders": leaders}
    complete = all(row["coverage"] == expected for row in metrics.values())
    return {"start": min(TRIAL), "through": max(TRIAL), "expected_per_duration_seconds": expected,
            "published": counts, "status": "complete" if complete else "partial",
            "method": "Median by duration at age 168 to under 192 hours. Each KPI requires both full groups. Descriptive only.",
            "metrics": metrics}


def weekly_review(now, publications, snapshots, issues):
    # At Monday's report the cohort from two Mondays ago has had a full seven days.
    local = now.astimezone(timezone(timedelta(hours=3))).date()
    first = local - timedelta(days=local.weekday() + 14)
    days = [first + timedelta(days=n) for n in range(7) if first + timedelta(days=n) >= START]
    if not days:
        return
    expected = Counter(series_for(day) for day in days)
    pubs = {slug: pub for slug, pub in publications.items()
            if pub.get("series") in SERIES and pub.get("publish_on") in {day.isoformat() for day in days}}
    missing = {slug: issues.get(slug, ["unmeasured"]) for slug in pubs
               if slug in issues or snapshots.get(slug, {}).get("media_id") != pubs[slug]["media_id"]}
    result = review(pubs, snapshots, missing, expected)
    result["week_start"] = first.isoformat()
    result["through"] = days[-1].isoformat()
    if len(pubs) != len(days):
        result["status"] = "partial"
    # Publishing only coverage and series rankings. Raw reach, watch time and counts stay private.
    if TRIAL_REPORT <= local <= TRIAL_REPORT + timedelta(days=21):
        result["duration_trial"] = duration_review(publications, snapshots)
    WEEKLY.write_text(json.dumps(result, indent=2) + "\n")


def run(now):
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    check_only = event == "push" or (event == "workflow_dispatch" and (
        now.date() < START + timedelta(days=7) or os.environ.get("CHECK_ONLY") == "true"))
    all_pubs = json.loads(PUBLICATIONS.read_text()) if PUBLICATIONS.exists() else {}
    pubs = {slug: pub for slug, pub in all_pubs.items() if pub.get("series") in SERIES
            and START.isoformat() <= pub.get("publish_on", "") <= now.date().isoformat()}
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()

    @lru_cache(maxsize=1)
    def controls():
        return verify_access(pubs, token, now)

    if check_only:
        if controls() is None:
            return 1
        # A check of only the latest video can miss faults on seven-day-old releases.
        failed = False
        for slug, pub in pubs.items():
            if due(pub, now):
                values, reasons = read_observation(slug, pub, token, controls)
                if len(values) == len(METRICS):
                    print(f"{slug}: all four metrics available (read-only).")
                elif reasons != ["media_unavailable"]:
                    failed = True
        return int(failed)
    if now.date() < START + timedelta(days=7):
        return 0
    state = json.loads(os.environ.get("REELS_PILOT_INSIGHTS") or '{"snapshots":{}, "issues":{}}')
    snapshots, issues = state["snapshots"], state["issues"]
    original = json.dumps(state, sort_keys=True)
    # Bound the private secret, including during the four-week pilot.
    for store in (snapshots, issues):
        for slug in list(store):
            if slug not in pubs or now - timestamp(pubs[slug]["published_at"]) > timedelta(days=65):
                del store[slug]
    needs_retry = False
    for slug, pub in pubs.items():
        if not due(pub, now):
            continue
        age = now - timestamp(pub["published_at"])
        previous = snapshots.get(slug, {})
        if previous.get("media_id") != pub["media_id"]:
            previous = {}
        prior_values = previous.get("values", {})
        if len(prior_values) == len(METRICS):
            continue
        if not token:
            print("::warning::Missing IG_ACCESS_TOKEN; no Insights were recorded.")
            needs_retry = True
            issues[slug] = ["missing_access_token"]
            continue
        values, reasons = read_observation(slug, pub, token, controls)
        if reasons:
            issues[slug] = reasons
        else:
            issues.pop(slug, None)
        if len(values) != len(METRICS) and reasons != ["media_unavailable"]:
            needs_retry = True
        # All values in a snapshot must be from the same observation; never mix denominators across retries.
        if values and (len(kpis(values)), len(values)) > (len(kpis(prior_values)), len(prior_values)):
            snapshots[slug] = {"media_id": pub["media_id"], "observed_at": now.isoformat(),
                               "age_hours": round(age.total_seconds() / 3600, 3), "values": values}
    if json.dumps(state, sort_keys=True) != original:
        private_file = Path(os.environ["RUNNER_TEMP"]) / "reels-pilot-snapshots.json"
        with open(private_file, "w", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
            json.dump(state, f, separators=(",", ":"))
    weekly_review(now, pubs, snapshots, issues)
    if FINAL_FROM <= now <= FINAL_FROM + timedelta(days=14):
        pubs = {slug: row for slug, row in pubs.items() if row["publish_on"] <= LAST_SLOT.isoformat()}
        final_issues = {key: value for key, value in issues.items() if key in pubs}
        if len(pubs) < sum(EXPECTED.values()):
            final_issues["publications"] = ["missing_publications"]
        for slug, pub in pubs.items():
            if slug not in snapshots and slug not in final_issues:
                age = now - timestamp(pub["published_at"])
                final_issues[slug] = ["observation_window_missed" if age >= timedelta(days=8) else "awaiting_observation"]
        result = review(pubs, snapshots, final_issues)
        result["duration_trial"] = duration_review(pubs, snapshots)
        REVIEW.write_text(json.dumps(result, indent=2) + "\n")
        if result["status"] == "partial":
            print("::warning::Incomplete pilot coverage. Check publication dates, Meta permissions, metric availability and workflow history for missed windows.")
    print(f"Tracked publications: {len(pubs)}. Private snapshots: {len(snapshots)}.")
    return 1 if needs_retry else 0


if __name__ == "__main__":
    sys.exit(run(datetime.now(UTC)))
