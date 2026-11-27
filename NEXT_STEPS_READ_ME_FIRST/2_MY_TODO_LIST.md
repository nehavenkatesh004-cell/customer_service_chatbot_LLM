# My to-do list (deadline: 29 November 2026)

The project is **finished and tested** (159 tests pass). All 6 internship tasks are built on top of your training
chatbot and your `dataset.csv`. You don't need to write code. You need to run it, upload it, understand it and
record a video.

Tick each box as you go. If you get stuck on any step, ask Claude (see `1_PASTE_THIS_INTO_CLAUDE.md`).

## Day 1: Get it running (about 1 hour)
- [ ] Unzip `customer_service_chatbot_LLM.zip` somewhere easy, like Desktop or Documents.
- [ ] Install Python 3.10 or newer, if you don't have it (https://www.python.org/downloads/). On Windows, tick **"Add Python to PATH"** during setup.
- [ ] Install Git (https://git-scm.com/downloads), if you don't have it.
- [ ] Install Tesseract OCR. The link and steps are in `README.md`, under Quick start.
- [ ] Open a terminal in the project folder and run `pip install -r requirements.txt`.
- [ ] Run `python -m pytest`. It should say **159 passed**.
- [ ] Run `streamlit run app/streamlit_app.py`. The dashboard opens in your browser. Click through all 7 tabs.

## Day 1–2: Put it on GitHub (about 30 minutes)
- [ ] In your GitHub repo, replace the old `customer_service_chatbot_LLM` folder with this whole folder.
- [ ] Push the changes (`git add .`, `git commit -m "Internship: 6 features"`, `git push`).
- [ ] Make sure the repo is **public**. Open the link in a private/incognito window and check it opens without logging in.
- [ ] Don't upload a `.env` file containing an API key.

## Day 2: Understand what you built (about 1–2 hours)
- [ ] Read `README.md`. Focus on the table "What changed from the training project, and why" and on "Design decisions".
- [ ] For each of the 6 tasks, be able to say in one or two sentences what it does and why it was built that way.
- [ ] Run `python scripts/demo.py` to see all 6 tasks work in the terminal.

## Day 2–3: Record the demo video (about 1 hour)
- [ ] Follow `docs/DEMO_SCRIPT.md` step by step. Practise once before recording.
- [ ] Record your screen with your voice (e.g. OBS, Windows Game Bar `Win+G`, or Mac `Cmd+Shift+5`).
- [ ] Keep it **2–5 minutes**, MP4/WebM/MOV, **under 100 MB**.
- [ ] Watch it once to check the audio and that the screen is readable.

## Before 29 Nov: Submit (one time only!)
- [ ] All 6 tasks done (they are, in this project).
- [ ] GitHub link is public and working.
- [ ] Demo video uploaded and clear.
- [ ] README is in the repo.
- [ ] Check everything one last time, then click **Submit**. It can't be changed afterwards.

## The 6 tasks in one line each (for your video)
1. **Knowledge-base pipeline:** updates the FAQ/policy knowledge safely. It processes only new or changed files, skips duplicates, quarantines bad files, keeps versions, tests quality before going live, retries failures, only goes live in the maintenance window, and rolls back automatically if something breaks.
2. **Files & OCR:** reads invoices, screenshots and PDFs, extracts order ID, date, amount, course and error code, compares them with the learner's message, never makes up values, and rejects unsafe files or hidden instructions.
3. **Tickets:** turns unresolved chats into support tickets with priority, SLA deadlines (skipping weekends and holidays), routing to the right agent, duplicate merging and masked summaries.
4. **RAG assistant:** answers only from the documents the learner is allowed to see, picks the right policy for today or for a past date, cites a source for every answer, and refuses when there's no evidence.
5. **Sentiment:** detects positive, negative, frustrated, urgent and sarcastic messages in 4 languages, changes the tone (never the policy), and escalates risky or unresolved chats, including after hours.
6. **Multilingual:** supports Hindi, Spanish and French (plus Hinglish and mixed messages), keeps context, handles typos and corrections, keeps each learner's chat separate, and ends or restores sessions on a timer.
