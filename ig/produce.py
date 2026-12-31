"""Render upcoming content into the media worktree.
python ig/produce.py <media_dir> [--days 2] [--only r000,r001]
Each item -> <media_dir>/<id>/ with meta.json + reel.mp4/cover.jpg or s1.jpg..sN.jpg
"""
import argparse, datetime as dt, json, os, sys, tempfile, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import plan, render, notify

ap = argparse.ArgumentParser()
ap.add_argument("media"); ap.add_argument("--days", type=int, default=2); ap.add_argument("--only", default=""); ap.add_argument("--force", action="store_true"); ap.add_argument("--all", action="store_true"); ap.add_argument("--shard", default="0/1")
a = ap.parse_args()

today = dt.datetime.now(plan.IST).date()
want = [s for s in plan.slots() if (a.only and s["id"] in a.only.split(",")) or
        (not a.only and (a.all or today <= dt.date.fromisoformat(s["date"]) <= today + dt.timedelta(days=a.days)))]
todo = [s for s in want if a.force or not os.path.exists(os.path.join(a.media, s["id"], "meta.json"))]
k, n = map(int, a.shard.split("/")); todo = todo[k::n]
print(f"{len(want)} slots in window, {len(todo)} to render", flush=True)

DESC = ("Divya speaks in an expressive, slightly dramatic and engaging storytelling tone at a slightly fast pace. "
        "The recording is very clear and close-up, with no background noise.")


def tts(lines, outdir):
    """lines: list of (key, text) -> outdir/key.wav using Indic Parler-TTS (Divya)."""
    import torch, soundfile as sf
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer
    repo = "ai4bharat/indic-parler-tts"
    model = ParlerTTSForConditionalGeneration.from_pretrained(repo)
    tok = AutoTokenizer.from_pretrained(repo)
    dtok = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)
    di = dtok(DESC, return_tensors="pt")
    for n, (key, text) in enumerate(lines):
        t0 = time.time()
        torch.manual_seed(7)
        pi = tok(text, return_tensors="pt")
        with torch.no_grad():
            g = model.generate(input_ids=di.input_ids, attention_mask=di.attention_mask,
                               prompt_input_ids=pi.input_ids, prompt_attention_mask=pi.attention_mask)
        sf.write(os.path.join(outdir, key + ".wav"), g.cpu().numpy().squeeze(), model.config.sampling_rate)
        print(f"tts {n+1}/{len(lines)} {time.time()-t0:.0f}s", flush=True)


reels = [s for s in todo if s["type"] == "reel"]
wdir = tempfile.mkdtemp()
if reels:
    lines = []
    for s in reels:
        for j, t in enumerate(plan.item(s)["lines"]):
            lines.append((f"{s['id']}_{j}", t))
    tts(lines, wdir)

done, failed = [], []
for s in todo:
    it = plan.item(s)
    out = os.path.join(a.media, s["id"]); os.makedirs(out, exist_ok=True)
    try:
        if s["type"] == "reel":
            wavs = [os.path.join(wdir, f"{s['id']}_{j}.wav") for j in range(len(it["lines"]))]
            it["duration"] = render.render_reel(it, wavs, os.path.join(out, "reel.mp4"), os.path.join(out, "cover.jpg"),
                                                os.path.join(HERE, "assets", "music.wav"))
            it["files"] = ["reel.mp4", "cover.jpg"]
        else:
            paths = [os.path.join(out, f"s{k+1}.jpg") for k in range(len(it["slides"]))]
            render.render_slides(it["slides"], paths)
            it["files"] = [os.path.basename(p) for p in paths]
        it.update(slot=s)
        json.dump(it, open(os.path.join(out, "meta.json"), "w"), ensure_ascii=False, indent=1)
        done.append(s["id"]); print("rendered", s["id"], flush=True)
    except Exception:
        traceback.print_exc(); failed.append(s["id"])

if done or failed:
    days = sorted({s["date"] for s in want})
    msg = f"🎬 Sawari Pyari content ready (part {k+1}/{n})\nRendered: {len(done)} ({sum(1 for d in done if d[0]=='r')} reels, {sum(1 for d in done if d[0]=='p')} posts)\nFor: {', '.join(days)}"
    if failed: msg += f"\n⚠️ Failed: {', '.join(failed)}"
    notify.tg(msg)
