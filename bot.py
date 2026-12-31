import os, time, json, urllib.request, urllib.error

BALE = f"https://tapi.bale.ai/bot{os.environ['BALE_TOKEN']}"
GKEY = os.environ["GEMINI_KEY"]
MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", str(5 * 3600 + 45 * 60)))
SYSTEM = ("تو یک دستیار هوش مصنوعی مفید و صمیمی در پیام‌رسان بله هستی. "
          "به زبان کاربر (معمولاً فارسی محاوره‌ای) کوتاه و دقیق جواب بده. "
          "از قالب‌بندی مارک‌داون سنگین استفاده نکن.")
history = {}

def http(url, data=None, headers=None, timeout=70):
    body = json.dumps(data).encode() if data is not None else None
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method="POST" if body else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())

def bale(method, **params):
    return http(f"{BALE}/{method}", params)

def ask_gemini(chat_id, text):
    h = history.setdefault(chat_id, [])
    h.append({"role": "user", "parts": [{"text": text}]})
    del h[:-20]
    payload = {"system_instruction": {"parts": [{"text": SYSTEM}]}, "contents": h}
    try:
        r = http(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
                 payload, {"x-goog-api-key": GKEY}, timeout=120)
        parts = r["candidates"][0]["content"]["parts"]
        out = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip() or "…"
    except urllib.error.HTTPError as e:
        h.pop()
        body = e.read().decode(errors="ignore")[:500]
        print("gemini http error", e.code, body, flush=True)
        return f"خطا از جمینای ({e.code}). یه کم بعد دوباره امتحان کن."
    except Exception as e:
        h.pop()
        print("gemini error", repr(e), flush=True)
        return "الان نتونستم جواب بگیرم، دوباره بفرست."
    h.append({"role": "model", "parts": [p for p in parts if "text" in p] or [{"text": out}]})
    return out

def main():
    print("self-test:", ask_gemini("selftest", "سلام")[:200], flush=True)
    history.pop("selftest", None)
    start, offset = time.time(), None
    while time.time() - start < RUN_SECONDS:
        try:
            params = {"timeout": 30}
            if offset is not None:
                params["offset"] = offset
            res = bale("getUpdates", **params)
        except Exception as e:
            print("poll error", e, flush=True); time.sleep(5); continue
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            m = u.get("message") or {}
            text, chat = m.get("text"), (m.get("chat") or {}).get("id")
            if not text or chat is None:
                continue
            if text.strip() in ("/start", "/reset"):
                history.pop(chat, None)
                reply = "سلام! هر سؤالی داری بپرس. /reset گفتگو رو از نو شروع می‌کنه."
            else:
                reply = ask_gemini(chat, text)
            for i in range(0, len(reply), 3900):
                try:
                    bale("sendMessage", chat_id=chat, text=reply[i:i+3900],
                         reply_to_message_id=m.get("message_id"))
                except Exception as e:
                    print("send error", e, flush=True)

if __name__ == "__main__":
    main()
