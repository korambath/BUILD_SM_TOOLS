"""
Voice / vision / desktop / document assistant for macOS, powered by OpenAI.

    Speech-to-text  : OpenAI Whisper (local)
    Voice detection : Silero VAD (local) - just talk, no key to press
    Language/vision : OpenAI GPT, with web search and web page reading
    Text-to-speech  : macOS `say`
    PDF rendering   : PyMuPDF

Menu options:

     1. Voice conversation
     2. Typed conversation
     3. Analyze an image (typed questions)
     4. Voice + image
     5. Camera + voice
     6. Desktop + voice
     7. Clear conversation
     8. PDF -> Markdown
     9. Table (PDF page or image) -> CSV
    10. Show me a device: identify it, ask questions, find its manual
    11. Ask about documents (PDF, CSV, Markdown, text, image)
     o. Output: read answers aloud / screen only / ask each time
     s. Web search on/off

Inside any option you can return to the main menu by typing `back`
(typed options), saying "go back" / "done" (voice options), or
pressing Ctrl+C.

Run:

    uv run python src-openai/audio_vis_desktop_pdf_csv_md_search_openai.py
    uv run python src-openai/audio_vis_desktop_pdf_csv_md_search_openai.py --output screen

See the README.md in the project root for setup and usage.
"""

import argparse
import base64
import csv
import io
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx2
import openai
from dotenv import load_dotenv
from PIL import Image, ImageOps

# cv2, numpy, sounddevice, torch, whisper and pymupdf are imported where they
# are used, so the menu opens quickly and typed options don't need audio.


# ============================================================
# Environment and configuration
# ============================================================

# The first file that sets a variable wins. ~/.config/.env goes first so an older
# key in a .env file of a parent folder is not picked up.
load_dotenv(Path.home() / ".config" / ".env")
load_dotenv()

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6.2-sol")

# How much the model reasons before answering: low, medium, high, xhigh or max.
OPENAI_EFFORT = os.getenv("OPENAI_EFFORT", "low")
CONVERSION_EFFORT = os.getenv("CONVERSION_EFFORT", "medium")

# Upper bound only. Reasoning counts toward it.
MAX_OUTPUT_TOKENS = int(os.getenv("OPENAI_MAX_OUTPUT_TOKENS", "32768"))

# Searches plus pages opened, per answer.
WEB_SEARCH_MAX_USES = int(os.getenv("WEB_SEARCH_MAX_USES", "5"))
MANUAL_SEARCH_MAX_USES = 10

# Previous question/answer pairs sent with each new question.
HISTORY_TURNS = int(os.getenv("HISTORY_TURNS", "10"))

# Uploaded files delete themselves after 48 hours (sooner on a clean exit).
FILE_EXPIRY_SECONDS = 48 * 3600

# Output modes
#   "speak"  - print the answer and read it aloud as it arrives
#   "screen" - print the answer only
#   "ask"    - print the answer, then ask whether to read it aloud
OUTPUT_MODES = ("speak", "screen", "ask")

# Audio
SAMPLE_RATE = 16000
VAD_CHUNK_SIZE = 512                # what Silero expects at 16 kHz
VAD_THRESHOLD = float(os.getenv("VAD_THRESHOLD", "0.5"))
SILENCE_DURATION = float(os.getenv("SILENCE_DURATION", "1.2"))
MIN_SPEECH_DURATION = 0.2           # shorter sounds are ignored
MAX_RECORDING_DURATION = 60.0
PRE_ROLL_CHUNKS = 10                # ~0.3 s kept from before speech starts
YES_NO_TIMEOUT = 8.0

WHISPER_MODEL_NAME = os.getenv("WHISPER_MODEL", "base")
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "en")

# Images: longest side in pixels before sending
CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "0"))
CAMERA_MAX_SIDE = int(os.getenv("IMAGE_MAX_SIDE", "1024"))
DETAIL_MAX_SIDE = 2048              # device photos, desktop, image files
MAX_DEVICE_PHOTOS = 5

# Documents
PDF_RENDER_DPI = 150
TABLE_RENDER_DPI = 200
MAX_PDF_BYTES = 50 * 1024 * 1024    # OpenAI's limit for one file
LARGE_PDF_PAGE_WARNING = 30
# Longer PDFs are sent as text only, which is far cheaper than page images.
FULL_PDF_MAX_PAGES = 30
MAX_MANUAL_BYTES = 60 * 1024 * 1024
READ_BACK_MAX_TABLE_ROWS = 10

SCRIPT_DIR = Path(__file__).resolve().parent
CAMERA_IMAGE_FILE = SCRIPT_DIR / "camera_capture.jpg"
MANUALS_DIR = SCRIPT_DIR / "manuals"

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
TEXT_SUFFIXES = {".csv", ".tsv", ".md", ".txt", ".html", ".htm", ".xml", ".json",
                 ".py", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".rst",
                 ".yaml", ".yml", ".log"}
DOCUMENT_SUFFIXES = {".pdf"} | TEXT_SUFFIXES | IMAGE_SUFFIXES


# ============================================================
# Commands understood inside every option
# ============================================================

BACK_WORDS = {"back", "b", "menu", "main menu", "q", "quit", "exit"}

STOP_PHRASES = {
    "done", "stop", "quit", "exit", "stop listening", "goodbye", "good bye",
    "bye", "back", "go back", "menu", "main menu", "go to menu",
    "go to main menu", "go to the main menu", "return to menu", "next option",
}

SPEAK_PHRASES = {"speak", "read aloud", "read out loud", "read answers aloud",
                 "read the answers aloud", "speech on", "voice on"}
SCREEN_PHRASES = {"screen", "screen only", "display only", "text only",
                  "stop reading", "dont read aloud", "do not read aloud",
                  "speech off", "voice off", "mute"}
CLEAR_PHRASES = {"clear", "clear conversation", "clear the conversation"}

YES_WORDS = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "please",
             "read", "go", "absolutely", "definitely"}
NO_WORDS = {"no", "nope", "nah", "dont", "skip", "not", "never", "cancel",
            "stop", "done", "back"}


# ============================================================
# Shared state
# ============================================================

@dataclass
class State:
    output_mode: str = "speak"
    search: bool = True
    voice_input: bool = False       # is the current option voice driven?
    next_text: str = ""             # said instead of yes/no: handle it next
    conversation: list = field(default_factory=list)    # options 1-6
    uploads: set = field(default_factory=set)           # files to delete
    last_sources: dict = field(default_factory=dict)    # {url: title}


state = State()
CLIENT: openai.OpenAI | None = None       # created in main()


class MicrophoneError(Exception):
    """Raised when the microphone cannot be used."""


# ============================================================
# Small console helpers
# ============================================================

def print_header(title):
    print("\n" + "=" * 60)
    print(title.center(60).rstrip())
    print("=" * 60 + "\n")


def normalize_spoken(text):
    """Lowercase and remove punctuation, so "Go back." matches "go back"."""
    return " ".join(re.sub(r"[^\w\s]", "", text.lower()).split())


def ask_yes_no(prompt, default=False):
    """Yes/no question on the keyboard. ENTER picks the default."""
    suffix = " [Y/n]: " if default else " [y/N]: "
    while True:
        try:
            reply = input(prompt + suffix).strip().lower()
        except EOFError:
            print()
            return False
        if not reply:
            return default
        if reply in {"y", "yes"}:
            return True
        if reply in {"n", "no"} or reply in BACK_WORDS:
            return False
        print("Please answer y or n.")


def clean_path_text(text):
    """Tidy a typed or dragged path: strip quotes, un-escape "My\\ File.pdf"."""
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    return re.sub(r"\\(.)", r"\1", text)


def prompt_for_path(label, allowed_suffixes):
    """Ask for an existing file. Returns a Path, or None for 'back'."""
    print(f"\n{label}:")
    print("  Accepted: " + ", ".join(sorted(allowed_suffixes)))
    print("  Tip: you can drag a file from Finder into this window,")
    print("  or press ENTER to choose it in a dialog. Type 'back' to leave.\n")
    while True:
        text = input("Path: ").strip()
        if text.lower() in BACK_WORDS:
            return None
        if not text:
            text = choose_file_dialog(label)
            if not text:
                print("No file chosen.")
                continue
            path = Path(text)
        else:
            path = Path(clean_path_text(text)).expanduser().resolve()
        if not path.is_file():
            print(f"❌ File not found: {path}")
        elif path.suffix.lower() not in allowed_suffixes:
            print(f"❌ Unsupported file type: {path.suffix or '(none)'}")
        else:
            return path


def choose_file_dialog(label):
    """macOS file picker. Returns a path string, or "" if cancelled."""
    script = ('on run argv\nreturn POSIX path of '
              '(choose file with prompt (item 1 of argv))\nend run')
    result = subprocess.run(["osascript", "-e", script, label],
                            capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else ""


def ask_output_path(default_path):
    """Ask where to save a file. Returns a Path, or None for 'back'."""
    default_path = Path(default_path)
    while True:
        print(f"\nOutput file: {default_path}")
        text = input("Save as (ENTER for default, or type a path): ").strip()
        if text.lower() in BACK_WORDS:
            return None
        path = default_path
        if text:
            path = Path(clean_path_text(text)).expanduser().resolve()
            if path.is_dir():
                path = path / default_path.name
            if not path.suffix:
                path = path.with_suffix(default_path.suffix)
        if not path.parent.exists():
            print(f"❌ Folder does not exist: {path.parent}")
        elif not path.exists() or ask_yes_no(
                f"⚠️  {path.name} already exists. Overwrite?"):
            return path


def open_file(target):
    """Open a file or web address with its default macOS application."""
    subprocess.run(["open", str(target)], check=False)


# ============================================================
# Text-to-speech
# ============================================================

def clean_for_speech(text):
    """Remove Markdown symbols and web addresses that sound bad read aloud."""
    text = re.sub(r"^\W*MANUAL:.*$", "", text, flags=re.M)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"```.*?```", " (code block omitted) ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\s*\|?\s*:?-{3,}.*$", "", text, flags=re.M)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.M)
    text = re.sub(r"[*`~$]+", "", text.replace("|", ", "))
    text = re.sub(r"[ \t]+", " ", text).replace(" ,", ",")
    text = re.sub(r"^[ \t,]+|[ \t,]+$", "", text, flags=re.M)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


class Speaker:
    """Speaks queued text in the background with macOS `say`.

    Text that piles up while something is being spoken is joined into one
    `say` call, which keeps the pauses between sentences short.
    """

    def __init__(self):
        self._queue = queue.Queue()
        self._lock = threading.Lock()
        self._process = None
        self._generation = 0        # raised by stop() to drop older text
        threading.Thread(target=self._run, daemon=True).start()

    def say(self, text):
        text = clean_for_speech(text)
        if text:
            self._queue.put((self._generation, text))

    def _run(self):
        while True:
            items = [self._queue.get()]
            while True:
                try:
                    items.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            try:
                self._speak(items)
            except Exception as exc:
                print(f"\n⚠️ Could not speak: {exc}")
            finally:
                for _ in items:
                    self._queue.task_done()

    def _speak(self, items):
        with self._lock:
            text = " ".join(t for g, t in items if g == self._generation)
            if not text:
                return
            # stdin avoids the command-line length limit. The new session
            # keeps Ctrl+C in our hands instead of killing `say` directly.
            process = self._process = subprocess.Popen(
                ["say", "-f", "-"], stdin=subprocess.PIPE, text=True,
                stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            process.communicate(text)
        except BrokenPipeError:
            pass
        with self._lock:
            self._process = None

    def stop(self):
        """Stop talking and forget everything still waiting."""
        with self._lock:
            self._generation += 1
            if self._process is not None:
                self._process.terminate()

    def wait(self):
        """Wait until everything is spoken. Ctrl+C stops the speech only."""
        try:
            while self._queue.unfinished_tasks:
                time.sleep(0.05)
        except KeyboardInterrupt:
            self.stop()
            print("\n🔇 Speech stopped. (Ctrl+C again returns to the menu.)")


speaker = Speaker()


def speak_and_wait(text):
    speaker.say(text)
    speaker.wait()


def offer_read_back(text, what="the answer", default=True):
    """In "ask" mode: ask whether to read `text` aloud, then read it."""
    if state.voice_input:
        wanted = ask_yes_no_by_voice(f"Would you like me to read {what} aloud?")
    else:
        wanted = ask_yes_no(f"🔊 Read {what} aloud?", default=default)
    if wanted:
        print("🔊 Reading aloud ... (Ctrl+C to stop)")
        speak_and_wait(text)


def set_output_mode(mode):
    state.output_mode = mode
    print({
        "speak": "🔊 Answers will be shown and read aloud.",
        "screen": "🖥️  Answers will be shown on the screen only.",
        "ask": "❓ I'll ask before reading an answer aloud.",
    }[mode])


# ============================================================
# Listening: Silero VAD + Whisper
# ============================================================

_vad_model = None
_whisper_model = None


def load_speech_models():
    """Load Silero VAD and Whisper the first time a voice option is used."""
    global _vad_model, _whisper_model
    if _whisper_model is not None:
        return
    print(f"⏳ Loading speech models (Whisper '{WHISPER_MODEL_NAME}') ...")
    import whisper
    from silero_vad import load_silero_vad
    _vad_model = load_silero_vad()
    _whisper_model = whisper.load_model(WHISPER_MODEL_NAME)
    print("✅ Speech models ready.")


def microphone_chunks():
    """Yield 512-sample float32 chunks from the microphone."""
    import sounddevice as sd
    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                            blocksize=VAD_CHUNK_SIZE) as stream:
            while True:
                audio, _overflowed = stream.read(VAD_CHUNK_SIZE)
                yield audio[:, 0].copy()
    except sd.PortAudioError as exc:
        raise MicrophoneError(str(exc)) from exc


def listen_for_speech(start_timeout=None):
    """Wait for speech, record it, and stop when the speaker goes silent.

    Returns the audio, or None if nothing usable was heard (or no speech
    started within start_timeout seconds).
    """
    import numpy as np
    import torch

    _vad_model.reset_states()
    chunk_seconds = VAD_CHUNK_SIZE / SAMPLE_RATE
    pre_roll = deque(maxlen=PRE_ROLL_CHUNKS)
    recorded = []
    waited = voiced = silence = 0.0

    print("\n🎤 Listening ... (just talk)", flush=True)
    chunks = microphone_chunks()
    try:
        for audio in chunks:
            with torch.no_grad():
                probability = _vad_model(torch.from_numpy(audio), SAMPLE_RATE).item()
            is_speech = probability >= VAD_THRESHOLD

            if not recorded:
                pre_roll.append(audio)
                if is_speech:
                    print("🗣️  Speech detected ...", flush=True)
                    recorded.extend(pre_roll)
                    voiced = chunk_seconds
                else:
                    waited += chunk_seconds
                    if start_timeout is not None and waited >= start_timeout:
                        return None
                continue

            recorded.append(audio)
            if is_speech:
                voiced += chunk_seconds
                silence = 0.0
            else:
                silence += chunk_seconds
            if silence >= SILENCE_DURATION:
                break
            if len(recorded) * chunk_seconds >= MAX_RECORDING_DURATION:
                print("⚠️ Maximum recording length reached.")
                break
    finally:
        chunks.close()              # releases the microphone

    if voiced < MIN_SPEECH_DURATION:
        print("(That was too short to be speech.)")
        return None
    return np.concatenate(recorded)


def listen_and_transcribe(start_timeout=None):
    """Listen for one utterance. Returns its text, or None."""
    audio = listen_for_speech(start_timeout)
    if audio is None:
        return None
    print("📝 Transcribing ...", flush=True)
    result = _whisper_model.transcribe(
        audio, language=WHISPER_LANGUAGE or None, fp16=False, temperature=0)
    text = result.get("text", "").strip()
    if not normalize_spoken(text):
        print("I didn't understand that. Please try again.")
        return None
    print(f"🗣️  You said: {text}")
    return text


def ask_yes_no_by_voice(question):
    """Speak a yes/no question and listen. Silence = no.

    Anything else, such as the next question or "go back", also counts as no
    and is kept in state.next_text so the question loop handles it.
    """
    print(f"\n❓ {question}  (say yes or no, or just ask your next question)")
    speak_and_wait(question)
    text = listen_and_transcribe(start_timeout=YES_NO_TIMEOUT)
    if text is None:
        print("→ Not reading aloud.")
        return False
    reply = normalize_spoken(text)
    words = reply.split()
    if len(words) <= 5 and (reply == "stop" or reply not in STOP_PHRASES):
        if NO_WORDS.intersection(words):
            return False
        if YES_WORDS.intersection(words):
            return True
    state.next_text = text
    return False


# ============================================================
# Images
# ============================================================

def image_part(image, max_side, png=False):
    """Shrink a PIL image and wrap it as an OpenAI image part."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((max_side, max_side))
    buffer = io.BytesIO()
    if png:
        image.save(buffer, format="PNG")
    else:
        image.save(buffer, format="JPEG", quality=88)
    kind = "png" if png else "jpeg"
    data = base64.standard_b64encode(buffer.getvalue()).decode("ascii")
    return {"type": "input_image", "detail": "auto",
            "image_url": f"data:image/{kind};base64,{data}"}


def image_file_part(path, max_side=DETAIL_MAX_SIDE):
    with Image.open(path) as image:
        return image_part(image, max_side)


def frame_part(frame, max_side):
    """Turn an OpenCV (BGR) frame into an OpenAI image part."""
    import cv2
    return image_part(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)),
                       max_side)


def open_camera():
    """Open the Mac's camera, or print why not and return None."""
    import cv2
    camera = cv2.VideoCapture(CAMERA_INDEX, cv2.CAP_AVFOUNDATION)
    if camera.isOpened():
        return camera
    camera.release()
    print("❌ Could not open the camera. Allow it for your terminal app in")
    print("   System Settings → Privacy & Security → Camera.")
    return None


def capture_camera():
    """Take one photo with the camera. Returns an image part or None."""
    import cv2
    print("📸 Taking a photo ...")
    camera = open_camera()
    if camera is None:
        return None
    try:
        # Skip about a second of frames while exposure and focus settle.
        frame = None
        deadline = time.time() + 1.2
        while time.time() < deadline:
            ok, new_frame = camera.read()
            if ok:
                frame = new_frame
            else:
                time.sleep(0.05)
    finally:
        camera.release()
    if frame is None:
        print("❌ The camera returned no picture.")
        return None
    cv2.imwrite(str(CAMERA_IMAGE_FILE), frame)
    print(f"📸 Photo saved: {CAMERA_IMAGE_FILE}")
    return frame_part(frame, CAMERA_MAX_SIDE)


def capture_desktop():
    """Screenshot the main display. Returns an image part or None.

    The screenshot file is deleted as soon as it has been read.
    """
    print("🖥️  Capturing the desktop ...")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "desktop.png"
        result = subprocess.run(["screencapture", "-x", "-m", str(path)],
                                capture_output=True, text=True, check=False)
        if result.returncode != 0 or not path.exists():
            print("❌ Could not capture the desktop.", result.stderr.strip())
            print("   Allow Screen Recording for your terminal app in")
            print("   System Settings → Privacy & Security.")
            return None
        return image_file_part(path)


def take_device_photos(max_photos=MAX_DEVICE_PHOTOS):
    """Live camera window. SPACE takes a photo, ENTER finishes, ESC cancels."""
    import cv2

    camera = open_camera()
    if camera is None:
        return []
    print("\n📷 A camera window is opening. Click it, hold up the device, then:")
    print("   SPACE = take a photo   ENTER = done   ESC = cancel")
    print("   Tip: also photograph the label with the model number.")

    window = "Show me the device"
    photos = []
    flash_until = 0.0
    try:
        while len(photos) < max_photos:
            ok, frame = camera.read()
            if not ok:
                print("❌ Lost the camera picture.")
                break
            view = frame.copy()
            if time.time() < flash_until:
                view[:] = 255
            label = f"SPACE = photo ({len(photos)} taken)   ENTER = done   ESC = cancel"
            for color, thickness in (((0, 0, 0), 5), ((255, 255, 255), 2)):
                cv2.putText(view, label, (20, 40), cv2.FONT_HERSHEY_SIMPLEX,
                            0.9, color, thickness, cv2.LINE_AA)
            cv2.imshow(window, view)
            key = cv2.waitKey(15) & 0xFF
            if key == ord(" "):
                photos.append(frame_part(frame, DETAIL_MAX_SIDE))
                flash_until = time.time() + 0.12
                print(f"   📸 Photo {len(photos)} taken")
            elif key in (13, 10, 3) and photos:
                break
            elif key in (27, ord("q")):
                photos = []
                break
    finally:
        camera.release()
        cv2.destroyAllWindows()
        for _ in range(5):          # lets macOS actually close the window
            cv2.waitKey(1)
    return photos


# ============================================================
# OpenAI: conversation requests
# ============================================================

BASE_PROMPT = """\
You are a helpful assistant running on the user's Mac. Depending on the mode, \
the user talks or types to you and may show you a camera photo, a screenshot, \
an image or documents. Answer the actual question directly. Mention only the \
visual details that matter for it. Spoken questions are transcribed \
automatically, so read past small transcription mistakes.

When you have web tools, use them for facts that change or that you are not \
sure of, such as product details, prices and news. Otherwise answer directly, \
which is faster. Earlier answers in this conversation may rest on web pages \
that are no longer shown to you, so don't describe them as from memory."""

SPOKEN_STYLE = """\
Your answer will be read aloud. Reply in two or three short, plain sentences \
unless the user asks for more detail. No lists, Markdown, tables, emojis or \
web addresses."""

SCREEN_STYLE = """\
Your answer will be shown as plain text in a terminal. Be concise. Simple \
dashes for lists are fine; avoid headings, tables and bold."""

# Web answers contain links such as " ([canon.com](https://...))". They are
# taken out of the text because the sources are listed below the answer.
CITATION = re.compile(r"\s*\((?:\[[^\]\n]*\]\([^)\s]*\)[,;\s]*)+\)")
UNFINISHED_CITATION = re.compile(r"\s*(?:\((?:\[[^\n]*)?)?\Z")

SENTENCE_END = re.compile(r"(.+?(?:[.!?](?=\s)|\n))\s*", re.S)


def trim_history(history):
    del history[:max(0, len(history) - 2 * HISTORY_TURNS)]


def text_part(text):
    return {"type": "input_text", "text": text}


API_ERRORS = (openai.APIError, httpx2.HTTPError)


def print_api_error(exc):
    """Explain an API error in plain words."""
    body = getattr(exc, "body", None)
    details = (body.get("message") if isinstance(body, dict) else None) or str(exc)
    if isinstance(exc, openai.AuthenticationError):
        message = "The OPENAI_API_KEY was not accepted. Check it in ~/.config/.env"
    elif isinstance(exc, openai.NotFoundError):
        message = f"Not found: {details}\n   Check OPENAI_MODEL."
    elif isinstance(exc, openai.RateLimitError):
        message = f"Rate limit or quota reached: {details}"
    elif isinstance(exc, openai.InternalServerError):
        message = f"OpenAI is busy or had a problem ({exc.status_code}). Try again shortly."
    elif isinstance(exc, openai.APIStatusError):
        message = f"OpenAI returned an error ({exc.status_code}): {details}"
    elif isinstance(exc, (openai.APIConnectionError, httpx2.HTTPError)):
        message = "Could not reach OpenAI. Check your internet connection."
    else:
        message = f"OpenAI returned an error: {details}"
    print(f"\n❌ {message}")


def split_citations(text):
    """Remove finished citations. Returns (text to show, text to hold back)."""
    text = CITATION.sub("", text)
    start = UNFINISHED_CITATION.search(text).start()
    return text[:start], text[start:]


def ask_openai(question, images=(), context=(), history=None, instructions="",
               search_uses=WEB_SEARCH_MAX_USES):
    """Ask the model, printing (and speaking) the answer as it arrives.

    images   parts that belong to this question only
    context  stable parts for the whole session (documents, device photos);
             sent first so OpenAI can reuse them from its cache
    history  list of earlier text turns; updated when an answer arrives

    Returns the answer text, or "" if there was none.
    """
    history = state.conversation if history is None else history
    state.last_sources = {}

    messages = []
    if context:
        messages.append({"role": "user", "content": list(context)})
    messages.extend(history)
    messages.append({"role": "user", "content": [*images, text_part(question)]})

    style = SPOKEN_STYLE if state.output_mode == "speak" else SCREEN_STYLE
    request = request_options(OPENAI_EFFORT)
    if state.search:
        request.update(tools=[{"type": "web_search"}], max_tool_calls=search_uses,
                       include=["web_search_call.action.sources"])

    speak_live = state.output_mode == "speak"
    print("🧠 GPT is thinking ...", flush=True)

    answer = ""
    held = ""                       # may turn out to be a citation
    pending = ""                    # text not yet handed to the speaker
    refused = False
    comments = set()                # progress notes, not part of the answer
    final = None

    def show(text):
        nonlocal answer, pending
        if not text:
            return
        if not answer:
            print("\n🤖 GPT: ", end="")
        print(text, end="", flush=True)
        answer += text
        pending += text
        while speak_live and (m := SENTENCE_END.match(pending)):
            speaker.say(m.group(1))
            pending = pending[m.end():]

    try:
        with CLIENT.responses.create(
                input=messages, stream=True,
                instructions="\n\n".join(filter(None, [
                    BASE_PROMPT, instructions, style,
                    f"Today is {date.today():%B %d, %Y}."])),
                **request) as stream:
            for event in stream:
                if event.type == "response.output_item.added":
                    if getattr(event.item, "phase", None) == "commentary":
                        comments.add(event.item.id)
                elif event.type == "response.output_item.done":
                    if event.item.type == "web_search_call":
                        print_web_step(event.item.action, bool(answer))
                elif event.type == "response.output_text.delta":
                    if event.item_id not in comments:
                        ready, held = split_citations(held + event.delta)
                        show(ready)
                elif event.type == "response.refusal.delta":
                    refused = True
                elif event.type in ("response.completed", "response.incomplete",
                                    "response.failed"):
                    final = event.response
    except API_ERRORS as exc:
        speaker.stop()
        print_api_error(exc)
        return ""

    show(held.rstrip())
    print("\n")
    reason = stop_reason(final)
    if refused or reason == "content_filter":
        speaker.stop()
        print("⚠️ OpenAI declined this request.")
        return ""
    answer = answer.strip()
    if not answer:
        print(f"⚠️ OpenAI returned no answer{f' ({reason})' if reason else ''}. "
              "Please try again.")
        return ""
    if reason:
        print(f"⚠️ The answer may be incomplete ({reason}).")

    if speak_live:
        speaker.say(pending)
    print_sources(final)
    history.append({"role": "user", "content": question})
    history.append({"role": "assistant", "content": answer, "phase": "final_answer"})
    trim_history(history)

    if speak_live:
        speaker.wait()
    elif state.output_mode == "ask":
        offer_read_back(answer)
    return answer


def request_options(effort):
    return dict(
        model=OPENAI_MODEL,
        reasoning={"effort": effort},
        max_output_tokens=MAX_OUTPUT_TOKENS,
        store=False,                # don't keep the conversation at OpenAI
    )


def stop_reason(response):
    """Why a response ended early, or "" if it finished normally."""
    if response is None:
        return "connection lost"
    if response.status == "completed":
        return ""
    if response.error:
        return response.error.message
    if response.incomplete_details and response.incomplete_details.reason:
        return response.incomplete_details.reason
    return response.status or "unknown"


def final_text(response):
    """The answer text of a response, without progress notes."""
    return "".join(
        part.text for item in response.output
        if item.type == "message" and item.phase != "commentary"
        for part in item.content if part.type == "output_text").strip()


def print_web_step(action, mid_answer):
    """Say what the model just did on the web."""
    gap = "\n" if mid_answer else ""
    if action is None:
        return
    if action.type == "search":
        queries = action.queries or [action.query or ""]
        print(f"{gap}🔎 Searched: {' | '.join(filter(None, queries))}", flush=True)
    elif action.type == "open_page" and action.url:
        print(f"{gap}🌐 Read a page on {urlparse(action.url).netloc}", flush=True)


def tidy_address(url):
    """Drop the tracking tag OpenAI adds to its source links."""
    return re.sub(r"[?&]utm_source=openai(?=$|#)", "", url)


def print_sources(response):
    """Print the pages the answer cites, or else the first few found.

    Everything found is kept in state.last_sources for the manual search.
    """
    cited, found = {}, {}
    for item in response.output if response else []:
        if item.type == "web_search_call" and item.action:
            urls = [getattr(item.action, "url", None)]
            urls += [getattr(source, "url", None)
                     for source in getattr(item.action, "sources", None) or []]
            for url in filter(None, urls):
                found.setdefault(tidy_address(url), urlparse(url).netloc)
        elif item.type == "message":
            for part in item.content:
                for note in getattr(part, "annotations", None) or []:
                    if note.type == "url_citation":
                        cited.setdefault(tidy_address(note.url), note.title)
    state.last_sources = {**cited, **found}
    sources = cited or dict(list(found.items())[:5])
    if sources:
        print("Sources:")
        for url, title in sources.items():
            print(f"   • {title or 'source'}: {url}")


# ============================================================
# The shared question loop
# ============================================================

def choose_voice_input():
    """Ask whether questions will be spoken. None means 'back'."""
    while True:
        reply = input("Ask questions by voice or by typing? [v/t]: ").strip().lower()
        if reply in BACK_WORDS:
            return None
        if reply in {"v", "voice"}:
            return True
        if reply in {"t", "type", "typing", "text"}:
            return False
        print("Please answer v or t.")


def question_loop(answer_question, voice, history=None):
    """Listen (or read the keyboard), handle commands, answer, repeat.

    answer_question(text) does the work. `history` is what "clear" empties
    (the shared conversation by default). Returns when the user goes back.
    """
    history = state.conversation if history is None else history
    state.voice_input = voice
    if voice:
        load_speech_models()
        print('\nSay "done" or "go back" to return to the menu.')
        print('Say "screen only" or "read aloud" to change the output.')
    else:
        print("\nType 'back' for the menu, 'clear' to start the conversation over,")
        print("'screen' or 'speak' to change the output.")

    while True:
        if state.next_text:
            text, state.next_text = state.next_text, ""
        elif voice:
            text = listen_and_transcribe()
        else:
            text = input("\nYou: ").strip()
        if not text:
            continue

        command = normalize_spoken(text)
        if command in (STOP_PHRASES if voice else BACK_WORDS):
            return
        if command in SPEAK_PHRASES:
            set_output_mode("speak")
        elif command in SCREEN_PHRASES:
            set_output_mode("screen")
        elif command in CLEAR_PHRASES:
            history.clear()
            print("🧹 Conversation cleared.")
        else:
            answer_question(text)
        if voice:
            time.sleep(0.3)         # let the speakers go quiet


# ============================================================
# 1-7. Conversation, image, camera and desktop options
# ============================================================

def voice_mode():
    print_header("VOICE CONVERSATION")
    print("Just start talking. I notice when you begin and when you stop.")
    question_loop(ask_openai, voice=True)


def text_mode():
    print_header("TYPED CONVERSATION")
    question_loop(ask_openai, voice=False)


def image_mode(voice=False):
    print_header("VOICE + IMAGE" if voice else "ANALYZE AN IMAGE")
    path = prompt_for_path("Image file", IMAGE_SUFFIXES)
    if path is None:
        return
    try:
        image = image_file_part(path)
    except OSError as exc:
        print(f"❌ That doesn't appear to be a valid image: {exc}")
        return
    open_file(path)
    print(f'\n🖼️  {path.name} is ready. For example: "Describe this image."')
    question_loop(lambda text: ask_openai(text, images=[image]), voice)


def voice_image_mode():
    image_mode(voice=True)


def camera_voice_mode():
    print_header("CAMERA + VOICE")
    print("A new photo is taken for every question.")
    print('For example: "What am I holding?" or "What color is this?"')

    def answer(text):
        photo = capture_camera()
        if photo:
            ask_openai(text, images=[photo],
                       instructions="The image is a photo just taken by the Mac's camera.")

    question_loop(answer, voice=True)


def desktop_voice_mode():
    print_header("DESKTOP + VOICE")
    print("A new screenshot of your main display is taken for every question")
    print("and sent to OpenAI, so close anything private first.")
    print('For example: "What error is showing?" or "Summarize this page."')

    def answer(text):
        screenshot = capture_desktop()
        if screenshot:
            ask_openai(text, images=[screenshot],
                       instructions="The image is a screenshot of the user's desktop.")

    question_loop(answer, voice=True)


def clear_conversation():
    state.conversation.clear()
    print("\n🧹 Conversation cleared.")


# ============================================================
# Uploaded documents (options 10 and 11)
# ============================================================

def upload_pdf(path):
    if path.stat().st_size > MAX_PDF_BYTES:
        raise OSError(f"{path.name} is larger than OpenAI's 50 MB limit")
    with open(path, "rb") as handle:
        uploaded = CLIENT.files.create(
            file=(path.name, handle, "application/pdf"), purpose="user_data",
            expires_after={"anchor": "created_at", "seconds": FILE_EXPIRY_SECONDS})
    state.uploads.add(uploaded.id)
    return [text_part(f"Document: {path.name}"),
            {"type": "input_file", "file_id": uploaded.id}]


def delete_uploads():
    """Delete everything this session uploaded. Leftovers expire in 48 h."""
    for file_id in list(state.uploads):
        try:
            CLIENT.files.delete(file_id)
        except API_ERRORS:
            pass
        state.uploads.discard(file_id)


def document_parts(name, text):
    """Send text as it is. (Uploaded CSV files would be cut to 1,000 rows.)"""
    return [text_part(f"Document: {name}\n\n{text}")]


def pdf_parts(path):
    """Prepare a PDF. Long ones are sent as page-numbered text to save tokens."""
    document = open_pdf(path)
    if document is None:
        return None
    with document:
        pages = document.page_count
        if pages > FULL_PDF_MAX_PAGES:
            texts = [page.get_text().strip() for page in document]
            # Only if there really is a text layer (not a scan).
            if sum(map(len, texts)) > 200 * pages:
                print(f"📄 {pages} pages: sending the text only (no pictures) to save tokens.")
                text = "\n\n".join(f"[page {n}]\n{t}" for n, t in enumerate(texts, 1))
                return document_parts(path.name, text)
            if not ask_yes_no(f"⚠️  {pages} scanned pages will use a lot of tokens. Continue?"):
                return None
    return upload_pdf(path)


def load_document(path):
    """Turn a local file into a list of parts, or None if it can't be used."""
    print(f"📤 Preparing {path.name} ...")
    try:
        suffix = path.suffix.lower()
        if suffix in IMAGE_SUFFIXES:
            parts = [text_part(f"Image: {path.name}"), image_file_part(path)]
        elif suffix == ".pdf":
            parts = pdf_parts(path)
        else:
            text = path.read_bytes().decode("utf-8", errors="replace")
            if not text.strip():
                print("❌ This file is empty.")
                return None
            parts = document_parts(path.name, text)
    except API_ERRORS as exc:
        print_api_error(exc)
        return None
    except OSError as exc:
        print(f"❌ Could not read the file: {exc}")
        return None
    if parts:
        print(f"✅ Ready: {path.name}")
    return parts


# ============================================================
# 10. Show me a device
# ============================================================

DEVICE_PROMPT = """\
The user is showing you a device (gadget, appliance, tool, instrument, ...). \
The first message holds their photos of it, and its manual if one was found.

Identify the device from what is visible: logos, model numbers, labels, ports, \
buttons, camera layout, shape. Say how sure you are, and never present a \
guessed model number as certain. If the exact model matters and you can't see \
it, say what to photograph (usually the label underneath or on the back).

For questions about using, fixing or resetting the device, answer from the \
manual when you have it and give the page number. Otherwise look it up on the \
web, preferring the manufacturer's site. Mention safety warnings that apply."""

IDENTIFY_QUESTION = (
    "What device is this? Tell me the make and model, how sure you are, "
    "what it is for and its key specifications.")

FIND_MANUAL_QUESTION = """\
Find the user manual for this device, as a PDF I can download, in English. \
Do several searches if needed: the model name with "manual PDF", then the \
product series with "manual PDF", then the manufacturer's download server. A \
web page is only second best, so if you find just pages, open the most \
promising one and look for its PDF link. Tell me in a sentence or two what you \
found and whether it is for this exact model. Then list up to three links, \
best first (PDFs from the manufacturer, then other PDFs, then web pages), each \
on its own line in exactly this form, using only addresses you actually found:
MANUAL: https://..."""

PHOTO_PHRASES = {"photo", "new photo", "another photo", "add photo",
                 "add a photo", "take a photo", "take another photo",
                 "take a new photo"}
NEW_DEVICE_PHRASES = {"new device", "next device", "another device",
                      "different device"}
FILE_PHRASES = {"file", "add file", "add a file", "add manual"}

# "find the manual", "can you download the user guide?" - but not
# "what does the manual say about ...", which is an ordinary question.
MANUAL_REQUEST = re.compile(
    r"^manual$|\b(find|get|download|look up|look for|search for|open|show me|locate)\b"
    r"(\s+\w+){0,5}\s+(manual|user guide|instruction book)"
    r"( for (it|this|that|the|my)( \w+){0,3})?$")


def extract_manual_links(answer):
    """The https links on "MANUAL:" lines, without duplicates."""
    links = re.findall(r"MANUAL:\W*(https?://[^\s<>\"']+)", answer)
    return list(dict.fromkeys(link.rstrip(".,;)*]") for link in links))


def check_link(url):
    """(address it leads to, is it a PDF?), or None if it doesn't exist."""
    import requests
    try:
        with requests.get(url, stream=True, timeout=10) as response:
            # Some sites answer a wrong address with a "not found" page.
            if (response.status_code in (404, 410)
                    or re.search(r"not[-_]?found|/404", response.url.lower())):
                return None
            # Some sites refuse scripts (403) but open fine in a browser.
            kind = response.headers.get("Content-Type", "").lower()
            if kind.startswith("image/"):
                return None
            return response.url, response.ok and "pdf" in kind
    except requests.RequestException:
        return None


def pdfs_first(urls):
    return sorted(urls, key=lambda url: not urlparse(url).path.lower().endswith(".pdf"))


def choose_manual_links(named, sources):
    """Links worth offering as [(url, is_pdf)], PDFs first.

    A model can write an address that doesn't exist, so every link is
    checked. If none is a PDF, the first PDF its search found is added. If
    none works at all, the pages its search found are offered instead.
    """
    links = list(dict.fromkeys([*named, *sources]))
    with ThreadPoolExecutor(8) as pool:
        checked = dict(zip(links, pool.map(check_link, links)))
    working = [checked[link] for link in named if checked[link]]
    found = [checked[link] for link in sources if checked[link]]
    if not working:
        offered = found
    elif any(is_pdf for _, is_pdf in working):
        offered = working
    else:
        offered = working + [item for item in found if item[1]][:1]
    return sorted(dict.fromkeys(offered), key=lambda item: not item[1])[:5]


def download_manual(url):
    """Download a PDF manual into MANUALS_DIR. Returns its path or None."""
    import requests

    print(f"⬇️  Downloading from {urlparse(url).netloc} ...")
    data = bytearray()
    try:
        with requests.get(url, stream=True, timeout=30) as response:
            response.raise_for_status()
            for chunk in response.iter_content(65536):
                data += chunk
                if len(data) > MAX_MANUAL_BYTES:
                    print("❌ The file is too large.")
                    return None
                if len(data) >= 1024 and b"%PDF-" not in data[:1024]:
                    break
    except requests.RequestException as exc:
        print(f"❌ Download failed: {exc}")
        return None
    if b"%PDF-" not in data[:1024]:
        print("ℹ️  That link is a web page, not a PDF.")
        return None

    name = re.sub(r"[^\w.-]+", "_", Path(unquote(urlparse(url).path)).name).strip("._")
    stem = Path(name).stem[:80] or "manual"
    MANUALS_DIR.mkdir(exist_ok=True)
    path = MANUALS_DIR / f"{stem}.pdf"
    number = 2
    while path.exists() and path.read_bytes() != data:
        path = MANUALS_DIR / f"{stem}_{number}.pdf"
        number += 1
    path.write_bytes(data)
    print(f"✅ Manual saved: {path}")
    return path


class DeviceSession:
    """One device: its photos, its manual, and the conversation about it."""

    def __init__(self, photos):
        self.photos = list(photos)
        self.manuals = []
        self.history = []

    def ask(self, question, **options):
        context = [
            text_part("Photos of my device:"),
            *self.photos, *self.manuals,
        ]
        return ask_openai(question, context=context, history=self.history,
                          instructions=DEVICE_PROMPT, **options)

    def add_photo(self):
        # Together with earlier photos, stay well within the request size.
        room = 2 * MAX_DEVICE_PHOTOS - len(self.photos)
        new = take_device_photos(min(MAX_DEVICE_PHOTOS, room)) if room > 0 else []
        if new:
            self.photos.extend(new)
            self.ask("I added more photos. What do they tell you about the "
                     "exact model?")
        else:
            print("No photo added.")

    def add_file(self):
        path = prompt_for_path("Manual or other document", DOCUMENT_SUFFIXES)
        parts = load_document(path) if path else None
        if parts:
            self.manuals.extend(parts)

    def find_manual(self):
        if not state.search:
            if not ask_yes_no("Web search is off. Turn it on to find the manual?",
                              default=True):
                return
            state.search = True
        named = extract_manual_links(self.ask(
            FIND_MANUAL_QUESTION, search_uses=MANUAL_SEARCH_MAX_USES))
        if named or state.last_sources:
            print("🔗 Checking the links ...")
        links = choose_manual_links(named, pdfs_first(state.last_sources)[:8])
        if not links:
            print("No manual link found. A photo of the model label may help: "
                  "say or type 'photo'.")
            return

        print("Manuals found:")
        for number, (link, is_pdf) in enumerate(links, 1):
            print(f"  {number}. {'PDF' if is_pdf else 'web'}  {link}")
        print("\n  1      download that PDF and use it to answer questions (PDFs only)")
        print("  o1     open it in your browser instead")
        print("  ENTER  skip")
        while True:
            reply = input("Your choice: ").strip().lower()
            if not reply or reply in BACK_WORDS:
                return
            match = re.fullmatch(r"(o?)\s*(\d+)", reply)
            if not match or not 1 <= int(match[2]) <= len(links):
                print("Please type a number, 'o' and a number, or ENTER.")
                continue
            link, _ = links[int(match[2]) - 1]
            if match[1]:
                open_file(link)
                return
            path = download_manual(link)
            parts = load_document(path) if path else None
            if parts:
                self.manuals.extend(parts)
                print("📘 Ask away: I'll answer from the manual.")
                return
            print("Try another one, or open it in the browser "
                  f"with o{match[2]}.")

    def handle(self, text):
        command = normalize_spoken(text)
        if command in PHOTO_PHRASES:
            self.add_photo()
        elif command in FILE_PHRASES:
            self.add_file()
        elif MANUAL_REQUEST.search(command):
            self.find_manual()
        else:
            self.ask(text)


def get_device_photos():
    """Photos from the camera or from image files. [] means 'back'."""
    while True:
        reply = input("Use the camera or a photo file? [c/f]: ").strip().lower()
        if reply in BACK_WORDS:
            return []
        if reply in {"c", "camera"}:
            return take_device_photos()
        if reply in {"f", "file"}:
            path = prompt_for_path("Photo of the device", IMAGE_SUFFIXES)
            if path is None:
                return []
            try:
                return [image_file_part(path)]
            except OSError as exc:
                print(f"❌ That doesn't appear to be a valid image: {exc}")
        else:
            print("Please answer c or f.")


class NextDevice(Exception):
    """Raised inside the question loop to start over with a new device."""


def device_mode():
    print_header("SHOW ME A DEVICE")
    print("Show me a phone, appliance, tool or any gadget. I'll identify it,")
    print("answer questions about it and find its manual.\n")
    voice = choose_voice_input()
    if voice is None:
        return
    state.voice_input = voice
    if voice:
        load_speech_models()

    while True:
        photos = get_device_photos()
        if not photos:
            print("No photos taken.")
            return
        session = DeviceSession(photos)
        print()
        session.ask(IDENTIFY_QUESTION)

        print("Now ask anything about it. You can also say or type:")
        print("  find the manual   look up the manual and use it for answers")
        print("  photo             add photos (model label, back, ports ...)")
        print("  file              add a manual you already have")
        print("  new device        start over with another device")

        def handle(text):
            if normalize_spoken(text) in NEW_DEVICE_PHRASES:
                raise NextDevice
            session.handle(text)

        try:
            question_loop(handle, voice, history=session.history)
            return
        except NextDevice:
            print("\n🔄 Next device.")


# ============================================================
# 11. Ask about documents
# ============================================================

DOCUMENT_PROMPT = """\
The first message holds the user's documents. Answer from them, name the page \
or section when you can, and say so if the answer is not in them. For totals \
or counts over a table, work through the rows carefully."""


def document_mode():
    print_header("ASK ABOUT DOCUMENTS")
    print("PDF, CSV, Markdown, text and image files. (Save Word files as PDF.)")

    documents, history = [], []

    def add_document():
        path = prompt_for_path("Document", DOCUMENT_SUFFIXES)
        parts = load_document(path) if path else None
        if parts:
            documents.extend(parts)
        return path is not None

    while not documents:
        if not add_document():
            return
    while ask_yes_no("Add another document?"):
        add_document()

    voice = choose_voice_input()
    if voice is None:
        return

    def answer(text):
        if normalize_spoken(text) in FILE_PHRASES:
            add_document()
        else:
            context = [text_part("My documents:"), *documents]
            ask_openai(text, context=context, history=history,
                       instructions=DOCUMENT_PROMPT)

    print("\nSay or type 'add file' to add another document.")
    question_loop(answer, voice, history=history)


# ============================================================
# PDF helpers
# ============================================================

def open_pdf(path):
    """Open a PDF with PyMuPDF. Returns the document or None."""
    import pymupdf
    try:
        document = pymupdf.open(path)
    except Exception as exc:
        print(f"❌ Could not open the PDF: {exc}")
        return None
    problem = None
    if document.needs_pass:
        problem = "This PDF is password-protected."
    elif document.page_count == 0:
        problem = "This PDF has no pages."
    if problem:
        print(f"❌ {problem}")
        document.close()
        return None
    return document


def parse_page_range(text, page_count):
    """Turn "1-3,5,8-" into zero-based page indexes. Empty or "all" = all."""
    text = text.replace(" ", "").lower()
    if text in {"", "all"}:
        return list(range(page_count))
    pages = set()
    for part in filter(None, text.split(",")):
        match = re.fullmatch(r"(\d*)(-?)(\d*)", part)
        if not match or not (match[1] or match[3]):
            raise ValueError(f"'{part}' is not a page or a range")
        start = int(match[1] or 1)
        end = int(match[3] or page_count) if match[2] else start
        if start < 1 or end > page_count or start > end:
            raise ValueError(f"'{part}' is outside 1-{page_count}")
        pages.update(range(start - 1, end))
    if not pages:
        raise ValueError("no pages selected")
    return sorted(pages)


def ask_page_selection(page_count):
    """Ask which pages to convert. Returns indexes, or None for 'back'."""
    if page_count == 1:
        return [0]
    while True:
        text = input(f"Pages, e.g. 1-3,5 (ENTER for all {page_count}): ").strip()
        if text.lower() in BACK_WORDS:
            return None
        try:
            pages = parse_page_range(text, page_count)
        except ValueError as exc:
            print(f"❌ {exc}")
            continue
        if len(pages) <= LARGE_PDF_PAGE_WARNING or ask_yes_no(
                f"⚠️  {len(pages)} pages will take a while and cost tokens. Continue?",
                default=True):
            return pages


def render_page(page, dpi):
    pixmap = page.get_pixmap(dpi=dpi, alpha=False)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    return image_part(image, DETAIL_MAX_SIDE, png=True)


# ============================================================
# Conversion requests (options 8 and 9)
# ============================================================

CONVERSION_SYSTEM_PROMPT = (
    "You are a precise document-conversion engine. You transcribe documents "
    "exactly and output only the requested format, without commentary.")

PDF_TO_MARKDOWN_PROMPT = """\
Convert this PDF page (page {page} of {count}) into clean GitHub-flavored Markdown.

- Reproduce all text faithfully, in natural reading order. Do not summarize, translate or skip anything.
- Use headings that match the visual hierarchy, and keep lists, bold and italics.
- Render tables as Markdown pipe tables, code as fenced blocks, and math as LaTeX ($...$ or $$...$$).
- For a figure, photo or chart, write one line: ![Figure: short description]()
- Leave out running headers, footers and page numbers.
- Output only the Markdown, without a code fence around the whole answer. If the page is blank, output exactly: <!-- blank page -->"""

TABLE_PROMPT = """\
Extract the table data from this image.

- Return every table separately, with one header per column. Join multi-level headers into one, for example "2024 Revenue".
- Keep every row and column, in order. Every row must have as many cells as the header.
- Copy text and numbers exactly as shown, including units, signs and decimals.
- Use an empty string for a blank cell. If a cell spans several rows or columns, repeat its value in each.
- If there is no table, return an empty list."""

TEXT_LAYER_HINT = """

The PDF's own text layer is below. It may be out of order. Use it for exact spelling and numbers, but follow the layout in the image.

<text_layer>
{text}
</text_layer>"""

TABLES_SCHEMA = {
    "type": "object",
    "properties": {
        "tables": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "header": {"type": "array", "items": {"type": "string"}},
                    "rows": {"type": "array", "items": {
                        "type": "array", "items": {"type": "string"}}},
                },
                "required": ["header", "rows"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["tables"],
    "additionalProperties": False,
}


def convert_image(prompt, image, schema=None):
    """One conversion request. Returns the reply text, or None on failure."""
    request = request_options(CONVERSION_EFFORT)
    if schema:
        request["text"] = {"format": {"type": "json_schema", "name": "tables",
                                      "strict": True, "schema": schema}}
    try:
        response = CLIENT.responses.create(
            instructions=CONVERSION_SYSTEM_PROMPT,
            input=[{"role": "user", "content": [image, text_part(prompt)]}],
            **request)
    except API_ERRORS as exc:
        print_api_error(exc)
        return None
    reason = stop_reason(response)
    text = final_text(response)
    if reason or not text:
        print(f"   ⚠️ GPT stopped early ({reason or 'no answer'}).")
        return None
    return text


def read_tables(prompt, image):
    """Tables in one image as [{"header", "rows"}], or None on failure.

    If a row doesn't have as many cells as the header, it is tried once more.
    """
    tables = None
    for _ in range(2):
        reply = convert_image(prompt, image, TABLES_SCHEMA)
        if reply is None:
            return tables
        try:
            tables = [{"header": clean_cells(t["header"]),
                       "rows": [clean_cells(row) for row in t["rows"]]}
                      for t in json.loads(reply)["tables"]]
        except (ValueError, KeyError, TypeError):
            continue
        if all(len(row) == len(t["header"]) for t in tables for row in t["rows"]):
            return tables
    if tables is None:
        print("   ⚠️ The reply was not a readable table.")
    return tables


def clean_cells(row):
    if not isinstance(row, list):
        raise TypeError("a row must be a list")
    return ["" if cell is None else str(cell) for cell in row]


def read_back_result(text, what):
    """After a conversion: read aloud only if the user wants to."""
    if state.output_mode != "screen":
        state.voice_input = False
        offer_read_back(text, what=what, default=False)


# ============================================================
# 8. PDF -> Markdown
# ============================================================

def convert_pdf_to_markdown(document, pages):
    """Convert pages. Returns (markdown, pages converted, failed page numbers).

    Ctrl+C stops and keeps the pages converted so far.
    """
    parts, failed = [], []
    try:
        for position, index in enumerate(pages, 1):
            number = index + 1
            print(f"📄 Page {number} ({position} of {len(pages)}) ...",
                  end=" ", flush=True)
            started = time.time()
            page = document[index]
            prompt = PDF_TO_MARKDOWN_PROMPT.format(
                page=number, count=document.page_count)
            text_layer = page.get_text().strip()
            if text_layer:
                prompt += TEXT_LAYER_HINT.format(text=text_layer)
            markdown = convert_image(prompt, render_page(page, PDF_RENDER_DPI))
            if markdown:
                print(f"✅ {time.time() - started:.0f}s")
            else:
                failed.append(number)
                markdown = "<!-- conversion failed -->"
            parts.append(f"<!-- page {number} -->\n\n{markdown}")
    except KeyboardInterrupt:
        print("\n⏹️  Stopped. Keeping the pages converted so far.")
    return "\n\n".join(parts) + "\n", len(parts) - len(failed), failed


def pdf_to_markdown_mode():
    print_header("PDF → MARKDOWN")
    print("Works for scanned PDFs too. Ctrl+C during the conversion stops it")
    print("and keeps the pages done so far.")
    while True:
        path = prompt_for_path("PDF file", {".pdf"})
        if path is None:
            return
        document = open_pdf(path)
        if document is None:
            continue
        with document:
            print(f"\n📄 {path.name}: {document.page_count} page(s)")
            pages = ask_page_selection(document.page_count)
            if pages is None:
                return
            output = ask_output_path(path.with_suffix(".md"))
            if output is None:
                return
            print()
            markdown, done, failed = convert_pdf_to_markdown(document, pages)

        if not done:
            print("❌ Nothing was converted.")
        else:
            output.write_text(markdown, encoding="utf-8")
            print(f"\n✅ Markdown saved: {output}")
            print(f"   {done} page(s), {len(markdown.split())} words")
            if failed:
                print(f"   ⚠️ Failed pages: {', '.join(map(str, failed))}")
            print("\n---------------- preview ----------------")
            print("\n".join(markdown.splitlines()[:25]))
            print("-----------------------------------------\n")
            if ask_yes_no("Open the Markdown file?"):
                open_file(output)
            read_back_result(markdown, "the converted text")
        if not ask_yes_no("Convert another PDF?"):
            return


# ============================================================
# 9. Table -> CSV
# ============================================================

def normalize_row(row):
    return [cell.strip().lower() for cell in row]


def extract_tables(images, note):
    """Read the tables in each (label, image, text layer).

    A table that continues on the next page with the same header is joined.
    Returns a list of {"header", "rows", "sources"} dicts.
    """
    tables = []
    try:
        for position, (label, image, text_layer) in enumerate(images, 1):
            print(f"📊 {label} ({position} of {len(images)}) ...", end=" ", flush=True)
            started = time.time()
            prompt = TABLE_PROMPT
            if tables:
                prompt += ("\n- This page may continue the previous page's table, whose "
                           "columns are below. If it does, use exactly that header, even "
                           "if it is not repeated on this page.\n  "
                           + json.dumps(tables[-1]["header"], ensure_ascii=False))
            if note:
                prompt += f"\n- Only extract the table(s) the user describes: {note}"
            if text_layer:
                prompt += TEXT_LAYER_HINT.format(text=text_layer)

            found = read_tables(prompt, image)
            if found is None:
                continue
            found = [t for t in found if t["header"] or t["rows"]]
            for index, table in enumerate(found):
                header = normalize_row(table["header"])
                rows = [r for r in table["rows"]
                        if any(c.strip() for c in r) and normalize_row(r) != header]
                # Only a page's first table can continue the previous page.
                if (index == 0 and tables
                        and header == normalize_row(tables[-1]["header"])):
                    tables[-1]["rows"].extend(rows)
                    tables[-1]["sources"].append(label)
                else:
                    tables.append({"header": table["header"], "rows": rows,
                                   "sources": [label]})
            print(f"✅ {len(found)} table(s), {time.time() - started:.0f}s")
    except KeyboardInterrupt:
        print("\n⏹️  Stopped. Keeping what was extracted so far.")
    return tables


def make_rectangular(header, rows):
    """Pad short rows. Returns (header, rows, number of uneven rows)."""
    width = max([len(header), *map(len, rows)])
    uneven = sum(len(row) != len(header) for row in rows)
    header = header + [f"column_{i + 1}" for i in range(len(header), width)]
    return header, [row + [""] * (width - len(row)) for row in rows], uneven


def print_table_preview(header, rows, max_rows=15, max_width=18):
    shown = [header] + rows[:max_rows]
    widths = [min(max_width, max(len(r[i]) for r in shown)) for i in range(len(header))]

    def line(row):
        cells = (" ".join(c.split()) for c in row)
        return " | ".join((c if len(c) <= w else c[:w - 1] + "…").ljust(w)
                          for c, w in zip(cells, widths))

    print(line(header))
    print("-+-".join("-" * w for w in widths))
    for row in rows[:max_rows]:
        print(line(row))
    if len(rows) > max_rows:
        print(f"... ({len(rows) - max_rows} more rows)")


def table_to_speech(header, rows):
    """A short spoken description of a table."""
    lines = [f"The table has {len(rows)} rows and {len(header)} columns.",
             "The columns are: " + ", ".join(header) + "."]
    for number, row in enumerate(rows[:READ_BACK_MAX_TABLE_ROWS], 1):
        cells = "; ".join(f"{n}: {v}" for n, v in zip(header, row) if v)
        lines.append(f"Row {number}. {cells}.")
    if len(rows) > READ_BACK_MAX_TABLE_ROWS:
        lines.append(f"And {len(rows) - READ_BACK_MAX_TABLE_ROWS} more rows.")
    return "\n".join(lines)


def collect_table_images(path):
    """List of (label, image, text layer), [] if unusable, None for 'back'."""
    if path.suffix.lower() != ".pdf":
        return [(path.name, image_file_part(path), "")]
    document = open_pdf(path)
    if document is None:
        return []
    with document:
        print(f"\n📄 {path.name}: {document.page_count} page(s)")
        pages = ask_page_selection(document.page_count)
        if pages is None:
            return None
        return [(f"page {i + 1}", render_page(document[i], TABLE_RENDER_DPI),
                 document[i].get_text().strip()) for i in pages]


def free_path(path):
    """`path`, or path_2, path_3 ... if it exists already."""
    candidate, number = path, 2
    while candidate.exists():
        candidate = path.with_stem(f"{path.stem}_{number}")
        number += 1
    return candidate


def table_to_csv_mode():
    print_header("TABLE → CSV")
    print("Turns a table in a PDF or an image (screenshot, photo, scan) into CSV.")
    while True:
        path = prompt_for_path("PDF or image with a table", {".pdf"} | IMAGE_SUFFIXES)
        if path is None:
            return
        try:
            images = collect_table_images(path)
        except OSError as exc:
            print(f"❌ Could not read the file: {exc}")
            continue
        if images is None:
            return
        if not images:
            continue
        note = input("Which table, if there are several (ENTER for all): ").strip()
        if note.lower() in BACK_WORDS:
            return
        output = ask_output_path(path.with_suffix(".csv"))
        if output is None:
            return

        print()
        tables = extract_tables(images, note)
        if not tables:
            print("❌ No table could be extracted.")
        for number, table in enumerate(tables, 1):
            header, rows, uneven = make_rectangular(table["header"], table["rows"])
            target = output if number == 1 else free_path(
                output.with_stem(f"{output.stem}_table{number}"))
            with open(target, "w", newline="", encoding="utf-8") as handle:
                csv.writer(handle).writerows([header, *rows])
            print(f"\n✅ CSV saved: {target}")
            print(f"   {len(rows)} row(s) × {len(header)} column(s) "
                  f"from {', '.join(table['sources'])}")
            if uneven:
                print(f"   ⚠️ {uneven} row(s) did not match the header width. Check them.")
            print()
            print_table_preview(header, rows)
            print()
            if ask_yes_no("Open the CSV file?"):
                open_file(target)
            read_back_result(table_to_speech(header, rows), "a summary of this table")
        if not ask_yes_no("Convert another table?"):
            return


# ============================================================
# Settings options
# ============================================================

def output_mode_menu():
    print_header("OUTPUT")
    print("1. 🔊 Read answers aloud (and show them)")
    print("2. 🖥️  Show answers on the screen only")
    print("3. ❓ Show answers, then ask whether to read them aloud\n")
    reply = input(f"Choose (now: {state.output_mode}): ").strip()
    if reply in {"1", "2", "3"}:
        set_output_mode(OUTPUT_MODES[int(reply) - 1])
    else:
        print("Not changed.")


def toggle_search():
    state.search = not state.search
    print(f"\n🔎 Web search is now {'ON' if state.search else 'OFF'}.")


# ============================================================
# Main menu
# ============================================================

MENU_OPTIONS = {
    "1": ("🎤 Voice conversation", voice_mode),
    "2": ("⌨️  Typed conversation", text_mode),
    "3": ("📷 Analyze an image", image_mode),
    "4": ("🎤📷 Voice + image", voice_image_mode),
    "5": ("📸 Camera + voice", camera_voice_mode),
    "6": ("🖥️  Desktop + voice", desktop_voice_mode),
    "7": ("🧹 Clear conversation", clear_conversation),
    "8": ("📄 PDF → Markdown", pdf_to_markdown_mode),
    "9": ("📊 Table (PDF or image) → CSV", table_to_csv_mode),
    "10": ("📱 Show me a device (identify, ask, find manual)", device_mode),
    "11": ("📚 Ask about documents (PDF, CSV, Markdown ...)", document_mode),
    "o": ("🔊 Output: read aloud or screen only", output_mode_menu),
    "s": ("🔎 Web search on/off", toggle_search),
}


def run_option(option):
    """Run one option and come back to the menu whatever happens in it."""
    state.voice_input = False
    state.next_text = ""
    try:
        option()
    except KeyboardInterrupt:
        print("\n\n↩️  Interrupted.")
    except EOFError:
        print()
    except MicrophoneError as exc:
        print(f"\n❌ Microphone error: {exc}")
        print("   Allow it for your terminal app in System Settings →")
        print("   Privacy & Security → Microphone.")
    except Exception as exc:
        print(f"\n❌ Unexpected error: {exc}")
        traceback.print_exc()
    finally:
        speaker.stop()
        if state.uploads:
            delete_uploads()


def parse_args():
    parser = argparse.ArgumentParser(
        description="Voice, vision, desktop and document assistant powered by OpenAI.")
    default = os.getenv("OUTPUT_MODE", "speak").lower()
    parser.add_argument("--output", choices=OUTPUT_MODES,
                        default=default if default in OUTPUT_MODES else "speak",
                        help="read answers aloud, show them on screen only, "
                             "or ask each time (default: %(default)s)")
    parser.add_argument("--no-search", action="store_true",
                        help="start with web search off")
    return parser.parse_args()


def main():
    global CLIENT

    args = parse_args()
    state.output_mode = args.output
    state.search = not args.no_search and os.getenv("ENABLE_WEB_SEARCH", "1") != "0"

    if not os.getenv("OPENAI_API_KEY", "").strip():
        sys.exit("❌ OPENAI_API_KEY is not set. Add it to ~/.config/.env")
    CLIENT = openai.OpenAI()

    while True:
        print_header("OPENAI VOICE, VISION & DOCUMENT ASSISTANT")
        print(f"Model: {OPENAI_MODEL}   Output: {state.output_mode}   "
              f"Web search: {'on' if state.search else 'off'}   "
              f"Memory: {len(state.conversation) // 2} question(s)\n")
        for key, (label, _) in MENU_OPTIONS.items():
            print(f"{key:>2}. {label}")
        print(" q. Quit\n")
        print("Inside an option: type 'back', say 'go back', or press Ctrl+C")
        print("to return here.\n")
        try:
            choice = input("Choose an option: ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            break
        if choice in {"q", "quit", "exit"}:
            break
        if choice in MENU_OPTIONS:
            run_option(MENU_OPTIONS[choice][1])
        else:
            print("\nPlease choose " + ", ".join(MENU_OPTIONS) + " or q.")
    print("Goodbye!")


if __name__ == "__main__":
    main()
