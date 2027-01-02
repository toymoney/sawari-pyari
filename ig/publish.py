"""Publish due items to Instagram, collect insights, send Telegram reports.
python ig/publish.py <media_dir> <media_sha> [--insights]
State: ig/state/posted.json (committed by the workflow).
"""
import datetime as dt, json, os, sys, time, urllib.parse, urllib.request, urllib.error, collections
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import plan, notify, growth

G = "https://graph.facebook.com/v21.0/"
CFG = plan.CFG
IG = CFG["ig_id"]
TOK = os.environ.get("IG_TOKEN", "").strip()
MEDIA, SHA = sys.argv[1], sys.argv[2]
STATE_P = os.path.join(HERE, "state", "posted.json")
os.makedirs(os.path.dirname(STATE_P), exist_ok=True)
state = json.load(open(STATE_P)) if os.path.exists(STATE_P) else {}
now = dt.datetime.now(plan.IST)


def api(method, path, **params):
    params["access_token"] = TOK
    data = urllib.parse.urlencode(params).encode()
    url = G + path
    req = urllib.request.Request(url + ("?" + data.decode() if method == "GET" else ""), data=None if method == "GET" else data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try: err = json.load(e).get("error", {})
        except Exception: err = {}
        raise RuntimeError(f"{err.get('message', e)} (code {err.get('code')}/{err.get('error_subcode')})")


def url_for(sid, fname):
    return f"https://cdn.jsdelivr.net/gh/{CFG['repo']}@{SHA}/{sid}/{fname}"


def wait_ready(cid, limit=600):
    t0 = time.time()
    while time.time() - t0 < limit:
        st = api("GET", cid, fields="status_code,status")
        if st.get("status_code") == "FINISHED": return
        if st.get("status_code") in ("ERROR", "EXPIRED"): raise RuntimeError(f"container {st}")
        time.sleep(8)
    raise RuntimeError("container not ready in time")


def publish(sid, meta):
    if meta["slot"]["type"] == "reel":
        c = api("POST", f"{IG}/media", media_type="REELS", video_url=url_for(sid, "reel.mp4"),
                cover_url=url_for(sid, "cover.jpg"), caption=meta["caption"], share_to_feed="true")["id"]
        wait_ready(c)
    elif len(meta["files"]) == 1:
        c = api("POST", f"{IG}/media", image_url=url_for(sid, meta["files"][0]), caption=meta["caption"])["id"]
        wait_ready(c, 120)
    else:
        kids = []
        for f in meta["files"]:
            k = api("POST", f"{IG}/media", image_url=url_for(sid, f), is_carousel_item="true")["id"]
            kids.append(k)
        for k in kids: wait_ready(k, 120)
        c = api("POST", f"{IG}/media", media_type="CAROUSEL", children=",".join(kids), caption=meta["caption"])["id"]
        wait_ready(c, 120)
    mid = api("POST", f"{IG}/media_publish", creation_id=c)["id"]
    pl = api("GET", mid, fields="permalink").get("permalink", "")
    return mid, pl


def do_publish():
    if not CFG.get("live"):
        print("not live yet"); return
    due = [s for s in plan.slots() if s["id"] not in state and dt.datetime.fromisoformat(s["when"]) <= now]
    # skip anything more than 6h late (e.g. runner outage) so the feed doesn't get a burst
    late = [s for s in due if now - dt.datetime.fromisoformat(s["when"]) > dt.timedelta(hours=6)]
    for s in late:
        state[s["id"]] = {"skipped": "late", "slot": s["when"]}
    due = [s for s in due if s not in late][:2]
    for s in due:
        mp = os.path.join(MEDIA, s["id"], "meta.json")
        if not os.path.exists(mp):
            notify.tg(f"⚠️ {s['id']} due at {s['when'][11:16]} but not rendered yet — will retry next run."); continue
        meta = json.load(open(mp))
        meta["caption"] = growth.tune_caption(meta["caption"], state)
        try:
            mid, pl = publish(s["id"], meta)
            state[s["id"]] = {"media_id": mid, "permalink": pl, "posted": now.isoformat(), "slot": s["when"],
                              "type": s["type"], "cat": meta.get("cat"), "hook": meta.get("hook", "")[:80],
                              "f": growth.features(meta, now.isoformat())}
            kind = "🎬 Reel" if s["type"] == "reel" else "🖼 Post"
            notify.tg(f"{kind} posted on @sawaripyari ({s['when'][11:16]} IST)\n{meta.get('hook','')[:80]}\n{pl}")
        except Exception as e:
            if "access blocked" in str(e).lower() or "code 190" in str(e) or "code 200/5258005" in str(e):
                # account-level block: don't burn the item, hold everything and alert once an hour
                if state.get("_blocked_alert", "")[:13] != now.isoformat()[:13]:
                    state["_blocked_alert"] = now.isoformat()
                    notify.tg(f"⏸ Instagram posting paused: Meta is blocking the app ({str(e)[:120]}). Nothing is lost — items post once access is back.")
                json.dump(state, open(STATE_P, "w"), indent=1, ensure_ascii=False)
                return
            n = state.get("_fails", {}).get(s["id"], 0) + 1
            state.setdefault("_fails", {})[s["id"]] = n
            notify.tg(f"❌ {s['id']} failed (try {n}): {str(e)[:300]}")
            if n >= 3: state[s["id"]] = {"skipped": "failed", "error": str(e)[:300], "slot": s["when"]}
        json.dump(state, open(STATE_P, "w"), indent=1, ensure_ascii=False)


METRICS = {"reel": "reach,likes,comments,shares,saved,views,total_interactions",
           "post": "reach,likes,comments,shares,saved,views,total_interactions"}


def do_insights():
    posted = {k: v for k, v in state.items() if isinstance(v, dict) and v.get("media_id")}
    for k, v in posted.items():
        try:
            r = api("GET", f"{v['media_id']}/insights", metric=METRICS[v["type"]])
            v["ins"] = {m["name"]: (m.get("values") or [{}])[0].get("value", m.get("total_value", {}).get("value")) for m in r.get("data", [])}
        except Exception as e:
            v["ins_err"] = str(e)[:120]
    try:
        acc = api("GET", IG, fields="followers_count,media_count")
    except Exception:
        acc = {}
    json.dump(state, open(STATE_P, "w"), indent=1, ensure_ascii=False)
    today = [v for v in posted.values() if v["posted"][:10] == now.date().isoformat()]
    def sc(v): i = v.get("ins", {}); return (i.get("reach") or 0) + 3 * (i.get("total_interactions") or 0)
    lines = [f"📊 @sawaripyari daily report — {now:%d %b}", f"Followers: {acc.get('followers_count','?')} · Posts: {acc.get('media_count','?')}",
             f"Posted today: {len(today)}"]
    for v in sorted(today, key=sc, reverse=True):
        i = v.get("ins", {})
        lines.append(f"{'🎬' if v['type']=='reel' else '🖼'} {v['slot'][11:16]} reach {i.get('reach','-')} · ❤️ {i.get('likes','-')} · 💬 {i.get('comments','-')} · 🔁 {i.get('shares','-')} · 🔖 {i.get('saved','-')}")
    best = sorted(posted.values(), key=sc, reverse=True)[:1]
    if best: lines.append(f"🏆 Best so far: {best[0].get('hook','')[:50]} → {best[0].get('permalink','')}")
    notify.tg("\n".join(lines))
    # one-time 30-post review: what works best (time / type / category)
    if len(posted) >= 30 and not state.get("_review30"):
        def agg(keyf):
            d = collections.defaultdict(list)
            for v in posted.values(): d[keyf(v)].append(sc(v))
            return sorted(((k, sum(x) / len(x), len(x)) for k, x in d.items()), key=lambda z: -z[1])
        rep = ["🧭 30-post review — what's working"]
        rep.append("By hour: " + ", ".join(f"{k}:00 ({s:.0f})" for k, s, n in agg(lambda v: v["slot"][11:13])[:5]))
        rep.append("By type: " + ", ".join(f"{k} ({s:.0f}, n={n})" for k, s, n in agg(lambda v: v["type"])))
        rep.append("By topic: " + ", ".join(f"{k} ({s:.0f}, n={n})" for k, s, n in agg(lambda v: v.get("cat") or "-")))
        rep.append("Score = reach + 3×interactions.")
        notify.tg("\n".join(rep))
        state["_review30"] = now.isoformat()
        json.dump(state, open(STATE_P, "w"), indent=1, ensure_ascii=False)


def save():
    json.dump(state, open(STATE_P, "w"), indent=1, ensure_ascii=False)


if "--insights" in sys.argv:
    do_insights()
elif "--growth-report" in sys.argv:  # manual test: send today's growth report now
    growth.daily(api, state, CFG, now, plan, notify); save()
elif "--weekly" in sys.argv:
    growth.weekly(api, state, CFG, now, notify); save()
else:
    do_publish()
    if "--auto" in sys.argv:
        # growth tracker: checkpoints every run; daily report after 22:10 IST; weekly review Sunday 22:25
        try:
            growth.run(api, state, CFG, now, MEDIA, plan, notify, save)
        except Exception as e:  # never let tracking break posting; alert once a day
            if state.get("_grow_err") != now.date().isoformat():
                state["_grow_err"] = now.date().isoformat(); save()
                notify.tg(f"⚠️ Growth tracker error (posting is unaffected): {str(e)[:200]}")
