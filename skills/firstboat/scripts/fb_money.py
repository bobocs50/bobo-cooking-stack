#!/usr/bin/env python3
"""fb_money.py - what the boats cost, read from the ledger for `fb_boat.py cost` (and the end of an order). It changes nothing.

What the ledger keeps of a deleted boat: its row stays with state deleted or gone, its size and every run (from, until,
deadline), so its cost can be counted later. A boat that took a second task (fb_crew.py reuse) notes in "held" until when it
held the earlier one; the earlier task's row is a ghost with no runs. A reuse from before that note has no such time: the split
of that boat between its tasks is "not known", never guessed. The same for an order given before an order noted its start, and
for a size whose price is not known.

  pieces(state, now)        [(row, task or None, from, until)] of every run, a boat that held two tasks split by time
  page(state, now, boat)    the lines of /firstboat cost; boat: what Boat itself says (fb_boat.boat_numbers), or None
  boat_numbers(state, now)  the lines with what Boat itself counts (fb_boat.Client.usage and .account), beside our own sum
  order_cost(state, now)    {"dollars", "hours", "tasks", "text"} of the newest order; "text" alone when it is not known
  away_line(state, now)     the caps of the away period and what is used of them, or ""
  recorded_cost(row)        a record of fb_pipeline_spend.py in a few words
  end_of_order(state, slug) the "text" of order_cost when slug was the last open task of its order, else None

Python 3, standard library only.
"""

import time

import fb_boat
import fb_common
import fb_task
from fb_common import FirstboatError

DAY, MONTH = 24 * 3600, 30 * 24 * 3600


def epoch(text):
    """A stamp of fb_common.stamp() as seconds, or None."""
    try:
        return time.mktime(time.strptime(text, "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return None


def price(row):
    try:
        return fb_boat.price(row.get("size"))
    except FirstboatError:
        return None


def unsplit(state):
    """The ids of boats that held more than one task with no note of when the first one ended."""
    held = {}
    for row in state["boats"]:
        if row.get("id"):
            held.setdefault(row["id"], set()).update(item["task"] for item in row.get("held") or [])
    return {row["id"] for row in state["boats"] if row.get("id") and row["state"] == "gone" and not row.get("runs") and row.get("task")
            and row["task"] not in held.get(row["id"], ())}


def pieces(state, now):
    """Every run of every boat as (row, task, from, until); an open run ends now. A boat that held two tasks is cut at the time it
    took the next one. A boat in unsplit() gives its pieces with task None and is named in tasks_not_known()."""
    found, unknown = [], unsplit(state)
    for row in state["boats"]:
        held = sorted(row.get("held") or [], key=lambda item: item["until"])
        for run in row.get("runs") or []:
            start, end = run["from"], run["until"] if run["until"] is not None else max(now, run["from"])
            for item in held + [{"task": row.get("task"), "until": None}]:
                stop = end if item["until"] is None else min(end, item["until"])
                if stop > start:
                    found.append((row, None if row.get("id") in unknown else item["task"], start, stop))
                    start = stop
    return found


def tasks_not_known(state):
    """The tasks whose share cannot be told: they were on a boat that held two tasks before that boat noted when."""
    ids = unsplit(state)
    return {row["task"] for row in state["boats"] if row.get("id") in ids and row.get("task")}


def total(parts, start, end):
    """(dollars, hours, a price was not known) of the parts between start and end."""
    dollars = hours = 0.0
    missing = False
    for row, _task, begin, until in parts:
        seconds = max(0, min(until, end) - max(begin, start))
        if not seconds:
            continue
        hours += seconds / 3600.0
        cost = price(row)
        missing = missing or cost is None
        dollars += seconds / 3600.0 * (cost or 0)
    return dollars, hours, missing


def money(dollars, missing=False):
    return "not known (a boat of a size without a known price)" if missing else "$%.2f" % dollars


def order_tasks(state):
    """(the tasks of the newest order, its start) or (None, None) when the order has no start noted."""
    started = (state.get("order") or {}).get("started")
    if not isinstance(started, (int, float)):
        return None, None
    return [task for task in state["tasks"] if (epoch(task.get("created")) or 0) >= started], started


def per_task(state, now, tasks):
    """[(task, dollars, hours, why not known or "")]."""
    parts, unknown = pieces(state, now), tasks_not_known(state)
    rows = []
    for task in tasks:
        if task["slug"] in unknown:
            rows.append((task, 0.0, 0.0, "not known: its boat also held another task, and when it changed was not noted"))
            continue
        dollars, hours, missing = total([part for part in parts if part[1] == task["slug"]], 0, now)
        rows.append((task, dollars, hours, "not known (a boat of a size without a known price)" if missing else ""))
    return rows


def order_cost(state, now=None):
    now = time.time() if now is None else now
    tasks, started = order_tasks(state)
    if tasks is None:
        return {"text": "The cost of this order is not known: it was given before firstboat noted when an order starts."}
    rows = per_task(state, now, tasks)
    if any(why for _task, _dollars, _hours, why in rows):
        return {"text": "The cost of this order is not known in full: %s."
                % "; ".join("%s %s" % (task["slug"], why) for task, _dollars, _hours, why in rows if why)}
    dollars, hours = sum(row[1] for row in rows), sum(row[2] for row in rows)
    return {"dollars": round(dollars, 4), "hours": round(hours, 2), "tasks": len(rows),
            "text": "This order cost $%.2f of rented boat time: %s, %.1f boat hours." % (dollars, fb_task.plural(len(rows), "task"), hours)}


def end_of_order(state, slug, now=None):
    """After a landing or a drop: the cost of the order in one line, when nothing of it is open any more. An order with no start noted
    is taken as all tasks there are."""
    tasks, _started = order_tasks(state)
    pool = state["tasks"] if tasks is None else tasks
    if slug not in [task["slug"] for task in pool] or not all(fb_task.is_over(task) for task in pool):
        return None
    return order_cost(state, now)["text"]


def away_line(state, now=None):
    """The caps of the away period and what is used of them, in one line; "" while the owner is not away (fb_afk_contract.py)."""
    import fb_afk_contract
    caps = fb_afk_contract.away_caps()
    if not caps:
        return ""
    now = time.time() if now is None else now
    line = "Away since %s: at most %s at once, %d now" % (fb_common.stamp(caps["since"]), fb_task.plural(caps["workers"], "boat"),
                                                          fb_afk_contract.live_ordinary_workers(state))
    if caps["dollars"] is not None:
        dollars, _hours, missing = total(pieces(state, now), caps["since"], now)
        line += "; %s of the $%.2f for this away period" % (money(dollars, missing), caps["dollars"])
    return line


def recorded_cost(row):
    """A record of fb_pipeline_spend.py in a few words: its boat time and, where a pipeline was read, its tokens."""
    boat, tokens = row.get("boat") or {}, row.get("total")
    text = "cost not known" if boat.get("dollars") is None else "$%.2f" % boat["dollars"]
    if tokens:
        parts = ["%s%d %s" % ("at least " if tokens[key]["unknown"] else "", tokens[key]["total"], word)
                 for key, word in (("input_tokens", "in"), ("output_tokens", "out"))]
        text += ", pipeline tokens: " + ", ".join(parts)
    return text


def record_lines(limit=10):
    """The newest records per task, for the page; none when nothing was recorded yet."""
    import fb_pipeline_spend
    rows = fb_pipeline_spend.recorded()
    if not rows:
        return []
    width = max(len(row["task"]) for row in rows[-limit:])
    lines = ["", "Finished tasks (the record of each, newest last)"]
    lines += ["  %s  %s  %s" % (row["task"].ljust(width), str(row.get("recorded_at"))[:10], recorded_cost(row)) for row in rows[-limit:]]
    return lines + (["  and %d older in %s" % (len(rows) - limit, fb_pipeline_spend.ledger_path())] if len(rows) > limit else [])


def clock(seconds):
    return time.strftime("%H:%M", time.localtime(seconds))


def page(state, now=None, boat=None):
    """The lines of /firstboat cost."""
    now = time.time() if now is None else now
    parts = pieces(state, now)
    limit = state["settings"]["limit"]
    day, _hours, missing = total(parts, now - DAY, now)
    lines = ["What the rented boats cost (Boat's bill for boat time; your Claude plan is apart)", "",
             "Last 24 hours: %s of the $%.2f limit" % (money(day, missing), limit), "  " + fb_boat.limit_line(state)]
    away = away_line(state, now)
    lines += (["  " + away] if away else []) + ["", "Running now"]
    running = [row for row in state["boats"] if row["state"] in fb_boat.COUNTED and row.get("runs")]
    for row in running:
        run, cost = row["runs"][-1], price(row)
        name = "%s (%s)" % (row["name"], row.get("task") or row.get("kind") or "-")
        if cost is None:
            lines.append("  %s: not known (a size without a known price)" % name)
            continue
        so_far = max(0, now - run["from"]) / 3600.0 * cost
        more = max(0, run["deadline"] - now) / 3600.0 * cost
        lines.append("  %s: $%.2f so far in this run; at most $%.2f more until it stops by itself at %s (while it works, that stop moves on)"
                     % (name, so_far, more, clock(run["deadline"])))
    if not running:
        lines.append("  none")
    tasks, started = order_tasks(state)
    if tasks is None:
        lines += ["", "This order: %s" % ("not known (it was given before firstboat noted when an order starts)" if state["tasks"] else "there is none yet")]
    else:
        rows = per_task(state, now, tasks)
        if any(why for *_rest, why in rows):
            head = "not known in full"
        else:
            head = "$%.2f, %.1f boat hours" % (sum(row[1] for row in rows), sum(row[2] for row in rows))
        lines += ["", "This order (since %s): %s" % (fb_common.stamp(started), head)]
        width = max([len(task["slug"]) for task, *_rest in rows] + [4])
        for task, dollars, hours, why in rows:
            lines.append("  %s  %-8s %s" % (task["slug"].ljust(width), task["state"], why or "%5.1f h  $%.2f" % (hours, dollars)))
        if not rows:
            lines.append("  no task yet")
    lines += record_lines()
    month, _hours, missing = total(parts, now - MONTH, now)
    first = min([run["from"] for row in state["boats"] for run in row.get("runs") or []] or [now])
    since = " (firstboat's record starts %s)" % fb_common.stamp(first)[:10] if first > now - MONTH and state["boats"] else ""
    lines += ["", "Last 30 days: %s%s" % (money(month, missing), since)]
    lines += night_lines(state, parts, now)
    if boat is not None:
        lines += [""] + boat
    return lines


def apart(one, other):
    """More than 10 percent and more than 5 cents apart."""
    gap = abs(one - other)
    return gap > 0.05 and gap > 0.10 * max(one, other)


def boat_numbers(state, now=None, client=None):
    """What Boat itself says about the last 24 hours, beside our own sum. No answer: ours stand, and that is said."""
    now = time.time() if now is None else now
    ours, _hours, missing = total(pieces(state, now), now - DAY, now)
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - DAY))
    ids = list(dict.fromkeys(row["id"] for row in state["boats"] if row.get("id") and any(
        run["until"] is None or run["until"] > now - DAY for run in row.get("runs") or [])))
    lines = ["Boat's own numbers"]
    try:
        client = client or fb_boat.Client()
        counted = [client.usage(ident, since) for ident in ids]
        account = client.account()
    except FirstboatError as error:
        return lines + ["  Boat did not answer (%s); the numbers above are firstboat's own." % fb_boat.short(str(error), 120)]
    theirs = sum(item["dollars"] for item in counted)
    per_dollar = counted[0]["per_dollar"] if counted else fb_boat.SECONDS_PER_DOLLAR
    everything = account["last24h_seconds"] / per_dollar
    lines.append("  firstboat's boats in the last 24 hours: $%.2f by Boat's count, %s by ours" % (theirs, money(ours, missing)))
    if not missing and apart(theirs, ours):
        lines.append("  These two differ by more than 10 percent: Boat's count is the one that is billed.")
    lines.append("  All boats of your account in the last 24 hours: $%.2f (this also counts boats that firstboat did not start)" % everything)
    if not missing and apart(everything, ours):
        lines.append("  That is $%.2f apart from firstboat's own sum; boats that firstboat did not start count there too." % abs(everything - ours))
    lines.append("  Left in your Boat plan: %.1f hours" % account["credit_hours"])
    return lines


def night_lines(state, parts, now):
    """The night boat's share of the last night, when there was one."""
    night = state.get("night")
    if not isinstance(night, dict) or not night.get("status"):
        return []
    start = epoch(night.get("since"))
    if start is None:
        return ["", "Night %s: not known (its start was not noted)" % night.get("number", "?")]
    end = epoch(night.get("taken")) or now
    dollars, _hours, missing = total(parts, start, end)
    own, _hours, missing_own = total([part for part in parts if part[0].get("kind") == "captain"], start, end)
    return ["", "Night %s (%s, %s to %s): %s in all, of which the night boat's own boat %s"
            % (night.get("number", "?"), night.get("date", "?"), night.get("since"), night.get("taken") or "now",
               money(dollars, missing), money(own, missing_own))]
