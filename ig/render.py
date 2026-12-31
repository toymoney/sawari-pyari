"""Render reels (mp4 + cover jpg) and post slides (jpg) from the HTML templates.
Usage inside produce.py; can run standalone for a test:  python ig/render.py test
"""
import json, os, subprocess, sys, tempfile, wave, contextlib
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = 30
CHROME = os.environ.get("CHROME")  # local: /usr/bin/google-chrome ; CI: playwright chromium


def wav_dur(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p], capture_output=True, text=True).stdout
    return float(out.strip())


def browser(p):
    kw = {"executable_path": CHROME} if CHROME else {}
    return p.chromium.launch(args=["--font-render-hinting=none"], **kw)


def build_voice(line_wavs, out_wav, gap=0.12, tempo=1.08):
    """Join line wavs with short gaps, speed up slightly. Returns per-line (start,end) in output time."""
    tmp = tempfile.mkdtemp()
    parts, times, t = [], [], 0.25
    sil = os.path.join(tmp, "sil.wav")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", str(gap), sil], check=True)
    lead = os.path.join(tmp, "lead.wav")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "0.25", lead], check=True)
    parts.append(lead)
    for i, w in enumerate(line_wavs):
        norm = os.path.join(tmp, f"l{i}.wav")
        # trim silence at both ends, resample
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", w, "-af",
                        "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse",
                        "-ar", "24000", "-ac", "1", norm], check=True)
        d = wav_dur(norm)
        times.append((t / tempo, (t + d) / tempo))
        t += d + gap
        parts.append(norm); parts.append(sil)
    lst = os.path.join(tmp, "list.txt")
    open(lst, "w").write("".join(f"file '{p}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-af", f"atempo={tempo},loudnorm=I=-15:TP=-1.5", "-ar", "44100", out_wav], check=True)
    return times, wav_dur(out_wav)


def render_reel(spec, line_wavs, out_mp4, out_cover, music):
    """spec: {emoji, cover, lines:[...], kinds:[...]}"""
    tmp = tempfile.mkdtemp()
    voice = os.path.join(tmp, "voice.wav")
    times, vdur = build_voice(line_wavs, voice)
    dur = round(vdur + 1.2, 2)
    segs = []
    for i, ((s, e), txt, k) in enumerate(zip(times, spec["lines"], spec["kinds"])):
        nxt = times[i + 1][0] if i + 1 < len(times) else dur
        segs.append({"i": i, "start": round(s if i else 0, 3), "end": round(nxt, 3), "text": txt, "kind": k})
    js = {"emoji": spec["emoji"], "segs": segs, "dur": dur}
    video = os.path.join(tmp, "v.mp4")
    n = int(dur * FPS)
    with sync_playwright() as p:
        b = browser(p)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})
        pg.goto("file://" + os.path.join(HERE, "reel_tpl.html"))
        pg.wait_for_function("document.fonts.ready.then(()=>true)")
        pg.evaluate("s=>setup(s)", js)
        ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                               "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart", video], stdin=subprocess.PIPE)
        for f in range(n):
            pg.evaluate(f"render({f / FPS})")
            ff.stdin.write(pg.screenshot(type="jpeg", quality=88))
        ff.stdin.close(); ff.wait()
        # cover
        pg2 = b.new_page(viewport={"width": 1080, "height": 1920})
        pg2.goto("file://" + os.path.join(HERE, "reel_tpl.html"))
        pg2.wait_for_function("document.fonts.ready.then(()=>true)")
        pg2.evaluate("s=>cover(s)", {"cover": spec["cover"], "emoji": spec["emoji"]})
        pg2.wait_for_timeout(200)
        pg2.screenshot(path=out_cover, type="jpeg", quality=92)
        b.close()
    # mix: voice + music bed (looped, ducked) + boom at reveal
    reveal = segs[3]["start"] if len(segs) > 3 else 0
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-i", voice, "-stream_loop", "-1", "-i", music,
                    "-f", "lavfi", "-t", "1.2", "-i", "sine=frequency=55:sample_rate=44100",
                    "-filter_complex",
                    f"[2:a]volume=0.16,atrim=0:{dur},afade=t=out:st={dur-1}:d=1[m];"
                    f"[3:a]volume=0.9,afade=t=out:st=0.05:d=1.1,adelay={int(reveal*1000)}|{int(reveal*1000)}[bm];"
                    f"[1:a][m][bm]amix=inputs=3:duration=first:normalize=0,apad=whole_dur={dur}[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-t", str(dur), out_mp4], check=True)
    return dur


def render_slides(slides, out_paths):
    with sync_playwright() as p:
        b = browser(p)
        pg = b.new_page(viewport={"width": 1080, "height": 1350})
        for d, out in zip(slides, out_paths):
            pg.goto("file://" + os.path.join(HERE, "post_tpl.html"))
            pg.wait_for_function("document.fonts.ready.then(()=>true)")
            pg.evaluate("d=>slide(d)", d)
            pg.wait_for_timeout(120)
            pg.screenshot(path=out, type="jpeg", quality=92)
        b.close()


if __name__ == "__main__" and sys.argv[1:] == ["test"]:
    sys.path.insert(0, HERE)
    import content as C
    i = 0
    lines = C.reel_lines(i)
    cat, key, *_ , cover = C.REELS[i]
    wavs = [f"/home/claude/cf/repo/tts/out/parler-divya-s{(j % 5) + 1}.wav" for j in range(len(lines))]
    spec = {"emoji": C.EMOJI[key], "cover": cover, "lines": lines, "kinds": ["hook", "hook", "twist", "reveal", "myth", "belief", "cta"]}
    os.makedirs("/tmp/rt", exist_ok=True)
    print(render_reel(spec, wavs, "/tmp/rt/test.mp4", "/tmp/rt/cover.jpg", os.path.join(HERE, "assets/music.wav")))
