# avappsdev — Multimodal Gemini Assistant

A webcam + voice assistant powered by Google Gemini
([src/multimodalinference_gemini.py](src/multimodalinference_gemini.py)).
Point your laptop camera at something, ask a question out loud (or type it),
and Gemini answers on screen and speaks the reply.

- **See and identify** — hold up a device (e.g. an iPhone) and ask what it is.
  Gemini reads visual clues and uses **Google Search** to confirm the exact
  make and model, specs, release date and price.
- **Ask about documents** — upload a PDF or text file and ask questions about it.
- **Voice in, voice out** — questions are transcribed locally with Whisper;
  answers are spoken with the macOS `say` command, sentence by sentence as
  they arrive.
- **Follow-up questions** — the last few questions and answers are remembered,
  so you can ask "how much does it cost?" right after "what phone is this?".

## Requirements

- macOS (uses `say` for speech and the native file picker for uploads)
- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- PortAudio (needed by PyAudio): `brew install portaudio`
- A Google Gemini API key

## Setup

1. Install dependencies:

   ```bash
   uv sync
   ```

2. Add your API key. The script loads `~/.config/.env` (and a `.env` in the
   current directory):

   ```
   GOOGLE_API_KEY=your-key-here
   ```

3. The first time you run it, macOS will ask for **Camera** and **Microphone**
   access for your terminal app. Allow both (System Settings → Privacy &
   Security if you missed the prompt).

## Running

```bash
uv run python src/multimodalinference_gemini.py
```

Start with one or more documents already loaded:

```bash
uv run python src/multimodalinference_gemini.py --doc ~/Documents/report.pdf --doc notes.md
```

Start with Google Search turned off:

```bash
uv run python src/multimodalinference_gemini.py --no-search
```

A video window opens. Its top lines show the available keys, whether search is
on, how many documents are loaded, and how many earlier questions are
remembered (`Memory: 2/3`). Keys work while the **video window** has
focus.

## Controls

| Key   | Action |
|-------|--------|
| SPACE | Ask by voice. Speak after "Listening…"; recording stops after a pause (max 15 s). |
| T     | Type a question in the terminal. Click the terminal window, type, press Enter. |
| U     | Upload a document using the macOS file picker. |
| C     | Clear all uploaded documents. |
| S     | Turn Google Search on/off. |
| R     | Reset the conversation, so Gemini forgets earlier questions. |
| Q     | Quit. Saying "exit", "stop" or "quit" also works. |

Every question is sent with the current camera frame, any uploaded documents,
and the last few questions and answers (text only; earlier camera frames are
not re-sent). The frame is shrunk to 1024 pixels on its longest side before
sending; a copy is saved as `last_snapshot.jpg` so you can check what Gemini saw.

Press R when you switch topics (for example, from a phone to a document) so
earlier answers don't confuse the new question.

## Examples

**Identify a device**
1. Hold the phone up to the camera, back side facing it (the camera layout is
   the best clue).
2. Press SPACE and ask: *"What phone is this and what are its main specs?"*
3. The answer is spoken. The terminal also prints the search queries Gemini ran
   and the web sources it used.
4. Ask a follow-up, such as *"How much does it cost?"* or *"Is it waterproof?"*.
   There's no need to name the phone again.

**Ask about a document**
1. Press U and choose a file (or start with `--doc`).
2. Wait for `✅ Document ready` in the terminal.
3. Press T (or SPACE) and ask: *"Summarize the key findings"* or
   *"What is the deadline mentioned in the document?"*
4. Press C when you're done to remove it.

## Supported document types

- PDF, plain text, HTML
- Markdown, CSV, JSON, YAML, logs and common code files (sent as plain text)
- Word files (`.docx`) are **not** supported — save them as PDF first.

Uploaded files are stored by the Gemini File API and expire automatically
after 48 hours; pressing C deletes them right away.

## Configuration

Optional environment variables (set in `~/.config/.env` or your shell):

| Variable | Default | Purpose |
|----------|---------|---------|
| `GOOGLE_API_KEY` | — | Gemini API key (required) |
| `ENABLE_GOOGLE_SEARCH` | `1` | Set to `0` to start with search off |
| `GEMINI_MAX_OUTPUT_TOKENS` | `2048` | Answer length limit (includes Gemini's thinking tokens) |
| `WHISPER_MODEL` | `base` | Whisper model size (`tiny`, `base`, `small`, …) |
| `HISTORY_TURNS` | `3` | Earlier question/answer pairs remembered (`0` turns memory off) |
| `IMAGE_MAX_SIDE` | `1024` | Longest side, in pixels, of the camera image sent to Gemini |
| `IMAGE_JPEG_QUALITY` | `85` | JPEG quality of the camera image sent to Gemini |
| `SILENCE_THRESHOLD` | `250` | Mic level treated as silence; raise it in a noisy room |
| `SILENCE_CHUNKS_TO_STOP` | `35` | How long a pause ends recording |
| `FAST_WHISPER_DEVICE` / `FAST_WHISPER_COMPUTE_TYPE` | `auto` / `int8` | Used only if `faster-whisper` is installed instead of `openai-whisper` |

The Gemini model is set by `GEMINI_MODEL` at the top of the script
(currently `gemini-3.8-flash`).

## Claude version

[src-claude/multimodalinference_claude.py](src-claude/multimodalinference_claude.py)
is the same assistant running on Anthropic's **Claude Opus 5.5**
(`claude-opus-5-5`). Keys, `--doc`, `--no-search`, memory, streaming speech and
the image settings all work the same way. Differences:

- **API key**: add `ANTHROPIC_API_KEY=your-key-here` to `~/.config/.env`.
  Run `uv run python src-claude/listallmodels.py` to check the key and see
  which Claude models it can use.
- **Web search** uses Claude's built-in web search tool instead of Google Search.
  The terminal shows `🔎 Searching the web …`, then the searches and cited pages.
- **Documents** go to the Claude Files API and delete themselves after 48 hours
  (C deletes them right away). Supported: PDF, text-like files (TXT, MD, CSV,
  JSON, HTML, code) and images (JPG, PNG, GIF, WebP). Word files are not
  supported — save them as PDF first.
- **Refusals**: if Claude's safety checks decline a request, it is retried
  automatically on Anthropic's recommended fallback model.

```bash
uv run python src-claude/multimodalinference_claude.py --doc ~/Documents/report.pdf
```

Claude-specific environment variables:

| Variable | Default | Purpose |
|----------|---------|---------|
| `ANTHROPIC_API_KEY` | — | Claude API key (required) |
| `CLAUDE_EFFORT` | `low` | How much Claude thinks before answering: `low`, `medium`, `high`, `xhigh`, `max`. Higher is slower. |
| `ENABLE_WEB_SEARCH` | `1` | Set to `0` to start with web search off |
| `WEB_SEARCH_MAX_USES` | `3` | Most web searches per question; lower means faster answers |
| `CLAUDE_MAX_OUTPUT_TOKENS` | `64000` | Upper limit on answer length (answers are normally short) |

`HISTORY_TURNS`, `IMAGE_MAX_SIDE`, `IMAGE_JPEG_QUALITY` and the microphone
settings work as in the Gemini version.

## Menu assistant: voice, camera, desktop, devices, PDF/CSV/Markdown (Claude)

[src-claude/audio_vis_desktop_pdf_csv_md_search.py](src-claude/audio_vis_desktop_pdf_csv_md_search.py)
combines the Claude assistant above with the menu and automatic voice detection
of the [LM Studio assistant](src-lms/README.md). In voice options you just talk:
it notices when you start and stop, so there is no key to press.

```bash
uv run python src-claude/audio_vis_desktop_pdf_csv_md_search.py
```

```bash
uv run python src-claude/audio_vis_desktop_pdf_csv_md_search.py --output screen
```

| Option | What it does |
|--------|--------------|
| 1, 2 | Voice or typed conversation |
| 3, 4 | Ask about an image file, by typing or by voice |
| 5 | Takes a camera photo for each spoken question |
| 6 | Takes a screenshot of the main display for each spoken question |
| 7 | Clears the conversation shared by options 1–6 |
| 8 | Converts a PDF to Markdown (scans too) |
| 9 | Converts tables in a PDF or image to CSV. A table that continues on the next page is joined; other tables get their own file. |
| 10 | **Show me a device**: identifies it, answers questions, finds its manual |
| 11 | Ask about PDF, CSV, Markdown, text and image files |
| o | Output: read aloud, screen only, or ask each time |
| s | Web search on/off |

Go back to the menu by typing `back`, saying "go back" or "done", or pressing
Ctrl+C. While an answer is being read aloud, Ctrl+C stops only the speech.

**Showing a device (option 10).** Choose voice or typing, then the camera or a
photo file. In the camera window press SPACE for each photo (include the label
with the model number) and ENTER when done. After it is identified, ask anything,
or say or type:

- `find the manual` — lists the manuals found. Pick one to download it to
  `src-claude/manuals/` and have questions answered from it with page numbers,
  or open it in the browser.
- `photo` — add more photos; `file` — add a manual you already have;
  `new device` — start over.

**Read aloud or screen only.** Use `--output speak|screen|ask`, menu option `o`,
or say "screen only" / "read aloud" (type `screen` / `speak`) inside an option.
Spoken answers are kept short; screen answers can be longer.

**Privacy.** Photos, screenshots, files and questions are sent to Claude; speech
is transcribed on your Mac. The desktop option sends your whole main display and
needs **Screen Recording** permission. Uploaded files are deleted when you leave
the option. The latest camera photo is kept as `src-claude/camera_capture.jpg`.

**Long PDFs.** In options 10 and 11, a PDF over 30 pages is sent as text without
its pictures, which uses far fewer tokens.

It reads the Claude variables above (`CLAUDE_EFFORT`, `WEB_SEARCH_MAX_USES`, …), plus:

| Variable | Default | Purpose |
|----------|---------|---------|
| `CLAUDE_MODEL` | `claude-opus-5-6` | Model to use |
| `OUTPUT_MODE` | `speak` | `speak`, `screen` or `ask` |
| `CONVERSION_EFFORT` | `medium` | Thinking effort for options 8 and 9 |
| `HISTORY_TURNS` | `10` | Earlier questions remembered |
| `SILENCE_DURATION` | `1.2` | Seconds of silence that end your question |
| `VAD_THRESHOLD` | `0.5` | Raise it if background noise triggers listening |
| `WHISPER_MODEL` | `base` | `small` or `medium` transcribe better but slower |
| `WHISPER_LANGUAGE` | `en` | Language you speak |
| `CAMERA_INDEX` | `0` | Which camera to use |

### The same assistant on Gemini

[src-gemini/audio_vis_desktop_pdf_csv_md_search_gemini.py](src-gemini/audio_vis_desktop_pdf_csv_md_search_gemini.py)
has the same menu, voice detection, commands and output choices, using Google's
Gemini and Google Search. It needs `GOOGLE_API_KEY` in `~/.config/.env`.

```bash
uv run python src-gemini/audio_vis_desktop_pdf_csv_md_search_gemini.py
```

What differs from the Claude version:

- Photos, screenshots, files and questions go to Google instead of Anthropic.
- Manuals and the latest camera photo are saved in `src-gemini/`.
- Manual links are checked before they are listed, because Gemini sometimes
  gives an address that doesn't exist. Each is marked `PDF` (can be downloaded)
  or `web` (open it in the browser).

`OUTPUT_MODE`, `HISTORY_TURNS`, the microphone, Whisper and camera variables
above work here too. The others are:

| Variable | Default | Purpose |
|----------|---------|---------|
| `GEMINI_MODEL` | `gemini-3.8-flash` | Model to use |
| `GEMINI_THINKING` | `low` | `minimal`, `low`, `medium` or `high` |
| `CONVERSION_THINKING` | `medium` | Thinking for options 8 and 9 |
| `GEMINI_MAX_OUTPUT_TOKENS` | `32768` | Upper limit per answer, thinking included |
| `ENABLE_GOOGLE_SEARCH` | `1` | `0` starts with web search off |

### The same assistant on OpenAI

[src-openai/audio_vis_desktop_pdf_csv_md_search_openai.py](src-openai/audio_vis_desktop_pdf_csv_md_search_openai.py)
has the same menu, voice detection, commands and output choices, using OpenAI's
GPT models and web search. It needs `OPENAI_API_KEY` in `~/.config/.env`, which
it reads before any `.env` in the project or its parent folders.

```bash
uv run python src-openai/audio_vis_desktop_pdf_csv_md_search_openai.py
```

What differs from the Claude version:

- Photos, screenshots, files and questions go to OpenAI. Speech is still
  transcribed on your Mac. Requests ask OpenAI not to store the conversation.
- Manuals and the latest camera photo are saved in `src-openai/`.
- Manual links are checked before they are listed, and marked `PDF` or `web`.
- A PDF can be at most 50 MB.

`OUTPUT_MODE`, `HISTORY_TURNS`, the microphone, Whisper and camera variables
above work here too. The others are:

| Variable | Default | Purpose |
|----------|---------|---------|
| `OPENAI_MODEL` | `gpt-6.2-sol` | Model to use |
| `OPENAI_EFFORT` | `low` | Reasoning effort: `low`, `medium`, `high`, `xhigh` or `max` |
| `CONVERSION_EFFORT` | `medium` | Reasoning effort for options 8 and 9 |
| `OPENAI_MAX_OUTPUT_TOKENS` | `32768` | Upper limit per answer, reasoning included |
| `WEB_SEARCH_MAX_USES` | `5` | Searches and pages opened per answer |
| `ENABLE_WEB_SEARCH` | `1` | `0` starts with web search off |

## Mock interview (Claude)

[src-claude/interview_claude.py](src-claude/interview_claude.py) turns the
assistant into a voice mock interview. A cartoon interviewer ("Alex") reads your
CV, asks you questions out loud one at a time, follows up when an answer is thin,
and writes a feedback report at the end. Your webcam is shown next to the
interviewer for realism only; it isn't used for scoring.

```bash
uv run python src-claude/interview_claude.py --cv ~/CV/my-cv.pdf
```

Options:

| Option | Purpose |
|--------|---------|
| `--cv PATH` | Your CV (PDF or text file). Required. |
| `--job PATH` | A job description, so questions are tailored to the role |
| `--type technical` | Technical interview: depth on the technologies and projects in your CV, design trade-offs, and one or two problem-solving questions you answer out loud. Default is `general`. |
| `--questions N` | Number of main questions (default 8). Use `2` or `3` for quick, cheap test runs. |
| `--voice NAME` | macOS voice for the interviewer, e.g. `Samantha` (list voices with `say -v '?'`) |
| `--no-camera` | Run without the webcam |

How it works:

1. Alex greets you and asks the first question. The app then **listens
   automatically**; there's no need to press anything.
2. Answer naturally. You can take up to 2 minutes. Your answer ends when you
   stop talking for about 3 seconds, or when you press **SPACE**.
3. Alex reacts briefly and asks a follow-up or the next question. No feedback
   is given during the interview, which keeps each turn quick and cheap.
4. After the last question, or whenever you press **E**, the interview ends
   and a feedback report is written. It covers an overall rating, each
   question (strengths, gaps and an outline of a stronger answer), strengths,
   areas to improve, technical depth for technical interviews, and how to
   prepare, followed by the full transcript.
5. The report is saved as `interview_reports/interview_<date>_<time>.md` in the
   folder you ran the command from.

Keys:

| Key | Action |
|-----|--------|
| SPACE | Finish your answer now (or start answering, if the app is waiting) |
| T | Type your answer in the terminal instead of speaking |
| E | End the interview now and get the feedback report |
| Q | Quit without feedback |

To save tokens while testing, use `--questions 2` and press **E** early.
Feedback is generated only once, at the end. If you end before answering
anything, no report is written and no feedback tokens are used.

Interview settings (environment variables):

| Variable | Default | Purpose |
|----------|---------|---------|
| `INTERVIEW_EFFORT` | `medium` | Claude's thinking for each interviewer turn (about 3 s per turn at `medium`); `low` is faster |
| `FEEDBACK_EFFORT` | `medium` | Claude's thinking for the final report; `high` gives a more thorough review |
| `ANSWER_MAX_SECONDS` | `120` | Longest answer recorded |
| `ANSWER_PAUSE_SECONDS` | `3` | Silence that ends your answer; raise it if you get cut off while thinking |
| `NO_ANSWER_TIMEOUT_SECONDS` | `20` | If you say nothing for this long, the app waits for SPACE or T |
| `INTERVIEWER_NAME` | `Alex` | The interviewer's name |
| `INTERVIEW_REPORT_DIR` | `interview_reports` | Where reports are saved |

Your CV is uploaded to the Claude Files API and deleted when the interview
ends (or after 48 hours at most).

### Gemini version of the interview

[src/interview_gemini.py](src/interview_gemini.py) is the same interview app
running on Google's `gemini-3.8-flash`. It has the same avatar, keys, options
and report format, so you can use whichever API key has tokens available:

```bash
# Claude (needs ANTHROPIC_API_KEY)
uv run python src-claude/interview_claude.py --cv ~/CV/my-cv.pdf --type technical
# Gemini (needs GOOGLE_API_KEY)
uv run python src/interview_gemini.py --cv ~/CV/my-cv.pdf --type technical
```

Gemini-specific settings:

| Variable | Default | Purpose |
|----------|---------|---------|
| `GOOGLE_API_KEY` | — | Gemini API key (required) |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Gemini model to use |
| `INTERVIEW_THINKING` | `LOW` | Thinking for each interviewer turn (`LOW`, `MEDIUM`, `HIGH`); `LOW` keeps turns at about 2–4 s |
| `FEEDBACK_THINKING` | `MEDIUM` | Thinking for the final report |

These replace `INTERVIEW_EFFORT` and `FEEDBACK_EFFORT` from the Claude version.
All other settings (`ANSWER_PAUSE_SECONDS`, `INTERVIEWER_NAME`, …) are shared.
Uploaded files go to the Gemini File API, are deleted when the interview ends,
and expire after 48 hours anyway.

## SQL database chat over MCP (srv-sql)

[srv-sql/](srv-sql/README.md) has an MCP server that exposes the Chinook
sample database (`srv-sql/data/chinook.db`) and two command-line chat clients
that query it in plain English: one using OpenAI `gpt-6.2-sol`, one using
Claude Opus 5.5. Keys come from `~/.config/.env` (`OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`).

```bash
cd srv-sql
uv run python mcpsqlclientanthropic.py -q "Which 5 artists have the most tracks?"
uv run python mcpsqlclientopenai.py
```

See [srv-sql/README.md](srv-sql/README.md) for details.

## Troubleshooting

- **"could not open the camera"** — grant camera access to your terminal app
  and close other apps using the camera.
- **"No clear speech detected"** or recording stops mid-sentence — speak closer
  to the mic, or lower `SILENCE_THRESHOLD` / raise `SILENCE_CHUNKS_TO_STOP`.
- **Pressing T does nothing visible** — the prompt is in the terminal; click
  the terminal window to type.
- **Answers are cut off** — raise `GEMINI_MAX_OUTPUT_TOKENS`.
- **Gemini misreads small text or details in the camera image** — raise
  `IMAGE_MAX_SIDE` (for example to `1600`).
- **Gemini mixes up an old topic with a new one** — press R to reset the conversation.
- **PyAudio fails to install** — run `brew install portaudio`, then `uv sync` again.
- **Claude version answers slowly** — most of the wait is web searching. Lower
  `WEB_SEARCH_MAX_USES` to `1`, or press S to turn search off for questions that
  don't need it.
