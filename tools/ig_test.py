"""Checks the IG_TOKEN secret. Prints only non-secret facts as JSON."""
import json, os, time, urllib.parse, urllib.request

G = "https://graph.facebook.com/v21.0/"
IG_ID = "17841457966827636"
tok = os.environ.get("IG_TOKEN", "").strip()
out = {"checked_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())}


def get(path, **params):
    params["access_token"] = tok
    url = G + path + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e).get("error", {})
        except Exception:
            err = {}
        return {"error": {"message": err.get("message", str(e)), "code": err.get("code")}}


if not tok:
    out["ok"] = False
    out["problem"] = "IG_TOKEN secret is empty or missing"
else:
    out["token_length"] = len(tok)
    me = get("me", fields="id,name")
    out["me_ok"] = "id" in me
    if "error" in me:
        out["me_error"] = me["error"]
    perms = get("me/permissions")
    out["granted"] = sorted(p["permission"] for p in perms.get("data", []) if p.get("status") == "granted")
    acc = get("me/accounts", fields="name,instagram_business_account")
    pages = acc.get("data", [])
    out["pages"] = [{"name": p.get("name"), "ig": (p.get("instagram_business_account") or {}).get("id")} for p in pages]
    out["page_token_available"] = any("access_token" in p for p in get("me/accounts").get("data", []))
    ig = get(IG_ID, fields="username,media_count,followers_count")
    out["ig"] = ig if "error" not in ig else {"error": ig["error"]}
    lim = get(IG_ID + "/content_publishing_limit", fields="quota_usage,config")
    out["publish_limit"] = lim.get("data", lim)
    # token expiry (debug_token works with the token itself as app-scoped user token)
    dbg = get("debug_token", input_token=tok).get("data", {})
    exp = dbg.get("expires_at")
    out["expires_at"] = (time.strftime("%Y-%m-%d", time.gmtime(exp)) if exp else ("never" if exp == 0 else None))
    out["ok"] = bool(out["me_ok"] and "username" in out["ig"])
print(json.dumps(out, indent=2))
