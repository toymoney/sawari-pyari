import json, os, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "config.json")))


def tg(text, photo=None):
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not tok:
        print("[telegram skipped]", text); return
    try:
        if photo:
            data = {"chat_id": CFG["chat_id"], "photo": photo, "caption": text[:1000]}
            url = f"https://api.telegram.org/bot{tok}/sendPhoto"
        else:
            data = {"chat_id": CFG["chat_id"], "text": text[:4000], "disable_web_page_preview": "true"}
            url = f"https://api.telegram.org/bot{tok}/sendMessage"
        urllib.request.urlopen(url, urllib.parse.urlencode(data).encode(), timeout=30).read()
    except Exception as e:
        print("telegram error", type(e).__name__)
