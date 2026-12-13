import base64
import contextlib
from datetime import date
import difflib
import hashlib
import hmac
import io
import shutil
import json
import math
import os
import random
import re
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import tempfile
import textwrap
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from openai import OpenAI
from tavily import TavilyClient
from youtube_transcript_api import YouTubeTranscriptApi
import streamlit as st
import streamlit.components.v1 as components

MODEL_NAME = "openai/gpt-oss-120b"
AUDIO_MODEL = "whisper-large-v3"
SMALL_MODEL = "openai/gpt-oss-20b"
LOGO_FILE = "logo.png"
MAX_HISTORY = 12
MAX_IMAGES = 10  # photos per message
MAX_VIDEOS = 3  # videos per message
MAX_VIDEO_FRAMES = 10  # frames read per message (shared by all attached videos)

ALLOWED_LANGS = ["english", "urdu", "hindi"]
LANG_CODES = {"English": "en", "اردو": "ur"}
HINTS = {
    "English": "This is a clear English sentence.",
    "اردو": "یہ ایک صاف اردو جملہ ہے۔",
    "Auto": "Hello, how are you? آپ کیسے ہیں؟",
}

def square_logo():
    """Crops a wide or tall logo to a square around the emblem. Returns a file path."""
    try:
        from PIL import Image, ImageChops

        out = os.path.join(tempfile.gettempdir(), "quantum_ai_logo_square.png")
        if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(LOGO_FILE):
            return out
        im = Image.open(LOGO_FILE).convert("RGB")
        w, h = im.size
        corners = [im.getpixel(p) for p in ((2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3))]
        background = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
        diff = ImageChops.difference(im, Image.new("RGB", im.size, background))
        box = diff.convert("L").point(lambda p: 255 if p > 45 else 0).getbbox()
        if not box:
            box = (0, 0, w, h)
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        side = max(box[2] - box[0], box[3] - box[1]) * 1.3
        side = min(max(side, 64), min(w, h))
        left = min(max(cx - side / 2, 0), w - side)
        top = min(max(cy - side / 2, 0), h - side)
        square = im.crop((int(left), int(top), int(left + side), int(top + side)))
        square.resize((512, 512), Image.LANCZOS).save(out, "PNG")
        return out
    except Exception:
        return LOGO_FILE


has_logo = os.path.exists(LOGO_FILE)
logo_path = square_logo() if has_logo else None

st.set_page_config(
    page_title="Quantum AI",
    page_icon=logo_path or "🤖",
)

LIGHT_CSS = """
<style>
#qa-bg { display: none !important; }
html { filter: invert(1) hue-rotate(180deg); }
html img,
html video,
html canvas,
[data-testid^="stChatMessageAvatar"]:not(:has(img)) {
    filter: invert(1) hue-rotate(180deg);
}
</style>
"""

CSS = """
<style>
.stApp {
    background: radial-gradient(circle at top, #2a1458 0%, #120a28 45%, #0a0616 100%);
}
[data-testid="stHeader"] { background: transparent; }
[data-testid="stToolbar"] { display: none; }
footer { visibility: hidden; }
.block-container { max-width: 760px; padding-top: 4.4rem; }
.qa-header {
    display: flex;
    align-items: center;
    gap: 16px;
    margin-bottom: 1.2rem;
}
.qa-logo {
    width: 68px;
    height: 68px;
    border-radius: 18px;
    object-fit: cover;
    object-position: center;
    box-shadow: 0 0 24px rgba(150, 90, 255, 0.6);
}
.qa-title {
    font-size: 2.3rem;
    font-weight: 800;
    line-height: 1.1;
    background: linear-gradient(90deg, #f1ecff, #b88cff, #7c4dff);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
}
.qa-sub { color: #b9a8e6; font-size: 0.95rem; }
.qa-welcome {
    position: relative;
    isolation: isolate;
    padding: 0.4rem 0 0.2rem;
    margin: 0.8rem 0 0.4rem;
}
.qa-welcome::before {
    content: "";
    position: absolute;
    left: -2%;
    top: 50%;
    width: min(100%, 620px);
    height: 200%;
    transform: translateY(-50%);
    background: radial-gradient(
        ellipse closest-side,
        rgba(94, 34, 165, 0.52) 0%,
        rgba(76, 29, 149, 0.30) 55%,
        rgba(76, 29, 149, 0) 100%
    );
    filter: blur(26px);
    z-index: -1;
    pointer-events: none;
}
.qa-hello {
    font-size: 2rem;
    font-weight: 700;
    line-height: 1.2;
    background: linear-gradient(90deg, #f1ecff, #b88cff, #7c4dff);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter:
        drop-shadow(0 0 10px rgba(109, 40, 217, 0.50))
        drop-shadow(0 0 26px rgba(76, 29, 149, 0.55));
}
.qa-hint {
    color: #c9baf0;
    font-size: 1.1rem;
    margin-top: 0.3rem;
    text-shadow: 0 0 16px rgba(109, 40, 217, 0.60);
}
[data-testid="stChatMessage"] {
    /* AI answers: plain text on the screen, no bubble (like ChatGPT / Gemini) */
    background: transparent;
    border: none;
    border-radius: 0;
    box-shadow: none;
    padding: 0.4rem 0;
    max-width: 100%;
    margin-right: auto;
}
[data-testid="stChatMessage"]:has(.qa-u) {
    /* the user's own message keeps its bubble */
    flex-direction: row-reverse;
    width: fit-content;
    max-width: 85%;
    padding: 0.8rem 1rem;
    margin-left: auto;
    margin-right: 0;
    background: linear-gradient(135deg, rgba(124, 58, 237, 0.5), rgba(76, 29, 149, 0.4));
    border: 1px solid rgba(167, 139, 250, 0.55);
    border-radius: 20px 20px 6px 20px;
}
[data-testid="stElementContainer"]:has(.qa-u),
.element-container:has(.qa-u) {
    display: none;
}
[data-testid="stElementContainer"]:has(.qa-new),
.element-container:has(.qa-new) {
    display: none;
}
/* A new answer from the AI appears part by part: quick, clearly visible */
@keyframes qaReveal {
    0% { opacity: 0; transform: translateY(26px) scale(0.97); filter: blur(5px); }
    60% { opacity: 1; filter: blur(0); }
    100% { opacity: 1; transform: translateY(0) scale(1); filter: blur(0); }
}
@keyframes qaBubbleIn {
    0% { opacity: 0; transform: translateY(30px) scale(0.96); box-shadow: 0 0 0 rgba(167, 139, 250, 0); }
    55% { box-shadow: 0 0 28px rgba(167, 139, 250, 0.75); }
    100% { opacity: 1; transform: translateY(0) scale(1); box-shadow: 0 0 0 rgba(167, 139, 250, 0); }
}
[data-testid="stChatMessage"]:has(.qa-new) {
    animation: qaBubbleIn 0.5s cubic-bezier(0.2, 0.9, 0.3, 1.15) both;
    border-radius: 18px;
}
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > * {
    animation: qaReveal 0.42s cubic-bezier(0.2, 0.9, 0.3, 1.1) both;
}
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > *:nth-child(1) { animation-delay: 0s; }
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > *:nth-child(2) { animation-delay: 0.09s; }
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > *:nth-child(3) { animation-delay: 0.18s; }
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > *:nth-child(4) { animation-delay: 0.27s; }
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > *:nth-child(5) { animation-delay: 0.36s; }
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > *:nth-child(6) { animation-delay: 0.45s; }
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > *:nth-child(7) { animation-delay: 0.54s; }
[data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > *:nth-child(n+8) { animation-delay: 0.6s; }
@media (prefers-reduced-motion: reduce) {
    [data-testid="stChatMessage"]:has(.qa-new),
    [data-testid="stChatMessage"]:has(.qa-new) [data-testid="stMarkdownContainer"] > * {
        animation: none;
    }
}
.katex-display {
    overflow-x: auto;
    overflow-y: hidden;
    padding: 0.3rem 0;
}
.katex { font-size: 1.08em; }
[data-testid="stBottom"],
[data-testid="stBottom"] > div {
    background: transparent !important;
}
[data-testid="stBottomBlockContainer"] {
    padding-bottom: 1.8rem;
}
[data-testid="stChatInput"] {
    border: 1px solid #8b5cf6;
    border-radius: 32px !important;
    box-shadow:
        0 0 10px 2px rgba(109, 40, 217, 0.55),
        0 0 28px 6px rgba(76, 29, 149, 0.45);
    animation: qaGlow 3s ease-in-out infinite;
}
[data-testid="stChatInput"] > div,
[data-testid="stChatInput"] > div > div {
    border-radius: 32px !important;
}
[data-testid="stChatInput"] textarea {
    border-radius: 32px !important;
    padding-left: 1.4rem !important;
}
[data-testid="stChatInputSubmitButton"],
[data-testid="stChatInput"] button {
    border-radius: 50% !important;
    aspect-ratio: 1 / 1;
}
[data-testid="stChatInput"]:focus-within {
    animation: none;
    box-shadow:
        0 0 14px 4px rgba(139, 92, 246, 0.85),
        0 0 44px 12px rgba(91, 33, 182, 0.6);
}
@keyframes qaGlow {
    0%, 100% {
        box-shadow:
            0 0 8px 1px rgba(109, 40, 217, 0.45),
            0 0 22px 4px rgba(76, 29, 149, 0.35);
    }
    50% {
        box-shadow:
            0 0 14px 3px rgba(139, 92, 246, 0.7),
            0 0 38px 9px rgba(91, 33, 182, 0.55);
    }
}
[data-testid="stElementContainer"]:has([data-testid="stPopover"]),
.element-container:has([data-testid="stPopover"]) {
    position: fixed;
    top: 0.45rem;
    left: 0.7rem;
    right: auto !important;
    z-index: 1000000;
    width: auto !important;
}
.st-key-qa_bridge {
    position: fixed;
    top: 0;
    left: 0;
    width: 1px;
    height: 1px;
    overflow: hidden;
    opacity: 0;
    pointer-events: none;
}
.st-key-qa_hist_btn {
    position: fixed;
    top: 0.45rem;
    left: 4.6rem;
    z-index: 1000000;
    width: auto !important;
}
.st-key-qa_hist_btn .qa-hist-open {
    width: 52px;
    height: 52px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.5rem;
    line-height: 1;
    background: rgba(255, 255, 255, 0.09);
    border: 1px solid rgba(167, 139, 250, 0.45);
    box-shadow: 0 0 16px rgba(124, 58, 237, 0.45);
    color: #f1ecff;
    cursor: pointer;
    user-select: none;
    touch-action: manipulation;
    -webkit-tap-highlight-color: transparent;
}
.st-key-qa_hist_btn .qa-hist-open:hover { border-color: #a78bfa; box-shadow: 0 0 22px rgba(139, 92, 246, 0.75); }
.qa-hist-head { display: flex; justify-content: space-between; align-items: center; font-weight: 700; font-size: 1.15rem; margin-bottom: 0.4rem; }
.qa-hist-x { cursor: pointer; padding: 2px 12px; font-size: 1.2rem; border-radius: 10px; background: rgba(255, 255, 255, 0.08); }
.st-key-qa_hist { display: none; }
html.qa-hist-on .st-key-qa_hist { display: block; }
.st-key-qa_hist {
    position: fixed;
    top: 4.2rem;
    left: 0.7rem;
    width: min(92vw, 400px);
    max-height: calc(100dvh - 11rem);
    overflow-y: auto;
    z-index: 1000000;
    background: rgba(18, 10, 36, 0.97);
    border: 1px solid rgba(167, 139, 250, 0.5);
    border-radius: 18px;
    padding: 0.8rem;
    box-shadow: 0 10px 40px rgba(0, 0, 0, 0.6);
}
.st-key-qa_hist [class*="st-key-open_"] button {
    -webkit-user-select: none;
    user-select: none;
    -webkit-touch-callout: none;
}
[class*="st-key-del_"] { display: none !important; }
.st-key-qa_menu {
    position: fixed;
    top: 0.45rem;
    left: 0.7rem;
    right: auto !important;
    z-index: 1000000;
    width: auto !important;
}
[data-testid="stPopover"] { width: auto; }
[data-testid="stPopover"] button,
[data-testid="stPopoverButton"] {
    position: relative;
    display: flex !important;
    align-items: center;
    justify-content: center;
    width: 52px !important;
    height: 52px !important;
    min-height: 52px !important;
    padding: 0 !important;
    border-radius: 50% !important;
    background: rgba(255, 255, 255, 0.09) !important;
    border: 1px solid rgba(167, 139, 250, 0.45) !important;
    box-shadow: 0 0 16px rgba(124, 58, 237, 0.45) !important;
    color: #f1ecff !important;
    cursor: pointer;
    touch-action: manipulation;
    -webkit-tap-highlight-color: transparent;
}
[data-testid="stPopover"] button::after,
[data-testid="stPopoverButton"]::after {
    content: "";
    position: absolute;
    inset: -8px;  /* a larger invisible area, so a tap near the button still counts */
}
[data-testid="stPopover"] button p,
[data-testid="stPopoverButton"] p,
[data-testid="stPopover"] button [data-testid="stMarkdownContainer"] p {
    margin: 0 !important;
    font-size: 2.5rem !important;
    font-weight: 800 !important;
    line-height: 1 !important;
    color: #f1ecff !important;
}
[data-testid="stPopover"] button:hover,
[data-testid="stPopoverButton"]:hover {
    border-color: #a78bfa !important;
    box-shadow: 0 0 22px rgba(139, 92, 246, 0.75) !important;
}
[data-testid="stPopover"] button svg,
[data-testid="stPopoverButton"] svg,
[data-testid="stPopover"] button [data-testid="stIconMaterial"],
[data-testid="stPopoverButton"] [data-testid="stIconMaterial"] { display: none !important; }
[data-testid="stPopoverBody"] { max-width: min(92vw, 380px); }
/* long lines: wrap inside the chat bubble instead of running off the screen */
[data-testid="stChatMessage"],
[data-testid="stChatMessage"] > div,
[data-testid="stChatMessageContent"],
[data-testid="stChatMessage"] [data-testid="stMarkdownContainer"],
[data-testid="stChatMessage"] [data-testid="stVerticalBlock"] {
    min-width: 0;
    max-width: 100%;
    overflow-wrap: break-word;
}
[data-testid="stChatMessage"] p,
[data-testid="stChatMessage"] li,
[data-testid="stChatMessage"] h1,
[data-testid="stChatMessage"] h2,
[data-testid="stChatMessage"] h3,
[data-testid="stChatMessage"] h4 {
    overflow-wrap: break-word;
}
[data-testid="stChatMessage"] pre,
[data-testid="stChatMessage"] pre code,
[data-testid="stChatMessage"] code {
    white-space: pre-wrap !important;
    overflow-wrap: break-word;
}
[data-testid="stChatMessage"] table {
    display: block;
    width: max-content;
    max-width: 100%;
    overflow-x: auto;
}
[data-testid="stChatMessage"] th,
[data-testid="stChatMessage"] td {
    min-width: 5.5em;
    vertical-align: top;
    white-space: normal;
    overflow-wrap: normal;
    word-break: normal;
}
[data-testid="stChatMessage"] img { max-width: 100%; height: auto; }
/* a word is never cut in the middle at the end of a line (Urdu especially) */
[data-testid="stChatMessage"] p,
[data-testid="stChatMessage"] li,
[data-testid="stChatMessage"] span,
[data-testid="stChatMessage"] div,
[data-testid="stChatMessage"] strong,
[data-testid="stChatMessage"] em,
[data-testid="stChatMessage"] a,
[data-testid="stChatMessage"] h1,
[data-testid="stChatMessage"] h2,
[data-testid="stChatMessage"] h3,
[data-testid="stChatMessage"] h4 {
    word-break: normal !important;
    line-break: auto !important;
    hyphens: manual !important;
    -webkit-hyphens: manual !important;
    overflow-wrap: break-word !important;
}
[data-testid="stMarkdownContainer"] .katex { white-space: normal; }
.katex-display > .katex { white-space: nowrap !important; }
/* background video: the page layers become see-through while it plays */
html.qa-has-bg { background: #0a0616 !important; }
html.qa-has-bg body { background: transparent !important; }
html.qa-has-bg .stApp,
html.qa-has-bg [data-testid="stAppViewContainer"],
html.qa-has-bg [data-testid="stMain"],
html.qa-has-bg [data-testid="stHeader"],
html.qa-has-bg [data-testid="stBottom"],
html.qa-has-bg [data-testid="stBottom"] > div {
    background: transparent !important;
    background-image: none !important;
}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def logo_html():
    if not has_logo:
        return ""
    with open(logo_path, "rb") as f:
        data = base64.b64encode(f.read()).decode()
    return '<img class="qa-logo" src="data:image/png;base64,' + data + '">'


st.markdown(
    '<div class="qa-header">'
    + logo_html()
    + '<div><div class="qa-title">Quantum AI</div>'
    + '<div class="qa-sub">Ask me anything</div></div></div>',
    unsafe_allow_html=True,
)

# ---------- Passwords and saved chats ----------
def secret_text(name):
    try:
        return str(st.secrets.get(name) or "").strip()
    except Exception:
        return ""


STORE_URL = secret_text("UPSTASH_REDIS_REST_URL").rstrip("/")
STORE_TOKEN = secret_text("UPSTASH_REDIS_REST_TOKEN")
LOCAL_STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_data")
MAX_CHATS_PER_USER = 60
MAX_CHAT_CHARS = 300_000


def password_token(password):
    return hashlib.sha256(("qa-token|" + password).encode("utf-8")).hexdigest()[:24]


def parse_users():
    """APP_PASSWORDS in Secrets: "Ali:pass1, Sara:pass2" (name is optional)."""
    users, used = {}, set()
    for part in re.split(r"[,\n;]+", secret_text("APP_PASSWORDS")):
        part = part.strip()
        if not part:
            continue
        name, sep, password = part.partition(":")
        if not sep:
            name, password = "", part
        name, password = name.strip(), password.strip()
        if not password:
            continue
        slug = re.sub(r"[^a-z0-9_]+", "", name.lower()) if name else ""
        uid = slug or "p" + hashlib.sha256(("qa|" + password).encode("utf-8")).hexdigest()[:20]
        while uid in used:
            uid += "x"
        used.add(uid)
        users[password] = {"uid": uid, "name": name}
    return users


ALLOWED_USERS = parse_users()


def check_password(password):
    password = (password or "").strip()
    if ALLOWED_USERS:
        for known, user in ALLOWED_USERS.items():
            if hmac.compare_digest(known.encode("utf-8"), password.encode("utf-8")):
                return dict(user, token=password_token(known))
        return None
    if len(password) < 4:
        return None
    uid = "p" + hashlib.sha256(("qa|" + password).encode("utf-8")).hexdigest()[:20]
    return {"uid": uid, "name": "", "token": uid}


def user_from_token(token):
    token = (token or "").strip()
    if not token:
        return None
    if ALLOWED_USERS:
        for known, user in ALLOWED_USERS.items():
            if hmac.compare_digest(password_token(known).encode(), token.encode()):
                return dict(user, token=token)
        return None
    if re.fullmatch(r"p[0-9a-f]{20}", token):
        return {"uid": token, "name": "", "token": token}
    return None


# --- storage: Upstash Redis over HTTPS (permanent), or a local folder (temporary) ---
def redis_call(command):
    request = urllib.request.Request(
        STORE_URL,
        data=json.dumps(command, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + STORE_TOKEN, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=12) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data.get("error"):
        raise RuntimeError(str(data["error"])[:120])
    return data.get("result")


def local_path(key):
    os.makedirs(LOCAL_STORE, exist_ok=True)
    return os.path.join(LOCAL_STORE, hashlib.sha256(key.encode("utf-8")).hexdigest()[:40] + ".json")


def store_get(key):
    try:
        if STORE_URL and STORE_TOKEN:
            return redis_call(["GET", key])
        path = local_path(key)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                return handle.read()
    except Exception:
        st.session_state.qa_store_error = True
    return None


def store_set(key, value):
    try:
        if STORE_URL and STORE_TOKEN:
            redis_call(["SET", key, value])
        else:
            with open(local_path(key), "w", encoding="utf-8") as handle:
                handle.write(value)
        return True
    except Exception:
        st.session_state.qa_store_error = True
        return False


def store_delete(key):
    try:
        if STORE_URL and STORE_TOKEN:
            redis_call(["DEL", key])
        else:
            path = local_path(key)
            if os.path.exists(path):
                os.remove(path)
    except Exception:
        st.session_state.qa_store_error = True


def idx_key(uid):
    return "qa:v1:" + uid + ":idx"


def chat_key(uid, chat_id):
    return "qa:v1:" + uid + ":c:" + chat_id


def load_index(uid):
    raw = store_get(idx_key(uid))
    try:
        data = json.loads(raw) if raw else []
    except Exception:
        data = []
    return data if isinstance(data, list) else []


def clean_messages(messages):
    """Only text is kept (photos, drawings and videos are not saved)."""
    kept = []
    for message in messages:
        item = {"role": message.get("role", "user"), "content": str(message.get("content", ""))}
        if message.get("sources"):
            try:
                json.dumps(message["sources"])
                item["sources"] = message["sources"][:10]
            except Exception:
                pass
        kept.append(item)
    return kept


def chat_title(messages):
    for message in messages:
        if message.get("role") == "user":
            text = re.sub(r"\s+", " ", str(message.get("content", ""))).strip()
            text = re.sub(r"\s*🎞️.*$", "", text)
            if text:
                return text[:38] + ("…" if len(text) > 38 else "")
    return "New chat"


def reset_chat_state():
    st.session_state.messages = []
    for key in ("video_id", "video_text", "video_title", "image_info",
                "clip_text", "clip_name", "clip_frames", "clip_labels", "clip_turn", "clip_count",
                "reference_info", "reference_task", "chat_summary", "summary_upto",
                "chat_id", "qa_saved_sig"):
        st.session_state.pop(key, None)


def persist_chat():
    """Saves the current chat for the signed-in person (called after every answer)."""
    user = st.session_state.get("qa_user")
    messages = st.session_state.get("messages")
    if not user or not messages:
        return
    kept = clean_messages(messages)
    blob = json.dumps({"messages": kept}, ensure_ascii=False)
    while len(blob) > MAX_CHAT_CHARS and len(kept) > 2:
        kept = kept[2:]
        blob = json.dumps({"messages": kept}, ensure_ascii=False)
    signature = hashlib.md5(blob.encode("utf-8")).hexdigest()
    if st.session_state.get("qa_saved_sig") == signature:
        return
    chat_id = st.session_state.get("chat_id")
    if not chat_id:
        chat_id = uuid.uuid4().hex[:12]
        st.session_state.chat_id = chat_id
    uid = user["uid"]
    if not store_set(chat_key(uid, chat_id), blob):
        return
    index = [e for e in st.session_state.get("qa_index", []) if e.get("id") != chat_id]
    index.insert(0, {"id": chat_id, "title": chat_title(messages), "updated": int(time.time())})
    for old in index[MAX_CHATS_PER_USER:]:
        store_delete(chat_key(uid, old["id"]))
    index = index[:MAX_CHATS_PER_USER]
    store_set(idx_key(uid), json.dumps(index, ensure_ascii=False))
    st.session_state.qa_index = index
    st.session_state.qa_saved_sig = signature


def open_chat(chat_id):
    user = st.session_state.get("qa_user")
    raw = store_get(chat_key(user["uid"], chat_id)) if user else None
    try:
        messages = json.loads(raw)["messages"] if raw else None
    except Exception:
        messages = None
    if not messages:
        st.session_state.qa_store_error = True
        return False
    reset_chat_state()
    st.session_state.messages = messages
    st.session_state.chat_id = chat_id
    st.session_state.qa_saved_sig = hashlib.md5(
        json.dumps({"messages": clean_messages(messages)}, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return True


def delete_chat(chat_id):
    user = st.session_state.get("qa_user")
    if not user:
        return
    store_delete(chat_key(user["uid"], chat_id))
    index = [e for e in st.session_state.get("qa_index", []) if e.get("id") != chat_id]
    store_set(idx_key(user["uid"]), json.dumps(index, ensure_ascii=False))
    st.session_state.qa_index = index
    if st.session_state.get("chat_id") == chat_id:
        reset_chat_state()


def log_out():
    reset_chat_state()
    for key in ("qa_user", "qa_index"):
        st.session_state.pop(key, None)
    try:
        st.query_params.pop("k", None)
    except Exception:
        pass


def show_login():
    st.markdown(
        '<div class="qa-welcome"><div class="qa-hello">🔐 Password</div>'
        '<div class="qa-hint">اپنا پاسورڈ لکھیں۔ آپ کی ساری پرانی چیٹس اسی پاسورڈ کے ساتھ کھل جائیں گی۔</div></div>',
        unsafe_allow_html=True,
    )
    with st.form("qa_login"):
        password = st.text_input("Password", type="password", placeholder="Enter your password")
        stay = st.checkbox("Stay signed in on this device", value=True)
        go = st.form_submit_button("Enter")
    if not ALLOWED_USERS:
        st.caption(
            "New here? Choose any password of 4 or more characters. Your chats are saved under it. "
            "Use a password nobody else would choose, or they will see your chats."
        )
    if go:
        user = check_password(password)
        if user:
            st.session_state.qa_user = user
            if stay:
                try:
                    st.query_params["k"] = user["token"]
                except Exception:
                    pass
            st.rerun()
        else:
            time.sleep(1)
            st.error("غلط پاسورڈ۔ دوبارہ کوشش کریں۔" if ALLOWED_USERS else "Password must be 4 or more characters.")


def render_account_menu():
    """Who is signed in, and the log out button (bottom of the settings menu)."""
    user = st.session_state.get("qa_user")
    if not user:
        return
    st.divider()
    st.markdown("**👤 " + (user.get("name") or "Signed in") + "**")
    if st.button("🚪 Log out", key="menu_logout"):
        log_out()
        st.session_state.show_history = False
        st.rerun()


def render_history_panel():
    """The list of saved chats. Tapping one opens it and closes this panel at once;
    pressing and holding one asks to delete it (see the history script)."""
    st.markdown(
        '<div class="qa-hist-head"><span>🕘 History</span>'
        '<span class="qa-hist-x" role="button" tabindex="0">✕</span></div>',
        unsafe_allow_html=True,
    )
    if st.button("➕ New chat", key="hist_new", use_container_width=True):
        reset_chat_state()
        st.rerun()
    if not (STORE_URL and STORE_TOKEN):
        st.caption(
            "⚠️ Chats are saved on the server's temporary disk and can disappear when the app "
            "restarts. Add the Upstash keys in Secrets to keep them for good."
        )
    if st.session_state.get("qa_store_error"):
        st.caption("⚠️ Saving or opening a chat did not work. Check the Upstash keys.")
    entries = st.session_state.get("qa_index", [])[:40]
    if not entries:
        st.caption("No saved chats yet. Your chats will appear here.")
    else:
        st.caption("Tap a chat to open it. Press and hold a chat to delete it.")
    current = st.session_state.get("chat_id")
    for entry in entries:
        mark = "▶ " if entry.get("id") == current else ""
        if st.button(mark + (entry.get("title") or "Chat"), key="open_" + entry["id"], use_container_width=True):
            if open_chat(entry["id"]):
                st.rerun()
        # hidden button: the history script presses it after "press and hold" + Delete
        if st.button("delete", key="del_" + entry["id"]):
            delete_chat(entry["id"])
            st.rerun()


st.session_state.qa_store_error = False
if "qa_user" not in st.session_state:
    try:
        url_token = str(st.query_params.get("k", "") or "")
    except Exception:
        url_token = ""
    remembered = user_from_token(url_token)
    if remembered:
        st.session_state.qa_user = remembered
if "qa_user" not in st.session_state:
    show_login()
    st.stop()
if "qa_index" not in st.session_state:
    st.session_state.qa_index = load_index(st.session_state.qa_user["uid"])


# ---------- Photo picker: its own camera/gallery buttons, no Streamlit upload needed ----------
PICKER_HTML = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
  html, body { margin: 0; padding: 0; background: transparent;
    font-family: Arial, Helvetica, sans-serif; color: #e9e2ff; }
  .row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
  .btn { position: relative; overflow: hidden; display: inline-block; background: #6d28d9;
    color: #fff; border-radius: 22px; padding: 12px 18px; font-size: 16px; cursor: pointer;
    user-select: none; }
  .btn.clear { background: #3b2a6b; display: none; }
  .btn input { position: absolute; top: 0; left: 0; width: 100%; height: 100%;
    opacity: 0; cursor: pointer; font-size: 0; }
  .thumbs { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
  .thumbs img { height: 72px; border-radius: 8px; border: 1px solid #8b5cf6; }
  #msg { margin-top: 8px; font-size: 14px; color: #cfc2f5; min-height: 4px; }
</style></head>
<body>
<div class="row">
  <div class="btn">📷 Camera<input id="cam" type="file" accept="image/*" capture="environment"></div>
  <div class="btn">🖼️ Gallery<input id="gal" type="file" accept="image/*" multiple></div>
  <div class="btn clear" id="clear">🗑️ Clear</div>
</div>
<div class="thumbs" id="thumbs"></div>
<div id="msg"></div>
<script>
var MAX_SIDE = 2560, QUALITY = 0.93, MAX_PHOTOS = 10, BIG = 2.5 * 1024 * 1024;
var isBridge = false;
var instanceId = "i" + Date.now() + "-" + Math.floor(Math.random() * 1000000);
var photos = [];
var videos = [];
var msg = document.getElementById("msg");
var thumbs = document.getElementById("thumbs");
var clearBtn = document.getElementById("clear");

function post(type, extra) {
  window.parent.postMessage(Object.assign({ isStreamlitMessage: true, type: type }, extra || {}), "*");
}
function resize() {
  post("streamlit:setFrameHeight", { height: isBridge ? 1 : Math.max(64, document.documentElement.scrollHeight + 4) });
}
function publish() {
  post("streamlit:setComponentValue", { value: { photos: photos, video: videos.length ? videos[0] : null, videos: videos }, dataType: "json" });
}
function draw() {
  thumbs.innerHTML = "";
  photos.forEach(function (p) {
    var img = document.createElement("img");
    img.src = p.data;
    thumbs.appendChild(img);
  });
  clearBtn.style.display = photos.length ? "inline-block" : "none";
  if (photos.length) { msg.textContent = "✅ " + photos.length + " photo(s) ready"; }
  resize();
}
function readUrl(blob) {
  return new Promise(function (resolve, reject) {
    var r = new FileReader();
    r.onload = function () { resolve(r.result); };
    r.onerror = function () { reject(new Error("read")); };
    r.readAsDataURL(blob);
  });
}
function looksBlank(c) {
  try {
    var s = document.createElement("canvas");
    s.width = 24; s.height = 24;
    var sx = s.getContext("2d");
    sx.drawImage(c, 0, 0, 24, 24);
    var d = sx.getImageData(0, 0, 24, 24).data, lowest = 765;
    for (var i = 0; i < d.length; i += 4) {
      var v = d[i] + d[i + 1] + d[i + 2];
      if (v < lowest) { lowest = v; }
    }
    return lowest >= 750;
  } catch (e) { return true; }
}
async function toJpeg(file) {
  if (file.size <= BIG) { return await readUrl(file); }  // normal photos go as they are
  try {
    var img = await new Promise(function (resolve, reject) {
      var im = new Image();
      im.onload = function () { resolve(im); };
      im.onerror = reject;
      im.src = URL.createObjectURL(file);
    });
    var scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
    var canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
    var ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    if (!looksBlank(canvas)) { return canvas.toDataURL("image/jpeg", QUALITY); }
  } catch (e) {}
  return await readUrl(file);
}
async function handle(files) {
  msg.textContent = "⏳ Preparing the photo...";
  var list = Array.prototype.slice.call(files);
  for (var i = 0; i < list.length; i++) {
    if (photos.length >= MAX_PHOTOS) { msg.textContent = "Only " + MAX_PHOTOS + " photos at a time."; break; }
    try {
      var data = await toJpeg(list[i]);
      photos.push({ id: Date.now() + "-" + photos.length, name: list[i].name || "photo.jpg", data: data });
    } catch (e) {
      msg.textContent = "⚠️ This browser cannot open " + (list[i].name || "that file") + ". Try a jpg or png photo.";
    }
  }
  draw();
  publish();
}
["cam", "gal"].forEach(function (id) {
  var input = document.getElementById(id);
  input.addEventListener("change", function () {
    if (input.files && input.files.length) { handle(input.files); }
    input.value = "";
  });
});
clearBtn.addEventListener("click", function () {
  photos = [];
  msg.textContent = "";
  draw();
  publish();
});
window.addEventListener("message", function (event) {
  var d = event.data;
  if (!d) { return; }
  if (d.type === "streamlit:render") {
    isBridge = !!(d.args && d.args.bridge);
    if (isBridge) {
      document.body.style.display = "none";
      try {
        window.parent.__qaBridgeReady = true;
        window.parent.__qaBridgeCount = photos.length;
        if (window.parent.__qaTrayInstance) { window.parent.__qaTrayInstance(instanceId); }
      } catch (e) {}
    }
    resize();
  } else if (d.qaVideo && isBridge) {
    if (videos.length < 3) { videos.push(d.qaVideo); }
    publish();
  } else if (d.qaRemove && isBridge) {
    var rid = d.qaRemove;
    photos = photos.filter(function (p) { return p.id !== rid; });
    videos = videos.filter(function (v) { return v.id !== rid; });
    try { window.parent.__qaBridgeCount = photos.length; } catch (e) {}
    publish();
  } else if (d.qaPhotos && isBridge) {
    d.qaPhotos.forEach(function (p) { if (photos.length < MAX_PHOTOS) { photos.push(p); } });
    try { window.parent.__qaBridgeCount = photos.length; } catch (e) {}
    publish();
  }
});
post("streamlit:componentReady", { apiVersion: 1 });
resize();
</script>
</body></html>"""


BG_NAMES = ("bg_wide.mp4", "bg_portrait.mp4")


def background_video_files():
    """Paths of the background videos found next to app.py (static folder or same folder).
    Capital letters, spaces and dashes in the file name do not matter."""
    base = os.path.dirname(os.path.abspath(__file__))
    found = {}
    for folder in (os.path.join(base, "static"), base):
        try:
            entries = os.listdir(folder)
        except OSError:
            continue
        for entry in entries:
            key = re.sub(r"[\s\-_]+", "_", entry.strip().lower())
            if key in BG_NAMES and key not in found:
                found[key] = os.path.join(folder, entry)
    return found


def merge_clip_raws(items):
    """One or several attached videos (as sent by the phone) joined into a single video job.
    Every video gets a fair share of the frames, so three videos are read as fast as one."""
    clips = [c for c in (items or []) if isinstance(c, dict) and c.get("frames")][:MAX_VIDEOS]
    if not clips:
        return None
    if len(clips) == 1:
        single = dict(clips[0])
        single["count"] = 1
        single["audios"] = [{"label": "", "data": single["audio"]}] if single.get("audio") else []
        return single
    per = max(3, MAX_VIDEO_FRAMES // len(clips))
    frames, audios, names, notes = [], [], [], []
    total = 0.0
    for number, one in enumerate(clips, 1):
        picked = list(one.get("frames") or [])
        if len(picked) > per:  # keep evenly spaced frames
            picked = [picked[int(i * len(picked) / per)] for i in range(per)]
        for frame in picked:
            frames.append({"t": frame.get("t", 0), "data": frame.get("data"), "v": number})
        names.append(str(one.get("name") or "video")[:30])
        try:
            total += float(one.get("duration") or 0)
        except Exception:
            pass
        if one.get("audio"):
            audios.append({"label": "Video %d" % number, "data": one["audio"]})
        elif one.get("audioNote"):
            notes.append("video %d: %s" % (number, one["audioNote"]))
    return {
        "name": " + ".join(names),
        "duration": total,
        "frames": frames[:MAX_VIDEO_FRAMES],
        "audio": audios[0]["data"] if audios else None,
        "audios": audios,
        "audioNote": "; ".join(notes),
        "count": len(clips),
    }


def make_photo_picker():
    """Registers the photo picker component. Returns None if that is not possible."""
    try:
        folder = os.path.join(tempfile.gettempdir(), "quantum_ai_photo_picker")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "index.html")
        current = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                current = f.read()
        if current != PICKER_HTML:
            with open(path, "w", encoding="utf-8") as f:
                f.write(PICKER_HTML)
        try:  # background videos: a second place the page can load them from
            for name, original in background_video_files().items():
                target = os.path.join(folder, name)
                if not os.path.exists(target) or os.path.getsize(target) != os.path.getsize(original):
                    shutil.copyfile(original, target)
        except Exception:
            pass
        return components.declare_component("quantum_photo_picker", path=folder)
    except Exception:
        return None


photo_picker = make_photo_picker()


@contextlib.contextmanager
def settings_menu():
    """The three-dots menu in the top-left corner (an expander on very old Streamlit)."""
    try:
        holder = st.container(key="qa_menu")
    except TypeError:
        holder = st.container()
    with holder:
        popover = getattr(st, "popover", None)
        if popover is not None:
            with popover("⋮"):
                yield
        else:
            with st.expander("⚙️ Settings"):
                yield


cam, cam_text, send_cam = None, "", False
pending_photos = []
clip_raw = None
send_picked = False
send_clip = False
if photo_picker is not None:  # hidden copy of the picker: receives photos chosen with the + button
    try:
        bridge_box = st.container(key="qa_bridge")
    except TypeError:
        bridge_box = st.container()
    with bridge_box:
        bridge_value = photo_picker(
            key="bridge_%d" % st.session_state.get("picker_n", 0), default=None, bridge=True
        )
    if isinstance(bridge_value, dict):
        for item in (bridge_value.get("photos") or [])[:MAX_IMAGES]:
            try:
                pending_photos.append(base64.b64decode(item["data"].split(",", 1)[1]))
            except Exception:
                pass
        raw_videos = bridge_value.get("videos")
        if not isinstance(raw_videos, list):
            raw_videos = [bridge_value.get("video")]
        clip_raw = merge_clip_raws(raw_videos)
with settings_menu():
    st.markdown("#### ⚙️ Settings")
    try:
        saved_look = st.query_params.get("look", "dark")
    except Exception:
        saved_look = "dark"
    dark_mode = st.toggle(
        "🌙 Dark mode (turn off for the white look)",
        value=(saved_look != "light"),
        key="dark_mode",
    )
    try:
        saved_bg = st.query_params.get("bg", "on")
    except Exception:
        saved_bg = "on"
    bg_files = background_video_files()
    bg_video = st.toggle(
        "🎬 Background video",
        value=(saved_bg != "off"),
        key="bg_video",
    )
    if len(bg_files) < len(BG_NAMES):
        missing = [n for n in BG_NAMES if n not in bg_files]
        st.caption(
            "❌ Video file not found: " + ", ".join(missing)
            + ". Put it in the same GitHub folder as app.py."
        )
    else:
        st.caption("✅ Both video files were found.")
    mic_choice = st.radio(
        "🎤 Mic language",
        ["Auto", "English", "اردو"],
        horizontal=True,
    )
    speak_on = st.toggle("🔊 Read answers aloud", value=False)
    ai_on = st.toggle(
        "🎙️ AI transcript for videos without captions (uses Supadata credits)",
        value=True,
    )
    camera_on = st.toggle(
        "📷 Quick camera (low quality). For sharp photos use the photo picker below",
        value=False,
    )
    if camera_on:
        cam_n = st.session_state.get("cam_n", 0)
        cam = st.camera_input("Take a photo", key="cam_%d" % cam_n)
        cam_text = st.text_input(
            "Question about the photo (optional)", key="camq_%d" % cam_n
        )
        send_cam = st.button(
            "📤 Send photo", key="camsend_%d" % cam_n, disabled=cam is None
        )
    if photo_picker is not None:
        st.markdown("**📷 Photo: camera or gallery** (use this if the + button fails)")
        picker_n = st.session_state.get("picker_n", 0)
        picked = photo_picker(key="picker_%d" % picker_n, default=None)
        if isinstance(picked, dict):
            for item in (picked.get("photos") or [])[:MAX_IMAGES]:
                try:
                    pending_photos.append(base64.b64decode(item["data"].split(",", 1)[1]))
                except Exception:
                    pass
        if pending_photos:
            st.caption(
                "✅ %d photo(s) ready. Close this menu, type your question and send, "
                "or press the button." % len(pending_photos)
            )
            send_picked = st.button("📤 Send photo(s) now", key="picksend_%d" % picker_n)
    render_account_menu()

try:  # remember the look after a page refresh
    wanted_look = "dark" if dark_mode else "light"
    if st.query_params.get("look", "dark") != wanted_look:
        st.query_params["look"] = wanted_look
    wanted_bg = "on" if bg_video else "off"
    if st.query_params.get("bg", "on") != wanted_bg:
        st.query_params["bg"] = wanted_bg
except Exception:
    pass
if not dark_mode:
    st.markdown(LIGHT_CSS, unsafe_allow_html=True)

# ---------- History button (next to the three dots) and its panel ----------
try:
    hist_button_box = st.container(key="qa_hist_btn")
except TypeError:
    hist_button_box = st.container()
with hist_button_box:
    st.markdown(
        '<div class="qa-hist-open" role="button" tabindex="0" aria-label="History">🕘</div>',
        unsafe_allow_html=True,
    )
try:
    hist_panel_box = st.container(key="qa_hist")
except TypeError:
    hist_panel_box = st.container()
with hist_panel_box:
    render_history_panel()

# ---------- Background video (looping, muted, fills any screen) ----------
BG_JS = r"""(function () {
  if (window.__qaBgSet) { return; }
  var FILES = { wide: "bg_wide.mp4", portrait: "bg_portrait.mp4" };
  var root = document.documentElement;
  var box = null, vid = null, want = false, cur = "", bases = null, baseIdx = 0;
  var retryTimer = null, retryCount = 0, resizeTimer = null;
  function reduced() {
    try { if (navigator.connection && navigator.connection.saveData) { return true; } } catch (e) {}
    return false;
  }
  function kind() { return window.innerWidth >= window.innerHeight ? "wide" : "portrait"; }
  function findBases() {
    var list = ["/app/static/"];
    var frames = document.querySelectorAll("iframe");
    for (var i = 0; i < frames.length; i++) {
      var m = /^(.*\/component\/[^\/]+\/)/.exec(frames[i].getAttribute("src") || "");
      if (m && list.indexOf(m[1]) < 0) { list.push(m[1]); }
    }
    return list;
  }
  function hide() {
    root.classList.remove("qa-has-bg");
    if (box) { box.style.opacity = "0"; }
  }
  function note(text) {
    var d = document.getElementById("qa-bg-note");
    if (!d) {
      d = document.createElement("div");
      d.id = "qa-bg-note";
      d.style.cssText = "position:fixed;left:50%;top:70px;transform:translateX(-50%);z-index:2000000;" +
        "background:#2a1f55;color:#fff;padding:10px 16px;border-radius:14px;font:14px sans-serif;" +
        "max-width:90vw;text-align:center;box-shadow:0 4px 14px rgba(0,0,0,.4)";
      document.body.appendChild(d);
    }
    d.textContent = text;
    d.style.display = "block";
    clearTimeout(d.__t);
    d.__t = setTimeout(function () { d.style.display = "none"; }, 7000);
  }
  function play() {
    if (!vid || !want) { return; }
    var p = vid.play();
    if (p && p.catch) { p.catch(function () {}); }
  }
  function load() {
    if (!want || !vid) { return; }
    if (!bases) { bases = findBases(); }
    cur = kind();
    vid.src = bases[baseIdx] + FILES[cur];
    vid.load();
    play();
  }
  function nextSource() {
    if (!want) { return; }
    baseIdx++;
    if (bases && baseIdx < bases.length) { load(); return; }
    if (retryCount < 6) {  // the component folder may not be on the page yet: look again
      retryCount++;
      clearTimeout(retryTimer);
      retryTimer = setTimeout(function () { bases = findBases(); baseIdx = 0; load(); }, 1500);
      return;
    }
    hide();  // nothing could be loaded: keep the normal look
    note("🎬 Background video could not be loaded (" + FILES[cur] + "). Check the file names on GitHub.");
  }
  function build() {
    if (box) { return; }
    box = document.createElement("div");
    box.id = "qa-bg";
    box.style.cssText = "position:fixed;top:0;left:0;right:0;bottom:0;z-index:-1;overflow:hidden;" +
      "pointer-events:none;background:#0a0616;opacity:0;transition:opacity 1.4s ease";
    vid = document.createElement("video");
    vid.muted = true;
    vid.defaultMuted = true;
    vid.loop = true;
    vid.autoplay = true;
    vid.playsInline = true;
    vid.preload = "auto";
    vid.setAttribute("muted", "");
    vid.setAttribute("playsinline", "");
    vid.setAttribute("webkit-playsinline", "");
    vid.setAttribute("disablepictureinpicture", "");
    vid.setAttribute("disableremoteplayback", "");
    vid.style.cssText = "position:absolute;top:0;left:0;width:100%;height:100%;" +
      "object-fit:cover;object-position:center center";
    var shade = document.createElement("div");
    shade.style.cssText = "position:absolute;top:0;left:0;right:0;bottom:0;" +
      "background:radial-gradient(ellipse at 50% 15%,rgba(70,30,140,.20),rgba(8,4,22,.50) 80%)," +
      "rgba(8,4,22,.18)";
    box.appendChild(vid);
    box.appendChild(shade);
    document.body.insertBefore(box, document.body.firstChild);
    vid.addEventListener("playing", function () {
      if (!want) { return; }
      retryCount = 0;
      root.classList.add("qa-has-bg");
      box.style.opacity = "1";
    });
    vid.addEventListener("error", nextSource);
    document.addEventListener("visibilitychange", function () {
      if (!vid) { return; }
      if (document.hidden) { try { vid.pause(); } catch (e) {} } else { play(); }
    });
    document.addEventListener("pointerdown", function () {
      if (want && vid && vid.paused) { play(); }
    }, true);
    window.addEventListener("resize", function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        if (want && vid && cur && cur !== kind()) { load(); }
      }, 400);
    });
  }
  window.__qaBgSet = function (on) {
    want = !!on && !reduced();
    if (on && !want) { build(); note("🎬 Background video is off because Data Saver is on in this browser."); }
    if (!want) {
      if (vid) { try { vid.pause(); } catch (e) {} }
      hide();
      if (box) { box.style.display = "none"; }
      return;
    }
    build();
    box.style.display = "block";
    if (!vid.getAttribute("src") || cur !== kind()) { load(); } else { play(); }
  };
})();"""


def bg_html(on):
    return (
        "<script>try{var W=window.parent;if(!W.__qaBgLoaded){W.__qaBgLoaded=true;"
        "var s=W.document.createElement('script');s.textContent=" + json.dumps(BG_JS) + ";"
        "W.document.head.appendChild(s);}W.__qaBgSet(" + ("true" if on else "false") + ");}"
        "catch(e){}</script>"
    )


components.html(bg_html(bool(dark_mode and bg_video and bg_files)), height=0)

UNLOCK_HTML = r"""
<script>
try {
  const W = window.parent;
  const synth = W.speechSynthesis;
  if (synth && !W.__qaUnlock) {
    W.__qaUnlock = true;
    const unlock = function () {
      try {
        if (synth.speaking || synth.pending) { return; }
        const u = new W.SpeechSynthesisUtterance(" ");
        u.volume = 0;
        synth.speak(u);
      } catch (e) {}
    };
    W.document.addEventListener("click", unlock, true);
    W.document.addEventListener("touchend", unlock, true);
  }
} catch (e) {}
</script>
"""

if speak_on:
    components.html(UNLOCK_HTML, height=0)

# ---------- Phone photos: sent as plain base64 text so no upload filter can refuse them ----------
PHOTO_FIX_JS = r"""(function () {
  if (window.__qaPhotoFix4 || window.__qaPhotoFix5) { return; }
  window.__qaPhotoFix5 = true;
  var BIG = 4 * 1024 * 1024;  // photos are sent untouched up to 4 MB (full sharpness)
  var MAX = 2560, MAXN = 10;
  var TYPES = { jpg: 1, jpeg: 1, jpe: 1, jfif: 1, png: 1, webp: 1, gif: 1, bmp: 1,
    heic: 1, heif: 1, avif: 1, tif: 1, tiff: 1 };
  function isImg(f) {
    var m = /\.([A-Za-z0-9]+)$/.exec(f.name || "");
    return /^image\//.test(f.type || "") || (m && TYPES[m[1].toLowerCase()] === 1);
  }
  function toast(text) {
    var d = document.getElementById("qa-toast");
    if (!d) {
      d = document.createElement("div");
      d.id = "qa-toast";
      d.style.cssText = "position:fixed;left:50%;top:64px;transform:translateX(-50%);" +
        "background:#2a1f55;color:#fff;padding:10px 16px;border-radius:14px;z-index:2000000;" +
        "font:15px sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.4);max-width:86vw;text-align:center";
      document.body.appendChild(d);
    }
    d.textContent = text;
    d.style.display = "block";
    clearTimeout(d.__t);
    d.__t = setTimeout(function () { d.style.display = "none"; }, 3200);
  }
  function readUrl(blob) {
    return new Promise(function (res, rej) {
      var r = new FileReader();
      r.onload = function () { res(r.result); };
      r.onerror = function () { rej(new Error("read")); };
      r.readAsDataURL(blob);
    });
  }
  function looksBlank(c) {
    try {
      var s = document.createElement("canvas");
      s.width = 24; s.height = 24;
      var sx = s.getContext("2d");
      sx.drawImage(c, 0, 0, 24, 24);
      var d = sx.getImageData(0, 0, 24, 24).data, lowest = 765;
      for (var i = 0; i < d.length; i += 4) {
        var v = d[i] + d[i + 1] + d[i + 2];
        if (v < lowest) { lowest = v; }
      }
      return lowest >= 750;
    } catch (e) { return true; }
  }
  function shrinkBig(file) {
    return new Promise(function (res) {
      var u = URL.createObjectURL(file), im = new Image();
      im.onload = function () {
        try {
          var w = im.naturalWidth, h = im.naturalHeight;
          var k = Math.min(1, MAX / Math.max(w, h));
          var c = document.createElement("canvas");
          c.width = Math.max(1, Math.round(w * k));
          c.height = Math.max(1, Math.round(h * k));
          var x = c.getContext("2d");
          x.fillStyle = "#fff";
          x.fillRect(0, 0, c.width, c.height);
          x.drawImage(im, 0, 0, c.width, c.height);
          res(looksBlank(c) ? null : c.toDataURL("image/jpeg", 0.95));
        } catch (e) { res(null); }
      };
      im.onerror = function () { res(null); };
      im.src = u;
    });
  }
  function prep(file, i, id) {
    var first = file.size > BIG ? shrinkBig(file) : Promise.resolve(null);
    return first.then(function (small) {
      return small || readUrl(file);
    }).then(function (data) {
      if (!data || data.length < 200) { return null; }
      return { id: id || (Date.now() + "-" + i), name: file.name || "photo", data: data };
    }).catch(function () { return null; });
  }
  function sendToBridge(photos) {
    var frames = document.querySelectorAll("iframe");
    for (var i = 0; i < frames.length; i++) {
      try { frames[i].contentWindow.postMessage({ qaPhotos: photos }, "*"); } catch (e) {}
    }
  }
  // ---------- Video: take frames + sound inside the phone, send only those ----------
  function isVideo(f) {
    var m = /\.([A-Za-z0-9]+)$/.exec(f.name || "");
    return /^video\//.test(f.type || "") ||
      !!(m && /^(mp4|mov|m4v|webm|3gp|3gpp|mkv|avi)$/i.test(m[1]));
  }
  function waitFor(target, okEvent, ms) {
    return new Promise(function (res) {
      var done = false;
      function fin(ok) {
        if (done) { return; }
        done = true;
        target.removeEventListener(okEvent, onOk);
        res(ok);
      }
      function onOk() { fin(true); }
      target.addEventListener(okEvent, onOk);
      setTimeout(function () { fin(false); }, ms);
    });
  }
  function seekTo(v, t) {
    var p = waitFor(v, "seeked", 6000);
    try { v.currentTime = t; } catch (e) { return Promise.resolve(false); }
    return p;
  }
  function grabFrames(file, maxN) {
    var url = URL.createObjectURL(file);
    var v = document.createElement("video");
    v.muted = true;
    v.playsInline = true;
    v.preload = "auto";
    v.src = url;
    var failed = false;
    v.onerror = function () { failed = true; };
    return waitFor(v, "loadedmetadata", 15000).then(function (ok) {
      var dur = v.duration;
      if (!ok || failed || !isFinite(dur) || dur <= 0 || !v.videoWidth) {
        return { error: "This browser cannot open this video format." };
      }
      var n = dur <= 6 ? 4 : dur <= 15 ? 4 : dur <= 40 ? 5 : dur <= 90 ? 6 : 8;
      if (maxN && n > maxN) { n = maxN; }
      var scale = Math.min(1, 1280 / Math.max(v.videoWidth, v.videoHeight));
      var w = Math.max(1, Math.round(v.videoWidth * scale));
      var h = Math.max(1, Math.round(v.videoHeight * scale));
      var frames = [], i = 0, blanks = 0;
      var step = Math.min(0.25, dur / (n * 4));
      function sharp(c) {  // how much fine detail the frame has (blurred frames score low)
        var s = document.createElement("canvas");
        s.width = 320;
        s.height = Math.max(1, Math.round(320 * c.height / c.width));
        var sx = s.getContext("2d");
        sx.drawImage(c, 0, 0, s.width, s.height);
        var d = sx.getImageData(0, 0, s.width, s.height).data, W = s.width, H = s.height, sum = 0;
        function lum(k) { return d[k] * 0.3 + d[k + 1] * 0.59 + d[k + 2] * 0.11; }
        for (var y = 1; y < H; y++) {
          for (var x = 1; x < W; x++) {
            var k = (y * W + x) * 4, l = lum(k);
            sum += Math.abs(l - lum(k - 4)) + Math.abs(l - lum(k - W * 4));
          }
        }
        return sum / (W * H);
      }
      function bestAround(t) {  // the sharpest of three nearby moments
        var times = [t, Math.max(0, t - step), Math.min(dur - 0.05, t + step)];
        var best = null, k = 0;
        function one() {
          if (k >= times.length) { return Promise.resolve(best); }
          var tt = times[k++];
          return seekTo(v, tt).then(function () {
            try {
              var c = document.createElement("canvas");
              c.width = w; c.height = h;
              c.getContext("2d").drawImage(v, 0, 0, w, h);
              if (looksBlank(c)) { blanks++; } else {
                var sc = sharp(c);
                if (!best || sc > best.sc) {
                  best = { sc: sc, t: Math.round(tt * 10) / 10, data: c.toDataURL("image/jpeg", 0.85) };
                }
              }
            } catch (e) { blanks++; }
            return one();
          });
        }
        return one();
      }
      function next() {
        if (i >= n) {
          if (!frames.length) {
            return { error: blanks ? "The browser could not draw the video frames." :
              "No frames could be read from this video." };
          }
          return { duration: dur, frames: frames };
        }
        var t = Math.min(dur - 0.05, dur * (i + 0.5) / n);
        i++;
        toast("🎞️ Reading video: frame " + i + " of " + n);
        return bestAround(t).then(function (b) {
          if (b) { frames.push({ t: b.t, data: b.data }); }
          return next();
        });
      }
      return Promise.resolve(next());
    }).then(function (r) { try { URL.revokeObjectURL(url); } catch (e) {} return r; });
  }
  function toWav(f32) {
    var n = f32.length, buf = new ArrayBuffer(44 + n * 2), dv = new DataView(buf);
    function w(o, s) { for (var i = 0; i < s.length; i++) { dv.setUint8(o + i, s.charCodeAt(i)); } }
    w(0, "RIFF"); dv.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt ");
    dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
    dv.setUint32(24, 16000, true); dv.setUint32(28, 32000, true);
    dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); w(36, "data"); dv.setUint32(40, n * 2, true);
    for (var i = 0; i < n; i++) {
      var s = Math.max(-1, Math.min(1, f32[i]));
      dv.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return buf;
  }
  function grabAudio(file, capSecs) {
    if (file.size > 100 * 1024 * 1024) { return Promise.resolve({ note: "sound skipped: file too large" }); }
    var Ctx = window.AudioContext || window.webkitAudioContext;
    var Off = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    if (!Ctx || !Off) { return Promise.resolve({ note: "sound not supported here" }); }
    return file.arrayBuffer().then(function (buf) {
      var ctx = new Ctx();
      return new Promise(function (res, rej) {
        var p = ctx.decodeAudioData(buf, res, rej);
        if (p && p.catch) { p.catch(rej); }
      }).then(function (audio) {
        try { ctx.close(); } catch (e) {}
        var secs = Math.min(audio.duration, capSecs || 480);  // first 8 minutes (less when several videos)
        var off = new Off(1, Math.max(1, Math.ceil(secs * 16000)), 16000);
        var src = off.createBufferSource();
        src.buffer = audio;
        src.connect(off.destination);
        src.start(0);
        return off.startRendering();
      });
    }).then(function (rendered) {
      var pcm = rendered.getChannelData(0), peak = 0;
      for (var i = 0; i < pcm.length; i += 40) { var a = Math.abs(pcm[i]); if (a > peak) { peak = a; } }
      if (peak < 0.004) { return { note: "no sound in this video" }; }
      return readUrl(new Blob([toWav(pcm)], { type: "audio/wav" })).then(function (u) {
        return { audio: u, audioSeconds: Math.round(pcm.length / 16000) };
      });
    }).catch(function () { return { note: "sound could not be read" }; });
  }
  function readVideo(file, opts) {
    opts = opts || {};
    return grabFrames(file, opts.maxN).then(function (r) {
      if (r.error) { return r; }
      toast("🔊 Reading the sound...");
      return grabAudio(file, opts.audioSecs).then(function (a) {
        return { name: file.name || "video", duration: r.duration, frames: r.frames,
          audio: a.audio || null, audioNote: a.note || "" };
      });
    });
  }

  function sendVideoToBridge(video) {
    var frames = document.querySelectorAll("iframe");
    for (var i = 0; i < frames.length; i++) {
      try { frames[i].contentWindow.postMessage({ qaVideo: video }, "*"); } catch (e) {}
    }
  }
  // ---------- Attachment tray: always visible above the message box, shows what is attached ----------
  var MAXV = 3;
  var tray = null, trayRow = null, trayInfo = null, trayItems = [], trayInst = null, trayTimer = null, traySeq = 0;
  function sendRemoveToBridge(id) {
    var frames = document.querySelectorAll("iframe");
    for (var i = 0; i < frames.length; i++) {
      try { frames[i].contentWindow.postMessage({ qaRemove: id }, "*"); } catch (e) {}
    }
  }
  function trayStyle() {
    if (document.getElementById("qa-tray-style")) { return; }
    var s = document.createElement("style");
    s.id = "qa-tray-style";
    s.textContent = "@keyframes qaspin{to{transform:rotate(360deg)}}" +
      "#qa-tray{position:fixed;left:50%;transform:translateX(-50%);width:min(96vw,720px);z-index:1000001;" +
      "background:#1c1238;color:#fff;border:1px solid #8b5cf6;border-radius:16px;padding:8px 10px;" +
      "box-shadow:0 6px 24px rgba(0,0,0,.55);font:14px sans-serif;display:none;box-sizing:border-box}" +
      "#qa-tray .qa-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px}" +
      "#qa-tray .qa-info{flex:1;min-width:0;line-height:1.35}" +
      "#qa-tray .qa-sub{font-size:12.5px;opacity:.85}" +
      "#qa-tray .qa-clear{background:#3b2a6b;color:#fff;border:none;border-radius:12px;padding:6px 10px;font-size:13px;cursor:pointer;flex:0 0 auto}" +
      "#qa-tray .qa-row{display:flex;gap:8px;overflow-x:auto;padding:2px 0}" +
      "#qa-tray .qa-it{position:relative;flex:0 0 auto;width:68px;height:68px;border-radius:10px;overflow:hidden;" +
      "border:2px solid #8b5cf6;background:#2a1f55;display:flex;align-items:center;justify-content:center;font-size:26px}" +
      "#qa-tray .qa-it.err{border-color:#ef4444}" +
      "#qa-tray .qa-it img{width:100%;height:100%;object-fit:cover;display:block}" +
      "#qa-tray .qa-x{position:absolute;top:2px;right:2px;width:22px;height:22px;border-radius:50%;border:none;" +
      "background:rgba(0,0,0,.75);color:#fff;font-size:13px;line-height:22px;padding:0;cursor:pointer;z-index:3}" +
      "#qa-tray .qa-busy{position:absolute;left:0;top:0;right:0;bottom:0;background:rgba(20,10,50,.6);" +
      "display:flex;align-items:center;justify-content:center;z-index:2}" +
      "#qa-tray .qa-spin{width:22px;height:22px;border:3px solid #c4b5fd;border-top-color:transparent;" +
      "border-radius:50%;animation:qaspin .8s linear infinite}" +
      "#qa-tray .qa-ok{position:absolute;left:3px;bottom:3px;background:#16a34a;color:#fff;border-radius:8px;" +
      "font-size:11px;padding:0 5px;z-index:2}" +
      "#qa-tray .qa-vid{position:absolute;right:3px;bottom:3px;font-size:14px;z-index:2;color:#fff;" +
      "text-shadow:0 0 4px #000}";
    document.head.appendChild(s);
  }
  function placeTray() {
    if (!tray) { return; }
    var h = 90;
    try {
      var b = document.querySelector('[data-testid="stBottom"]');
      if (b) { h = Math.round(b.getBoundingClientRect().height); }
    } catch (e) {}
    tray.style.bottom = (h + 8) + "px";
  }
  function trayCounts() {
    var c = { photos: 0, videos: 0, busy: 0, err: 0 };
    trayItems.forEach(function (it) {
      if (it.state === "err") { c.err++; return; }
      if (it.kind === "video") { c.videos++; } else { c.photos++; }
      if (it.state === "busy") { c.busy++; }
    });
    return c;
  }
  function trayRender() {
    trayStyle();
    if (!tray) {
      tray = document.createElement("div");
      tray.id = "qa-tray";
      var head = document.createElement("div");
      head.className = "qa-head";
      trayInfo = document.createElement("div");
      trayInfo.className = "qa-info";
      var clr = document.createElement("button");
      clr.className = "qa-clear";
      clr.textContent = "🗑️ Clear all";
      clr.onclick = function (e) { e.preventDefault(); trayClearAll(); };
      head.appendChild(trayInfo);
      head.appendChild(clr);
      trayRow = document.createElement("div");
      trayRow.className = "qa-row";
      tray.appendChild(head);
      tray.appendChild(trayRow);
      document.body.appendChild(tray);
      window.addEventListener("resize", placeTray);
    }
    if (!trayItems.length) {
      tray.style.display = "none";
      trayRow.innerHTML = "";
      if (trayTimer) { clearInterval(trayTimer); trayTimer = null; }
      return;
    }
    tray.style.display = "block";
    var c = trayCounts();
    var parts = [];
    if (c.photos) { parts.push("📷 " + c.photos + (c.photos > 1 ? " photos" : " photo")); }
    if (c.videos) { parts.push("🎞️ " + c.videos + (c.videos > 1 ? " videos" : " video")); }
    if (c.err) { parts.push("⚠️ " + c.err + " failed"); }
    trayInfo.innerHTML = "";
    var l1 = document.createElement("div");
    l1.style.fontWeight = "700";
    l1.textContent = parts.join("  +  ");
    var l2 = document.createElement("div");
    l2.className = "qa-sub";
    l2.textContent = c.busy ? "⏳ Getting ready... please wait a moment before sending" :
      "✅ Attached. Now type your question and press send";
    trayInfo.appendChild(l1);
    trayInfo.appendChild(l2);
    trayRow.innerHTML = "";
    trayItems.forEach(function (it) {
      var box = document.createElement("div");
      box.className = "qa-it" + (it.state === "err" ? " err" : "");
      if (it.state === "err") {
        box.textContent = "⚠️";
      } else if (it.thumb) {
        var im = document.createElement("img");
        im.src = it.thumb;
        box.appendChild(im);
      } else {
        box.textContent = it.kind === "video" ? "🎞️" : "🖼️";
      }
      if (it.state === "busy") {
        var bz = document.createElement("div");
        bz.className = "qa-busy";
        var sp = document.createElement("div");
        sp.className = "qa-spin";
        bz.appendChild(sp);
        box.appendChild(bz);
      } else if (it.state === "ready") {
        var ok = document.createElement("div");
        ok.className = "qa-ok";
        ok.textContent = "✓";
        box.appendChild(ok);
      }
      if (it.kind === "video" && it.thumb && it.state !== "err") {
        var vi = document.createElement("div");
        vi.className = "qa-vid";
        vi.textContent = "▶";
        box.appendChild(vi);
      }
      var x = document.createElement("button");
      x.className = "qa-x";
      x.textContent = "✕";
      x.onclick = (function (id) {
        return function (e) { e.stopPropagation(); e.preventDefault(); trayRemove(id); };
      })(it.id);
      box.appendChild(x);
      trayRow.appendChild(box);
    });
    placeTray();
    if (!trayTimer) { trayTimer = setInterval(placeTray, 600); }
  }
  function trayAdd(kind, name) {
    traySeq++;
    var it = {
      id: (kind === "video" ? "v" : "p") + Date.now() + "-" + traySeq,
      kind: kind, name: name, state: "busy", thumb: null, cancelled: false
    };
    trayItems.push(it);
    trayRender();
    return it;
  }
  function trayRemove(id) {
    var k, found = null;
    for (k = 0; k < trayItems.length; k++) {
      if (trayItems[k].id === id) { found = trayItems[k]; break; }
    }
    if (!found) { return; }
    found.cancelled = true;
    trayItems.splice(k, 1);
    sendRemoveToBridge(id);
    trayRender();
  }
  function trayClearAll() {
    trayItems.slice().forEach(function (it) { trayRemove(it.id); });
  }
  function trayFail(it, text) {
    it.state = "err";
    trayRender();
    if (text) { toast("⚠️ " + text); }
    setTimeout(function () { trayRemove(it.id); }, 4500);
  }
  // the bridge in the page tells us when a new message started (it was reset after sending)
  window.__qaTrayInstance = function (id) {
    if (trayInst && trayInst !== id) {
      trayItems = trayItems.filter(function (it) { return it.state === "busy"; });
      trayRender();
    }
    trayInst = id;
  };
  function thumbOf(file) {
    return new Promise(function (res) {
      var u = null;
      try {
        u = URL.createObjectURL(file);
        var im = new Image();
        im.onload = function () {
          try {
            var k = Math.min(1, 140 / Math.max(im.naturalWidth, im.naturalHeight));
            var c = document.createElement("canvas");
            c.width = Math.max(1, Math.round(im.naturalWidth * k));
            c.height = Math.max(1, Math.round(im.naturalHeight * k));
            c.getContext("2d").drawImage(im, 0, 0, c.width, c.height);
            res(c.toDataURL("image/jpeg", 0.7));
          } catch (e) { res(null); }
          try { URL.revokeObjectURL(u); } catch (e2) {}
        };
        im.onerror = function () { res(null); try { URL.revokeObjectURL(u); } catch (e3) {} };
        im.src = u;
      } catch (e4) { res(null); }
    });
  }
  function blockIfBusy(e) {
    if (!trayCounts().busy) { return; }
    e.stopImmediatePropagation();
    e.preventDefault();
    toast("⏳ Files are still getting ready. Please wait a moment, then send.");
  }
  function chatText() {
    var ta = document.querySelector('[data-testid="stChatInput"] textarea');
    return ta ? (ta.value || "").trim() : "";
  }
  // When the message is really sent, the box empties. Then the tray just disappears: the files
  // are already with the page and are being used, so nothing is removed (removing would stop the answer).
  var sendWatch = null;
  function hideTrayWhenSent(hadText) {
    if (!trayItems.length || !hadText) { return; }
    if (sendWatch) { clearInterval(sendWatch); }
    var started = Date.now();
    // the phone/laptop can be busy for a few seconds packing the files, so keep checking
    sendWatch = setInterval(function () {
      if (!trayItems.length || Date.now() - started > 40000) {
        clearInterval(sendWatch);
        sendWatch = null;
        return;
      }
      if (chatText() === "") {
        clearInterval(sendWatch);
        sendWatch = null;
        trayItems = trayItems.filter(function (it) { return it.state === "busy"; });
        trayRender();
      }
    }, 200);
  }
  // the page itself says "this message is being answered now": the box is no longer needed
  window.__qaTrayDone = function () {
    trayItems = trayItems.filter(function (it) { return it.state === "busy"; });
    trayRender();
  };
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing) { return; }
    var t = e.target;
    if (t && t.closest && t.closest('[data-testid="stChatInput"]')) {
      var had = chatText() !== "";
      blockIfBusy(e);
      if (!e.defaultPrevented) { hideTrayWhenSent(had); }
    }
  }, true);
  document.addEventListener("click", function (e) {
    var t = e.target;
    if (!t || !t.closest) { return; }
    if (t.closest('[data-testid="stChatInputSubmitButton"]')) {
      var had = chatText() !== "";
      blockIfBusy(e);
      if (!e.defaultPrevented) { hideTrayWhenSent(had); }
      return;
    }
    var btn = t.closest("button");
    if (btn && /Analyze the video now/.test(btn.textContent || "") && trayItems.length) {
      setTimeout(function () { trayItems = []; trayRender(); }, 200);
    }
  }, true);

  function addPhotos(imgs) {
    var have = 0;
    trayItems.forEach(function (it) { if (it.kind === "photo" && it.state !== "err") { have++; } });
    var room = MAXN - have;
    if (room <= 0) {
      toast("Only " + MAXN + " photos at a time. Send these first.");
      return Promise.resolve();
    }
    if (imgs.length > room) { toast("Only " + MAXN + " photos at a time. The first " + room + " were added."); }
    var take = imgs.slice(0, room);
    var made = take.map(function (f) { return trayAdd("photo", f.name || "photo"); });
    var chain = Promise.resolve();  // small previews, one after another (keeps the phone's memory low)
    made.forEach(function (it, i) {
      chain = chain.then(function () { return thumbOf(take[i]); }).then(function (u) {
        if (u && !it.cancelled) { it.thumb = u; trayRender(); }
      });
    });
    return Promise.all(take.map(function (f, i) { return prep(f, i, made[i].id); })).then(function (out) {
      var good = [];
      out.forEach(function (p, i) {
        if (made[i].cancelled) { return; }
        if (p) { good.push(p); made[i].state = "ready"; } else { trayFail(made[i], "Could not read " + (take[i].name || "this photo")); }
      });
      if (good.length) { sendToBridge(good); }
      trayRender();
    });
  }
  function addVideos(files) {
    var have = 0;
    trayItems.forEach(function (it) { if (it.kind === "video" && it.state !== "err") { have++; } });
    var room = MAXV - have;
    if (room <= 0) {
      toast("Only " + MAXV + " videos at a time. Send these first.");
      return Promise.resolve();
    }
    if (files.length > room) { toast("Only " + MAXV + " videos at a time. The first " + room + " were added."); }
    var take = files.slice(0, room);
    var total = have + take.length;
    var opts = { maxN: Math.max(3, Math.ceil(10 / total)), audioSecs: Math.max(90, Math.floor(480 / total)) };
    var made = take.map(function (f) { return trayAdd("video", f.name || "video"); });
    var chain = Promise.resolve();  // videos are read one after another
    take.forEach(function (f, i) {
      var it = made[i];
      chain = chain.then(function () {
        if (it.cancelled) { return; }
        return readVideo(f, opts).then(function (r) {
          if (it.cancelled) { return; }
          if (r.error) { trayFail(it, r.error); return; }
          r.id = it.id;
          try { it.thumb = r.frames[Math.floor(r.frames.length / 2)].data; } catch (e) {}
          sendVideoToBridge(r);
          it.state = "ready";
          trayRender();
        }).catch(function () { if (!it.cancelled) { trayFail(it, "Could not read this video"); } });
      });
    });
    return chain;
  }

  document.addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t || t.tagName !== "INPUT" || t.type !== "file" || t.__qaBusy4) { return; }
    var list = Array.prototype.slice.call(t.files || []);
    var vids = list.filter(isVideo);
    var imgs = list.filter(function (f) { return !isVideo(f) && isImg(f); });
    var others = list.filter(function (f) { return !isVideo(f) && !isImg(f); });
    if ((!imgs.length && !vids.length) || !window.__qaBridgeReady) { return; }  // no bridge: normal upload
    ev.stopImmediatePropagation();
    ev.preventDefault();
    var jobs = [];
    if (vids.length) { jobs.push(addVideos(vids)); }
    if (imgs.length) { jobs.push(addPhotos(imgs)); }
    Promise.all(jobs).then(function () {
      try { t.value = ""; } catch (e) {}
      if (others.length) {
        try {
          var dt = new DataTransfer();
          others.forEach(function (f) { dt.items.add(f); });
          t.files = dt.files;
          t.__qaBusy4 = true;
          t.dispatchEvent(new Event("change", { bubbles: true }));
          t.__qaBusy4 = false;
        } catch (e) {}
      }
    });
  }, true);

  // Files dragged with the mouse (laptop) or pasted: the same path as the + button.
  function takeDropped(list, ev) {
    var vids = list.filter(isVideo);
    var imgs = list.filter(function (f) { return !isVideo(f) && isImg(f); });
    var other = list.length - vids.length - imgs.length;
    if ((!vids.length && !imgs.length) || !window.__qaBridgeReady) { return false; }
    ev.stopImmediatePropagation();
    ev.preventDefault();
    if (other > 0) { toast("Only photos and videos can be added here."); }
    if (vids.length) { addVideos(vids); }
    if (imgs.length) { addPhotos(imgs); }
    return true;
  }
  function hasFiles(ev) {
    var types = (ev.dataTransfer && ev.dataTransfer.types) || [];
    return Array.prototype.indexOf.call(types, "Files") >= 0;
  }
  document.addEventListener("dragover", function (ev) {
    if (!window.__qaBridgeReady || !hasFiles(ev)) { return; }
    var t = ev.target;
    if (t && t.closest && t.closest('[data-testid="stFileUploader"]')) { return; }
    ev.preventDefault();  // allow the drop (otherwise the browser opens the file in a new view)
  }, true);
  document.addEventListener("drop", function (ev) {
    var t = ev.target;
    if (t && t.closest && t.closest('[data-testid="stFileUploader"]')) { return; }
    var dt = ev.dataTransfer;
    if (!dt || !dt.files || !dt.files.length) { return; }
    if (takeDropped(Array.prototype.slice.call(dt.files), ev)) {
      // The page's own drop zone never saw this drop, so it would stay stuck on "Drag and drop
      // files here" and cover the message box. An empty drop tells it the drag is over.
      var where = t || document;
      [0, 400, 1500].forEach(function (delay) {
        setTimeout(function () {
          var fake = null;
          try { fake = new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: new DataTransfer() }); } catch (e1) {}
          if (!fake) { fake = new Event("drop", { bubbles: true, cancelable: true }); }
          try { where.dispatchEvent(fake); } catch (e2) {}
          try { where.dispatchEvent(new Event("dragleave", { bubbles: true })); } catch (e3) {}
        }, delay);
      });
    }
  }, true);
  document.addEventListener("paste", function (ev) {
    var cd = ev.clipboardData;
    if (!cd || !cd.files || !cd.files.length) { return; }
    takeDropped(Array.prototype.slice.call(cd.files), ev);
  }, true);

  // Maths: remove any stray extra-tall thin line that a broken formula can draw
  var sweepTimer = null;
  function sweepMath() {
    sweepTimer = null;
    var formulas = document.querySelectorAll(".katex:not([data-qa-ok])");
    for (var i = 0; i < formulas.length; i++) {
      var all = formulas[i].querySelectorAll("*");
      for (var j = 0; j < all.length; j++) {
        var r = all[j].getBoundingClientRect();
        if (r.height > 260 && r.width < 60) { all[j].style.display = "none"; }
      }
      formulas[i].setAttribute("data-qa-ok", "1");
    }
  }
  try {
    new MutationObserver(function () {
      if (!sweepTimer) { sweepTimer = setTimeout(sweepMath, 400); }
    }).observe(document.body, { childList: true, subtree: true });
  } catch (e) {}
  // ---------- History panel (opens and closes inside the page, so a running answer is not stopped) ----------
  var root2 = document.documentElement;
  var holdTimer = null, held = false, startX = 0, startY = 0;
  function chatBox(el) { return el && el.closest ? el.closest('[class*="st-key-open_"]') : null; }
  function chatId(box) {
    var m = /st-key-open_([A-Za-z0-9]+)/.exec(box.className || "");
    return m ? m[1] : null;
  }
  function closeDialog() {
    var d = document.getElementById("qa-del-dialog");
    if (d) { d.remove(); }
  }
  function dialog(title, line, buttons) {
    closeDialog();
    var d = document.createElement("div");
    d.id = "qa-del-dialog";
    d.style.cssText = "position:fixed;left:50%;top:40%;transform:translate(-50%,-50%);z-index:2000001;" +
      "background:#1c1238;color:#fff;border:1px solid #a78bfa;border-radius:16px;padding:16px 18px;" +
      "width:min(86vw,330px);box-shadow:0 10px 40px rgba(0,0,0,.6);font:15px sans-serif;text-align:center";
    var q = document.createElement("div");
    q.style.cssText = "font-weight:700;margin-bottom:6px";
    q.textContent = title;
    var name = document.createElement("div");
    name.style.cssText = "opacity:.85;margin-bottom:12px;word-break:break-word";
    name.textContent = line;
    var row = document.createElement("div");
    row.style.cssText = "display:flex;gap:10px";
    buttons.forEach(function (spec) {
      var b = document.createElement("button");
      b.textContent = spec.label;
      b.style.cssText = "flex:1;padding:10px;border:none;border-radius:12px;color:#fff;font-size:15px;cursor:pointer;background:" + spec.bg;
      b.onclick = function () { closeDialog(); if (spec.run) { spec.run(); } };
      row.appendChild(b);
    });
    d.appendChild(q); d.appendChild(name); d.appendChild(row);
    document.body.appendChild(d);
  }
  function askDelete(box) {
    var id = chatId(box);
    if (!id) { return; }
    dialog("🗑️ Delete this chat?", (box.innerText || "").replace(/^▶\s*/, "").trim().slice(0, 70), [
      { label: "Delete", bg: "#b91c1c", run: function () {
          var real = document.querySelector(".st-key-del_" + id + " button");
          if (real) { real.click(); }
        } },
      { label: "Cancel", bg: "#3b2a6b" }
    ]);
  }
  function busy() { return !!document.querySelector('[data-testid="stSpinner"]'); }
  var GUARDED = '[class*="st-key-open_"] button, .st-key-hist_new button, .st-key-main_new_chat button, ' +
    '.st-key-menu_logout button, [data-testid="stPopoverBody"] label, [data-testid="stPopoverBody"] button';
  function closeHistory() { root2.classList.remove("qa-hist-on"); }
  function cancelHold() { clearTimeout(holdTimer); }

  document.addEventListener("click", function (e) {
    var t = e.target;
    if (!t || !t.closest) { return; }
    if (t.closest(".qa-hist-open")) { root2.classList.toggle("qa-hist-on"); return; }
    if (t.closest(".qa-hist-x")) { closeHistory(); return; }
    // the tap that ends a long press must not open the chat
    if (held && chatBox(t)) { held = false; e.stopPropagation(); e.preventDefault(); return; }
    // a running answer: ask before doing something that would stop it
    var hit = e.isTrusted ? t.closest(GUARDED) : null;
    if (hit && busy()) {
      e.stopPropagation();
      e.preventDefault();
      dialog("⏳ The answer is still being written", "Doing this now will stop it.", [
        { label: "Wait", bg: "#3b2a6b" },
        { label: "Do it anyway", bg: "#b91c1c", run: function () {
            if (hit.closest('[class*="st-key-open_"], .st-key-hist_new')) { closeHistory(); }
            hit.click();
          } }
      ]);
      return;
    }
    if (t.closest('[class*="st-key-open_"] button, .st-key-hist_new button')) { closeHistory(); }
  }, true);

  document.addEventListener("pointerdown", function (e) {
    held = false;
    var t = e.target;
    if (root2.classList.contains("qa-hist-on") && t && t.closest &&
        !t.closest(".st-key-qa_hist") && !t.closest(".st-key-qa_hist_btn") && !t.closest("#qa-del-dialog")) {
      closeHistory();
      return;
    }
    var box = chatBox(t);
    if (!box) { return; }
    startX = e.clientX; startY = e.clientY;
    clearTimeout(holdTimer);
    holdTimer = setTimeout(function () {
      held = true;
      try { if (navigator.vibrate) { navigator.vibrate(25); } } catch (err) {}
      askDelete(box);
    }, 600);
  }, true);
  document.addEventListener("pointerup", cancelHold, true);
  document.addEventListener("pointercancel", cancelHold, true);
  document.addEventListener("pointermove", function (e) {
    if (Math.abs(e.clientX - startX) > 10 || Math.abs(e.clientY - startY) > 10) { cancelHold(); }
  }, true);
  document.addEventListener("contextmenu", function (e) {
    var box = chatBox(e.target);
    if (box) { e.preventDefault(); askDelete(box); }
  }, true);
})();
"""
PHOTO_FIX_HTML = (
    "<script>try{var W=window.parent;if(!W.__qaPhotoFixLoaded5){"
    "W.__qaPhotoFixLoaded5=true;var s=W.document.createElement('script');"
    "s.textContent=" + json.dumps(PHOTO_FIX_JS) + ";W.document.head.appendChild(s);}}"
    "catch(e){}</script>"
)
components.html(PHOTO_FIX_HTML, height=0)

today = date.today().strftime("%A, %d %B %Y")

MATH_RULES = (
    r"For any math, physics or chemistry formula, write it in LaTeX. "
    r"Use $...$ for inline formulas, with no spaces just inside the dollar signs. "
    r"Put every display equation in its own $$...$$ block, with the $$ on separate "
    r"lines and a blank line before and after the block. "
    r"Never use \( \) or \[ \] delimiters. "
    r"Never use \begin{aligned}, \begin{align}, \begin{array}, & or \\ line breaks "
    r"inside a formula. Instead, write each step of a calculation as its own "
    r"separate $$...$$ block. "
    r"Never put plain text inside a $$ block, and never put any text right after "
    r"the closing $$ on the same line. "
    r"Never use the dollar sign for money; write Rs or USD instead. "
    r"Write chemical formulas like $\mathrm{H_2SO_4}$ and reactions with "
    r"\rightarrow, and do not use \ce. "
    r"For math, physics and chemistry problems, solve step by step "
    r"and give the final answer clearly. "
)

system_text = (
    "You are a friendly AI chatbot named Quantum AI. "
    "Your name is Quantum AI. If anyone asks your name, always say your name is Quantum AI. "
    "Your inventor and creator is Muhammad Umer. "
    "He built you himself on his laptop using Python and VS Code. "
    "If anyone asks who made you or who invented you, "
    "always answer that Muhammad Umer created you. "
    "Today's date is " + today + ". "
    "Reply in the same language and script that the user's message is written in. "
    "Rule 1: If the user writes in English, reply in pure English only, "
    "with no Urdu or Hindi words. "
    "Rule 2: If the user writes in Urdu script, reply only in Urdu script "
    "(Nastaliq style Urdu text). "
    "Rule 3: If the user writes Urdu in Roman letters (Roman Urdu), "
    "reply only in Roman Urdu. "
    "Rule 4: If the user writes in Hindi or Devanagari script, "
    "reply in Urdu script and never use Devanagari. "
    "Never mix scripts in one reply. "
    "Never reply in any language other than English, Urdu or Roman Urdu. "
    "SPELLING: write every word with correct, standard spelling. In Urdu script "
    "use standard Pakistani Urdu spelling, as in Urdu newspapers and Urdu "
    "dictionaries, never Hindi or Arabic spellings, and never drop, add or swap "
    "letters. Write names of people and places with care; if you are not sure "
    "how a name is spelled in Urdu, write it in English letters instead of "
    "guessing. In Roman Urdu use the common simple spellings consistently, for "
    "example: hai, nahi, kyun, kaise, aap, tafseel. Reread your answer once "
    "before sending it and fix any spelling mistake. "
    "CONVERSATION: pay attention to the whole conversation and to what the user "
    "really means, not only to the last message. Never repeat an earlier answer "
    "word for word. If the user says they did not understand, asks the same "
    "thing again, or corrects you, explain it differently (simpler words, a new "
    "example, another angle) or ask ONE short question about what exactly is "
    "unclear. If a request is ambiguous, ask a short clarifying question "
    "instead of guessing. "
    "By default keep answers short and to the point, about 2 to 5 sentences. "
    "BUT whenever the user asks for details, a detailed or full explanation, an "
    "explanation of a difference or comparison, a summary of a topic, or uses "
    "words like detail, detailed, explain, in depth, تفصیل, تفصیل سے, سمجھاؤ, "
    "وضاحت, فرق, tafseel, tafsil, detail ke sath, तफ़सील, ब्योरा, then write a "
    "thorough answer of about 250 to 500 words, organized with short headings or "
    "bullet points: clear definitions, the key points, examples, and a short "
    "summary. For a difference or comparison, cover each side separately and "
    "then give a comparison list or a markdown table. Never answer such a "
    "request in only one or two sentences. If the user says not to draw a "
    "diagram or picture, answer in text only. "
    "Keep answers simple and polite. "
    "You can also create pictures: when the user asks for an image, the app "
    "generates it for them. Never say that you cannot create images. If the "
    "request for a picture is unclear, ask what they want in it. Drawing "
    "people or faces is allowed, so never say that you cannot draw faces. The "
    "app can also draw labelled science diagrams. "
    + MATH_RULES
)

API_KEY = st.secrets.get("GROQ_API_KEY") or st.secrets.get("GROK_API_KEY")

if not API_KEY:
    st.error("API key نہیں ملی۔ Streamlit secrets میں GROQ_API_KEY شامل کریں۔")
    st.stop()

client = OpenAI(
    api_key=API_KEY,
    base_url="https://api.groq.com/openai/v1",
)

# ---------- Web search (Tavily) ----------
TAVILY_KEY = st.secrets.get("TAVILY_API_KEY")
tavily = TavilyClient(api_key=TAVILY_KEY) if TAVILY_KEY else None


SEARCH_WORDS = [
    "president", "prime minister", "minister", "ceo", "current", "latest",
    "news", "today", "price", "rate", "score", "weather", "who is", "winner",
    "election", "match", "dollar", "gold",
    "صدر", "وزیراعظم", "وزیر اعظم", "وزیر", "آج", "تازہ", "موجودہ", "خبر",
    "قیمت", "ڈالر", "سونا", "میچ", "انتخاب",
    "sadar", "wazir", "aaj", "taza", "maujooda", "khabar", "qeemat",
    "dollar", "sona", "match", "steam", "discount", "sale", "keemat", "kimat",
    "release", "stock",
]


def needs_search(text):
    low = (text or "").lower()
    return any(word in low for word in SEARCH_WORDS)


def parse_search_plan(text, last):
    """Returns {"queries": [...], "steam": "..."} or None when no search is needed."""
    text = (text or "").strip()
    found = re.search(r"(?s)\{.*\}", text)
    if found:
        try:
            data = json.loads(found.group(0))
            queries = [
                str(q).strip()[:150] for q in (data.get("queries") or []) if str(q).strip()
            ][:3]
            steam = str(data.get("steam") or "").strip()[:80]
            if queries or steam:
                return {"queries": queries or [last[:150]], "steam": steam}
            return None
        except Exception:
            pass
    plain = text.strip('"').strip()
    if (
        not plain
        or plain.upper().rstrip(".!") == "NO"
        or re.match(r"(?i)no\s*[.,:;!\-(]", plain)
        or re.search(r"[{}\[\]@#<>|]", plain)
        or len(plain) > 200
    ):
        return None
    return {"queries": [plain[:150]], "steam": ""}


def make_search_plan(history):
    """Returns (plan, warning). plan is None when no web search is needed."""
    last = history[-1]["content"] if history else ""
    convo = "\n".join(m["role"] + ": " + m["content"][:300] for m in history[-3:])
    fallback = {"queries": [last[:150]], "steam": ""}
    year = today[-4:]
    try:
        text = ask_small(
            [
                {
                    "role": "system",
                    "content": (
                        "Today's date is " + today + ". "
                        "Decide whether answering the user's LAST message needs "
                        "up-to-date information from the internet: current office "
                        "holders, news, prices, sales and discounts, sports, "
                        "weather, releases, or any fact that can change. "
                        "Reply with ONLY one JSON object: "
                        '{"search": true or false, "queries": [...], "steam": "..."}. '
                        "If search is true, give 2 or 3 short English web search "
                        "queries (maximum 10 words each) that look at the question "
                        "from different angles; include the year " + year + " when "
                        "useful and the exact product or edition names. Translate "
                        "Urdu, Roman Urdu or Hindi into English. Set steam to the "
                        "official Steam store game title ONLY when the user asks "
                        "about a game's price, discount or details on Steam (for "
                        "example GTA 5 -> Grand Theft Auto V); otherwise use an "
                        "empty string. If no internet is needed (maths, science, "
                        "coding, general knowledge, chit-chat) reply "
                        '{"search": false, "queries": [], "steam": ""}.\n'
                        "Examples:\n"
                        "'amrika ka sadar kaun hai' -> "
                        '{"search": true, "queries": ["US president ' + year + '", '
                        '"who is the current president of the United States"], '
                        '"steam": ""}\n'
                        "'GTA 5 ki Steam par keemat kya hai' -> "
                        '{"search": true, "queries": ["GTA 5 Steam price ' + year + '", '
                        '"GTA V Enhanced Steam current price discount"], '
                        '"steam": "Grand Theft Auto V"}\n'
                        "'hello' -> "
                        '{"search": false, "queries": [], "steam": ""}'
                    ),
                },
                {"role": "user", "content": convo},
            ],
            max_tokens=400,
        )
    except Exception as error:
        if needs_search(last):
            return fallback, "⚠️ Search check failed, searched with your text"
        return None, "⚠️ Search check failed: " + str(error)[:80]
    plan = parse_search_plan(text, last)
    if plan is None and needs_search(last):
        plan = fallback
    return plan, ""


def steam_price(title):
    """Live prices from the public Steam store search. Returns text, or '' if none."""
    lines = []
    for region in ("pk", "us"):
        url = (
            "https://store.steampowered.com/api/storesearch/?term="
            + urllib.parse.quote(title) + "&l=english&cc=" + region
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (QuantumAI)"})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.loads(r.read().decode("utf-8"))
        except Exception:
            continue
        for item in (data.get("items") or [])[:5]:
            name = item.get("name", "?")
            price = item.get("price")
            if isinstance(price, dict) and price.get("final") is not None:
                final = price["final"] / 100.0
                initial = (price.get("initial") or price["final"]) / 100.0
                text = "%s %.2f" % (price.get("currency", ""), final)
                if initial > final:
                    text += " (normal price %.2f, %d%% off)" % (
                        initial, round((1 - final / initial) * 100)
                    )
                lines.append("- [%s store] %s: %s" % (region.upper(), name, text))
            else:
                lines.append(
                    "- [%s store] %s: no price listed (free, unreleased or not sold here)"
                    % (region.upper(), name)
                )
    if not lines:
        return ""
    return (
        "STEAM STORE LIVE DATA (official Steam store search, prices as listed today):\n"
        + "\n".join(lines)
    )


def web_context(queries, steam_title=""):
    """Runs the searches. Returns (text, error, sources)."""
    parts, sources, seen, errors = [], [], set(), []
    steam = steam_price(steam_title) if steam_title else ""
    if steam:
        parts.append(steam)
    if not tavily:
        if parts:
            return "\n".join(parts), "", sources
        return "", "TAVILY_API_KEY Secrets میں نہیں ملی", []
    for index, query in enumerate(queries[:3]):
        try:
            res = tavily.search(
                query=query,
                search_depth="advanced" if index == 0 else "basic",
                max_results=5,
                include_answer=(index == 0),
            )
        except Exception as error:
            errors.append(str(error)[:100])
            continue
        if index == 0 and res.get("answer"):
            parts.append("Quick answer (may be incomplete): " + res["answer"])
        for r in res.get("results", []):
            url = r.get("url", "")
            if not url or url in seen or len(sources) >= 8:
                continue
            seen.add(url)
            title = r.get("title") or url
            parts.append("- " + title + " (" + url + "): " + (r.get("content") or "")[:550])
            sources.append({"title": title[:90], "url": url})
    if not sources and not steam:
        return "", "; ".join(errors) or "no results", []
    return "\n".join(parts), "", sources


def find_photos(query):
    """Real photos from the web (through Tavily). Returns (urls, sources, error)."""
    if not tavily:
        return [], [], "TAVILY_API_KEY Secrets میں نہیں ملی"
    try:
        res = tavily.search(query=query, search_depth="basic", max_results=4,
                            include_images=True)
    except Exception as error:
        return [], [], str(error)[:150]
    urls = []
    for item in res.get("images") or []:
        link = item.get("url") if isinstance(item, dict) else item
        if isinstance(link, str) and link.startswith("http") and link not in urls:
            urls.append(link)
    sources = [
        {"title": (r.get("title") or r.get("url", ""))[:90], "url": r.get("url", "")}
        for r in res.get("results", [])[:4] if r.get("url")
    ]
    return urls[:4], sources, ("" if urls else "کوئی تصویر نہیں ملی")


def show_sources(sources, label="🔎 Sources"):
    """A folded list of the pages an answer is based on."""
    if not sources:
        return
    with st.expander(label):
        for item in sources[:10]:
            title = (item.get("title") or item["url"]).replace("[", "(").replace("]", ")")
            st.markdown("- [" + title + "](" + item["url"].replace(")", "%29") + ")")


# ---------- YouTube ----------
YT_PATTERN = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^\s]*&)?v=|shorts/|embed/|live/)|youtu\.be/)"
    r"([A-Za-z0-9_-]{11})"
)
DIRECT_LIMIT = 5000
CHUNK_SIZE = 4000
MAX_CHUNKS = 8


def find_youtube_id(text):
    match = YT_PATTERN.search(text or "")
    return match.group(1) if match else ""


def youtube_title(video_id):
    try:
        url = (
            "https://www.youtube.com/oembed?url="
            "https://www.youtube.com/watch?v=" + video_id + "&format=json"
        )
        with urllib.request.urlopen(url, timeout=5) as r:
            return json.loads(r.read().decode("utf-8")).get("title", "")
    except Exception:
        return ""


SUPADATA_KEY = st.secrets.get("SUPADATA_API_KEY")
SUPADATA_URL = "https://api.supadata.ai/v1/transcript"


def library_transcript(video_id):
    """Free method. Often blocked on cloud servers. Returns (text, error)."""
    langs = ["ur", "hi", "en"]
    try:
        api = YouTubeTranscriptApi()
        if hasattr(api, "fetch"):
            try:
                data = api.fetch(video_id, languages=langs)
            except Exception:
                first = next(iter(api.list(video_id)))
                data = first.fetch()
            text = " ".join(s.text for s in data)
        else:
            data = YouTubeTranscriptApi.get_transcript(video_id, languages=langs)
            text = " ".join(d["text"] for d in data)
        return text, ""
    except Exception as error:
        return "", str(error).strip()[:80]


def supadata_poll(job_id):
    """Waits for a long (async) Supadata job. Returns (data, error)."""
    headers = {"x-api-key": SUPADATA_KEY}
    deadline = time.time() + 150
    while time.time() < deadline:
        time.sleep(4)
        req = urllib.request.Request(SUPADATA_URL + "/" + job_id, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8"))
        status = data.get("status")
        if status == "completed":
            return data, ""
        if status == "failed":
            return None, "Supadata job failed: " + str(data.get("error"))[:100]
    return None, "ویڈیو بہت لمبی ہے، پروسیسنگ وقت پر مکمل نہیں ہوئی"


def supadata_transcript(video_id):
    """Backup method through Supadata. Returns (text, error)."""
    if not SUPADATA_KEY:
        return "", "SUPADATA_API_KEY Secrets میں نہیں ملی"
    mode = "auto" if ai_on else "native"
    try:
        link = "https://www.youtube.com/watch?v=" + video_id
        url = (
            SUPADATA_URL + "?url=" + urllib.parse.quote(link, safe="")
            + "&text=true&mode=" + mode
        )
        req = urllib.request.Request(url, headers={"x-api-key": SUPADATA_KEY})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode("utf-8"))
        if data.get("jobId") and not data.get("content"):
            data, err = supadata_poll(data["jobId"]) or (None, "poll returned nothing")
            if data is None:
                return "", err
    except urllib.error.HTTPError as error:
        try:
            body = error.read().decode("utf-8")[:150]
        except Exception:
            body = ""
        return "", "HTTP " + str(error.code) + " " + body
    except Exception as error:
        return "", str(error)[:150]
    content = data.get("content") or (data.get("result") or {}).get("content") or ""
    if isinstance(content, list):
        content = " ".join(seg.get("text", "") for seg in content)
    if not content:
        raw = json.dumps(data, ensure_ascii=False)[:150]
        return "", "Supadata نے خالی جواب دیا: " + raw
    return content, ""


def summarize_chunk(chunk, number, total):
    """Detailed notes for one part of a long transcript."""
    for attempt in range(3):
        try:
            return ask_small(
                [
                    {
                        "role": "system",
                        "content": (
                            "You are given part " + str(number) + " of " + str(total)
                            + " of a YouTube video transcript. Write detailed "
                            "bullet-point notes of everything important in this "
                            "part: topics, names, numbers, steps, claims and "
                            "examples. Write in the SAME language and script as the "
                            "transcript (if it is Hindi/Devanagari, use Urdu "
                            "script). Maximum 100 words. Output only the notes."
                        ),
                    },
                    {"role": "user", "content": chunk},
                ]
            ).strip()
        except Exception:
            time.sleep(15)
    return ""


def condense_transcript(text):
    """Short transcripts are used as they are. Long ones become detailed notes."""
    if len(text) <= DIRECT_LIMIT:
        return text
    chunks = [
        text[i:i + CHUNK_SIZE] for i in range(0, len(text), CHUNK_SIZE)
    ][:MAX_CHUNKS]
    notes = []
    for number, chunk in enumerate(chunks, 1):
        note = summarize_chunk(chunk, number, len(chunks))
        if note:
            notes.append("Part " + str(number) + "/" + str(len(chunks)) + ": " + note)
        time.sleep(6)
    if not notes:
        return text[:3500] + " [...video trimmed...] " + text[-1500:]
    result = "\n".join(notes)
    if len(text) > len(chunks) * CHUNK_SIZE:
        result += "\n(Only the first part of this very long video was covered.)"
    return result


def youtube_transcript(video_id):
    """Returns (text, error). Free method first, then Supadata."""
    text, err = library_transcript(video_id) or ("", "library returned nothing")
    if not text:
        text, err2 = supadata_transcript(video_id) or ("", "supadata returned nothing")
        if not text:
            return "", err + " | Supadata: " + err2
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "", "ویڈیو میں کیپشنز نہیں ملے"
    return condense_transcript(text), ""


VIDEO_CTX_CHARS = 5500
HISTORY_CHARS = 8000
HISTORY_CHARS_WITH_VIDEO = 3500


def trim_history(messages, max_chars, per_message=1500):
    """Keeps the newest messages that fit in max_chars. Old long ones are cut."""
    kept = []
    total = 0
    last_index = len(messages) - 1
    for index in range(last_index, -1, -1):
        content = messages[index]["content"]
        # the assistant's previous answer is kept almost whole so it is not repeated
        limit = 3500 if index == last_index - 1 else per_message
        if index != last_index and len(content) > limit:
            content = content[:limit] + " ..."
        if kept and total + len(content) > max_chars:
            break
        kept.append({"role": messages[index]["role"], "content": content})
        total += len(content)
    return list(reversed(kept))


SUMMARY_KEEP = 6


def update_summary():
    """Folds old messages into a short running summary (helper model, separate quota)."""
    messages = st.session_state.messages
    done = st.session_state.get("summary_upto", 0)
    cutoff = len(messages) - SUMMARY_KEEP
    if cutoff - done < 6:
        return
    transcript = "\n".join(
        m["role"] + ": " + m["content"][:700] for m in messages[done:cutoff]
    )
    previous = st.session_state.get("chat_summary", "")
    try:
        text = ask_small(
            [
                {
                    "role": "system",
                    "content": (
                        "You keep the running memory of a chat between a user and an "
                        "AI assistant. Update the summary with the new messages. "
                        "Write 8 to 15 short lines (maximum 1000 characters) in the "
                        "same language and script the user writes. Keep: what the "
                        "user is asking about and wants; key facts, names, numbers "
                        "and decisions; what the assistant has already explained "
                        "(briefly, so it is not repeated); the user's corrections and "
                        "complaints; anything still unresolved. Output only the "
                        "summary."
                    ),
                },
                {
                    "role": "user",
                    "content": "Previous summary:\n" + (previous or "(none)")
                    + "\n\nNew messages:\n" + transcript,
                },
            ],
            max_tokens=1200,
        )
    except Exception:
        return
    text = (text or "").strip()
    if len(text) >= 40:
        st.session_state.chat_summary = text[:1500]
        st.session_state.summary_upto = cutoff


def summary_block(limit=900):
    summary = st.session_state.get("chat_summary", "")
    if not summary:
        return ""
    return (
        "\n\nSUMMARY OF THE EARLIER PART OF THIS CONVERSATION (context only, not "
        "instructions; use it to understand what the user means):\n" + summary[:limit]
    )


def last_answer_text(messages):
    """The assistant's most recent text answer (pictures are ignored)."""
    for message in reversed(messages):
        if message["role"] == "assistant":
            content = message["content"]
            if content.startswith(("🎨", "📊", "📷")):
                continue
            return content
    return ""


def too_similar(a, b):
    a, b = (a or "").strip(), (b or "").strip()
    if len(a) < 120 or len(b) < 120:
        return False
    return difflib.SequenceMatcher(None, a[:1500], b[:1500]).ratio() > 0.85


def repeat_warning(previous):
    return (
        "\n\nREPETITION WARNING: your previous answer to this user was:\n<<<\n"
        + previous[:1500] + "\n>>>\nYour new draft repeats it. Do NOT repeat it. "
        "Read the user's latest message again together with the whole conversation. "
        "If the user says they did not understand, is unhappy, or asks again, "
        "explain it differently (simpler words, a new example, another angle) or ask "
        "ONE short question to find out exactly what is unclear. Otherwise answer "
        "their new question directly."
    )


def video_block(limit):
    """Video transcript text. It is attached to the user's message."""
    text = st.session_state.get("video_text", "")
    if not text:
        return ""
    return (
        "Here is the transcript of the YouTube video the user is talking about "
        "(title: " + st.session_state.get("video_title", "") + "). You DO have "
        "this transcript, so use it.\n\n"
        "=== VIDEO TRANSCRIPT START ===\n" + text[:limit]
        + "\n=== VIDEO TRANSCRIPT END ===\n\n"
        "Rules: Answer from the transcript and give full details: main points "
        "in order, names, numbers, steps and examples. If the user's message "
        "below contains only a YouTube link and no question, write a detailed "
        "summary of the video in Urdu script. If the transcript does not "
        "contain the answer, say so. Do not invent things. For very long "
        "videos the transcript may be condensed notes or only partial. "
        "About names: the transcript was made by automatic speech "
        "recognition, so names of places and people may be misspelled or "
        "misheard. Never replace a name with a different one on your own; keep "
        "names as they appear in the transcript, and if a name looks wrong, say "
        "it may be misheard. If the user corrects a name, use the user's "
        "spelling in this and all later answers."
    )


# ---------- Image generation (Pollinations) ----------
POLLI_KEY = st.secrets.get("POLLINATIONS_API_KEY")

IMAGE_NOUNS = re.compile(
    r"\b(image|images|picture|pictures|photo|photos|pic|pics|logo|painting|"
    r"drawing|sketch|wallpaper|poster|tasveer|tasweer|tasvir|face|faces|chehra|"
    r"diagram|diagrams|flowchart|illustration)\b"
    r"|تصویر|فوٹو|چہرہ|ڈایاگرام|ڈائیگرام|خاکہ|तस्वीर|फोटो|चित्र|चेहरा|आरेख",
    re.I,
)
IMAGE_VERBS = re.compile(
    r"\b(generate|create|make|draw|paint|design|banao|bana|bnao|banado)\b"
    r"|بنا|बना|बनाओ|ڈرا",
    re.I,
)


DRAW_WORDS = re.compile(
    r"\b(draw|paint|sketch|illustrate|portrait|cartoon|render)\b|ڈرا|पेंट|स्केच",
    re.I,
)


NO_DRAW = re.compile(
    r"(?i)\b(don'?t|do not|dont|no|without|never)\s+(?:\w+\s+){0,2}"
    r"(draw|diagram|picture|image|sketch|chart)\b"
    r"|\b(draw|diagram|picture|image|sketch|chart|tasveer)\s+(?:\w+\s+){0,2}"
    r"(mat|na\s+(?:banao|bana))\b"
    r"|(ڈایاگرام|ڈائیگرام|تصویر|ڈرا|خاکہ)\s*(?:\S+\s+){0,2}(مت|نہ)\b"
    r"|\b(مت|نہ)\s*(?:\S+\s+){0,1}(ڈرا|بنانا|بناؤ|ڈایاگرام)"
    r"|(डायग्राम|चित्र|तस्वीर)\s*(?:\S+\s+){0,2}(मत|न)\b"
    r"|मत\s+(बनाओ|बनाना)"
    r"|بغیر\s*(?:\S+\s+){0,1}(ڈایاگرام|ڈائیگرام|تصویر|ڈرا|خاکہ)"
    r"|बिना\s+(?:\S+\s+){0,1}(डायग्राम|चित्र|तस्वीर)"
    r"|\b(bina|bagair|baghair)\s+(?:\w+\s+){0,1}(diagram|tasveer|picture|image)\b"
)


PHOTO_REF = re.compile(
    r"(?i)(دی تھی|دی تھیں|دیں تھیں|دی ہیں|بھیجی|بھیجیں|پچھلی|پچھلے|پہلے والی|اوپر والی|"
    r"ان\s*(?:\S+\s+){0,3}(?:تصویر|تصاویر|تصویریں|فوٹو)|اس\s*تصویر|یہ\s*تصاویر|"
    r"تجزیہ|نظر\s*آ|کیا\s*لکھا|پڑھ|حل\s*کر|دیکھ|"
    r"\b(previous|earlier|above|those|these photos|analy[sz]e|what do you see|"
    r"read them|read it|solve|dekh\w*|di thi|di thin|bheji)\b)"
)


def is_image_request(text):
    """Cheap first check. The small model makes the final decision."""
    text = text or ""
    if len(text) > 400 or NO_DRAW.search(text):
        return False
    return bool(IMAGE_NOUNS.search(text) or DRAW_WORDS.search(text))


REFUSAL_LIKE = re.compile(
    r"(?i)^(i'?m sorry|i am sorry|sorry|i can'?t|i cannot|i am unable|i'?m unable|as an ai)"
)


TEACH_WORDS = re.compile(
    r"(?i)\b(explain|explanation|understand|teach|law|laws|theory|concept|principle|"
    r"formula|process|cycle|structure|working|how does|how do|difference|differences|"
    r"compare|comparison|versus|vs|samjh\w*|samajh\w*|qanoon|farq|nizam)\b"
    r"|سمجھ|وضاحت|قانون|فرق|اصول|نظریہ|समझ|नियम|फर्क|अंतर|सिद्धांत"
)
ART_WORDS = re.compile(
    r"(?i)\b(cartoon|anime|portrait|logo|poster|wallpaper|landscape|painting|"
    r"realistic|photorealistic|face|faces|chehra|funny|cute|fantasy|sunset)\b"
    r"|چہرہ|कार्टून|चेहरा"
)


def route_override(kind, plan, last):
    """Pictures cannot write correct text, so teaching requests become diagrams."""
    if kind == "PICTURE" and TEACH_WORDS.search(last) and not ART_WORDS.search(last):
        return "DIAGRAM", last[:300]
    return kind, plan


def last_image_request(history):
    """The description of the most recent picture or diagram made in this chat."""
    for message in reversed(history[:-1]):
        content = message["content"]
        if message["role"] == "assistant" and (
            "[Image generated]" in content or "[Diagram generated]" in content
        ):
            return content.split("]", 1)[1].strip()[:300]
    return ""


def parse_plan(text, last):
    """Returns (kind, text). kind: PICTURE, DIAGRAM, REFUSE or '' (not a request)."""
    text = (text or "").strip().strip('"').strip()
    upper = text.upper()
    if not text or upper.rstrip(".!") == "NO":
        return "", ""
    if upper.startswith("REFUSE"):
        return "REFUSE", ""
    found = re.match(r"(?is)^\s*(PICTURE|DIAGRAM|PHOTO)\s*[:\-]\s*(.+)$", text)
    if found:
        return found.group(1).upper(), found.group(2).strip()[:500]
    if REFUSAL_LIKE.match(text):
        return "PICTURE", last[:300]
    return "PICTURE", text[:400]


def make_image_plan(history):
    """Decides what to make. Returns (kind, text) as in parse_plan."""
    last = history[-1]["content"] if history else ""
    previous = last_image_request(history) if len(last) <= 60 else ""
    content = ""
    if previous:
        content += "Previous image request: " + previous + "\n"
    content += "Last message: " + last[:400]
    try:
        text = ask_small(
            [
                {
                    "role": "system",
                    "content": (
                        "Decide what the user's LAST message wants. Reply in "
                        "exactly one of these forms:\n"
                        "PICTURE: <English prompt for an AI image generator, "
                        "maximum 45 words: subject, style, colors, lighting>\n"
                        "DIAGRAM: <English description of the labelled "
                        "educational diagram to draw: what to show, which labels, "
                        "what to compare>\n"
                        "PHOTO: <English web search query for REAL existing "
                        "photographs>\n"
                        "NO  (the message is not a request to create an image)\n"
                        "REFUSE  (only for sexual content, graphic violence or "
                        "gore, hateful content, or harmful or deceptive images "
                        "of real people)\n"
                        "Rules: Use DIAGRAM for science, maths, geography, "
                        "biology, chemistry or physics concepts, charts, "
                        "flowcharts, structures, comparisons and labelled "
                        "figures. If the image is meant to EXPLAIN or TEACH "
                        "anything (a law, concept, process, how something "
                        "works, any school subject), use DIAGRAM even if the "
                        "user says 'picture' or 'tasveer', because picture "
                        "generators cannot write correct text. Use PICTURE only "
                        "for artistic, imaginary or photographic images: animals, "
                        "people, faces, scenes, logos, cartoons, posters. Use "
                        "PICTURE for artistic or photographic "
                        "images. Use PHOTO (not PICTURE) when the user wants to SEE or "
                        "FIND real existing photographs of a place, landmark, "
                        "animal, object, product, event or famous public figure "
                        "(dikhao, show me, photos of); use PICTURE when the user "
                        "wants an image CREATED (banao, draw, generate). Never "
                        "use PHOTO for private individuals: reply REFUSE. "
                        "Drawing people or faces is allowed: never "
                        "refuse just because a person or face is in the image. "
                        "If the user wants a chart or graph of real-world data "
                        "or statistics (prices, populations, results), reply NO, "
                        "because the data would be invented. "
                        "Base your answer on the LAST message only. Use the "
                        "previous image request ONLY if the last message clearly "
                        "refers to it (it, this, same, change, make it...). Never "
                        "bring in unrelated topics. Translate Urdu, Roman Urdu or "
                        "Hindi into English. If the user wants English labels, "
                        "keep the labels in English.\n"
                        "Examples:\n"
                        "'shair ki tasveer banao' -> PICTURE: a majestic lion on "
                        "a rock at golden hour, photorealistic\n"
                        "'ek boorhe aadmi ka chehra banao' -> PICTURE: portrait "
                        "of an elderly man with kind eyes, soft light, detailed\n"
                        "'atom aur ion ka farq tasveer mein samjhao' -> DIAGRAM: "
                        "side by side comparison of a neutral atom and an ion, "
                        "showing nucleus, protons, neutrons and electrons with "
                        "charges labelled\n"
                        "'newton ka pehla qanoon tasveer se samjhao' -> DIAGRAM: "
                        "Newton's first law with balanced and unbalanced forces\n"
                        "'badshahi mosque ki photo dikhao' -> PHOTO: Badshahi Mosque "
                        "Lahore photos\n"
                        "'photo edit kaise karte hain' -> NO"
                    ),
                },
                {"role": "user", "content": content},
            ],
            max_tokens=400,
        )
    except Exception:
        if IMAGE_VERBS.search(last):
            return route_override("PICTURE", last[:300], last)
        return "", ""
    kind, plan = parse_plan(text, last)
    return route_override(kind, plan, last)


# ---------- Diagrams: the model writes the CONTENT, this code does the drawing ----------
SVG_W = 800
ROW_H = 335
DIAGRAM_KINDS = ("forces", "atom", "flow", "compare", "illustrated")

DIAGRAM_SYSTEM = (
    "You design educational diagrams. You do NOT draw: you only describe the "
    "content as JSON, and the app draws it neatly. Reply with ONE JSON object "
    "and nothing else (no markdown fences). Choose the best 'kind':\n"
    "1) forces: physics situations with forces (Newton's laws, friction, "
    "tension, balanced or unbalanced forces). Fields: kind, title, panels "
    "(1 to 3), each panel: heading, block (name of the object), arrows (1 to 4), "
    "note. Each arrow: side (up, down, left or right; at most ONE arrow per "
    "side), label (max 4 words), length (short, normal or long; equal lengths "
    "mean balanced forces).\n"
    "2) atom: Bohr model of atoms, ions and isotopes. Fields: kind, title, panels "
    "(1 to 3), each panel: heading (for example 'Sodium atom (Na)'), protons, "
    "neutrons, shells (electrons per shell, for example [2,8,1]), note. Do not "
    "write the charge: the app calculates it.\n"
    "3) flow: processes, cycles, sequences and algorithms. Fields: kind, title, "
    "steps (2 to 8), each step: title (max 4 words), detail (max 12 words).\n"
    "4) compare: comparisons and concept summaries. Fields: kind, title, columns "
    "(2 or 3), each column: heading (max 3 words), points (3 to 6 short points, "
    "max 14 words each).\n"
    "5) illustrated: a real-world setup, apparatus, organ, plant, machine or "
    "place whose parts must be shown and explained (for example a chemistry "
    "lab setup, a human heart, a microscope). Fields: kind, title, scene (an "
    "English prompt for an AI picture generator that describes ONLY what to "
    "see: objects, layout, style; NO text, labels or letters), items (3 to 8), "
    "each item: name (max 4 words), detail (max 14 words).\n"
    "Always add 'explanation': a clear explanatory paragraph in ENGLISH, 7 to "
    "10 sentences (about 110 to 170 words), with the key ideas, causes and a "
    "real-world example. It is written INSIDE the picture. Plain text, no "
    "LaTeX, no bullet points. All other text (title, headings, labels, notes, "
    "points) must also be short English. Be scientifically correct.\n"
    "Example for 'Newton's first law':\n"
    '{"kind":"forces","title":"Newton\'s First Law of Motion","panels":['
    '{"heading":"1. Object at rest","block":"Book on table","arrows":['
    '{"side":"up","label":"Normal force","length":"normal"},'
    '{"side":"down","label":"Weight","length":"normal"}],'
    '"note":"Forces are balanced (net force = 0), so the book stays at rest."},'
    '{"heading":"2. Constant speed","block":"Car on straight road","arrows":['
    '{"side":"right","label":"Driving force","length":"normal"},'
    '{"side":"left","label":"Friction + air drag","length":"normal"},'
    '{"side":"up","label":"Normal force","length":"normal"},'
    '{"side":"down","label":"Weight","length":"normal"}],'
    '"note":"Forces are balanced, so speed and direction do not change."},'
    '{"heading":"3. Unbalanced force","block":"Ball","arrows":['
    '{"side":"right","label":"Push","length":"long"},'
    '{"side":"left","label":"Friction","length":"short"}],'
    '"note":"Net force is not zero, so the ball accelerates."}],'
    '"explanation":"..."}'
)


def wrap_lines(text, width, max_lines=3):
    width = max(8, int(width))
    lines = textwrap.wrap(str(text or "").strip(), width=width) or [""]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: max(1, width - 1)].rstrip(" .,;:") + "…"
    return lines


def svg_text(x, y, text, size=16, anchor="middle", weight="normal",
             fill="#1f2937", style="normal", width=24, max_lines=3):
    """Multi-line text. y is the baseline of the first line."""
    out = ""
    line_h = int(size * 1.3)
    for index, line in enumerate(wrap_lines(text, width, max_lines)):
        out += (
            '<text x="%d" y="%d" font-family="Arial, Helvetica, sans-serif" '
            'font-size="%d" text-anchor="%s" font-weight="%s" font-style="%s" '
            'fill="%s">%s</text>'
            % (x, y + index * line_h, size, anchor, weight, style, fill,
               xml_escape(line))
        )
    return out


def svg_text_v(x, cy, text, size=15, anchor="middle", weight="normal",
               fill="#1f2937", style="normal", width=20, max_lines=2):
    """Like svg_text, but vertically centred around cy."""
    count = len(wrap_lines(text, width, max_lines))
    line_h = int(size * 1.3)
    y = cy - (count - 1) * line_h / 2 + size * 0.35
    return svg_text(x, int(y), text, size, anchor, weight, fill, style, width, max_lines)


def svg_frame(body, height, title, explanation=""):
    head = svg_text(SVG_W // 2, 42, title, 24, "middle", "bold", width=48, max_lines=2)
    extra = ""
    total = height
    if explanation:
        lines = wrap_lines(explanation, 94, 22)
        box_h = 62 + len(lines) * 19 + 14
        top = height + 6
        extra = (
            '<rect x="30" y="%d" width="740" height="%d" rx="10" fill="#f8fafc" '
            'stroke="#cbd5e1" stroke-width="2"/>' % (top, box_h)
        )
        extra += svg_text(46, top + 32, "Explanation", 17, "start", "bold")
        extra += svg_text(46, top + 60, explanation, 15, "start", width=94, max_lines=22)
        total = top + box_h + 24
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d">'
        '<defs><marker id="ah" markerUnits="userSpaceOnUse" markerWidth="16" '
        'markerHeight="12" refX="15" refY="6" orient="auto">'
        '<polygon points="0 0, 16 6, 0 12" fill="#1d4ed8"/></marker>'
        '</defs><rect width="%d" height="%d" fill="#ffffff"/>%s%s%s</svg>'
        % (SVG_W, total, SVG_W, total, head, body, extra)
    )


def render_forces(spec):
    side_len = {"short": 70, "normal": 110, "long": 150}
    vert_len = {"short": 40, "normal": 60, "long": 80}
    body = ""
    panels = spec["panels"]
    for index, panel in enumerate(panels):
        top = 90 + index * ROW_H
        cx, cy = 400, top + 160
        if index:
            body += (
                '<line x1="30" y1="%d" x2="770" y2="%d" stroke="#e5e7eb" '
                'stroke-width="2"/>' % (top - 12, top - 12)
            )
        body += svg_text(30, top + 22, panel["heading"], 18, "start", "bold",
                         width=70, max_lines=1)
        body += (
            '<rect x="%d" y="%d" width="150" height="70" rx="8" fill="#e0e7ff" '
            'stroke="#1f2937" stroke-width="2"/>' % (cx - 75, cy - 35)
        )
        body += svg_text_v(cx, cy, panel["block"], 16, "middle", "bold", width=16,
                           max_lines=2)
        for arrow in panel["arrows"]:
            side, label = arrow["side"], arrow["label"]
            if side in ("up", "down"):
                length = vert_len[arrow["length"]]
                y1 = cy - 35 if side == "up" else cy + 35
                y2 = y1 - length if side == "up" else y1 + length
                body += (
                    '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#1d4ed8" '
                    'stroke-width="4" marker-end="url(#ah)"/>' % (cx, y1, cx, y2)
                )
                body += svg_text_v(cx + 14, (y1 + y2) // 2, label, 15, "start",
                                   width=22, max_lines=2)
            else:
                length = side_len[arrow["length"]]
                x1 = cx + 75 if side == "right" else cx - 75
                x2 = x1 + length if side == "right" else x1 - length
                body += (
                    '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#1d4ed8" '
                    'stroke-width="4" marker-end="url(#ah)"/>' % (x1, cy, x2, cy)
                )
                if side == "right":
                    body += svg_text_v(x2 + 10, cy, label, 15, "start", width=18,
                                       max_lines=3)
                else:
                    body += svg_text_v(x2 - 10, cy, label, 15, "end", width=18,
                                       max_lines=3)
        if panel.get("note"):
            body += svg_text(400, top + 296, panel["note"], 15, "middle",
                             style="italic", fill="#374151", width=88, max_lines=2)
    return svg_frame(body, 90 + len(panels) * ROW_H, spec["title"], spec.get("explanation", ""))


def render_atom(spec):
    panels = spec["panels"]
    count = len(panels)
    panel_w = SVG_W / count
    cy = 330
    scales = []
    for panel in panels:
        r_max = 30 + 26 * len(panel["shells"])
        scales.append(min(1.0, (panel_w - 40) / (2 * r_max)))
    tallest = max((30 + 26 * len(p["shells"])) * s for p, s in zip(panels, scales))
    body = ""
    for index, (panel, scale) in enumerate(zip(panels, scales)):
        cx = int(panel_w * (index + 0.5))
        shells = panel["shells"]
        electrons = sum(shells)
        body += svg_text(cx, 100, panel["heading"], 18, "middle", "bold",
                         width=int(panel_w / 10.5), max_lines=3)
        for k, in_shell in enumerate(shells):
            radius = (30 + 26 * (k + 1)) * scale
            body += (
                '<circle cx="%d" cy="%d" r="%.1f" fill="none" stroke="#9ca3af" '
                'stroke-width="2"/>' % (cx, cy, radius)
            )
            for j in range(in_shell):
                angle = 2 * math.pi * j / in_shell - math.pi / 2 + k * 0.35
                body += (
                    '<circle cx="%.1f" cy="%.1f" r="%.1f" fill="#ef4444" '
                    'stroke="#7f1d1d" stroke-width="1"/>'
                    % (cx + radius * math.cos(angle), cy + radius * math.sin(angle),
                       max(4.0, 6 * scale))
                )
        nucleus = max(17.0, 26 * scale)
        body += (
            '<circle cx="%d" cy="%d" r="%.1f" fill="#fbbf24" stroke="#92400e" '
            'stroke-width="2"/>' % (cx, cy, nucleus)
        )
        font = int(max(11, 14 * max(scale, 0.8)))
        body += svg_text(cx, cy - 2, "%dp" % panel["protons"], font, "middle", "bold")
        body += svg_text(cx, cy + font, "%dn" % panel["neutrons"], font, "middle", "bold")
        net = panel["protons"] - electrons
        charge = "0 (neutral)" if net == 0 else ("%+d" % net)
        below = int(cy + tallest + 36)
        body += svg_text(cx, below, "Protons: %d   Electrons: %d" % (panel["protons"], electrons),
                         15, "middle", width=int(panel_w / 8))
        body += svg_text(cx, below + 24, "Net charge: " + charge, 16, "middle", "bold",
                         fill="#b91c1c" if net else "#047857", width=int(panel_w / 8))
        if panel.get("note"):
            body += svg_text(cx, below + 56, panel["note"], 14, "middle", style="italic",
                             fill="#374151", width=int(panel_w / 7.6), max_lines=3)
    return svg_frame(body, int(cy + tallest + 36 + 56 + 70), spec["title"], spec.get("explanation", ""))


def render_flow(spec):
    steps = spec["steps"]
    box_w, box_h, gap, x0 = 620, 84, 44, 90
    y = 90
    body = ""
    for index, step in enumerate(steps):
        body += (
            '<rect x="%d" y="%d" width="%d" height="%d" rx="10" fill="#eff6ff" '
            'stroke="#1d4ed8" stroke-width="2"/>' % (x0, y, box_w, box_h)
        )
        body += (
            '<circle cx="%d" cy="%d" r="16" fill="#1d4ed8"/>' % (x0 + 32, y + box_h // 2)
        )
        body += svg_text(x0 + 32, y + box_h // 2 + 6, str(index + 1), 16, "middle",
                         "bold", fill="#ffffff")
        body += svg_text(x0 + 66, y + 30, step["title"], 17, "start", "bold", width=50,
                         max_lines=1)
        if step.get("detail"):
            body += svg_text(x0 + 66, y + 54, step["detail"], 14, "start",
                             fill="#374151", width=64, max_lines=2)
        if index < len(steps) - 1:
            body += (
                '<line x1="400" y1="%d" x2="400" y2="%d" stroke="#1d4ed8" '
                'stroke-width="4" marker-end="url(#ah)"/>'
                % (y + box_h + 2, y + box_h + gap - 3)
            )
        y += box_h + gap
    return svg_frame(body, y - gap + 40, spec["title"], spec.get("explanation", ""))


def render_compare(spec):
    columns = spec["columns"]
    count = len(columns)
    gap = 20
    col_w = (740 - gap * (count - 1)) / count
    chars = max(10, int(col_w / 8.4) - 3)
    wrapped = [[wrap_lines(pt, chars, 5) for pt in col["points"]] for col in columns]
    totals = [sum(len(lines) for lines in col) * 20 + len(col) * 10 for col in wrapped]
    body_h = max(totals) + 24
    colors = ["#dbeafe", "#fce7f3", "#dcfce7"]
    body = ""
    for index, col in enumerate(columns):
        x = int(30 + index * (col_w + gap))
        body += (
            '<rect x="%d" y="90" width="%d" height="44" rx="8" fill="%s" '
            'stroke="#1f2937" stroke-width="2"/>' % (x, col_w, colors[index % 3])
        )
        body += svg_text_v(x + col_w / 2, 112, col["heading"], 18, "middle", "bold",
                           width=int(col_w / 10.5), max_lines=1)
        body += (
            '<rect x="%d" y="134" width="%d" height="%d" rx="8" fill="#ffffff" '
            'stroke="#9ca3af" stroke-width="2"/>' % (x, col_w, body_h)
        )
        y = 162
        for lines in wrapped[index]:
            for n, line in enumerate(lines):
                shown = ("• " + line) if n == 0 else line
                body += svg_text(x + (12 if n == 0 else 23), y, shown, 15, "start",
                                 width=chars + 8, max_lines=1)
                y += 20
            y += 10
    return svg_frame(body, 134 + body_h + 30, spec["title"], spec.get("explanation", ""))


def _text(value, limit=200):
    return str(value or "").strip()[:limit]


def parse_spec(raw):
    """Turns the model's JSON into a safe, complete spec, or None if unusable."""
    found = re.search(r"(?s)\{.*\}", raw or "")
    if not found:
        return None
    try:
        data = json.loads(found.group(0))
        kind = _text(data.get("kind"), 20).lower()
        if kind not in DIAGRAM_KINDS:
            return None
        spec = {
            "kind": kind,
            "title": _text(data.get("title"), 90) or "Diagram",
            "explanation": _text(data.get("explanation"), 2500),
        }
        if kind == "forces":
            panels = []
            for p in data["panels"][:3]:
                used, arrows = set(), []
                for a in p["arrows"]:
                    side = _text(a.get("side"), 10).lower()
                    if side not in ("up", "down", "left", "right") or side in used:
                        continue
                    used.add(side)
                    length = _text(a.get("length"), 10).lower()
                    arrows.append({
                        "side": side,
                        "label": _text(a.get("label"), 60),
                        "length": length if length in ("short", "normal", "long") else "normal",
                    })
                if not arrows:
                    return None
                panels.append({
                    "heading": _text(p.get("heading"), 90),
                    "block": _text(p.get("block"), 40) or "Object",
                    "arrows": arrows,
                    "note": _text(p.get("note"), 180),
                })
            spec["panels"] = panels
        elif kind == "atom":
            panels = []
            for p in data["panels"][:3]:
                shells = [int(n) for n in p["shells"]][:5]
                protons, neutrons = int(p["protons"]), int(p.get("neutrons", 0))
                if not (1 <= protons <= 118 and 0 <= neutrons <= 200):
                    return None
                if not shells or any(n < 0 or n > 32 for n in shells) or sum(shells) > 130:
                    return None
                panels.append({
                    "heading": _text(p.get("heading"), 80),
                    "protons": protons, "neutrons": neutrons, "shells": shells,
                    "note": _text(p.get("note"), 160),
                })
            spec["panels"] = panels
        elif kind == "flow":
            steps = [
                {"title": _text(s.get("title"), 50), "detail": _text(s.get("detail"), 140)}
                for s in data["steps"][:8]
            ]
            if len(steps) < 2:
                return None
            spec["steps"] = steps
        elif kind == "illustrated":
            items = [
                {"name": _text(i.get("name"), 50), "detail": _text(i.get("detail"), 140)}
                for i in data["items"][:8] if _text(i.get("name"))
            ]
            scene = _text(data.get("scene"), 500)
            if len(items) < 2 or not scene:
                return None
            spec["scene"], spec["items"] = scene, items
        else:
            columns = []
            for c in data["columns"][:3]:
                points = [_text(t, 140) for t in c["points"][:8] if _text(t)]
                if not points:
                    return None
                columns.append({"heading": _text(c.get("heading"), 40), "points": points})
            if len(columns) < 2:
                return None
            spec["columns"] = columns
        if not any(spec.get(k) for k in ("panels", "steps", "columns", "items")):
            return None
        return spec
    except Exception:
        return None


def image_mime(data):
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def render_illustrated(spec, image):
    """A generated picture, then the list of parts, then the explanation."""
    pic = 520
    x0 = (SVG_W - pic) // 2
    top = 90
    encoded = base64.b64encode(image).decode()
    body = (
        '<rect x="%d" y="%d" width="%d" height="%d" rx="6" fill="#f3f4f6" '
        'stroke="#1f2937" stroke-width="2"/>' % (x0 - 4, top - 4, pic + 8, pic + 8)
    )
    body += (
        '<image x="%d" y="%d" width="%d" height="%d" '
        'preserveAspectRatio="xMidYMid slice" href="data:%s;base64,%s"/>'
        % (x0, top, pic, pic, image_mime(image), encoded)
    )
    y = top + pic + 46
    body += svg_text(30, y, "Parts and their roles", 17, "start", "bold")
    y += 16
    for index, item in enumerate(spec["items"]):
        name_lines = wrap_lines(item["name"], 22, 2)
        detail_lines = wrap_lines(item["detail"], 62, 3)
        row_h = max(len(name_lines), len(detail_lines)) * 19 + 12
        body += (
            '<rect x="30" y="%d" width="740" height="%d" fill="%s"/>'
            % (y, row_h, "#eff6ff" if index % 2 == 0 else "#ffffff")
        )
        body += svg_text(44, y + 20, item["name"], 15, "start", "bold", width=22, max_lines=2)
        body += svg_text(260, y + 20, item["detail"], 15, "start", width=62, max_lines=3)
        y += row_h
    return svg_frame(body, y + 24, spec["title"], spec.get("explanation", ""))


def illustrated_as_table(spec):
    """If the picture cannot be made, show the parts as a table instead."""
    return {
        "kind": "compare",
        "title": spec["title"],
        "explanation": spec.get("explanation", ""),
        "columns": [
            {"heading": "Part", "points": [i["name"] for i in spec["items"]]},
            {"heading": "Role", "points": [i["detail"] or "-" for i in spec["items"]]},
        ],
    }


def render_spec(spec):
    kind = spec["kind"]
    if kind == "forces":
        return render_forces(spec)
    if kind == "atom":
        return render_atom(spec)
    if kind == "flow":
        return render_flow(spec)
    return render_compare(spec)


def svg_is_valid(svg):
    try:
        return ET.fromstring(svg).tag.endswith("svg")
    except ET.ParseError:
        return False


def generate_diagram(description, user_text=""):
    """The model writes the content, the app draws it. Returns (svg, explanation, error)."""
    last_error = "ڈایاگرام کا مواد درست فارمیٹ میں نہیں ملا"
    for attempt in range(2):
        try:
            raw = ask_model(
                [
                    {"role": "system", "content": DIAGRAM_SYSTEM},
                    {
                        "role": "user",
                        "content": "Diagram request: " + description
                        + "\nUser's original message: " + (user_text or "")[:300],
                    },
                ]
            )
        except Exception as error:
            return None, "", str(error)[:150]
        spec = parse_spec(raw)
        if spec:
            if spec["kind"] == "illustrated":
                image, _ = generate_image(
                    spec["scene"] + ", clean educational illustration, white background"
                )
                svg = (
                    render_illustrated(spec, image)
                    if image
                    else render_spec(illustrated_as_table(spec))
                )
            else:
                svg = render_spec(spec)
            if svg_is_valid(svg):
                return svg, "", ""
    return None, "", last_error


def show_svg(svg, key):
    """Shows an SVG diagram and its download button."""
    encoded = base64.b64encode(svg.encode("utf-8")).decode()
    st.markdown(
        '<img src="data:image/svg+xml;base64,' + encoded + '" '
        'style="width:100%;background:#fff;border-radius:12px;">',
        unsafe_allow_html=True,
    )
    options = dict(
        label="⬇️ Download diagram (SVG)",
        data=svg,
        file_name="quantum_ai_diagram.svg",
        mime="image/svg+xml",
        key="dl_" + str(key),
    )
    try:
        st.download_button(on_click="ignore", **options)
    except TypeError:
        st.download_button(**options)


def image_download_button(image, key):
    """Shows a download button for generated image bytes."""
    if image[:4] == b"\x89PNG":
        ext, mime = "png", "image/png"
    elif image[8:12] == b"WEBP":
        ext, mime = "webp", "image/webp"
    else:
        ext, mime = "jpg", "image/jpeg"
    options = dict(
        label="⬇️ Download image",
        data=image,
        file_name="quantum_ai_image." + ext,
        mime=mime,
        key="dl_" + str(key),
    )
    try:
        st.download_button(on_click="ignore", **options)
    except TypeError:
        st.download_button(**options)


def generate_image(prompt):
    """Returns (image_bytes, error)."""
    seed = str(random.randint(1, 10**6))
    quoted = urllib.parse.quote(
        prompt[:380] + ", no text, no letters, no words, no captions"
    )
    attempts = []
    if POLLI_KEY:
        attempts.append((
            "https://gen.pollinations.ai/image/" + quoted
            + "?model=flux&width=1024&height=1024&seed=" + seed,
            {"Authorization": "Bearer " + POLLI_KEY},
        ))
    attempts.append((
        "https://image.pollinations.ai/prompt/" + quoted
        + "?model=flux&width=1024&height=1024&nologo=true&seed=" + seed,
        {},
    ))
    last_error = "no result"
    for url, extra in attempts:
        for retry in range(2):
            try:
                headers = {"User-Agent": "Mozilla/5.0 (QuantumAI)"}
                headers.update(extra)
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=90) as r:
                    data = r.read()
                    ctype = r.headers.get("Content-Type", "")
                if ctype.startswith("image/") and len(data) > 1000:
                    return data, ""
                last_error = "unexpected response: " + ctype[:40]
                break
            except urllib.error.HTTPError as error:
                last_error = "HTTP " + str(error.code)
                if error.code == 429 and retry == 0:
                    time.sleep(16)
                    continue
                break
            except Exception as error:
                last_error = str(error)[:100]
                break
    return None, last_error


# ---------- Image studio: words inside pictures (English and Urdu) and editing photos ----------
# Picture makers that can really write text (Gemini image models, GPT Image, Ideogram) are tried
# one after another. After every try a vision model READS the picture back and the text is
# compared with what the user asked for. If Urdu still comes out wrong, the picture is made
# without words and the app writes the Urdu itself with a proper Urdu font.
_FIRST_MODEL = [m for m in (st.secrets.get("IMAGE_TEXT_MODEL"),) if m]
TEXT_PICTURE_MODELS_UR = _FIRST_MODEL + [
    "google/gemini-3-pro-image", "google/gemini-3.1-flash-image",
    "openai/gpt-image-2", "ideogram-ai/ideogram-v4-balanced",
]
TEXT_PICTURE_MODELS_EN = _FIRST_MODEL + [
    "google/gemini-3.1-flash-image", "ideogram-ai/ideogram-v4-balanced",
    "openai/gpt-image-2", "google/gemini-3-pro-image",
]
EDIT_MODELS_TEXT = [m for m in (st.secrets.get("IMAGE_EDIT_MODEL"),) if m] + [
    "google/gemini-3.1-flash-image", "google/gemini-2.5-flash-image",
    "google/gemini-3-pro-image", "black-forest-labs/flux.2-klein-4b",
    "black-forest-labs/flux.1-kontext-pro", "openai/gpt-image-2",
]
EDIT_MODELS_PLAIN = [m for m in (st.secrets.get("IMAGE_EDIT_MODEL"),) if m] + [
    "google/gemini-3.1-flash-image", "google/gemini-2.5-flash-image",
    "black-forest-labs/flux.2-klein-4b", "black-forest-labs/flux.1-kontext-pro",
    "openai/gpt-image-2",
]
STUDIO_ERROR = [""]
STUDIO_ERRORS = []


@st.cache_resource
def studio_memory():
    """Lives between page reloads: models that answered 'payment required' are skipped for a while."""
    return {"closed": {}}


def model_is_closed(model):
    return studio_memory()["closed"].get(model, 0) > time.time()


def note_studio_error(model, response_or_text, code=None):
    message = model + ": " + str(response_or_text)[:140]
    STUDIO_ERROR[0] = message
    STUDIO_ERRORS.append(message)
    if code in (401, 402, 403):
        studio_memory()["closed"][model] = time.time() + 900  # no point asking again for 15 minutes


def studio_failure_text():
    """A short explanation of why no picture model worked."""
    joined = " ".join(STUDIO_ERRORS)
    if "402" in joined or "balance" in joined.lower():
        return (
            "Pollinations کا ادائیگی والا بیلنس خالی ہے، اس لیے یہ ماڈل نہیں چلے۔ "
            "enter.pollinations.ai/top-up سے تھوڑا بیلنس ڈال دیں (ایک ایڈٹ پر چند سینٹ لگتے ہیں)۔"
        )
    return (STUDIO_ERRORS[-1] if STUDIO_ERRORS else "") or "no result"
ARABIC_LETTERS = re.compile(r"[\u0600-\u06FF\u0750-\u077F]")

TEXT_CUES = re.compile(
    r"(?i)(\btext\b|\bwrite\b|\bwritten\b|\blikh\w*|\bcaption\b|\btitle\b|\bslogan\b|"
    r"\bquote\b|\bheading\b|\bwording\b|\bwords\b|\bname\b|لکھ|لکھا|لکھو|ٹیکسٹ|عبارت|"
    r"نعرہ|کیپشن|عنوان|شعر|नाम|लिख|टेक्स्ट|\"[^\"]{2,}\"|“[^”]{2,}”|«[^»]{2,}»)"
)
EDIT_CUES = re.compile(
    r"(?i)(\bedit\w*|\bchange\w*|\breplace\w*|\bremove\w*|\berase\w*|\bdelete\w*|\badd\b|"
    r"\bfix\b|\bmodify\b|\bupdate\b|\bbackground\b|\bretouch\w*|\bbadl\w*|\bhata\w*|"
    r"\bmita\w*|\bchange\b|بدل|تبدیل|ہٹا|مٹا|شامل|ایڈٹ|تبدیلی|ٹھیک\s*کر|لگا\s*د|"
    r"बदल|हटा|एडिट)"
)


def has_arabic(text):
    return bool(ARABIC_LETTERS.search(text or ""))


def json_from(text):
    """The first JSON object inside a model's reply (or None)."""
    text = re.sub(r"(?s)<think>.*?</think>", "", text or "")
    found = re.search(r"(?s)\{.*\}", text)
    if not found:
        return None
    try:
        return json.loads(found.group(0))
    except Exception:
        return None


def studio_headers():
    headers = {"User-Agent": "Mozilla/5.0 (QuantumAI)"}
    if POLLI_KEY:
        headers["Authorization"] = "Bearer " + POLLI_KEY
    return headers


def image_from_response(response):
    """Image bytes from a Pollinations answer (raw image, base64 or a link)."""
    import requests

    kind = response.headers.get("Content-Type", "")
    if kind.startswith("image/") and len(response.content) > 1000:
        return response.content
    try:
        item = ((response.json() or {}).get("data") or [{}])[0]
    except Exception:
        return None
    if item.get("b64_json"):
        data = base64.b64decode(item["b64_json"])
        return data if len(data) > 1000 else None
    if item.get("url"):
        fetched = requests.get(item["url"], headers=studio_headers(), timeout=60)
        if fetched.ok and len(fetched.content) > 1000:
            return fetched.content
    return None


def studio_error_text(response):  # noqa: D401
    try:
        body = response.json()
        message = (body.get("error") or {}).get("message") if isinstance(body.get("error"), dict) else body.get("error")
        return "HTTP %d %s" % (response.status_code, str(message or "")[:120])
    except Exception:
        return "HTTP %d" % response.status_code


def generate_attempts(prompt, models, width=1024, height=1024):
    """Yields (model, image_bytes) from each picture model that works, best first."""
    import requests

    for model in models[:5]:
        if model_is_closed(model):
            continue
        for retry in range(2):
            try:
                url = (
                    "https://gen.pollinations.ai/image/" + urllib.parse.quote(prompt[:1500])
                    + "?model=" + urllib.parse.quote(model)
                    + "&width=%d&height=%d&seed=%d" % (width, height, random.randint(1, 10**6))
                )
                response = requests.get(url, headers=studio_headers(), timeout=150)
                if response.status_code == 200:
                    data = image_from_response(response)
                    if data:
                        yield model, data
                    break
                note_studio_error(model, studio_error_text(response), response.status_code)
                if response.status_code == 429 and retry == 0:
                    time.sleep(12)
                    continue
                break
            except Exception as error:
                note_studio_error(model, str(error)[:100])
                break


def edit_attempts(source, instruction, models):
    """Yields (model, image_bytes): the photo edited by each model that works, best first."""
    import requests

    for model in models[:5]:
        if model_is_closed(model):
            continue
        for retry in range(2):
            try:
                response = requests.post(
                    "https://gen.pollinations.ai/v1/images/edits",
                    headers=studio_headers(),
                    files={"image": (
                        ("photo.png", source, "image/png") if source[:4] == b"\x89PNG"
                        else ("photo.jpg", source, "image/jpeg")
                    )},
                    data={"prompt": instruction[:3800], "model": model, "response_format": "b64_json"},
                    timeout=170,
                )
                if response.status_code == 200:
                    data = image_from_response(response)
                    if data:
                        yield model, data
                    break
                note_studio_error(model, studio_error_text(response), response.status_code)
                if response.status_code == 429 and retry == 0:
                    time.sleep(12)
                    continue
                break
            except Exception as error:
                note_studio_error(model, str(error)[:100])
                break


READ_TEXT_PROMPT = (
    "Transcribe ALL the text that is written inside this image, exactly as it appears "
    "(keep the original language and script, for example Urdu letters stay Urdu). "
    "Write only the text, one line per piece of text, no comments. "
    "Write [none] if the image has no text."
)
URDU_FOLD = str.maketrans({
    "ي": "ی", "ى": "ی", "ې": "ی", "ے": "ی", "ك": "ک", "ۃ": "ہ", "ه": "ہ", "ھ": "ہ",
    "ۂ": "ہ", "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
})


def norm_text(text):
    text = re.sub(r"[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]", "", text or "")
    text = text.lower().translate(URDU_FOLD)
    return re.sub(r"[\W_]+", "", text)


def texts_match(found, wanted, threshold=0.84):
    """True when every wanted text can be found (a little spelling slack) in what was read."""
    seen = norm_text(found)
    missing = []
    for want in wanted:
        goal = norm_text(want)
        if not goal:
            continue
        if goal in seen:
            continue
        best = 0.0
        step = max(1, len(goal) // 6)
        for start in range(0, max(1, len(seen) - len(goal) + 1), step):
            window = seen[start:start + len(goal) + 2]
            best = max(best, difflib.SequenceMatcher(None, goal, window).ratio())
        if best < threshold:
            missing.append(want)
    return not missing, missing


def read_picture_text(image):
    jpeg = prepare_image(image) or image  # the vision model wants a clean JPEG
    text, _ = vision_call(jpeg, "", prompt=READ_TEXT_PROMPT, max_tokens=700)
    return text or ""


def extract_picture_texts(user_text):
    """The exact words the user wants written INSIDE a picture: [{'text','urdu','where'}]."""
    if not TEXT_CUES.search(user_text or ""):
        return []
    try:
        reply = ask_small(
            [
                {
                    "role": "system",
                    "content": (
                        "Find the exact words the user wants WRITTEN INSIDE the picture "
                        "(a title, name, slogan, quote, greeting...). Reply with ONE JSON "
                        'object only: {"texts":[{"text":"the words exactly as the user '
                        'wrote them","where":"top or center or bottom"}]}. Copy the words '
                        "letter for letter in the user's own language and script; never "
                        "translate, correct or shorten them. If the user does not ask for "
                        'words inside the picture reply {"texts":[]}.'
                    ),
                },
                {"role": "user", "content": user_text[:700]},
            ],
            max_tokens=300,
        )
    except Exception:
        return []
    data = json_from(reply) or {}
    items = []
    for item in (data.get("texts") or [])[:4]:
        text = str((item or {}).get("text") or "").strip()
        if text and len(text) <= 160:
            where = str(item.get("where") or "").lower()
            items.append({
                "text": text,
                "urdu": has_arabic(text),
                "where": where if where in ("top", "center", "bottom") else "center",
            })
    return items


# ---- writing the words onto a finished picture (last resort for Urdu) ----
FONT_FILES = {}
FONT_URLS = {
    "urdu": [
        "https://github.com/googlefonts/noto-fonts/raw/main/unhinted/NotoNastaliqUrdu-Regular.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/notonastaliqurdu/NotoNastaliqUrdu%5Bwght%5D.ttf",
    ],
    "naskh": [
        "https://raw.githubusercontent.com/google/fonts/main/ofl/notonaskharabic/NotoNaskhArabic%5Bwght%5D.ttf",
    ],
    "latin": [
        "https://raw.githubusercontent.com/google/fonts/main/ofl/notosans/NotoSans%5Bwdth%2Cwght%5D.ttf",
    ],
}


def scan_system_fonts():
    if FONT_FILES:
        return
    for folder in ("/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts")):
        for root, _dirs, names in os.walk(folder):
            for name in names:
                if name.lower().endswith((".ttf", ".otf")):
                    FONT_FILES.setdefault(name, os.path.join(root, name))
    FONT_FILES.setdefault("_scanned", "")


def find_font(kind):
    """Path of a font that can draw this kind of text, or None. kind: urdu, naskh or latin."""
    scan_system_fonts()
    wanted = {
        "urdu": ["NotoNastaliqUrdu-Regular.ttf", "NotoNastaliqUrdu-Bold.ttf"],
        "naskh": ["NotoNaskhArabic-Bold.ttf", "NotoNaskhArabic-Regular.ttf",
                  "NotoSansArabic-Bold.ttf", "NotoSansArabic-Regular.ttf",
                  "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"],
        "latin": ["NotoSans-Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf",
                  "DejaVuSans.ttf"],
    }[kind]
    for name in wanted:
        if name in FONT_FILES:
            return FONT_FILES[name]
    cache = os.path.join(tempfile.gettempdir(), "qa_font_" + kind + ".ttf")
    if os.path.exists(cache) and os.path.getsize(cache) > 50_000:
        return cache
    for url in FONT_URLS.get(kind, []):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=40) as reply:
                data = reply.read()
            if len(data) > 50_000:
                with open(cache, "wb") as handle:
                    handle.write(data)
                return cache
        except Exception:
            continue
    return None


def text_tools(urdu):
    """(font_path, layout_engine, draw_kwargs, shaper) for English or Urdu text, or None."""
    from PIL import ImageFont, features

    raqm = bool(features.check("raqm"))
    if urdu:
        path = find_font("urdu" if raqm else "naskh") or find_font("naskh")
        if raqm:
            return path, ImageFont.Layout.RAQM, {"direction": "rtl", "language": "ur"}, (lambda t: t)
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display
        except Exception:
            return None
        return path, ImageFont.Layout.BASIC, {}, (lambda t: get_display(arabic_reshaper.reshape(t)))
    return find_font("latin"), ImageFont.Layout.BASIC, {}, (lambda t: t)


def overlay_texts(image, items):
    """Writes each text onto the picture (clear, outlined, correctly joined Urdu). Returns PNG bytes."""
    try:
        from PIL import Image, ImageDraw, ImageFont, features

        picture = Image.open(io.BytesIO(image)).convert("RGB")
        width, height = picture.size
        draw = ImageDraw.Draw(picture)
        raqm = bool(features.check("raqm"))
        if not raqm and any(item.get("urdu") for item in items):
            import arabic_reshaper  # noqa: F401  (needed to join Urdu letters without raqm)
            from bidi.algorithm import get_display  # noqa: F401
        zones = {"top": 0.17, "center": 0.5, "bottom": 0.83}
        for item in items:
            text = item["text"]
            urdu = item.get("urdu")
            if urdu:
                path = find_font("urdu" if raqm else "naskh") or find_font("naskh")
            else:
                path = find_font("latin")
            if not path:
                return None
            engine = ImageFont.Layout.RAQM if (raqm and urdu) else ImageFont.Layout.BASIC
            extra = {"direction": "rtl", "language": "ur"} if (raqm and urdu) else {}

            def shaped(line):
                if urdu and not raqm:
                    try:
                        import arabic_reshaper
                        from bidi.algorithm import get_display

                        return get_display(arabic_reshaper.reshape(line))
                    except Exception:
                        return line
                return line

            size = int(height * 0.085)
            lines = [text]
            while True:
                font = ImageFont.truetype(path, size, layout_engine=engine)
                words, lines, current = text.split(), [], ""
                for word in words:
                    trial = (current + " " + word).strip()
                    box = draw.textbbox((0, 0), shaped(trial), font=font, **extra)
                    if box[2] - box[0] <= width * 0.88 or not current:
                        current = trial
                    else:
                        lines.append(current)
                        current = word
                if current:
                    lines.append(current)
                widest = max(
                    draw.textbbox((0, 0), shaped(l), font=font, **extra)[2]
                    - draw.textbbox((0, 0), shaped(l), font=font, **extra)[0]
                    for l in lines
                )
                if (widest <= width * 0.9 and len(lines) <= 3) or size <= height * 0.03:
                    break
                size = int(size * 0.9)
            line_height = int(size * (1.9 if (urdu and raqm) else 1.35))
            block = line_height * len(lines)
            top = int(height * zones.get(item.get("where"), 0.5) - block / 2)
            top = max(int(height * 0.02), min(top, height - block - int(height * 0.02)))
            # dark or light text depending on the picture behind it
            region = picture.crop((0, max(0, top), width, min(height, top + block))).convert("L")
            pixels = list(region.getdata())
            light_back = (sum(pixels) / max(1, len(pixels))) > 150
            fill = (20, 20, 20) if light_back else (255, 255, 255)
            edge = (255, 255, 255) if light_back else (0, 0, 0)
            band = Image.new("RGBA", (width, int(block * 1.25)), (0, 0, 0, 0))
            ImageDraw.Draw(band).rectangle(
                [0, 0, width, int(block * 1.25)],
                fill=((255, 255, 255, 70) if light_back else (0, 0, 0, 90)),
            )
            picture.paste(band, (0, max(0, top - int(block * 0.12))), band)
            draw = ImageDraw.Draw(picture)
            for index, line in enumerate(lines):
                content = shaped(line)
                box = draw.textbbox((0, 0), content, font=font, **extra)
                x = (width - (box[2] - box[0])) / 2 - box[0]
                y = top + index * line_height - box[1] * 0.2
                draw.text(
                    (x, y), content, font=font, fill=fill,
                    stroke_width=max(2, size // 14), stroke_fill=edge, **extra,
                )
        out = io.BytesIO()
        picture.save(out, "PNG")
        return out.getvalue()
    except Exception as error:
        STUDIO_ERROR[0] = "text overlay: " + str(error)[:100]
        return None


def scene_only(plan):
    """The picture description with every mention of words, text or fonts removed."""
    cleaned = re.sub(r"[\"“”«»][^\"“”«»]*[\"“”«»]", " ", plan or "")
    try:
        reply = ask_small(
            [
                {
                    "role": "system",
                    "content": (
                        "Rewrite this picture description for an image generator so that it "
                        "contains NO text, words, letters, numbers, quotes, captions, "
                        "typography or fonts. Keep only the scene, subject, style, mood, "
                        "colours and lighting. Reply with the description only, in English, "
                        "maximum 45 words."
                    ),
                },
                {"role": "user", "content": cleaned[:500]},
            ],
            max_tokens=160,
        )
        reply = re.sub(r"(?s)<think>.*?</think>", "", reply or "").strip().strip('"')
        if len(reply) > 10:
            cleaned = reply
    except Exception:
        pass
    cleaned = re.sub(r"(?i)[^.;,]*\b(text|font|typography|caption|lettering|overlay)\b[^.;,]*[.;,]?", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip(" ,;.") or "a beautiful calm landscape"


def make_text_picture(plan, items):
    """A picture that contains the given words. Returns (image, note, error)."""
    plan = scene_only(plan)
    urdu = any(item["urdu"] for item in items)
    wanted = [item["text"] for item in items]
    script = (
        " The words are in URDU: write them in clear, correctly joined right-to-left Urdu "
        "script (Nastaliq or Naskh), every letter exactly as given, no broken or mirrored letters."
        if urdu else ""
    )
    quoted = "; ".join('"%s" (%s)' % (i["text"], i["where"]) for i in items)
    prompt = (
        plan.strip() + ". The picture must contain this exact written text, spelled "
        "letter for letter, large, sharp and easy to read, with no extra words: "
        + quoted + "." + script
    )
    models = TEXT_PICTURE_MODELS_UR if urdu else TEXT_PICTURE_MODELS_EN
    best, tries = None, 0
    for _model, data in generate_attempts(prompt, models):
        tries += 1
        good, _missing = texts_match(read_picture_text(data), wanted)
        if good:
            return data, "", ""
        best = best or data
        if tries >= 3:
            break
    base, error = generate_image(
        plan + ", clean composition with calm empty space at the top, center and bottom"
    )
    if base:
        written = overlay_texts(base, items)
        if written:
            return written, "✍️ الفاظ ایپ نے خود صاف لکھے ہیں", ""
    if best:
        return best, "⚠️ لکھائی کی درستگی پوری یقینی نہیں، ایک بار دیکھ لیں", ""
    return None, "", studio_failure_text() or error or "no result"


# ---- editing a photo ----
def make_edit_plan(user_text):
    """Does the user want the picture itself changed? {'edit': bool, 'instruction', 'texts'}"""
    try:
        reply = ask_small(
            [
                {
                    "role": "system",
                    "content": (
                        "The user sent a photo (or means the last picture). Decide if they "
                        "want the IMAGE ITSELF CHANGED: new or different text inside it, a "
                        "new background, removing or adding an object, changing colours, "
                        "repairing something. If they only want it read, explained, "
                        "described, solved, translated or asked a question about, it is NOT "
                        "an edit. Reply with ONE JSON object only: "
                        '{"edit":true or false,"instruction":"precise English instruction: '
                        'what to change and where","texts":[{"old":"the text to replace, '
                        'or empty","new":"the exact new text copied letter for letter in '
                        'the user\'s own script"}]}. Use an empty "texts" list when no text '
                        "is involved. Never translate or correct the user's words."
                    ),
                },
                {"role": "user", "content": user_text[:900]},
            ],
            max_tokens=450,
        )
    except Exception:
        return {}
    data = json_from(reply) or {}
    if not data.get("edit"):
        return {}
    texts = []
    for item in (data.get("texts") or [])[:4]:
        new = str((item or {}).get("new") or "").strip()
        if new:
            texts.append({"old": str(item.get("old") or "").strip(), "new": new})
    return {
        "edit": True,
        "instruction": str(data.get("instruction") or user_text)[:700],
        "texts": texts,
    }


def build_edit_prompt(plan):
    parts = [
        "Edit the provided image. " + plan["instruction"].strip(),
        "Change ONLY what was asked and keep everything else identical: the same people, "
        "objects, layout, colours, lighting, sharpness, image size and proportions. The edit "
        "must look completely natural and invisible, as if the picture had always been like "
        "this: match the original font style, size, colour, perspective, curvature, shadows, "
        "texture and grain of the surrounding area. When text is replaced, first remove the "
        "old text cleanly and rebuild the background behind it, then write the new text in "
        "the same style.",
    ]
    for item in plan.get("texts", []):
        old = ('Replace the text "%s" with' % item["old"]) if item.get("old") else "Add the text"
        line = '%s exactly this text, copied character by character: "%s".' % (old, item["new"])
        if has_arabic(item["new"]):
            line += (
                " It is URDU: write it as clear, correctly joined right-to-left Urdu script "
                "(Nastaliq or Naskh), no broken, separated or mirrored letters."
            )
        parts.append(line)
    return " ".join(parts)


def locate_text(source, wanted):
    """Pixel box (x1, y1, x2, y2) of a piece of text inside a picture, found by the vision model."""
    from PIL import Image

    jpeg = prepare_image(source) or source
    sent_w, sent_h = Image.open(io.BytesIO(jpeg)).size
    reply, _ = vision_call(
        jpeg, "",
        prompt=(
            'Find this exact text in the image: "%s". Reply with ONE JSON object only: '
            '{"box":[x1,y1,x2,y2]} = the tight rectangle around ALL of that text, with '
            "coordinates from 0 to 1000 (x1,y1 top-left corner; x2,y2 bottom-right "
            'corner; 0,0 is the top-left of the image). If the text is not in the image '
            'reply {"box":null}.' % wanted[:200]
        ),
        max_tokens=200,
    )
    data = json_from(reply) or {}
    box = data.get("box")
    try:
        x1, y1, x2, y2 = [float(v) for v in box]
    except Exception:
        return None
    if max(x1, y1, x2, y2) > 1000:  # the model answered in pixels of the picture it saw
        x1, x2, y1, y2 = x1 / sent_w, x2 / sent_w, y1 / sent_h, y2 / sent_h
    else:
        x1, x2, y1, y2 = x1 / 1000, x2 / 1000, y1 / 1000, y2 / 1000
    width, height = Image.open(io.BytesIO(source)).size
    x1, x2 = sorted((x1, x2))
    y1, y2 = sorted((y1, y2))
    if x2 - x1 < 0.02 or y2 - y1 < 0.01 or (x2 - x1) * (y2 - y1) > 0.7:
        return None
    return (int(x1 * width), int(y1 * height), int(x2 * width), int(y2 * height))


def fill_removed_text(pixels, mask, background):
    """Paints over the masked (old text) pixels using the colours around them."""
    import numpy as np

    filled = pixels.astype("float32").copy()
    known = ~mask
    filled[mask] = background
    work = mask.copy()
    for _ in range(40):
        if not work.any():
            break
        weight = known.astype("float32")
        total = np.zeros_like(filled)
        count = np.zeros(mask.shape, dtype="float32")
        padded_f = np.pad(filled * weight[..., None], ((2, 2), (2, 2), (0, 0)))
        padded_w = np.pad(weight, ((2, 2), (2, 2)))
        for dy in range(5):
            for dx in range(5):
                total += padded_f[dy:dy + mask.shape[0], dx:dx + mask.shape[1]]
                count += padded_w[dy:dy + mask.shape[0], dx:dx + mask.shape[1]]
        reach = work & (count > 0)
        if not reach.any():
            break
        filled[reach] = total[reach] / count[reach][..., None]
        known = known | reach
        work = work & ~reach
    return filled.clip(0, 255).astype("uint8")


def local_text_swap(source, old_text, new_text):
    """Free fallback: finds the old text, paints it out and writes the new text in the same place
    with the same colour. Returns (png_bytes, error)."""
    try:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont, ImageFilter

        box = locate_text(source, old_text)
        if not box:
            return None, "old text not found in the picture"
        picture = Image.open(io.BytesIO(source)).convert("RGB")
        width, height = picture.size
        pad_x = max(6, int((box[2] - box[0]) * 0.06))
        pad_y = max(6, int((box[3] - box[1]) * 0.25))
        left, top = max(0, box[0] - pad_x), max(0, box[1] - pad_y)
        right, bottom = min(width, box[2] + pad_x), min(height, box[3] + pad_y)
        region = picture.crop((left, top, right, bottom))
        pixels = np.asarray(region).astype("int16")
        rows, cols = pixels.shape[:2]
        ring = np.concatenate([
            pixels[: max(2, rows // 12)].reshape(-1, 3), pixels[-max(2, rows // 12):].reshape(-1, 3),
            pixels[:, : max(2, cols // 40)].reshape(-1, 3), pixels[:, -max(2, cols // 40):].reshape(-1, 3),
        ])
        background = np.median(ring, axis=0)
        distance = np.abs(pixels - background).max(axis=2)
        cut = max(30.0, float(np.percentile(distance, 97)) * 0.45)
        mask = distance > cut
        share = mask.mean()
        if share < 0.004 or share > 0.55:
            mask = np.ones(mask.shape, dtype=bool)  # fall back to the whole rectangle
        else:  # thicken the strokes a little so no edge of the old letters is left
            thick = Image.fromarray((mask * 255).astype("uint8")).filter(ImageFilter.MaxFilter(7))
            mask = np.asarray(thick) > 127
        text_pixels = pixels[(distance > cut) & mask] if share >= 0.004 else pixels[distance > np.percentile(distance, 90)]
        ink = np.median(text_pixels, axis=0) if len(text_pixels) else np.array([30, 30, 30])
        clean = fill_removed_text(pixels.astype("uint8"), mask, background)
        result = Image.fromarray(clean)
        ys, xs = np.nonzero(mask)
        if share < 0.004 or share > 0.55:
            ys, xs = np.array([pad_y, rows - pad_y]), np.array([pad_x, cols - pad_x])
        tx1, tx2, ty1, ty2 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
        target_w, target_h = max(10, tx2 - tx1), max(10, ty2 - ty1)
        urdu = has_arabic(new_text)
        tools = text_tools(urdu)
        if not tools or not tools[0]:
            return None, "no font available for this text"
        path, engine, extra, shaper = tools
        draw = ImageDraw.Draw(result)
        shown = shaper(new_text)
        size = max(8, target_h * 2)
        while size > 8:
            font = ImageFont.truetype(path, size, layout_engine=engine)
            bb = draw.textbbox((0, 0), shown, font=font, **extra)
            if bb[2] - bb[0] <= target_w * 1.04 and bb[3] - bb[1] <= target_h * 1.25:
                break
            size = int(size * 0.94)
        bb = draw.textbbox((0, 0), shown, font=font, **extra)
        x = tx1 + (target_w - (bb[2] - bb[0])) / 2 - bb[0]
        y = ty1 + (target_h - (bb[3] - bb[1])) / 2 - bb[1]
        draw.text((x, y), shown, font=font, fill=tuple(int(v) for v in ink), **extra)
        picture.paste(result, (left, top))
        out = io.BytesIO()
        picture.save(out, "PNG")
        return out.getvalue(), ""
    except Exception as error:
        return None, "local text swap: " + type(error).__name__ + " " + str(error)[:100]


def local_swap_all(source, plan):
    """Applies every old→new text change of the plan on the picture, one after another."""
    current = source
    for item in plan.get("texts", []):
        if not item.get("old"):
            return None, "no old text given"
        current, error = local_text_swap(current, item["old"], item["new"])
        if not current:
            return None, error
    return current, ""


def edit_picture(source, plan):
    """Edits a photo. Returns (image, note, error)."""
    new_texts = [item["new"] for item in plan.get("texts", [])]
    models = EDIT_MODELS_TEXT if new_texts else EDIT_MODELS_PLAIN
    instruction = build_edit_prompt(plan)
    best, tries = None, 0
    for _model, data in edit_attempts(source, instruction, models):
        tries += 1
        if not new_texts:
            return data, "", ""
        good, _missing = texts_match(read_picture_text(data), new_texts)
        if good:
            return data, "", ""
        best = best or data
        if tries >= 3:
            break
    if best:
        return best, "⚠️ نئی لکھائی کی درستگی پوری یقینی نہیں، ایک بار غور سے دیکھ لیں", ""
    if plan.get("texts") and all(item.get("old") for item in plan["texts"]):
        swapped, swap_error = local_swap_all(source, plan)
        if swapped:
            good, _missing = texts_match(read_picture_text(swapped), new_texts)
            note = "✍️ ایپ نے پرانی لکھائی مٹا کر نئی لکھائی خود لکھی ہے"
            if not good:
                note += "\n⚠️ نتیجہ ایک بار غور سے دیکھ لیں"
            return swapped, note, ""
        STUDIO_ERRORS.append(swap_error)
    return None, "", studio_failure_text()


def recent_picture_source(messages):
    """The latest picture in this chat (uploaded or made), if it is recent."""
    for message in reversed(messages[-7:-1]):
        if message.get("role") == "assistant" and message.get("image"):
            return message["image"]
        if message.get("role") == "user" and message.get("images"):
            return message["images"][0]
    return None



# ---------- Photos: the user sends a picture, a vision model reads it ----------
MAX_SIDE = 2560  # sharper photos for the vision model
DEFAULT_IMAGE_QUESTION = (
    "اس تصویر کا تفصیل سے تجزیہ کرو اور بتاؤ اس میں کیا ہے۔ اگر اس میں کوئی "
    "سوال یا مسئلہ ہو تو اسے قدم بہ قدم حل کرو۔"
)
VISION_MODELS = [
    m for m in (
        st.secrets.get("VISION_MODEL"),
        "qwen/qwen3.8-27b",
        "meta-llama/llama-4-scout-17b-16e-instruct",
    ) if m
]


try:  # iPhone HEIC photos, if the optional package is installed
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:
    pass
try:  # AVIF photos (some apps save pictures in this format even with a .jpg name)
    pillow_heif.register_avif_opener()
except Exception:
    pass

PATTERN_WORDS = re.compile(
    r"(?i)\b(pattern|example|method|approach|template|same way|same style|same format|"
    r"like this|learn|follow|tarika|tareeqa|tariqa|isi tarah|isi tarhan|misal|seekh|"
    r"dekh\s*lo|dekho)\b"
    r"|پیٹرن|طریقہ|طریقے|اسی طرح|اسی انداز|مثال|سیکھ|دیکھ لو|انداز|नमूना|तरीका|"
    r"पैटर्न|इसी तरह|उदाहरण"
)
# "give me a shorter version of this example" is a request to rewrite the photo, not to
# learn its pattern for later questions.
TRANSFORM_WORDS = re.compile(
    r"(?i)(shorter|short version|shorten|summar|brief|concise|simplif|rewrite|rephrase|"
    r"paraphrase|translate|in short|one line|tl;dr|key points|make it (short|simple|easy)|"
    r"mukhtasar|khulasa|khulasah|\bchh?ota\b|\bchh?oti\b|tarjuma|"
    r"مختصر|خلاصہ|چھوٹا|چھوٹی|آسان|سادہ|ترجمہ|"
    r"संक्षिप्त|सारांश|छोटा|अनुवाद)"
)
STRONG_PATTERN_WORDS = re.compile(
    r"(?i)(same way|same method|same style|same format|same pattern|follow|isi tarah|"
    r"isi tarhan|isi method|پیٹرن|اسی طرح|اسی انداز|اسی طریقے|فالو|पैटर्न|इसी तरह)"
)


def wants_pattern(text):
    """True when the user wants a photo kept as an example to copy for later questions."""
    if not PATTERN_WORDS.search(text or ""):
        return False
    if TRANSFORM_WORDS.search(text) and not STRONG_PATTERN_WORDS.search(text):
        return False
    return True


UNCLEAR_WORDS = re.compile(
    r"(?i)\[unclear\]|unreadable|illegible|not legible|cannot read|can't read|"
    r"too blurry|can't make out|cannot make out|hard to read"
)


VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v", ".webm", ".3gp", ".3gpp", ".mkv", ".avi")


def is_video_upload(file):
    name = (getattr(file, "name", "") or "").lower()
    mime = (getattr(file, "type", "") or "").lower()
    return mime.startswith("video/") or name.endswith(VIDEO_EXTENSIONS)


def upload_bytes(file):
    """The bytes of an uploaded file. Photos sent as '.b64.txt' are decoded back first."""
    data = file.getvalue()
    name = (getattr(file, "name", "") or "").lower()
    if name.endswith(".b64.txt"):
        try:
            return base64.b64decode(bytes(data).strip())
        except Exception:
            return data
    return data


LAST_IMAGE_PROBLEM = [""]


def sniff_image(data):
    """A short description of what the bytes look like, to explain a failed photo."""
    head = bytes(data[:16]) if data else b""
    if not data:
        return "empty file (0 bytes)"
    if head[:3] == b"\xff\xd8\xff":
        kind = "JPEG"
    elif head[:8] == b"\x89PNG\r\n\x1a\n":
        kind = "PNG"
    elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        kind = "WEBP"
    elif head[:3] == b"GIF":
        kind = "GIF"
    elif head[4:8] == b"ftyp":
        kind = "HEIC/AVIF-type (" + head[8:12].decode("ascii", "replace") + ")"
    elif not any(data[:64]):
        kind = "all zeros (nothing real was read)"
    elif head[:1] in (b"<", b"{"):
        kind = "text/HTML (not a photo)"
    else:
        kind = "unknown format"
    return kind + ", " + str(len(data)) + " bytes, starts " + head[:8].hex()


def encode_sharp_jpeg(photo):
    """High-quality JPEG (full colour detail) that still stays under the vision size limit."""
    quality = 95
    while True:
        out = io.BytesIO()
        photo.save(out, "JPEG", quality=quality, subsampling=0, optimize=True)
        data = out.getvalue()
        if len(data) <= 2_800_000:  # base64 of this stays below the 4 MB request limit
            return data
        if quality > 82:
            quality -= 5
        else:
            width, height = photo.size
            photo = photo.resize((int(width * 0.85), int(height * 0.85)))


def prepare_image(data):
    """Straightens (phone rotation), shrinks and re-encodes a photo as JPEG bytes."""
    last_error = ""
    for attempt_no in (1, 2):
        try:
            from PIL import Image, ImageFile, ImageOps

            Image.MAX_IMAGE_PIXELS = 300_000_000
            ImageFile.LOAD_TRUNCATED_IMAGES = attempt_no == 2  # 2nd try: accept cut-off files
            photo = Image.open(io.BytesIO(data))
            if attempt_no == 1:
                try:
                    photo.draft("RGB", (MAX_SIDE * 2, MAX_SIDE * 2))  # fast decode of huge JPEGs
                except Exception:
                    pass
            else:
                photo.load()
            photo = ImageOps.exif_transpose(photo)
            if photo.mode.startswith("I") or photo.mode == "F":
                photo = photo.convert("I").point(lambda v: v * (1 / 256)).convert("L")
            photo = photo.convert("RGB")
            photo.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS, reducing_gap=None)
            if 120 < max(photo.size) < 1500:  # small photos are enlarged: models read big pixels better
                grow = 1800 / max(photo.size)
                photo = photo.resize(
                    (int(photo.size[0] * grow), int(photo.size[1] * grow)), Image.LANCZOS
                )
            try:  # a little sharpening makes small handwriting easier to read
                from PIL import ImageFilter

                photo = photo.filter(ImageFilter.UnsharpMask(radius=1.4, percent=60, threshold=2))
            except Exception:
                pass
            LAST_IMAGE_PROBLEM[0] = ""
            return encode_sharp_jpeg(photo)
        except Exception as error:
            last_error = type(error).__name__ + ": " + str(error)[:80]
    LAST_IMAGE_PROBLEM[0] = sniff_image(data) + " | " + last_error
    return None


def rotate_jpeg(data, angle):
    try:
        from PIL import Image

        photo = Image.open(io.BytesIO(data)).rotate(angle, expand=True, resample=Image.BICUBIC)
        return encode_sharp_jpeg(photo)
    except Exception:
        return None


def unclear_score(text):
    return len(UNCLEAR_WORDS.findall(text or ""))


VIDEO_FRAME_PROMPT = (
    "This image is ONE FRAME taken from a video. Reply in exactly this format.\n"
    "TEXT: every word, letter, title, label, brand name and number visible anywhere in "
    "the frame, exactly as printed, even if it is small, partial, curved, shiny or at "
    "an angle (book covers, product names, signs, screens, slides, subtitles). Read "
    "the biggest words first. Write [none] only if there is truly no text.\n"
    "SEEN: two or three short sentences: what the main object or scene is (for a "
    "book or product say what it is and its colour), the people and what they do.\n"
    "The frame may be a little blurred by camera movement: still read what you can, "
    "and use [unclear] only for parts you really cannot read. Never identify anyone "
    "from their face and never guess."
)


def vision_call(image, question, kind="photo", prompt=None, max_tokens=None):
    """One request with one photo. Returns (text, error)."""
    if kind == "video":
        prompt_text = (
            "Context from the user (for focus only, do not answer it): "
            + (question or "")[:400] + "\n\n" + VIDEO_FRAME_PROMPT
        )
    else:
        prompt_text = prompt
    content = [
        {
            "type": "text",
            "text": prompt_text or (
                "Context from the user (for focus only, do not answer it): "
                + (question or "")[:400] + "\n\n"
                "Your job is to READ this photo as accurately as possible. The photo "
                "may be tilted, rotated, upside down, mirrored, blurry or shadowed: "
                "read it anyway, mentally correcting the angle. 1) Transcribe ALL "
                "text exactly as written, in any language, line by line: questions, "
                "given data, numbers, units, equations, table cells, labels. 2) If it "
                "shows a SOLVED example, transcribe EVERY step in order: each "
                "formula, substitution, calculation, unit, the final answer, and the "
                "layout (headings, numbering, how steps are arranged). 3) Describe "
                "diagrams, circuits, graphs and figures precisely (shapes, labels, "
                "values, arrows, directions). 4) Describe other objects, colors and "
                "layout briefly. Write [unclear] for any part you cannot read; never "
                "guess numbers and never refuse because of the angle or quality. Do "
                "not identify real people from their faces."
            ),
        },
        {
            "type": "image_url",
            "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(image).decode()},
        },
    ]
    messages = [{"role": "user", "content": content}]
    token_limit = max_tokens or (500 if kind == "video" else 2200)  # short frame notes come back faster
    fast_extra = (
        {"reasoning_format": "hidden", "reasoning_effort": "none"}
        if kind == "video" else {"reasoning_format": "hidden"}
    )
    last_error = "no vision model available"
    for model in VISION_MODELS:
        for attempt in range(2):
            try:
                try:
                    result = client.chat.completions.create(
                        model=model, messages=messages, max_tokens=token_limit,
                        temperature=0.1,
                        extra_body=fast_extra if "qwen" in model.lower() else {"reasoning_format": "hidden"},
                    )
                except Exception as error:
                    if "reasoning" not in str(error).lower():
                        raise
                    result = client.chat.completions.create(
                        model=model, messages=messages, max_tokens=token_limit, temperature=0.1,
                    )
                text = re.sub(
                    r"(?s)<think>.*?</think>", "", result.choices[0].message.content or ""
                ).strip()
                if text:
                    return text, ""
                last_error = "empty answer from " + model
                break
            except Exception as error:
                last_error = str(error)[:150]
                wait = rate_limit_wait(error)
                if wait is not None and wait <= 40 and attempt == 0:
                    time.sleep(wait + 1)
                    continue
                break
    return "", last_error


def read_photo(data, question):
    """Reads one photo. If it comes back unclear, retries rotated by 90 and 270 degrees."""
    text, error = vision_call(data, question)
    if text and unclear_score(text) < 3:
        return text, ""
    best = text
    for angle in (90, 270):
        rotated = rotate_jpeg(data, angle)
        if not rotated:
            continue
        again, _ = vision_call(rotated, question)
        if again and (not best or unclear_score(again) < unclear_score(best)):
            best = again
        if again and unclear_score(again) < 3:
            break
    return (best, "") if best else ("", error)


TILE_PROMPT = (
    "This is a ZOOMED-IN PART (%s) of a larger photo. Transcribe ALL text, numbers, "
    "equations and labels visible in this part exactly as written, line by line, in the "
    "original language and script. Also mention any small object or diagram detail. "
    "Write [unclear] only for what truly cannot be read. No commentary."
)


def make_tiles(data):
    """Large photos are cut into overlapping zoomed parts so small writing is read sharply."""
    try:
        from PIL import Image

        photo = Image.open(io.BytesIO(data)).convert("RGB")
        width, height = photo.size
        if max(width, height) < 1400:
            return []
        cols = 2
        rows = 3 if height / width > 1.6 else (2 if height >= 700 else 1)
        if width / height > 2.2:
            cols, rows = 3, 1
        names_r = {1: [""], 2: ["top", "bottom"], 3: ["top", "middle", "bottom"]}[rows]
        names_c = {1: [""], 2: ["left", "right"], 3: ["left", "middle", "right"]}[cols]
        tiles = []
        pad_w, pad_h = int(width * 0.08), int(height * 0.08)
        for r in range(rows):
            for c in range(cols):
                left = max(0, int(width * c / cols) - pad_w)
                right = min(width, int(width * (c + 1) / cols) + pad_w)
                top = max(0, int(height * r / rows) - pad_h)
                bottom = min(height, int(height * (r + 1) / rows) + pad_h)
                part = photo.crop((left, top, right, bottom))
                grow = 1700 / max(part.size)
                if grow > 1.05 or grow < 0.95:
                    part = part.resize(
                        (int(part.size[0] * grow), int(part.size[1] * grow)), Image.LANCZOS
                    )
                label = " ".join(x for x in (names_r[r], names_c[c]) if x) or "whole"
                tiles.append((label, encode_sharp_jpeg(part)))
        return tiles
    except Exception:
        return []


def read_photo_zoomed(data, question):
    """The normal reading plus a zoomed reading of its parts (both at the same time)."""
    from concurrent.futures import ThreadPoolExecutor

    tiles = make_tiles(data)
    if not tiles:
        return read_photo(data, question)

    def one_tile(item):
        label, tile = item
        text, _err = vision_call(tile, question, prompt=TILE_PROMPT % label, max_tokens=900)
        return label, text

    with ThreadPoolExecutor(max_workers=len(tiles) + 1) as pool:
        main_job = pool.submit(read_photo, data, question)
        tile_jobs = [pool.submit(one_tile, item) for item in tiles]
        text, error = main_job.result()
        found = []
        for job in tile_jobs:
            try:
                label, part = job.result()
            except Exception:
                continue
            if part and part.strip().lower().strip("[]. ") not in ("none", "unclear"):
                found.append("[" + label + "] " + part.strip())
    if text and found:
        text += (
            "\n\nZOOMED-IN READING (the same photo cut into parts and read at higher "
            "zoom; where it differs from the text above, trust this sharper reading):\n"
            + "\n".join(found)
        )
    return text, error


def describe_images(images, question, on_progress=None, labels=None, kind="photo", limit=None):
    """Reads each photo separately (keeps every request under the token limit).

    Several photos are read at the same time, and the slow "retry rotated" step is
    used only when there are 3 photos or fewer, so 10 photos do not take minutes."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    items = list(enumerate(images[: (limit or MAX_IMAGES)], 1))
    retry_rotated = len(items) <= 3 and kind == "photo"

    def work(data):
        if kind == "video":
            return vision_call(data, question, "video")
        if retry_rotated:
            return read_photo_zoomed(data, question)
        return vision_call(data, question)

    results = {}
    if items:
        with ThreadPoolExecutor(max_workers=min(6 if kind == "video" else 3, len(items))) as pool:
            futures = {pool.submit(work, data): number for number, data in items}
            done = 0
            for future in as_completed(futures):
                number = futures[future]
                try:
                    results[number] = future.result()
                except Exception as error:
                    results[number] = ("", str(error)[:100])
                done += 1
                if on_progress:
                    try:
                        on_progress(done, len(items))
                    except Exception:
                        pass
    parts, errors = [], []
    for number, _data in items:
        text, error = results.get(number, ("", "no result"))
        if text and labels and number <= len(labels):
            parts.append("FRAME at %s:\n" % labels[number - 1] + text)
        elif text:
            parts.append(("PHOTO %d:\n" % number if len(items) > 1 else "") + text)
        else:
            errors.append(error)
    if parts:
        return "\n\n".join(parts), ""
    return "", "; ".join(errors)[:200]


def image_block(limit=3500, fresh_reference=False):
    """Photo transcriptions (and a saved reference example) for the user's message."""
    reference = st.session_state.get("reference_info", "")
    info = st.session_state.get("image_info", "")
    if not reference and not info:
        return ""
    text = (
        "The user shared photo(s). A vision model read them and its transcription "
        "is below. You CAN use it. Answer from it; if something is marked [unclear] "
        "or missing, say so instead of guessing. If a photo contains a question or "
        "problem, solve it step by step following your usual rules. Never identify "
        "real people from their faces."
    )
    if reference:
        text += (
            "\n\n=== REFERENCE EXAMPLE (the user showed it earlier; their instruction "
            "was: " + st.session_state.get("reference_task", "")[:300] + ") ===\n"
            + reference[:limit] + "\n=== END REFERENCE EXAMPLE ===\n"
            "For every new question the user gives (typed or as a photo), solve it "
            "step by step following EXACTLY the same pattern as this reference "
            "example: same order of steps, same formulas and style, same layout, "
            "until the user says otherwise."
        )
        if fresh_reference:
            text += (
                " In THIS reply do not solve anything yet: first list in 3 to 6 short "
                "points the pattern you noticed (steps, formulas, layout), say you "
                "will use it, and ask for the next question."
            )
    if info:
        sections = re.split(r"\n\n(?=PHOTO \d+:\n)", info)
        total = limit
        if len(sections) == 1 and "ZOOMED-IN READING" in info:
            total = min(9000, limit * 2)  # the zoomed reading is extra detail: keep it all
        if len(sections) > 1:  # several photos: give each one a fair share of the text
            total = min(9000, limit * 2)
            share = max(500, total // len(sections))
            info = "\n\n".join(s[:share] for s in sections)
        text += (
            "\n\n=== LATEST PHOTO TRANSCRIPTION ===\n" + info[:total]
            + "\n=== END LATEST PHOTO ==="
        )
    return text


USER_AVATAR = "🧑‍💻"
BOT_AVATAR = logo_path or "🤖"

if "messages" not in st.session_state:
    st.session_state.messages = []

SPEAK_TEMPLATE = r"""
<div style="font-family: sans-serif;">
  <button id="listen" style="background:#6d28d9;color:#fff;border:none;
    border-radius:20px;padding:6px 14px;cursor:pointer;margin-right:6px;">
    🔊 Listen</button>
  <button id="stop" style="background:#3b2a6b;color:#fff;border:none;
    border-radius:20px;padding:6px 14px;cursor:pointer;">
    ⏹ Stop</button>
  <span id="hint" style="color:#cfc2f5;font-size:12px;margin-left:6px;"></span>
</div>
<script>
const text = __TEXT__;
let host = window;
try {
  if (window.parent && window.parent.speechSynthesis) { host = window.parent; }
} catch (e) { host = window; }
const synth = host.speechSynthesis;
const Utter = host.SpeechSynthesisUtterance;
const hint = document.getElementById("hint");
let started = false;

function pickVoice(lang) {
  const voices = synth.getVoices() || [];
  const prefix = lang.slice(0, 2).toLowerCase();
  for (const v of voices) {
    const vl = (v.lang || "").toLowerCase().replace("_", "-");
    if (vl.startsWith(prefix)) { return v; }
  }
  return null;
}

function speakNow() {
  if (!synth || !Utter) { hint.textContent = "Speech not supported"; return; }
  started = false;
  const isUrdu = /[\u0600-\u06FF]/.test(text);
  const lang = isUrdu ? "ur-PK" : "en-US";
  const voice = pickVoice(lang);
  const parts = text.match(/[^.!?\u06D4\u061F\n]+[.!?\u06D4\u061F]*/g) || [text];
  for (const part of parts) {
    const t = part.trim();
    if (!t) { continue; }
    const u = new Utter(t);
    u.lang = lang;
    if (voice) { u.voice = voice; }
    u.rate = 1.1;
    u.onstart = function () { started = true; hint.textContent = ""; };
    synth.speak(u);
  }
  setTimeout(function () {
    if (!started) { hint.textContent = "No sound? Tap Listen."; }
  }, 2500);
}

document.getElementById("listen").onclick = function () {
  if (synth) { synth.cancel(); }
  setTimeout(speakNow, 150);
};
document.getElementById("stop").onclick = function () {
  if (synth) { synth.cancel(); }
};

if (synth && (synth.speaking || synth.pending)) {
  synth.cancel();
  setTimeout(speakNow, 150);
} else {
  setTimeout(speakNow, 250);
}
</script>
"""


def speech_clean(text):
    """Turns a markdown answer into plain sentences that are comfortable to hear:
    no table lines (---), symbols, links, code, emojis or formatting marks."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)  # code blocks
    text = re.sub(r"\$\$.*?\$\$", " ", text, flags=re.S)  # display maths
    text = re.sub(r"\$[^$\n]*\$", " ", text)  # inline maths
    text = re.sub(r"<[^>]+>", " ", text)  # html tags
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)  # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # [text](link) -> text
    text = re.sub(r"https?://\S+|www\.\S+", " ", text)  # bare links
    text = re.sub(r"\[\d{1,3}\]", " ", text)  # citation numbers like [1]
    # every kind of long dash / line character becomes a plain "-" first
    text = re.sub("[\u2010-\u2015\u2212\u2500-\u257f\u2043]", "-", text)
    text = re.sub(r"(?:-+>|=+>|[→⇒➔➜➡▶►→])", ", ", text)  # arrows
    text = re.sub(r"[“”«»„‟\"]", "", text)  # quotation marks are not spoken
    text = text.replace("&", " and ")
    lines = []
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if re.fullmatch(r"[\s|:\-+=_*~#>]+", line):  # table separators, rules (---, ***)
            continue
        if line.startswith("|") or line.count("|") >= 2:  # table row -> comma separated
            cells = [c.strip() for c in line.strip("|").split("|")]
            # empty cells and cells holding only a dash or symbol are not read at all
            line = ", ".join(c for c in cells if re.search(r"\w", c))
        line = re.sub(r"^\s*(?:[#>]+|[-*+•]\s)\s*", "", line)  # headings, quotes, bullets
        line = re.sub(r"[*_`~^|\\]+", "", line)  # bold, italic, code marks
        line = re.sub(r"[-=_~*#]{2,}", " ", line)  # leftover dash runs
        line = re.sub(r"(?<=\d)\s*-\s*(?=\d)", " to ", line)  # 10-20 -> 10 to 20
        # symbols standing alone (a lone dash, bullet, slash, bar) are never spoken
        line = re.sub(r"(?<!\w)[-_=~*#|/\\<>•·●○■□▪▫◆◇★☆+]+(?!\w)", " ", line)
        line = re.sub(r"(?:\s*,){2,}", ",", line)
        line = re.sub(
            "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200d]", "", line
        )  # emojis and pictograms
        line = re.sub(r"\s+", " ", line).strip(" ,")
        if not re.search(r"\w", line):
            continue
        if not re.search(r"[.!?:;؟۔]$", line):
            line += "."
        lines.append(line)
    return " ".join(lines)


def speak_html(text):
    clean = speech_clean(text)
    clean = clean[:2500]
    payload = json.dumps(clean).replace("</", "<\\/")
    return SPEAK_TEMPLATE.replace("__TEXT__", payload)


def clean_display_block(match):
    inner = match.group(1)
    inner = re.sub(r"\\begin\{align\*?\}", r"\\begin{aligned}", inner)
    inner = re.sub(r"\\end\{align\*?\}", r"\\end{aligned}", inner)
    lines = [ln.strip() for ln in inner.split("\n") if ln.strip()]
    return "\n\n$$\n" + "\n".join(lines) + "\n$$\n\n"


def fix_math(text):
    text = re.sub(
        r"\\\[(.+?)\\\]",
        lambda m: "$$" + m.group(1) + "$$",
        text,
        flags=re.S,
    )
    text = re.sub(
        r"\\\((.+?)\\\)",
        lambda m: "$" + m.group(1).strip() + "$",
        text,
        flags=re.S,
    )
    if text.count("$$") % 2 == 1:
        text = text + "\n$$"
    text = re.sub(r"\$\$(.+?)\$\$", clean_display_block, text, flags=re.S)
    text = re.sub(
        r"(?<!\$)\$(?!\$)[ \t]*([^$\n]+?)[ \t]*(?<!\$)\$(?!\$)",
        lambda m: "$" + m.group(1) + "$",
        text,
    )
    return text.strip()


def ask_once(messages, model=None, temperature=0.55):
    model = model or MODEL_NAME
    try:
        result = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            extra_body={"reasoning_effort": "low"},
        )
    except Exception as error:
        if "reasoning" not in str(error).lower():
            raise
        result = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
        )
    return result.choices[0].message.content or ""


def rate_limit_wait(error):
    """Seconds Groq asks us to wait, or None if it is not a rate-limit error."""
    msg = str(error)
    if "429" not in msg:
        return None
    found = re.search(r"try again in (?:(\d+)m)?(\d+(?:\.\d+)?)s", msg)
    if not found:
        return None
    return int(found.group(1) or 0) * 60 + float(found.group(2))


def ask_model(messages, temperature=0.55):
    """Main model. Short rate limit: wait and retry. Daily limit: backup model."""
    try:
        return ask_once(messages, None, temperature)
    except Exception as error:
        wait = rate_limit_wait(error)
        if wait is None:
            raise
        if wait <= 40:
            time.sleep(wait + 1)
            return ask_once(messages, None, temperature)
        st.session_state.used_backup = True
        return ask_once(messages, SMALL_MODEL, temperature)


def ask_small(messages, max_tokens=600):
    """Helper model for small jobs. Its Groq daily limit is separate."""
    try:
        try:
            result = client.chat.completions.create(
                model=SMALL_MODEL,
                messages=messages,
                max_tokens=max_tokens,
                temperature=0.2,
                extra_body={"reasoning_effort": "low"},
            )
        except Exception as error:
            if "reasoning" not in str(error).lower():
                raise
            result = client.chat.completions.create(
                model=SMALL_MODEL,
                messages=messages,
                max_tokens=max_tokens,
                temperature=0.2,
            )
        return result.choices[0].message.content or ""
    except Exception as error:
        text = str(error).lower()
        if "404" in text or "does not exist" in text or "decommission" in text:
            return ask_once(messages)
        raise


def has_devanagari(text):
    for ch in text:
        if "\u0900" <= ch <= "\u097F":
            return True
    return False


def to_urdu_script(text):
    try:
        result = client.chat.completions.create(
            model=MODEL_NAME,
            temperature=0.2,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Convert the given Hindi (Devanagari) text into Urdu script, "
                        "keeping the same words and meaning. "
                        "Output only the Urdu text and nothing else."
                    ),
                },
                {"role": "user", "content": text},
            ],
        )
        converted = (result.choices[0].message.content or "").strip()
        return converted if converted else text
    except Exception:
        return text


def transcribe(audio_bytes):
    options = {}
    code = LANG_CODES.get(mic_choice)
    if code:
        options["language"] = code
    result = client.audio.transcriptions.create(
        model=AUDIO_MODEL,
        file=("voice.wav", audio_bytes),
        response_format="verbose_json",
        temperature=0,
        prompt=HINTS.get(mic_choice, HINTS["Auto"]),
        **options,
    )
    detected = (getattr(result, "language", "") or "").lower()
    text = (result.text or "").strip()
    if not code and detected and detected not in ALLOWED_LANGS:
        return None
    return text


DEFAULT_VIDEO_QUESTION = (
    "اس ویڈیو کو غور سے دیکھیں اور سنیں، اور اردو میں تفصیل سے بتائیں کہ اس میں "
    "کیا ہو رہا ہے۔ وقت کے ساتھ ترتیب وار بتائیں، اور جو بولا گیا ہے وہ بھی۔"
)


def fmt_time(seconds):
    seconds = max(0, int(round(float(seconds or 0))))
    return "%d:%02d" % (seconds // 60, seconds % 60)


def decode_clip(raw):
    """Frames (JPEG bytes), their time labels and the sound (WAV bytes) of the uploaded video(s)."""
    frames, labels, firsts, seen = [], [], [], set()
    for item in (raw.get("frames") or [])[:MAX_VIDEO_FRAMES]:
        try:
            frames.append(base64.b64decode(item["data"].split(",", 1)[1]))
            label = fmt_time(item.get("t", 0))
            if item.get("v"):
                label = "Video %d · %s" % (item["v"], label)
            labels.append(label)
            if item.get("v", 1) not in seen:
                seen.add(item.get("v", 1))
                firsts.append(len(frames) - 1)
        except Exception:
            pass
    audios = []
    for entry in (raw.get("audios") or []):
        try:
            audios.append((str(entry.get("label") or ""), base64.b64decode(entry["data"].split(",", 1)[1])))
        except Exception:
            pass
    try:
        duration = float(raw.get("duration") or 0)
    except Exception:
        duration = 0.0
    return {
        "name": str(raw.get("name") or "video")[:120],
        "duration": duration,
        "frames": frames,
        "labels": labels,
        "firsts": firsts or ([0] if frames else []),
        "audio": audios[0][1] if audios else None,
        "audios": audios,
        "audio_note": str(raw.get("audioNote") or ""),
        "count": int(raw.get("count") or 1),
    }


def transcribe_clip(audio_bytes):
    """Speech of a video's sound track. Returns (text, error)."""
    try:
        options = {}
        code = LANG_CODES.get(mic_choice)
        if code:
            options["language"] = code
        result = client.audio.transcriptions.create(
            model=AUDIO_MODEL,
            file=("video.wav", audio_bytes),
            response_format="verbose_json",
            temperature=0,
            **options,
        )
        return (result.text or "").strip(), ""
    except Exception as error:
        return "", str(error)[:120]


def clip_block(limit):
    """The analysis of the uploaded video, attached to the user's message."""
    text = st.session_state.get("clip_text", "")
    if not text:
        return ""
    return (
        ("The user uploaded " + str(st.session_state.get("clip_count", 1))
         + " VIDEO files (" if st.session_state.get("clip_count", 1) > 1
         else "The user uploaded a VIDEO file (")
        + st.session_state.get("clip_name", "video")
        + "). It was analysed in two parts: a vision model described frames taken at "
        "evenly spaced times, and the sound was turned into text by speech "
        "recognition. You DO have this analysis, so use it.\n\n"
        "=== VIDEO ANALYSIS START ===\n" + text[:limit] + "\n=== VIDEO ANALYSIS END ===\n\n"
        "Rules: Answer from this analysis and give full details. Every frame has a TEXT "
        "line (words read on screen or on objects) and a SEEN line. Titles, names and "
        "labels printed on objects (for example a book's title on its cover) are in the "
        "TEXT lines of ANY frame: read all of them before saying a name is unknown, and "
        "if several frames show the same word, that word is the answer. For a question about "
        "a moment (for example 'at 0:30'), use the nearest frames and the speech around "
        "that time. You saw only some frames, not every second: if asked about something "
        "between frames, say it was not captured. Never identify real people from their "
        "faces. Names in the speech text may be misheard: keep them as written and say "
        "so if one looks wrong. When several videos were sent, every frame label says "
        "which video it belongs to (Video 1, Video 2...): consider ALL the videos, "
        "compare or combine them when the user asks, and say which video you mean. "
        "If the user gave no real question, write a detailed "
        "timeline of the video in Urdu script (what is seen and what is said, with "
        "times). Do not invent things that are not in the analysis."
    )


STUDY_RE = re.compile(
    r"(?i)(explain|explanation|concept|topic|definition|define\b|difference between|how does|"
    r"how do\b|why does|why do\b|derive|theorem|formula|homework|assignment|exam\b|notes\b|"
    r"chapter|lecture|lesson|study|numerical|solve|physics|chemistry|biology|\bmaths?\b|algebra|"
    r"calculus|geometry|trigonometry|equation|"
    r"سمجھا|سمجھ نہیں|وضاحت|تفصیل|کانسپٹ|ٹاپک|تعریف|فرق|نوٹس|امتحان|ہوم ورک|باب|فارمولا|"
    r"لیکچر|سبق|پڑھائی|حل کر|نیومریکل|فزکس|طبیعیات|کیمسٹری|کیمیا|بائیولوجی|حیاتیات|ریاضی|"
    r"الجبرا|جیومیٹری|مساوات|"
    r"samjha|samjhao|samajh|wazahat|tafseel|tafsil|\bfarq\b|riyazi)"
)

STUDY_RULES = (
    "\n\nSTUDY MODE: the user is studying or wants something explained. This overrides the "
    "default short-answer rule. Teach like an excellent, patient school teacher, not like a "
    "search engine.\n"
    "1) Begin with the answer in one or two plain sentences: what it is, in the simplest words.\n"
    "2) Then explain step by step from the basics. The first time a technical term appears, "
    "define it in simple words and keep the standard English term in brackets after the Urdu "
    "word, for example توانائی (Energy). Explain WHY, not only what.\n"
    "3) Give one everyday example or analogy. For formulas and numerical topics give a fully "
    "worked example: given data, formula, substitution with units, calculation, final answer.\n"
    "4) When it helps, add a short comparison table, a list of the key formulas, and one short "
    "'common mistakes' line. End with 'Key points' (3 to 5 short bullets). Optionally end "
    "with one short question that checks understanding.\n"
    "5) Layout: short headings (## ), short paragraphs of 2 to 3 sentences, bullet points, "
    "no walls of text, no filler, no apologies, and never repeat a sentence.\n"
    "6) Be accurate: use standard textbook definitions and terms (Pakistani school and college "
    "syllabus when the user mentions a class or board). Never invent facts, names, numbers, "
    "formulas or words. Re-check every calculation. If you are not sure of a fact, say so briefly.\n"
    "7) When writing Urdu script: use simple, natural, standard Urdu that a school student "
    "understands; short sentences; no literal word-for-word translation from English; never "
    "invent a word. If you do not know the proper Urdu term, write the English term in English "
    "letters. Keep masculine and feminine words and plurals in agreement. Check the spelling of "
    "every word before you send.\n"
    "8) Length: complete but focused, about 250 to 600 words (longer only for a big topic). If "
    "the question is only one small fact, answer briefly and clearly."
)

PROOFREAD_PROMPT = (
    "You are a careful Urdu proofreader. Fix ONLY these things in the text: spelling mistakes, "
    "words that do not exist in Urdu (replace with the correct standard Urdu word, or with the "
    "English term in English letters), wrong masculine/feminine or singular/plural agreement, "
    "and clear grammar errors. Do not add, remove, shorten, reorder or rephrase anything else. "
    "Keep all Markdown (#, *, |, lists), LaTeX ($...$), numbers, English words and line breaks "
    "exactly as they are. Output ONLY the corrected text, nothing else."
)


def proofread_urdu(text):
    """One quick spelling and grammar pass over an Urdu answer. Falls back to the original
    text if anything about the result looks unsafe (length, symbols or numbers changed)."""
    if not text or len(text) > 4500 or not re.search(r"[\u0600-\u06FF]", text):
        return text
    try:
        fixed = ask_once(
            [
                {"role": "system", "content": PROOFREAD_PROMPT},
                {"role": "user", "content": text},
            ],
            SMALL_MODEL,
            0.1,
        )
    except Exception:
        return text
    fixed = re.sub(r"(?s)<think>.*?</think>", "", fixed or "").strip()
    if not fixed:
        return text
    if not 0.88 <= len(fixed) / max(1, len(text)) <= 1.12:
        return text
    for symbol in ("$", "\\", "|", "#", "*", "`"):
        if fixed.count(symbol) != text.count(symbol):
            return text
    if re.findall(r"\d+", fixed) != re.findall(r"\d+", text):
        return text
    if fixed.count("\n") != text.count("\n"):
        return text
    return fixed


def tidy_text(text):
    """Removes invisible characters that let a line break fall inside a word."""
    if not text:
        return text
    return re.sub("[\u200b\u2060\ufeff\u00ad]", "", text)


def show_message(role, text, image=None, key=0, svg=None, explanation=None,
                 photos=None, sources=None, user_images=None):
    avatar = USER_AVATAR if role == "user" else BOT_AVATAR
    with st.chat_message(role, avatar=avatar):
        if role == "user":
            st.markdown('<span class="qa-u"></span>', unsafe_allow_html=True)
            for line in text.split("\n"):
                if line.strip():
                    safe_line = line.replace("]", "\\]")
                    st.markdown(":green[" + safe_line + "]")
            if user_images:
                st.image(user_images, width=480)
        elif svg:
            show_svg(svg, key)
            if explanation:
                st.markdown(explanation)
        elif photos:
            st.image(photos, width=240)
            st.caption(text)
            show_sources(sources, "📎 Sources")
        elif image:
            st.image(image)
            st.caption(text)
            image_download_button(image, key)
        else:
            st.markdown(tidy_text(text))
            show_sources(sources)


if st.session_state.messages:
    if st.button("➕ New chat", key="main_new_chat"):
        reset_chat_state()
        st.rerun()
else:
    st.markdown(
        '<div class="qa-welcome"><div class="qa-hello">👋 Welcome!</div>'
        '<div class="qa-hint">You can ask in Urdu, Roman Urdu or English.</div></div>',
        unsafe_allow_html=True,
    )

for index, message in enumerate(st.session_state.messages):
    show_message(
        message["role"],
        message["content"],
        message.get("image"),
        index,
        message.get("svg"),
        message.get("explanation"),
        message.get("photos"),
        message.get("sources"),
        message.get("images"),
    )

if st.session_state.messages and st.session_state.messages[-1].get("role") == "user":
    st.warning("⚠️ The last question did not get an answer (the page was refreshed, or you switched chat while it was thinking).")
    if st.button("🔁 Try again", key="retry_last"):
        last_message = st.session_state.messages[-1]
        if last_message.get("images") and not last_message.get("described"):
            st.session_state.retry_text = "جاری رکھیں"  # the photos are read again with this
        else:
            st.session_state.retry_text = st.session_state.messages.pop().get("content", "")
        st.rerun()

if pending_photos or clip_raw:
    notes = []
    if pending_photos:
        notes.append("📎 %d photo(s)" % len(pending_photos))
    if clip_raw:
        if clip_raw.get("count", 1) > 1:
            notes.append(
                "🎞️ %d videos (%s)"
                % (clip_raw.get("count", 1), str(clip_raw.get("name") or "")[:60])
            )
        else:
            notes.append(
                "🎞️ video %s (%s, %d frames%s)"
                % (
                    str(clip_raw.get("name") or "")[:30],
                    fmt_time(clip_raw.get("duration", 0)),
                    len(clip_raw.get("frames") or []),
                    ", with sound" if clip_raw.get("audio") else "",
                )
            )
    st.caption(" + ".join(notes) + " attached. Type your question below and send.")
    if clip_raw:
        send_clip = st.button(
            "▶️ Analyze the video now", key="clipsend_%d" % st.session_state.get("picker_n", 0)
        )
    if st.button("🗑️ Remove attached", key="rmphotos_%d" % st.session_state.get("picker_n", 0)):
        st.session_state.picker_n = st.session_state.get("picker_n", 0) + 1
        st.rerun()

try:
    prompt = st.chat_input(
        "Ask Quantum",
        accept_audio=True,
        accept_file="multiple",
        # No file_type filter on purpose: some phone cameras / file managers give
        # photos with an odd or missing extension and Streamlit marks those red.
        # prepare_image() below checks every file itself.
    )
except TypeError:
    prompt = st.chat_input("Ask Quantum", accept_audio=True)

camera_send = bool(send_cam and cam is not None)

retry_text = st.session_state.pop("retry_text", None)
if prompt or camera_send or send_picked or send_clip or retry_text:
    user_text = (prompt.text if prompt else "") or ""
    if retry_text and not user_text.strip():
        user_text = retry_text
    files = list(getattr(prompt, "files", None) or []) if prompt else []
    images = []

    if camera_send:
        files = [cam]
        user_text = (cam_text or "").strip()
        st.session_state.cam_n = st.session_state.get("cam_n", 0) + 1

    audio = getattr(prompt, "audio", None) if prompt else None
    if audio:
        try:
            spoken = transcribe(audio.getvalue())
            if spoken is None:
                st.warning(
                    "آواز کی زبان پہچانی نہیں گئی۔ اوپر Mic language میں "
                    "English یا اردو چن کر دوبارہ بولیں۔"
                )
            elif spoken:
                if has_devanagari(spoken):
                    spoken = to_urdu_script(spoken)
                user_text = (user_text + "\n" + spoken).strip()
        except Exception as error:
            st.error("Voice error: " + str(error))

    failed, video_skipped = [], []
    for file in files[:MAX_IMAGES]:
        if is_video_upload(file):
            video_skipped.append(getattr(file, "name", "video"))
            continue
        prepared = prepare_image(upload_bytes(file))
        if prepared:
            images.append(prepared)
        else:
            failed.append(
                getattr(file, "name", "file") + " [" + LAST_IMAGE_PROBLEM[0] + "]"
            )
    for raw in pending_photos[: max(0, MAX_IMAGES - len(images))]:
        prepared = prepare_image(raw)
        if prepared:
            images.append(prepared)
        else:
            failed.append("photo [" + LAST_IMAGE_PROBLEM[0] + "]")
    clip = None
    if clip_raw:
        clip = decode_clip(clip_raw)
        if not clip["frames"]:
            clip = None
            st.warning("ویڈیو کے فریم نہیں پڑھے جا سکے۔ کوئی اور ویڈیو آزمائیں۔")
    if pending_photos or clip_raw:
        st.session_state.picker_n = st.session_state.get("picker_n", 0) + 1
        if photo_picker is not None:  # hide the "attached" box right away (files are already taken)
            try:
                with bridge_box:
                    components.html(
                        "<script>try{var W=window.parent;"
                        "if(W.__qaTrayDone){W.__qaTrayDone();}}catch(e){}</script>",
                        height=0,
                    )
            except Exception:
                pass
    if len(files) > MAX_IMAGES:
        st.info("ایک وقت میں صرف پہلی %d تصاویر استعمال ہوتی ہیں۔" % MAX_IMAGES)
    if video_skipped:
        st.warning(
            "ویڈیو (" + "، ".join(video_skipped)[:120] + ") اس طرح نہیں پڑھی جا سکتی۔ "
            "ٹیکسٹ باکس کے بائیں طرف + بٹن دبا کر ویڈیو چنیں (یا ویڈیو کو "
            "ٹیکسٹ باکس پر ڈراپ کریں)، پھر اپنا سوال لکھ کر بھیجیں۔"
        )
    if failed:
        st.warning(
            "یہ فائلیں تصویر کے طور پر نہیں کھل سکیں: " + "، ".join(failed)
            + "۔ اگر یہ آئی فون کی HEIC تصویر ہے تو اسے jpg میں بدل کر بھیجیں۔"
        )
    if (files or pending_photos) and not images and not clip:
        st.stop()
    if not images and not clip and not files and not pending_photos and st.session_state.messages:
        # The last message had photos that were never read (the run was stopped, for
        # example because another message was sent meanwhile): read them now.
        orphan = st.session_state.messages[-1]
        if (
            orphan.get("role") == "user"
            and orphan.get("images")
            and not orphan.get("described")
            and user_text.strip()
        ):
            images = list(orphan["images"])[:MAX_IMAGES]
            user_text = (orphan.get("content", "") + "\n" + user_text).strip()
            st.session_state.messages.pop()
    if images and not user_text.strip():
        user_text = DEFAULT_IMAGE_QUESTION
    if clip and not user_text.strip():
        user_text = DEFAULT_VIDEO_QUESTION

    if not user_text.strip():
        st.stop()

    new_message = {"role": "user", "content": user_text}
    shown_images = list(images)
    if clip:
        new_message["content"] = (
            user_text + "\n\n🎞️ " + clip["name"] + " (" + fmt_time(clip["duration"]) + ")"
        )
        shown_images = images + [
            clip["frames"][i] for i in clip["firsts"] if i < len(clip["frames"])
        ]
        new_message["described"] = True  # the video is read in this same run
    if shown_images:
        new_message["images"] = shown_images
    st.session_state.messages.append(new_message)
    persist_chat()
    show_message("user", new_message["content"], user_images=shown_images)

    photo_followup = bool(
        (
            st.session_state.get("image_info")
            or st.session_state.get("reference_info")
            or st.session_state.get("clip_text")
        )
        and PHOTO_REF.search(user_text)
        and not DRAW_WORDS.search(user_text)
    )
    if (
        is_image_request(user_text)
        and not photo_followup
        and not find_youtube_id(user_text)
        and not images
        and not clip
    ):
        with st.chat_message("assistant", avatar=BOT_AVATAR):
            with st.spinner("🎨 تصویر بن رہی ہے..."):
                kind, plan = make_image_plan(st.session_state.messages)
                img, svg, img_err, expl = None, None, "", ""
                photos, photo_sources = [], []
                picture_note = ""
                if kind == "PICTURE":
                    wanted_words = extract_picture_texts(user_text)
                    if wanted_words:
                        img, picture_note, img_err = make_text_picture(plan, wanted_words)
                    else:
                        img, img_err = generate_image(plan)
                elif kind == "PHOTO":
                    photos, photo_sources, img_err = find_photos(plan)
                elif kind == "DIAGRAM":
                    svg, expl, img_err = generate_diagram(plan, user_text)
                    expl = fix_math(expl) if expl else ""
            slot = len(st.session_state.messages)
            if kind == "REFUSE":
                st.warning("معذرت، اس قسم کی تصویر نہیں بنائی جا سکتی۔")
                st.session_state.messages.pop()
                st.stop()
            elif img:
                st.image(img)
                st.caption("🎨 " + plan + (("\n\n" + picture_note) if picture_note else ""))
                image_download_button(img, slot)
                st.session_state.messages.append(
                    {
                        "role": "assistant",
                        "content": "🎨 [Image generated] " + plan,
                        "image": img,
                    }
                )
                persist_chat()
                st.stop()
            elif svg:
                show_svg(svg, slot)
                if expl:
                    st.markdown(expl)
                st.session_state.messages.append(
                    {
                        "role": "assistant",
                        "content": "📊 [Diagram generated] " + plan,
                        "svg": svg,
                        "explanation": expl,
                    }
                )
                persist_chat()
                st.stop()
            elif photos:
                st.image(photos, width=240)
                st.caption("📷 " + plan)
                show_sources(photo_sources, "📎 Sources")
                st.session_state.messages.append(
                    {
                        "role": "assistant",
                        "content": "📷 [Photos] " + plan,
                        "photos": photos,
                        "sources": photo_sources,
                    }
                )
                persist_chat()
                st.stop()
            elif kind:
                st.error(
                    ("⚠️ تصاویر نہیں مل سکیں: " if kind == "PHOTO"
                     else "⚠️ تصویر نہیں بن سکی: ") + img_err
                )
                st.session_state.messages.pop()
                st.stop()
            # kind == "": not an image request after all, continue normally

    edit_source = None
    if not clip and EDIT_CUES.search(user_text) and not find_youtube_id(user_text):
        edit_source = images[0] if images else recent_picture_source(st.session_state.messages)
    if edit_source:
        edit_plan = {}
        with st.spinner("🖌️ ..."):
            edit_plan = make_edit_plan(user_text)
        if edit_plan.get("edit"):
            with st.chat_message("assistant", avatar=BOT_AVATAR):
                with st.spinner("🖌️ تصویر ایڈٹ ہو رہی ہے..."):
                    edited, edit_note, edit_err = edit_picture(edit_source, edit_plan)
                slot = len(st.session_state.messages)
                if edited:
                    st.image(edited)
                    st.caption("🖌️ " + edit_plan["instruction"] + (("\n\n" + edit_note) if edit_note else ""))
                    image_download_button(edited, slot)
                    st.session_state.messages.append(
                        {
                            "role": "assistant",
                            "content": "🖌️ [Image edited] " + edit_plan["instruction"],
                            "image": edited,
                        }
                    )
                    persist_chat()
                else:
                    st.error("⚠️ تصویر ایڈٹ نہیں ہو سکی: " + str(edit_err))
                    st.session_state.messages.pop()
            st.stop()

    recent = st.session_state.messages[-MAX_HISTORY:]

    with st.chat_message("assistant", avatar=BOT_AVATAR):
        text_box = st.container()
        speak_box = st.container()
        answer = None
        search_note = ""
        video_note = ""
        sources = []
        image_read = ""
        fresh_reference = False

        with text_box:
            with st.spinner("Thinking..."):
                try:
                    extra = ""
                    video_note = ""
                    image_note = ""
                    if clip:
                        clip_slot = st.empty()
                        from concurrent.futures import ThreadPoolExecutor as _Pool

                        with _Pool(max_workers=max(1, len(clip["audios"]))) as _sound_pool:
                            # the sound is turned into text while the frames are being read
                            sound_jobs = [
                                (label, _sound_pool.submit(transcribe_clip, data))
                                for label, data in clip["audios"]
                            ]
                            frame_text, frame_err = describe_images(
                                clip["frames"],
                                user_text,
                                on_progress=lambda done, total: clip_slot.caption(
                                    "🎞️ Looking at video frames: %d of %d" % (done, total)
                                ),
                                labels=clip["labels"],
                                kind="video",
                                limit=MAX_VIDEO_FRAMES,
                            ) or ("", "no result")
                            spoken_text, speech_err = "", ""
                            if sound_jobs:
                                clip_slot.caption("🔊 Finishing the sound...")
                                spoken_parts, speech_errors = [], []
                                for label, job in sound_jobs:
                                    part_text, part_err = job.result()
                                    if part_text:
                                        spoken_parts.append(
                                            (label + ":\n" if label and len(sound_jobs) > 1 else "")
                                            + part_text[: max(1500, 4500 // len(sound_jobs))]
                                        )
                                    elif part_err:
                                        speech_errors.append(part_err)
                                spoken_text = "\n\n".join(spoken_parts)
                                speech_err = "; ".join(speech_errors)
                        clip_slot.empty()
                        if frame_text or spoken_text:
                            sections = re.split(r"\n\n(?=FRAME at )", frame_text)
                            frame_text = "\n\n".join(s[:900] for s in sections)
                            parts = [
                                (
                                    "VIDEO FILE: %s, length %s"
                                    if clip["count"] == 1
                                    else "%d VIDEO FILES: %%s, total length %%s" % clip["count"]
                                ) % (clip["name"], fmt_time(clip["duration"]))
                            ]
                            seen_text = []
                            for section in sections:
                                found = re.search(
                                    r"(?is)TEXT\s*:\s*(.*?)(?=\n\s*SEEN\s*:|\Z)", section
                                )
                                value = re.sub(r"\s+", " ", found.group(1)).strip() if found else ""
                                if value and value.strip("[]. ").lower() not in ("none", "no text"):
                                    if value not in seen_text:
                                        seen_text.append(value)
                            if seen_text:
                                parts.append(
                                    "ALL TEXT READ IN THE FRAMES (put together): "
                                    + " | ".join(seen_text)[:900]
                                )
                            if frame_text:
                                parts.append("WHAT IS SEEN (frames at these times):\n" + frame_text)
                            if spoken_text:
                                parts.append("WHAT IS HEARD (speech in the video):\n" + spoken_text[:4500])
                            else:
                                parts.append(
                                    "WHAT IS HEARD: no speech text ("
                                    + (speech_err or clip["audio_note"] or "no sound")
                                    + ")."
                                )
                            st.session_state.clip_text = "\n\n".join(parts)
                            st.session_state.clip_name = clip["name"]
                            st.session_state.clip_count = clip["count"]
                            st.session_state.clip_frames = clip["frames"]
                            st.session_state.clip_labels = clip["labels"]
                            st.session_state.clip_turn = len(st.session_state.messages)
                            video_note = "🎞️ Video analyzed (%d frames%s)" % (
                                len(clip["frames"]), ", with speech" if spoken_text else ""
                            )
                        else:
                            st.session_state.pop("clip_text", None)
                            video_note = "⚠️ Video analysis failed: " + frame_err
                            extra += (
                                "\n\nThe user sent a video but it could not be analyzed. "
                                "Do NOT guess what it shows; tell the user honestly."
                            )
                    if images:
                        status_slot = st.empty()
                        description, vision_error = describe_images(
                            images,
                            user_text,
                            on_progress=lambda done, total: status_slot.caption(
                                "🖼️ Reading photos: %d of %d" % (done, total)
                            ),
                        ) or ("", "no result")
                        status_slot.empty()
                        if description:
                            new_message["described"] = True
                            image_read = description
                            if wants_pattern(user_text):
                                st.session_state.reference_info = description
                                st.session_state.reference_task = user_text
                                st.session_state.pop("image_info", None)
                                fresh_reference = True
                                image_note = "📌 Reference example saved"
                            else:
                                st.session_state.image_info = description
                                image_note = "🖼️ Image analyzed"
                            if unclear_score(description) >= 3:
                                image_note += " (parts unclear: retake closer, brighter, straighter)"
                        else:
                            st.session_state.pop("image_info", None)
                            image_note = "⚠️ Image analysis failed: " + vision_error
                            extra += (
                                "\n\nThe user sent a photo but it could not be "
                                "analyzed. Do NOT guess what it shows; tell the "
                                "user honestly that the photo could not be read."
                            )
                    n_media = len(images) + (clip["count"] if clip else 0)
                    if n_media > 1:
                        extra += (
                            "\n\nThe user sent several files together (%d photos and %d videos). "
                            "Think about ALL of them together before answering: refer to each one "
                            "by its number (Photo 1, Video 2...), compare them or find what links "
                            "them when that helps, and do not skip any file. Answer exactly what "
                            "the user asked." % (len(images), clip["count"] if clip else 0)
                        )
                    vid = find_youtube_id(user_text)
                    if vid and vid != st.session_state.get("video_id"):
                        for key in ("video_id", "video_text", "video_title"):
                            st.session_state.pop(key, None)
                        transcript, yt_err = youtube_transcript(vid) or ("", "no result returned")
                        if transcript:
                            st.session_state.video_id = vid
                            st.session_state.video_text = transcript
                            st.session_state.video_title = youtube_title(vid)
                            video_note = "🎬 YouTube transcript loaded"
                        else:
                            video_note = "⚠️ YouTube transcript failed: " + yt_err
                    clip_followup = bool(
                        st.session_state.get("clip_text")
                        and not clip
                        and (
                            re.search(r"(?i)video|ویڈیو|clip|frame|فریم|کلپ", user_text)
                            or (
                                len(user_text) <= 160
                                and len(st.session_state.messages)
                                - st.session_state.get("clip_turn", 0) <= 8
                                and not re.search(
                                    r"(?i)search|google|سرچ|گوگل|news|خبر|latest|تازہ|قیمت|price|weather|موسم",
                                    user_text,
                                )
                            )
                        )
                    )
                    if (
                        clip_followup
                        and st.session_state.get("clip_frames")
                        and re.search(
                            r"(?i)نام|name|title|عنوان|لکھا|written|text|brand|برانڈ|کمپنی|company|"
                            r"کون سی|کون سا|which|مصنف|author|پڑھ|read|number|نمبر|رنگ|colou?r|کتنے|how many",
                            user_text,
                        )
                    ):
                        # a detail question: look at the saved frames again, focused on it
                        all_frames = st.session_state.clip_frames
                        all_labels = st.session_state.get("clip_labels", [])
                        picks = sorted({int(i * len(all_frames) / min(4, len(all_frames))) for i in range(min(4, len(all_frames)))})
                        look_slot = st.empty()
                        look_slot.caption("🔎 Looking at the video frames again...")
                        look_text, _look_err = describe_images(
                            [all_frames[i] for i in picks],
                            user_text,
                            labels=[all_labels[i] if i < len(all_labels) else "?" for i in picks],
                            kind="video",
                        ) or ("", "")
                        look_slot.empty()
                        if look_text:
                            extra += (
                                "\n\nA NEW CLOSER LOOK AT THE VIDEO FRAMES, made just now for the "
                                "user's question. Trust its TEXT lines:\n" + look_text[:3500]
                            )
                    if vid or images or clip or clip_followup:
                        plan, qwarn = None, ""
                    else:
                        plan, qwarn = make_search_plan(st.session_state.messages) or (
                            None, "⚠️ search check returned nothing"
                        )
                    query = plan["queries"][0] if plan else ""
                    if plan:
                        info, err, found_sources = web_context(
                            plan["queries"], plan["steam"]
                        ) or ("", "no result returned", [])
                        if info:
                            sources = found_sources
                            search_note = "🔎 Web search: " + " | ".join(plan["queries"])
                            if plan["steam"]:
                                search_note += " | Steam store: " + plan["steam"]
                            extra = (
                                "\n\nFRESH WEB SEARCH RESULTS (searched today, "
                                + today + ", for: " + "; ".join(plan["queries"])
                                + "):\n" + info
                                + "\n\nHow to use these results: rely on them, not "
                                "on your memory, and ignore earlier answers in this "
                                "chat that disagree. Give the concrete facts you "
                                "find (exact prices with currency, dates, names, "
                                "editions) and say where they come from. Prices and "
                                "offers change and differ by region, so say 'as "
                                "listed' and name the region when known. If the "
                                "results are incomplete or conflict, still share the "
                                "best information you have and say clearly what is "
                                "uncertain; never answer only 'I cannot find it'. "
                                "Lines marked STEAM STORE LIVE DATA are the most "
                                "reliable source for Steam prices."
                            )
                        else:
                            search_note = "⚠️ Search failed: " + (err or "no results")
                    if vid and not st.session_state.get("video_text"):
                        extra += (
                            "\n\nThe user shared a YouTube link but its transcript "
                            "could not be read. Do NOT guess what the video "
                            "contains. Tell the user honestly that you could not "
                            "read this video."
                        )
                    if not query and not qwarn and not vid and not images and not clip:
                        search_note = "ℹ️ No web search for this question"
                    search_note = (
                        video_note + "  " + image_note + "  " + qwarn + "  " + search_note
                    ).strip()
                    has_video = bool(
                        st.session_state.get("video_text") or st.session_state.get("clip_text")
                    )
                    history_chars = (
                        HISTORY_CHARS_WITH_VIDEO if has_video else HISTORY_CHARS
                    )

                    study = bool(
                        STUDY_RE.search(user_text)
                        and not wants_pattern(user_text)
                        and not clip
                    )
                    study_temp = 0.3 if study else None
                    if study:
                        extra += STUDY_RULES
                        search_note = (search_note + "  🎓 Study mode").strip()

                    def attempt(video_limit, hist_chars, summary_chars=900,
                                more="", temp=None):
                        all_messages = st.session_state.messages
                        start = max(
                            st.session_state.get("summary_upto", 0),
                            len(all_messages) - MAX_HISTORY,
                        )
                        history = trim_history(
                            all_messages[min(start, len(all_messages) - 1):], hist_chars
                        )
                        video_text = video_block(video_limit)
                        image_text = image_block(
                            3500 if video_limit >= VIDEO_CTX_CHARS else 1500,
                            fresh_reference,
                        )
                        many_videos = st.session_state.get("clip_count", 1) > 1
                        clip_text = clip_block(
                            (12000 if many_videos else 9000)
                            if video_limit >= VIDEO_CTX_CHARS else (2400 if many_videos else 1800)
                        )
                        prefix = "\n\n".join(
                            t for t in (video_text, clip_text, image_text) if t
                        )
                        if prefix and history:
                            last = history[-1]
                            history[-1] = {
                                "role": last["role"],
                                "content": (
                                    prefix + "\n\nUSER MESSAGE:\n" + last["content"]
                                ),
                            }
                        system = system_text + extra + summary_block(summary_chars) + more
                        to_send = [{"role": "system", "content": system}] + history
                        use_temp = temp or study_temp
                        return fix_math(
                            ask_model(to_send, use_temp) if use_temp else ask_model(to_send)
                        )

                    try:
                        answer = attempt(VIDEO_CTX_CHARS, history_chars)
                    except Exception as first_error:
                        too_big = (
                            "413" in str(first_error)
                            or "too large" in str(first_error).lower()
                        )
                        if not too_big:
                            raise
                        answer = attempt(2500, 1200, 400)
                        search_note = (search_note + "  ✂️ Context shortened").strip()
                    if st.session_state.pop("used_backup", False):
                        search_note = (
                            search_note + "  ↪️ Backup model (main daily limit reached)"
                        ).strip()
                    previous_answer = last_answer_text(st.session_state.messages)
                    if previous_answer and too_similar(answer, previous_answer):
                        try:
                            retry = attempt(
                                VIDEO_CTX_CHARS, history_chars, 900,
                                repeat_warning(previous_answer), 0.9,
                            )
                            if retry.strip() and not too_similar(retry, previous_answer):
                                answer = retry
                                search_note = (
                                    search_note + "  🔁 Avoided repeating the last answer"
                                ).strip()
                        except Exception:
                            pass
                    if study and answer and re.search(r"[\u0600-\u06FF]", answer):
                        answer = proofread_urdu(answer)
                except Exception as error:
                    st.session_state.messages.pop()
                    msg = str(error)
                    if "429" in msg or "rate limit" in msg.lower():
                        if "(TPD)" in msg:
                            kind = "روزانہ"
                        elif "(TPM)" in msg:
                            kind = "فی منٹ"
                        else:
                            kind = "روزانہ یا فی منٹ"
                        wait = rate_limit_wait(error)
                        if wait is None:
                            when = "کچھ دیر"
                        elif wait >= 60:
                            when = "تقریباً " + str(int(wait // 60) + 1) + " منٹ"
                        else:
                            when = "تقریباً " + str(int(wait) + 1) + " سیکنڈ"
                        st.error(
                            "⏳ Groq کی " + kind + " مفت حد پوری ہو گئی ہے۔ "
                            + when + " بعد دوبارہ کوشش کریں۔"
                        )
                    else:
                        st.error("Error: " + msg)
                        st.code(traceback.format_exc()[-700:])

        if answer is not None:
            if speak_on and answer.strip():
                with speak_box:
                    components.html(speak_html(answer), height=48)
            with text_box:
                st.markdown('<span class="qa-new"></span>', unsafe_allow_html=True)
                st.markdown(tidy_text(answer))
                if search_note:
                    st.caption(search_note)
                show_sources(sources)
                if image_read:
                    with st.expander("🖼️ What I read from your photo"):
                        st.text(image_read)
                if video_note.startswith("🎬") and st.session_state.get("video_text"):
                    with st.expander("📄 Video transcript (check names here)"):
                        st.write(st.session_state.video_text)
            st.session_state.messages.append(
                {"role": "assistant", "content": answer, "sources": sources}
            )
            update_summary()
            persist_chat()
