import os, time, json, threading, urllib.request, urllib.error

PLATFORMS = {"bale": f"https://tapi.bale.ai/bot{os.environ['BALE_TOKEN']}"}
if os.environ.get("TG_TOKEN"):
    PLATFORMS["telegram"] = f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}"
GKEY = os.environ["GEMINI_KEY"]
CHOICES = {"helium": "gemini-4-helium", "hydrogen": "gemini-4-hydrogen", "flash": "gemini-3.5-flash",
           "gemma": "gemma-4-31b-it", "lite": "gemini-flash-lite-latest"}
DEFAULT = "helium"
FALLBACK = ["gemini-3.5-flash", "gemini-flash-latest", "gemini-flash-lite-latest"]
chat_model = {}
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", str(5 * 3600 + 45 * 60)))
SYSTEM = ("تو مدل جمینای (Gemini) گوگل هستی که با کلید API شخصی حسین به یک ربات شخصی در پیام‌رسان‌های بله و تلگرام وصل شده. "
          "این ربات مال خود حسینه و روی سرور خودش (GitHub Actions) اجرا می‌شه؛ تو دستیار رسمی یا عمومی بله یا تلگرام نیستی و نگو که هستی. "
          "اگه پرسیدن چه مدلی هستی، بگو جمینای گوگل هستی که با API خود کاربر وصل شده. "
          "به زبان کاربر (معمولاً فارسی محاوره‌ای) کوتاه و دقیق جواب بده. از قالب‌بندی مارک‌داون سنگین استفاده نکن.")
ALLOWED = {x.strip() for x in os.environ.get("ALLOWED_IDS", "").split(",") if x.strip()}
history = {}

def http(url, data=None, headers=None, timeout=70):
    body = json.dumps(data).encode() if data is not None else None
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method="POST" if body else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())

def api(base, method, **params):
    return http(f"{base}/{method}", params)

def _call(model, payload):
    return http(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                payload, {"x-goog-api-key": GKEY}, timeout=120)

def _gemini(contents, first="gemini-4-helium"):
    payload = {"system_instruction": {"parts": [{"text": SYSTEM}]}, "contents": contents}
    last = None
    for model in [first] + [m for m in FALLBACK if m != first]:
        for attempt in range(1):
            try:
                r = _call(model, payload)
                break
            except urllib.error.HTTPError as e:
                last = e
                if e.code not in (429, 500, 502, 503, 504):
                    raise
                print("gemini busy", model, e.code, flush=True)
                time.sleep(1)
            except (urllib.error.URLError, TimeoutError) as e:
                last = e
                time.sleep(2)
        else:
            continue
        break
    else:
        raise last
    parts = r["candidates"][0]["content"]["parts"]
    out = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip() or "…"
    return out, parts

def ask_gemini(chat_id, text):
    h = history.setdefault(chat_id, [])
    user_turn = {"role": "user", "parts": [{"text": text}]}
    h.append(user_turn)
    del h[:-20]
    try:
        out, parts = _gemini(h, CHOICES[chat_model.get(chat_id, DEFAULT)])
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="ignore")[:500]
        print("gemini http error", e.code, body, flush=True)
        # retry once without history (a bad earlier turn cannot break the chat)
        try:
            out, parts = _gemini([user_turn], CHOICES[chat_model.get(chat_id, DEFAULT)])
            history[chat_id] = [user_turn, {"role": "model", "parts": [{"text": out}]}]
            return out
        except Exception as e2:
            print("gemini retry failed", repr(e2), flush=True)
            if h and h[-1] is user_turn:
                h.pop()
            return f"خطا از جمینای ({e.code}). یه کم بعد دوباره امتحان کن."
    except Exception as e:
        print("gemini error", repr(e), flush=True)
        if h and h[-1] is user_turn:
            h.pop()
        return "الان نتونستم جواب بگیرم، دوباره بفرست."
    h.append({"role": "model", "parts": [p for p in parts if "text" in p] or [{"text": out}]})
    return out

def main():
    print("self-test:", ask_gemini("selftest", "سلام")[:200], flush=True)
    history.pop("selftest", None)
    threads = [threading.Thread(target=serve, args=(n, b), daemon=True) for n, b in PLATFORMS.items()]
    for t in threads:
        t.start()
    print("serving", list(PLATFORMS), flush=True)
    for t in threads:
        t.join()

def serve(name, base):
    start, offset = time.time(), None
    while time.time() - start < RUN_SECONDS:
        try:
            params = {"timeout": 30}
            if offset is not None:
                params["offset"] = offset
            res = api(base, "getUpdates", **params)
        except Exception as e:
            print(name, "poll error", e, flush=True); time.sleep(5); continue
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            m = u.get("message") or {}
            text, cid = m.get("text"), (m.get("chat") or {}).get("id")
            if not text or cid is None:
                continue
            chat = f"{name}:{cid}"
            uid = (m.get("from") or {}).get("id")
            ctype = (m.get("chat") or {}).get("type")
            if f"{name}:{uid}" not in ALLOWED or ctype not in (None, "private"):
                print(name, "blocked", uid, flush=True)
                continue
            if text.strip() in ("/start", "/reset"):
                history.pop(chat, None)
                reply = ("سلام! هر سؤالی داری بپرس. /reset گفتگو رو از نو شروع می‌کنه.\n"
                         "/model مدل رو عوض می‌کنه.")
            elif text.strip().startswith("/model"):
                arg = text.strip()[6:].strip().lower()
                if arg in CHOICES:
                    chat_model[chat] = arg
                    reply = f"مدل شد {CHOICES[arg]}"
                else:
                    cur = chat_model.get(chat, DEFAULT)
                    reply = ("مدل فعلی: " + CHOICES[cur] + "\nبرای عوض کردن یکی رو بفرست:\n"
                             "/model helium (قوی‌ترین، پیش‌فرض)\n/model hydrogen\n/model flash (سریع)\n"
                             "/model gemma\n/model lite (سبک)\nاگه مدلی شلوغ یا تموم‌سهمیه بود، خودش می‌ره سراغ بعدی.")
            else:
                reply = ask_gemini(chat, text)
            for i in range(0, len(reply), 3900):
                try:
                    api(base, "sendMessage", chat_id=cid, text=reply[i:i+3900],
                         reply_to_message_id=m.get("message_id"))
                except Exception as e:
                    print(name, "send error", e, flush=True)


if __name__ == "__main__":
    main()
