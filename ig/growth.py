"""Growth tracker for @sawaripyari.

Called from publish.py on every loop run (cheap: only does work that is due).
- features(): what each post *was* (hour, weekday, topic, poster kind, hook style, cover, tags, CTA, length)
- checkpoints: insights snapshot per post at 3h / 24h / 72h / 7d, so posts are compared at the same age
- account snapshot once a day: followers, profile views, link taps, reach; follower online hours weekly
- site: Instagram visitors / readings / leads / orders from the website (worker /api/igstats)
- learnings: which hour / day / topic / poster / hook / tag / CTA wins, with sample sizes and confidence
- auto-tune: hashtags that keep under-performing are swapped for proven ones at publish time
- weekly review (Sunday night) + hashtag pulse + "content running out" alert
All reports go to Telegram only.
"""
import collections, datetime as dt, json, os, re, statistics, urllib.request

CHECK = [("h3", 3), ("d1", 24), ("d3", 72), ("d7", 168)]
M_BASE = "reach,views,likes,comments,shares,saved,total_interactions"
M_REEL = M_BASE + ",ig_reels_avg_watch_time,ig_reels_video_view_total_time"
M_POST = M_BASE + ",profile_visits,follows"
TAG_RE = re.compile(r"#[\w\u0900-\u097F]+")
WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
ALWAYS_KEEP = {"#sawaripyari"}


# ---------- features ----------
def daypart(h):
    return "morning 6-11" if 6 <= h < 11 else "midday 11-15" if h < 15 else "evening 15-19" if h < 19 else "night 19-24" if h >= 19 else "late night"


def hook_style(h):
    h = h or ""
    if "?" in h: return "question"
    if re.search(r"\d", h): return "number"
    if "..." in h or "…" in h: return "cliffhanger"
    return "statement"


def features(meta, posted_iso):
    t = dt.datetime.fromisoformat(posted_iso)
    s = meta.get("slot", {})
    typ = s.get("type") or ("reel" if "reel.mp4" in meta.get("files", []) else "post")
    if typ == "reel":
        kind = "reel"
        idx = s.get("idx", 0)
        cta = "mantrit ending" if idx % 2 == 0 else "site ending"
        d = meta.get("duration") or 0
        length = "<25s" if d < 25 else "25-30s" if d <= 30 else ">30s"
    else:
        sl = meta.get("slides") or [{}]
        kind = {"mt_vs": "mantrit", "mt_steps": "mantrit", "mt_list": "mantrit", "quote": "quote"}.get(sl[0].get("kind"), "story carousel" if len(sl) > 1 else "single poster")
        cta, length = "-", f"{len(sl)} slides"
    return {"type": typ, "topic": meta.get("cat") or "-", "kind": kind, "sawari": meta.get("sawari") or "-",
            "hour": t.hour, "weekday": WD[t.weekday()], "daypart": daypart(t.hour), "hook_style": hook_style(meta.get("hook")),
            "cover": (meta.get("cover") or "")[:40], "cta": cta, "length": length,
            "tags": TAG_RE.findall(meta.get("caption") or "")}


# ---------- scoring ----------
def score(i):
    """Weighted: shares/saves/follows say 'this is worth spreading', reach is distribution."""
    if not i: return None
    g = lambda k: i.get(k) or 0
    return g("reach") + 5 * g("shares") + 4 * g("saved") + 3 * g("comments") + g("likes") + 10 * g("follows")


def snap(v):
    return (v.get("ck") or {}).get("d1")


# ---------- API helpers ----------
def media_insights(api, mid, typ):
    for m in ((M_REEL if typ == "reel" else M_POST), M_BASE):
        try:
            r = api("GET", f"{mid}/insights", metric=m)
            out = {}
            for x in r.get("data", []):
                val = (x.get("values") or [{}])[0].get("value")
                if val is None: val = (x.get("total_value") or {}).get("value")
                out[x["name"]] = val
            return out
        except Exception as e:
            err = str(e)
            if "metric" not in err.lower(): raise
    return {}


def one_metric(api, ig, metric, **kw):
    try:
        r = api("GET", f"{ig}/insights", metric=metric, **kw)
        d = (r.get("data") or [{}])[0]
        tv = (d.get("total_value") or {}).get("value")
        if tv is not None: return tv
        vals = d.get("values") or []
        return vals[-1].get("value") if vals else None
    except Exception:
        return None


def site_stats(cfg):
    import hashlib
    bt = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    key = hashlib.sha256(("igstats:" + bt).encode()).hexdigest() if bt else ""
    url = cfg.get("site_stats_url", "https://sawaripyari.in/api/igstats")
    try:
        req = urllib.request.Request(url + ("?k=" + key if key else ""), headers={"User-Agent": "sawari-growth"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r).get("days", {})
    except Exception:
        return {}


# ---------- main entry ----------
def run(api, state, cfg, now, media_dir, plan, notify, save):
    posted = {k: v for k, v in state.items() if isinstance(v, dict) and v.get("media_id")}
    # 1) backfill features for older posts
    for k, v in posted.items():
        if "f" not in v:
            mp = os.path.join(media_dir, k, "meta.json")
            if os.path.exists(mp):
                try: v["f"] = features(json.load(open(mp)), v.get("posted") or v["slot"])
                except Exception: pass
    # 2) checkpoints (at most 12 API calls per run)
    calls = 0
    for k, v in sorted(posted.items(), key=lambda kv: kv[1].get("posted", "")):
        age = (now - dt.datetime.fromisoformat(v["posted"])).total_seconds() / 3600
        ck = v.setdefault("ck", {})
        for name, hrs in CHECK:
            if name in ck or age < hrs or age > hrs + 96:  # too late for a fair comparison -> skip
                continue
            if calls >= 12: break
            try:
                ins = media_insights(api, v["media_id"], v.get("type", "post")); calls += 1
                ins["age_h"] = round(age, 1); ck[name] = ins; v["ins"] = ins
            except Exception as e:
                v["ins_err"] = str(e)[:120]
                if "access blocked" in str(e).lower(): save(); return
    save()
    # 3) daily report + account snapshot after 22:10 IST
    if (now.hour, now.minute) >= (22, 10) and state.get("_grow_day") != now.date().isoformat():
        state["_grow_day"] = now.date().isoformat()
        daily(api, state, cfg, now, plan, notify)
        save()
    # 4) weekly review Sunday after 22:25 (needs data)
    wk = now.strftime("%G-W%V")
    if now.weekday() == 6 and (now.hour, now.minute) >= (22, 25) and state.get("_grow_week") != wk:
        state["_grow_week"] = wk
        weekly(api, state, cfg, now, notify)
        save()


def daily(api, state, cfg, now, plan, notify):
    ig = cfg["ig_id"]
    posted = {k: v for k, v in state.items() if isinstance(v, dict) and v.get("media_id")}
    today = now.date().isoformat()
    yday = (now.date() - dt.timedelta(days=1)).isoformat()
    # refresh today's posts (live numbers)
    for v in posted.values():
        if v["posted"][:10] == today:
            try: v["ins"] = media_insights(api, v["media_id"], v.get("type", "post"))
            except Exception: pass
    acc = {}
    try: acc = api("GET", ig, fields="followers_count,media_count")
    except Exception: pass
    a = {"followers": acc.get("followers_count"), "media": acc.get("media_count")}
    for m in ("reach", "profile_views", "profile_links_taps", "website_clicks", "accounts_engaged", "views"):
        a[m] = one_metric(api, ig, m, period="day", metric_type="total_value")
    fu = one_metric(api, ig, "follows_and_unfollows", period="day", metric_type="total_value")
    a["follows_and_unfollows"] = fu
    state.setdefault("_acct", {})[today] = a
    prev = state["_acct"].get(yday, {})
    site = site_stats(cfg)
    state["_site"] = site
    st = site.get(today, {})
    # weekly-ish: follower online hours
    if now.weekday() == 6 or "_online" not in state:
        try:
            r = api("GET", f"{ig}/insights", metric="online_followers", period="lifetime")
            hrs = collections.Counter()
            for day in (r.get("data") or [{}])[0].get("values", []):
                for h, n in (day.get("value") or {}).items():
                    hrs[int(h)] += n or 0
            if hrs:
                # Instagram reports these hours in Pacific time (UTC-8 in winter); IST = +13h30
                state["_online"] = {"at": today, "top": [f"{(h + 13) % 24}:30" for h, _ in hrs.most_common(4)]}
        except Exception:
            pass

    def delta(k):
        if a.get(k) is None or prev.get(k) is None: return ""
        d = a[k] - prev[k]
        return f" ({'+' if d >= 0 else ''}{d})"

    L = [f"📊 @sawaripyari — {now:%d %b} growth report"]
    L.append(f"👥 Followers {a.get('followers', '?')}{delta('followers')} · Profile views {a.get('profile_views', '-')} · Bio-link taps {a.get('profile_links_taps', a.get('website_clicks', '-'))}")
    L.append(f"📡 Account reach today {a.get('reach', '-')} · Accounts engaged {a.get('accounts_engaged', '-')}")
    if st:
        L.append(f"🌐 Website from Instagram: {st.get('visitors', 0)} visitors · {st.get('readings', 0)} readings · {st.get('leads', 0)} leads · {st.get('orders', 0)} orders")
    tp = [v for v in posted.values() if v["posted"][:10] == today]
    if tp:
        L.append("")
        L.append(f"Today's {len(tp)} posts (live numbers):")
        for v in sorted(tp, key=lambda v: -(score(v.get("ins")) or 0)):
            i = v.get("ins") or {}
            wt = i.get("ig_reels_avg_watch_time")
            L.append(f"{'🎬' if v.get('type') == 'reel' else '🖼'} {v['posted'][11:16]} · 👁 {i.get('reach', '-')} · ❤️ {i.get('likes', '-')} · 💬 {i.get('comments', '-')} · 🔁 {i.get('shares', '-')} · 🔖 {i.get('saved', '-')}"
                     + (f" · ⏱ {wt / 1000:.1f}s" if wt else "") + f" — {(v.get('hook') or '')[:34]}")
    # yesterday's posts at 24h — the fair comparison
    yd = [v for v in posted.values() if v["posted"][:10] == yday and snap(v)]
    if yd:
        b = max(yd, key=lambda v: score(snap(v)))
        L.append("")
        L.append(f"🏆 Yesterday's winner at 24h: {(b.get('hook') or '')[:50]} — score {score(snap(b))} ({b['f']['kind']}, {b['posted'][11:16]}) {b.get('permalink', '')}")
    lr = learn(posted)
    if lr["n"] >= 6:
        L.append("")
        L.append(f"🧠 Learning so far ({lr['n']} posts with 24h data, {lr['conf']}):")
        for dim in ("daypart", "kind", "topic", "hook_style"):
            if lr["dims"].get(dim):
                best = lr["dims"][dim][0]
                L.append(f"• Best {LABEL[dim]}: {best[0]} (avg {best[1]:.0f}, n={best[2]})")
    left = content_left(plan, state, now)
    if left is not None and left <= 3:
        L.append("")
        L.append(f"⚠️ Content runs out in {left} day(s) (last scheduled post {last_slot(plan)[:10]}). Ask Claude to build the next batch from these results so posting doesn't stop.")
    L.append("")
    L.append("Score = reach + 5×shares + 4×saves + 3×comments + likes + 10×follows, compared at the same age (24h).")
    notify.tg("\n".join(L))


LABEL = {"hour": "hour", "daypart": "time of day", "weekday": "day", "type": "format", "kind": "poster/video type", "topic": "topic",
         "hook_style": "hook style", "cta": "reel ending", "length": "length", "sawari": "Sawari"}


def learn(posted):
    rows = [(v["f"], score(snap(v)), snap(v)) for v in posted.values() if v.get("f") and snap(v)]
    out = {"n": len(rows), "dims": {}, "tags": [], "avg": 0}
    if not rows: return out
    allv = [s for _, s, _ in rows]
    out["avg"] = statistics.mean(allv)
    out["conf"] = "early signal — keep watching" if len(rows) < 15 else "moderate" if len(rows) < 40 else "reliable"
    for dim in LABEL:
        d = collections.defaultdict(list)
        for f, s, _ in rows:
            if dim == "cta" and f.get("type") != "reel": continue
            d[f.get(dim)].append(s)
        res = sorted(((k, statistics.mean(x), len(x)) for k, x in d.items() if len(x) >= 2), key=lambda z: -z[1])
        if len(res) >= 2: out["dims"][dim] = res
    # reels: watch time vs score
    tg = collections.defaultdict(list)
    for f, _, i in rows:
        for t in set(f.get("tags", [])): tg[t].append(i.get("reach") or 0)
    avg_reach = statistics.mean([(i.get("reach") or 0) for _, _, i in rows]) or 1
    out["tags"] = sorted(((t, statistics.mean(x) / avg_reach, len(x)) for t, x in tg.items() if len(x) >= 3), key=lambda z: -z[1])
    return out


def weekly(api, state, cfg, now, notify):
    posted = {k: v for k, v in state.items() if isinstance(v, dict) and v.get("media_id")}
    lr = learn(posted)
    L = [f"🧭 Weekly growth review — week ending {now:%d %b}"]
    acct = state.get("_acct", {})
    days = sorted(acct)[-8:]
    if len(days) >= 2 and acct[days[0]].get("followers") is not None and acct[days[-1]].get("followers") is not None:
        L.append(f"👥 Followers {acct[days[0]]['followers']} → {acct[days[-1]]['followers']} this week")
    site = state.get("_site", {})
    wk = [(now.date() - dt.timedelta(days=i)).isoformat() for i in range(7)]
    sv = {k: sum((site.get(d) or {}).get(k, 0) for d in wk) for k in ("visitors", "readings", "leads", "orders")}
    if any(sv.values()):
        L.append(f"🌐 From Instagram to website: {sv['visitors']} visitors → {sv['readings']} readings → {sv['leads']} leads → {sv['orders']} orders")
    if lr["n"] < 4:
        L.append(f"Only {lr['n']} posts have 24h numbers so far — patterns show up after ~15.")
        notify.tg("\n".join(L)); return
    L.append(f"Based on {lr['n']} posts compared at 24h ({lr['conf']}). Average score {lr['avg']:.0f}.")
    for dim in ("daypart", "hour", "weekday", "type", "kind", "topic", "hook_style", "cta", "length"):
        r = lr["dims"].get(dim)
        if not r: continue
        top = ", ".join(f"{k} {s:.0f} (n={n})" for k, s, n in r[:3])
        low = r[-1]
        L.append(f"• {LABEL[dim].capitalize()}: best {top} · weakest {low[0]} {low[1]:.0f}")
    # top & bottom posts
    ranked = sorted(posted.values(), key=lambda v: -(score(snap(v)) or -1))
    ranked = [v for v in ranked if snap(v)]
    if ranked:
        L.append("")
        L.append("🏆 Top 3 so far:")
        for v in ranked[:3]:
            i = snap(v)
            L.append(f"  {score(i)} · 👁{i.get('reach')} 🔁{i.get('shares')} 🔖{i.get('saved')} — {(v.get('hook') or '')[:40]} {v.get('permalink', '')}")
        L.append("🔻 Weakest: " + (ranked[-1].get("hook") or "")[:40])
    # reels: watch time
    wt = [(snap(v).get("ig_reels_avg_watch_time"), v) for v in posted.values() if v.get("type") == "reel" and snap(v) and snap(v).get("ig_reels_avg_watch_time")]
    if wt:
        avg = statistics.mean(w for w, _ in wt) / 1000
        L.append(f"⏱ Reels hold people for {avg:.1f}s on average (reels are ~21-35s). Under ~8s means the first 2 seconds need a stronger hook.")
    if state.get("_online", {}).get("top"):
        L.append(f"🕐 Your followers are most online around: {', '.join(sorted(state['_online']['top'], key=lambda x: int(x.split(':')[0])))} IST")
    # hashtags: lift & auto-tune
    tags = lr["tags"]
    if tags:
        L.append("")
        L.append("#️⃣ Hashtags vs average reach: best " + ", ".join(f"{t} ×{l:.2f}" for t, l, n in tags[:4])
                 + (" · weakest " + ", ".join(f"{t} ×{l:.2f}" for t, l, n in tags[-3:]) if len(tags) > 4 else ""))
        tune = {"drop": [t for t, l, n in tags if l < 0.75 and n >= 4 and t not in ALWAYS_KEEP][:3],
                "add": [t for t, l, n in tags if l > 1.2 and n >= 4][:3], "at": now.isoformat()}
        if tune["drop"] and tune["add"] and lr["n"] >= 15:
            state["_tagtune"] = tune
            L.append(f"🔧 Auto-tune ON: replacing {', '.join(tune['drop'])} with {', '.join(tune['add'])} in upcoming captions.")
    pulse = hashtag_pulse(api, state, cfg, now)
    if pulse:
        L.append("📈 Hashtag activity on Instagram (top posts' avg engagement): " + ", ".join(f"{t} {e:.0f}" for t, e in pulse[:6]))
    L.append("")
    L.append("Next steps are chosen from these numbers; with fewer than ~5 posts in a group, treat it as a hint, not a rule.")
    notify.tg("\n".join(L))


def hashtag_pulse(api, state, cfg, now):
    """Instagram allows 30 unique hashtag lookups per 7 days — use 8, rotating."""
    ig = cfg["ig_id"]
    used = collections.Counter()
    for v in state.values():
        if isinstance(v, dict) and v.get("f"): used.update(v["f"].get("tags", []))
    pool = [t for t, _ in used.most_common(40) if t not in ALWAYS_KEEP]
    if not pool: return []
    wkn = int(now.strftime("%V"))
    pick = [pool[(wkn * 8 + i) % len(pool)] for i in range(min(8, len(pool)))]
    out = []
    for t in dict.fromkeys(pick):
        try:
            hid = api("GET", "ig_hashtag_search", user_id=ig, q=t.lstrip("#"))["data"][0]["id"]
            tm = api("GET", f"{hid}/top_media", user_id=ig, fields="like_count,comments_count", limit=25).get("data", [])
            if tm: out.append((t, statistics.mean((m.get("like_count") or 0) + 2 * (m.get("comments_count") or 0) for m in tm)))
        except Exception:
            continue
    state["_pulse"] = {"at": now.isoformat(), "tags": out}
    return sorted(out, key=lambda z: -z[1])


def tune_caption(caption, state):
    t = state.get("_tagtune")
    if not t: return caption
    tags = TAG_RE.findall(caption)
    add = [a for a in t["add"] if a not in tags]
    for d in t["drop"]:
        if d in tags and add:
            caption = re.sub(re.escape(d) + r"(?![\w\u0900-\u097F])", add.pop(0), caption, count=1)
    return caption


def last_slot(plan):
    s = plan.slots()
    return s[-1]["when"] if s else ""


def content_left(plan, state, now):
    ls = last_slot(plan)
    if not ls: return None
    return (dt.datetime.fromisoformat(ls).date() - now.date()).days
