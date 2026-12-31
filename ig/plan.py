"""14-day ramp schedule (IST) and item specs (captions, slides) for @sawaripyari."""
import json, os, datetime as dt
import content as C

HERE = os.path.dirname(os.path.abspath(__file__))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
CFG = json.load(open(os.path.join(HERE, "config.json")))
DATA = json.load(open(os.path.join(HERE, "sawari_data.json"), encoding="utf-8"))

# slot times per phase (24h IST). Times shift by 0/15/30 min day to day so the 30-post review can compare hours.
PHASES = [  # (first day, last day, reel times, post times)
    (1, 3, ["13:00", "20:00"], ["09:00", "16:30", "21:30"]),
    (4, 7, ["08:30", "13:00", "20:00"], ["07:30", "10:30", "15:00", "17:30", "19:00", "22:00"]),
    (8, 14, ["08:00", "12:00", "15:30", "19:00", "21:30"],
     ["07:00", "08:45", "10:00", "11:00", "13:30", "14:30", "16:30", "17:30", "18:30", "20:15", "22:30"]),
]


def slots():
    """All slots in order: dict(id, when(ISO IST), type, idx, day)."""
    start = dt.date.fromisoformat(CFG["start"])
    out, ri, pi = [], 0, 0
    for day in range(1, 15):
        ph = next(p for p in PHASES if p[0] <= day <= p[1])
        shift = (day % 3) * 15
        date = start + dt.timedelta(days=day - 1)
        items = [(t, "reel") for t in ph[2]] + [(t, "post") for t in ph[3]]
        for t, kind in sorted(items):
            hh, mm = map(int, t.split(":"))
            when = dt.datetime(date.year, date.month, date.day, hh, mm, tzinfo=IST) + dt.timedelta(minutes=shift)
            if kind == "reel":
                idx, ri = ri, ri + 1
                if idx >= len(C.REELS): continue
            else:
                idx, pi = pi, pi + 1
            out.append({"id": f"{kind[0]}{idx:03d}", "when": when.isoformat(), "type": kind, "idx": idx, "day": day, "date": date.isoformat()})
    return out


def tags_for(cat, deity, i):
    base = C.TAGS["base"]
    extra = C.TAGS.get(cat, [])
    k = i % len(extra) if extra else 0
    pick = (extra[k:] + extra[:k])[:6]
    d = C.TAGS["deity"].get(deity)
    t = base + pick + ([d] if d else []) + ["#hindu", "#reelsindia" if i % 2 else "#explorepage"]
    seen, res = set(), []
    for x in t:
        if x not in seen: seen.add(x); res.append(x)
    return " ".join(res[:16])


def reel_item(i):
    cat, key, h1, h2, cover = C.REELS[i]
    name, deity, myth, belief = C.SW[key]
    q = C.QUESTIONS[cat][i % 3]
    cap = (f"{h1} {h2}\n\n{C.EMOJI[key]} {deity} की सवारी — {name}\n{myth}\n{belief}\n\n"
           f"🔮 आपकी सवारी कौन सी है? जन्म-तारीख़ से फ्री में जानिए — sawaripyari.in (लिंक बायो में)\n"
           f"🛕 अपनी सवारी की 3D मूर्ति मँगवाइए · फ्री डिलीवरी\n✨ मंत्रित सवारी: बेस पर देवता का मंत्र + आपके नाम-गोत्र से 108 जाप\n\n💬 {q}\n\n"
           f"(कथाओं और मान्यताओं पर आधारित कहानी)\n.\n{tags_for(cat, deity, i)}")
    return {"cat": cat, "sawari": key, "emoji": C.EMOJI[key], "cover": cover, "lines": C.reel_lines(i),
            "kinds": ["hook", "hook", "twist", "reveal", "myth", "belief", "cta"], "caption": cap, "hook": h1}


def post_order():
    """Feed order: Sawari stories, a quote every 9th slot, a mantrit explainer at slots 12, 40, 70 (and repeats later)."""
    order, qi, si = [], 0, 0
    MT = {11: 0, 39: 1, 69: 2, 95: 0, 105: 1}
    while si < len(DATA) or qi < len(C.QUOTES):
        if len(order) in MT and len(order) >= 9:
            order.append(("mantrit", MT[len(order)])); continue
        if (len(order) + 1) % 9 == 0 and qi < len(C.QUOTES):
            order.append(("quote", qi)); qi += 1
        elif si < len(DATA):
            order.append(("sawari", si)); si += 1
        else:
            order.append(("quote", qi)); qi += 1
    return order


QS = ["आपको इनमें से कौन सी कथा पता थी? 👇", "इस सवारी के बारे में और क्या जानते हैं? कमेंट करें 👇", "अपनी सवारी कमेंट में लिखिए 👇",
      "किसे भेजेंगे ये कथा? टैग करें 👇", "1 से 10 — ये कथा कितनी पसंद आई? 👇"]


def post_item(i):
    order = post_order()
    kind, j = order[i % len(order)]
    if kind == "mantrit":
        m = dict(C.MANTRIT_POSTS[j])
        cap = (f"✨ {m['title']}\n\nहर मंत्रित सवारी आपके जन्म-विवरण से चुनी जाती है, उसके बेस पर उसी देवता का मंत्र अंकित होता है, "
               f"और भेजने से पहले आपके नाम और गोत्र से 108 बार जाप किया जाता है।\n\n"
               f"🔮 अपनी सवारी फ्री में जानिए, फिर ऑर्डर में ✨ मंत्रित चुनिए — sawaripyari.in (लिंक बायो में)\n\n💬 {QS[i % len(QS)]}\n.\n{tags_for('base', None, i)} #mantra #mantrit")
        return {"cat": "mantrit", "slides": [m], "caption": cap, "hook": m["title"]}
    if kind == "quote":
        a, b = C.QUOTES[j]
        emo = ["🪔", "🐂", "🐭", "🦉", "🐂", "🦢", "🐿️", "🐢", "🦁", "🔮", "🦚", "🦅"][j % 12]
        cap = f"{a} {b}\n\n🔮 अपनी सवारी फ्री में जानिए — sawaripyari.in (लिंक बायो में)\n\n💬 {QS[i % len(QS)]}\n.\n{tags_for('base', None, i)}"
        return {"cat": "quote", "slides": [{"kind": "quote", "emoji": emo, "a": a, "b": b}], "caption": cap, "hook": a}
    d = DATA[j]
    deity, en, emo = d["deity"], d["en"], d["emoji"]
    title = f"{deity} ने <b>{en}</b> को ही क्यों चुना?"
    slides = [
        {"kind": "title", "tag": f"{d['name']} · {deity}", "emoji": emo, "h": title, "s": "कथा जानने के लिए स्वाइप करें →", "swipe": True},
        {"kind": "story", "k": f"{d['name']} की कथा", "p": d["story"], "swipe": True},
        {"kind": "guard", "emoji": emo, "k": "मान्यता है कि...", "p1": d["p1"], "p2": d["p2"], "mantra": d["mantra"], "note": "कथाओं और लोक-मान्यताओं पर आधारित", "swipe": True},
        {"kind": "cta"},
    ]
    cap = (f"{emo} Why did {deity} choose the {en}? | {d['name']}\n\n{d['story']}\n\n✦ {d['p1']}\n✦ {d['p2']}\n\n"
           f"(कथाओं और मान्यताओं पर आधारित)\n\n🔮 अपनी सवारी फ्री में जानिए — sawaripyari.in (लिंक बायो में)\n"
           f"🛕 3D सवारी मूर्ति · ब्लैक या व्हाइट · फ्री डिलीवरी\n✨ मंत्रित सवारी: बेस पर मंत्र “{d['mantra']}” + आपके नाम-गोत्र से 108 जाप\n\n💬 {QS[i % len(QS)]}\n.\n{tags_for('base', None, i)}")
    return {"cat": "sawari", "slides": slides, "caption": cap, "hook": title.replace('<b>', '').replace('</b>', '')}


def item(slot):
    return reel_item(slot["idx"]) if slot["type"] == "reel" else post_item(slot["idx"])
