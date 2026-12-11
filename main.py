#!/usr/bin/env python3
"""IRAN RADAR: Telegram sources -> concise rewrite -> channel publishing."""
from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

import config
import publisher
import sources
import translator
from textutil import (actions, concepts, norm, numbers, numbers_core, places, shorten, stems,  # noqa: F401
                      tokens)  # (re-exported for callers/tests)


def is_breaking(item: sources.Item) -> bool:
    return translator.is_urgent_item(item)


def sort_items(items: list, now: datetime) -> list:
    """Priority first (image of a Trump / US / Iranian-official statement or an Israeli-media report), then
    breaking news (whatever the source), then oldest -> newest so the timeline reads in the order things happened."""
    def rank(item) -> int:
        if translator.is_priority_item(item):
            return 0
        return 1 if is_breaking(item) else 2
    return sorted(items, key=lambda item: (rank(item), (item.published or now).timestamp()))


class State:
    def __init__(self, path: str):
        self.path = path
        self.fresh = not os.path.exists(path)
        self.seen: dict[str, float] = {}
        self.fails: dict[str, int] = {}
        self.defer: dict[str, float] = {}       # uid -> do not retry before this time
        self.chan_fail: dict[str, int] = {}     # channel -> consecutive unusable polls
        self.titles: list[tuple[float, str]] = []   # (timestamp, text) of recently published events
        self.pending: dict[str, float] = {}     # uid -> time a send started (still here = outcome unknown)
        self.skips: list[dict] = []             # last stories NOT published and why (review the AI's decisions)
        self.run_skips: list[dict] = []         # same, this run only (job summary)
        self.last_ai_alert: float = 0.0        # when the admin was last told that the AI rewrite is failing
        self.published: list[tuple[float, str]] = []   # (timestamp, "headline — start of text") of PUBLISHED posts only
        self._sigs: dict[str, tuple] = {}
        if not self.fresh:
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                self.seen = data.get("seen", {})
                self.fails = data.get("fails", {})
                self.defer = data.get("defer", {})
                self.chan_fail = data.get("chan_fail", {})
                self.pending = data.get("pending", {})
                self.skips = data.get("skips", [])
                for entry in data.get("published", []):
                    if isinstance(entry, (list, tuple)) and len(entry) == 2:
                        self.published.append((float(entry[0]), str(entry[1])))
                self.last_ai_alert = float(data.get("last_ai_alert", 0.0) or 0.0)
                now = time.time()
                for entry in data.get("titles", []):
                    if isinstance(entry, str):          # old state format: no timestamp
                        self.titles.append((now, entry))
                    elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                        self.titles.append((float(entry[0]), str(entry[1])))
            except (OSError, ValueError, AttributeError, TypeError):
                self.fresh = True

    def mark(self, uid: str, item: sources.Item | None = None) -> None:
        # (The old per-uid "meta" dict was written on every story and never read: dropped.)
        self.seen[uid] = time.time()
        self.fails.pop(uid, None)
        self.defer.pop(uid, None)
        self.pending.pop(uid, None)

    def remember_title(self, title: str) -> None:
        clean = re.sub(r"\s+", " ", (title or "")).strip()[:700]
        if clean:
            self.titles = (self.titles + [(time.time(), clean)])[-1200:]

    def remember_published(self, post) -> None:
        """Short description of a post that really went out: what the AI is shown as «already published»."""
        text = post.title or ""
        if post.body:
            text = f"{text} — {shorten(post.body, 110)}"
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            self.published = (self.published + [(time.time(), text)])[-400:]

    def log_skip(self, item: sources.Item, reason: str) -> None:
        entry = {"ts": int(time.time()), "reason": reason, "source": item.source, "title": item.title[:200], "url": item.url}
        self.skips = (self.skips + [entry])[-300:]
        self.run_skips.append(entry)

    # ---------------------------------------------------------------- duplicates
    def _signature(self, text: str) -> tuple:
        """Everything the duplicate rules need about a text, computed once: (places, actions, entities, topics,
        polarity, word stems, figures)."""
        sig = self._sigs.get(text)
        if sig is None:
            head = text[:700]
            entities, topics, polarity = concepts(head)
            sig = (frozenset(places(head)), frozenset(actions(head)), entities, topics, polarity,
                   frozenset(stems(head)), frozenset(numbers_core(head)))
            if len(self._sigs) > 3000:
                self._sigs.clear()
            self._sigs[text] = sig
        return sig

    @staticmethod
    def _conflict(a: tuple, b: tuple) -> bool:
        """True when two texts that look alike are still different news: other place, other figures, or opposite
        outcome (accepted vs rejected)."""
        if a[0] and b[0] and not (a[0] & b[0]):
            return True                                   # same wording, different place
        if a[6] and b[6] and not (a[6] & b[6]):
            return True                                   # different figures -> an update / another event
        return a[4] != b[4]                               # «accepted» vs «rejected» / «resumed» vs «cancelled»

    @staticmethod
    def _adds_fact(a: tuple, b: tuple) -> bool:
        """The new text brings something the old one lacks: another actor, or casualties / arrests."""
        return bool(a[2] - b[2]) or bool((a[3] - b[3]) & {"killed", "wounded", "arrest"})

    def find_duplicate(self, text: str, extra=()) -> str | None:
        """Return the earlier text this one repeats, or None. Three rules, all blocked by _conflict():
        1. wording      similar words (after stemming) inside the dedup window;
        2. concept      same actors + same kind of news (Persian/English alike) inside CONCEPT_DEDUP_MINUTES:
                        catches statements, diplomacy and economy news, and stories re-told by another channel;
        3. event        same city + same kind of military event inside EVENT_DEDUP_MINUTES."""
        now = time.time()
        cutoff = now - config.DEDUP_WINDOW_HOURS * 3600
        recent = [(ts, old) for ts, old in self.titles if ts >= cutoff] + [(now, old) for old in extra]
        a = self._signature(text)
        places_a, actions_a, ent_a, top_a, _pol_a, stems_a, nums_a = a

        # ---- 1. wording
        if len(stems_a) >= 4:
            norm_a = " ".join(sorted(stems_a))
            for _, old in recent:
                b = self._signature(old)
                stems_b = b[5]
                if len(stems_b) < 4:
                    continue
                common = len(stems_a & stems_b)
                if common < 3:
                    continue
                overlap = common / len(stems_a | stems_b)
                contained = common / min(len(stems_a), len(stems_b))
                anchored = bool(nums_a and b[6] and nums_a & b[6])      # they quote the same figure
                similar = ((overlap >= 0.45 and common >= 4) or (contained >= 0.70 and common >= 4)
                           or (anchored and contained >= 0.60 and common >= 3))
                if not similar and overlap >= 0.80:
                    similar = SequenceMatcher(None, norm_a, " ".join(sorted(stems_b))).ratio() >= 0.92
                if similar and not self._conflict(a, b):
                    return old

        # ---- 2. concept (works across languages: Persian rewrite vs English source)
        if config.CONCEPT_DEDUP_MINUTES > 0 and top_a and (ent_a or places_a):
            concept_cutoff = now - config.CONCEPT_DEDUP_MINUTES * 60
            all_a = ent_a | top_a | places_a
            for ts, old in reversed(recent):
                if ts < concept_cutoff:
                    continue
                b = self._signature(old)
                core_topics = top_a & b[3]
                core_who = (ent_a & b[2]) | (places_a & b[0])
                if not core_topics or len(core_who) < 2 or len(core_who) + len(core_topics) < 3:
                    continue
                if self._adds_fact(a, b):
                    continue                      # the new text brings a new actor / casualties -> new fact
                all_b = b[2] | b[3] | b[0]
                if len(all_a & all_b) / len(all_a | all_b) < 0.60:
                    continue
                if self._conflict(a, b):
                    continue
                return old

        # ---- 3. event: same city + same kind of military event
        if config.EVENT_DEDUP_MINUTES > 0 and places_a and actions_a:
            event_cutoff = now - config.EVENT_DEDUP_MINUTES * 60
            for ts, old in reversed(recent):
                if ts < event_cutoff:
                    continue
                b = self._signature(old)
                if not (places_a & b[0] and actions_a & b[1]):
                    continue
                if self._adds_fact(a, b):
                    continue
                if nums_a and b[6] and not (nums_a & b[6]):
                    continue
                if a[4] != b[4]:
                    continue
                return old
        return None

    def is_duplicate(self, text: str, extra=()) -> bool:
        return self.find_duplicate(text, extra) is not None

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        now = time.time()
        newest = dict(sorted(self.seen.items(), key=lambda pair: pair[1])[-8000:])
        titles = [[ts, text] for ts, text in self.titles if now - ts < 24 * 3600][-1200:]
        defer = {k: v for k, v in self.defer.items() if v > now}
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"seen": newest, "titles": titles, "fails": self.fails, "defer": defer,
                       "chan_fail": self.chan_fail, "pending": self.pending,
                       "skips": self.skips[-300:], "last_ai_alert": self.last_ai_alert,
                       "published": [[ts, text] for ts, text in self.published if now - ts < 24 * 3600][-400:]},
                      fh, ensure_ascii=False)
        os.replace(tmp, self.path)


RETRY = object()

_OUTCOME_FA = {"machine_translation": "منتشر شد با ترجمه ماشینی کوتاه", "original_short": "منتشر شد با خلاصهٔ متن اصلی (بدون بازنویسی)",
               "retry_later": "منتشر نشد؛ در نوبت تلاش مجدد"}


def alert_ai_failures(state: "State") -> bool:
    """One short Telegram message to the admin when the AI rewrite failed for any story in this run.
    Rate limited (ADMIN_ALERT_COOLDOWN_MINUTES) so a dead key / exhausted quota is reported, not spammed."""
    failures, translator.AI_FAILURES[:] = list(translator.AI_FAILURES), []
    if not failures or not config.ADMIN_CHAT_ID:
        return False
    now = time.time()
    if now - state.last_ai_alert < config.ADMIN_ALERT_COOLDOWN_MINUTES * 60:
        return False
    counts = Counter(f["outcome"] for f in failures)
    lines = [f"⚠️ IRAN RADAR: بازنویسی هوش مصنوعی برای {len(failures)} خبر کار نکرد."]
    lines += [f"• {_OUTCOME_FA.get(k, k)}: {v}" for k, v in counts.items()]
    lines.append(f"علت: {failures[0]['note'] or 'نامشخص'}")
    lines.append("نمونه:")
    lines += [f"– [{f['source']}] {f['title']}" for f in failures[:4]]
    lines.append("کلید API / سهمیهٔ Groq و OpenRouter را بررسی کن.")
    publisher.notify_admin("\n".join(lines))
    state.last_ai_alert = now
    state.save()
    return True


def prepare(item: sources.Item):
    try:
        post = translator.make_post(item)
        if post is not None and translator.is_priority_item(item):
            post.impact = "high"        # priority news also makes a notification sound
        return post
    except Exception as exc:
        print(f"WARN rewrite unavailable for {item.source}: {config.redact(exc)}", file=sys.stderr)
        return RETRY


def _register_failure(state: State, item: sources.Item, reason: str) -> None:
    n = state.fails.get(item.uid, 0) + 1
    state.fails[item.uid] = n
    state.defer[item.uid] = time.time() + min(300, 30 * n)   # back off: 30s, 60s, 90s ...
    print(f"WARN {config.redact(reason)} for {item.uid} (attempt {n}/{config.MAX_FAILS})", file=sys.stderr)


def check_channels(state: State) -> None:
    """Count consecutive polls in which a source returned nothing usable and alert the owner once."""
    for src in config.TELEGRAM_SOURCES:
        channel = src["channel"]
        if sources.STATUS.get(channel, "ok") in ("ok", "backoff"):   # backoff = we paused it ourselves (HTTP 429)
            if sources.STATUS.get(channel, "ok") == "ok":
                state.chan_fail[channel] = 0
            continue
        n = state.chan_fail.get(channel, 0) + 1
        state.chan_fail[channel] = n
        if n == config.CHANNEL_ALERT_AFTER:
            msg = f"⚠️ IRAN RADAR: source «{channel}» returned nothing usable for {n} polls in a row ({sources.STATUS.get(channel)})."
            print(msg, file=sys.stderr)
            publisher.notify_admin(msg)


def resolve_pending(state: State, stats: Counter) -> None:
    """A send that started but never finished (process killed, timeout) may or may not be on the channel."""
    for uid in list(state.pending):
        if config.AMBIGUOUS_SEND_POLICY == "retry":
            state.pending.pop(uid, None)         # story is still unseen -> will be sent again (possible duplicate)
            stats["pending_retry"] += 1
        else:
            print(f"WARN send of {uid} was interrupted; treated as published to avoid a duplicate", file=sys.stderr)
            publisher.notify_admin(f"⚠️ IRAN RADAR: a send was interrupted ({uid}); not repeated to avoid a duplicate.")
            state.mark(uid)
            stats["pending_skipped"] += 1


def cycle(state: State, deadline: float | None = None) -> bool:
    now = datetime.now(timezone.utc)
    stats: Counter = Counter()
    translator.AI_FAILURES.clear()
    translator.GLOBAL_DEADLINE = deadline
    resolve_pending(state, stats)
    items = sources.collect_all()
    check_channels(state)
    stats["collected"] = len(items)
    new = [item for item in items if item.uid not in state.seen]
    stats["new"] = len(new)

    if state.fresh and config.BOOTSTRAP:
        for item in items:
            state.mark(item.uid, item)
            state.remember_title(item.title)
        state.fresh = False
        state.save()
        print(f"Bootstrap: {len(items)} existing Telegram posts marked as seen.")
        return False

    # Missing state (e.g. the Actions cache was evicted) must not re-publish six hours of old news.
    max_age = config.MAX_AGE_MINUTES
    if state.fresh:
        max_age = min(max_age, config.FRESH_START_MAX_AGE_MINUTES)
        print(f"INFO no saved state: only stories from the last {max_age} minutes are eligible")
    state.fresh = False

    cutoff = now - timedelta(minutes=max_age)
    ready = []
    ts_now = time.time()
    for item in new:
        if item.published and item.published < cutoff:
            state.mark(item.uid, item)
            stats["stale"] += 1
        elif state.fails.get(item.uid, 0) >= config.MAX_FAILS:
            print(f"ERROR giving up on {item.uid} after {config.MAX_FAILS} failed attempts: {item.title!r}", file=sys.stderr)
            publisher.notify_admin(f"⚠️ IRAN RADAR: story dropped after {config.MAX_FAILS} failures:\n{item.title[:200]}\n{item.url}")
            state.log_skip(item, "gave_up")
            state.mark(item.uid, item)
            stats["gave_up"] += 1
        elif state.defer.get(item.uid, 0) > ts_now:
            stats["deferred"] += 1
        else:
            ready.append(item)

    batch, raw_pool = [], []
    for item in sort_items(ready, now):
        if len(batch) >= config.MAX_PER_CYCLE:
            break   # the rest stays unseen and is picked up by the next cycle
        # Compare the headline AND the opening of the text (the headline alone is often only a few words).
        probe = item.title if item.text.startswith(item.title) else f"{item.title} {item.text[:250]}"
        dup = state.find_duplicate(item.title, raw_pool) or state.find_duplicate(probe, raw_pool)
        if dup is not None:
            state.mark(item.uid, item)
            stats["dup_before_ai"] += 1
            continue
        raw_pool.append(probe)
        batch.append(item)

    # The model sees what was already published so it can drop a repeat that wording/event rules missed.
    window_start = time.time() - config.DEDUP_WINDOW_HOURS * 3600
    # What the AI is shown as «already published»: the real posts only (the old list held every post twice: raw
    # source headline + rewrite, so 20 lines covered ~10 stories).
    translator.RECENT_POSTS = [text for ts, text in state.published if ts >= window_start][-60:]

    if not batch:
        print("CYCLE " + " ".join(f"{k}={v}" for k, v in sorted(stats.items())))
        state.save()
        return False

    # Rewrites run in parallel but are consumed IN ORDER (breaking first). The old code waited for the whole
    # batch (list(pool.map(...))), so a breaking story could sit behind the slowest rewrite of 11 other stories,
    # and nothing enforced the run deadline while waiting.
    pool = ThreadPoolExecutor(max_workers=config.AI_WORKERS)
    futures = [pool.submit(prepare, item) for item in batch]
    published_count = 0
    try:
        for item, future in zip(batch, futures):
            remaining = None if not deadline else deadline - time.time()
            if remaining is not None and remaining <= 0:
                print("INFO run time is over; remaining stories are left for the next run")
                break
            try:
                post = future.result(timeout=remaining)
            except FutureTimeout:
                print("INFO run time is over while waiting for a rewrite; remaining stories are left for the next run")
                break

            if post is RETRY:
                _register_failure(state, item, "rewrite failed")
                stats["ai_retry"] += 1
                continue
            if post is None:
                # Explicit editorial skip (not a provider failure). Logged so it never looks like a silent failure.
                reason = "too_short" if translator.too_short_to_publish(item) else "ai_skip"
                print(f"INFO NOT_PUBLISHED: {reason}; source={item.source}; title={item.title!r}", file=sys.stderr)
                state.log_skip(item, reason)
                state.mark(item.uid, item)
                stats["skipped"] += 1
                continue

            # Second duplicate gate after the rewrite catches the same event told in other words / languages.
            event_text = f"{post.title} {post.body}"
            dup = state.find_duplicate(event_text)
            if dup is not None:
                print(f"INFO duplicate event suppressed: {post.title}")
                state.mark(item.uid, item)
                stats["dup_after_ai"] += 1
                continue

            if published_count:
                time.sleep(config.PUBLISH_INTERVAL_SECONDS)   # short spacing, posts go out back to back

            silent = bool(config.SILENT_NON_URGENT and post.kind != "breaking" and post.impact != "high")

            state.pending[item.uid] = time.time()    # «send started»: survives a crash between send and mark
            state.save()
            try:
                result = publisher.publish(item, post, silent=silent)
            except publisher.AmbiguousSend as exc:
                state.pending.pop(item.uid, None)
                if config.AMBIGUOUS_SEND_POLICY == "retry":
                    _register_failure(state, item, f"publish outcome unknown ({exc}); will retry")
                else:
                    print(f"WARN publish outcome unknown ({exc}); NOT retrying to avoid a duplicate: {item.title!r}", file=sys.stderr)
                    publisher.notify_admin(f"⚠️ IRAN RADAR: send outcome unknown ({exc}); not repeated:\n{item.title[:200]}")
                    state.log_skip(item, "send_unknown")
                    state.mark(item.uid, item)
                stats["send_unknown"] += 1
            except Exception as exc:
                state.pending.pop(item.uid, None)
                _register_failure(state, item, f"publish error: {exc}")
                stats["publish_error"] += 1
            else:
                published_count += 1
                stats["published"] += 1
                state.mark(item.uid, item)
                state.remember_title(item.title)
                state.remember_title(event_text)
                state.remember_published(post)
                print(f"Published [{post.kind}{'/silent' if silent else ''}] "
                      f"internal_source={item.source}: {post.title}")
            state.save()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    print("CYCLE " + " ".join(f"{k}={v}" for k, v in sorted(stats.items())))
    state.save()
    alert_ai_failures(state)
    return published_count > 0


def write_job_summary(state: State) -> None:
    """On GitHub Actions: list this run's unpublished stories in the job summary so the AI's decisions can be reviewed."""
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path or not state.run_skips:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("### Stories not published in this run\n\n| reason | source | title |\n|---|---|---|\n")
            for entry in state.run_skips[-100:]:
                title = entry["title"].replace("|", "\\|").replace("\n", " ")
                fh.write(f"| {entry['reason']} | {entry['source']} | {title} |\n")
    except OSError:
        pass


def main() -> None:
    if "--show-skips" in sys.argv:
        for entry in State(config.STATE_FILE).skips[-50:]:
            when = datetime.fromtimestamp(entry["ts"], timezone.utc).strftime("%m-%d %H:%M")
            print(f"{when}  {entry['reason']:<12} {entry['source']:<20} {entry['title']}")
        return
    if not config.DRY_RUN and not (config.BOT_TOKEN and config.CHANNEL):
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing")
    if not (config.GROQ_API_KEY or config.OPENROUTER_API_KEY):
        print("WARN no Groq/OpenRouter API key configured; source text / machine translation will be used", file=sys.stderr)
    state = State(config.STATE_FILE)
    once = "--once" in sys.argv
    deadline = time.time() + config.RUN_MINUTES * 60 if config.RUN_MINUTES else None
    while True:
        if deadline and time.time() >= deadline:
            break
        started = time.time()
        try:
            cycle(state, deadline)
        except Exception as exc:
            print(f"ERROR cycle: {config.redact(exc)}", file=sys.stderr)
        if once:
            break
        # Poll at a fixed rhythm. (The old code also waited PUBLISH_INTERVAL_SECONDS=60 after every
        # publication, which delayed the next poll by a full minute.)
        sleep_for = max(1.0, config.POLL_SECONDS - (time.time() - started))
        if deadline:
            runtime_left = deadline - time.time()
            if runtime_left <= 1:
                break
            sleep_for = min(sleep_for, runtime_left)
        time.sleep(max(0.1, sleep_for))
    try:
        state.save()
    except Exception as exc:
        print(f"WARN final state save failed: {exc}", file=sys.stderr)
    write_job_summary(state)


if __name__ == "__main__":
    main()
