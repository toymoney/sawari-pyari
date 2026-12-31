import sys, torch, soundfile as sf
from parler_tts import ParlerTTSForConditionalGeneration
from transformers import AutoTokenizer
out = sys.argv[1]
desc = {"rohit": "Rohit speaks in a calm, warm and devotional tone at a moderate pace. The recording is very clear and close-up, with no background noise.",
        "divya": "Divya speaks in a soft, warm and devotional tone at a moderate pace. The recording is very clear and close-up, with no background noise."}
lines = [l.strip().split("|", 1) for l in open("tts/lines.txt", encoding="utf-8") if "|" in l]
for repo in ["ai4bharat/indic-parler-tts", "ai4bharat/indic-parler-tts-pretrained"]:
    try:
        model = ParlerTTSForConditionalGeneration.from_pretrained(repo)
        tok = AutoTokenizer.from_pretrained(repo)
        dtok = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)
    except Exception as e:
        print("cannot load", repo, e); continue
    print("loaded", repo)
    open(f"{out}/MODEL_USED.txt", "w").write(repo + "\n")
    for spk, d in desc.items():
        for lid, text in lines:
            torch.manual_seed(7)
            di = dtok(d, return_tensors="pt"); pi = tok(text, return_tensors="pt")
            with torch.no_grad():
                g = model.generate(input_ids=di.input_ids, attention_mask=di.attention_mask, prompt_input_ids=pi.input_ids, prompt_attention_mask=pi.attention_mask)
            sf.write(f"{out}/parler-{spk}-{lid}.wav", g.cpu().numpy().squeeze(), model.config.sampling_rate)
            print("done", spk, lid, flush=True)
    break
