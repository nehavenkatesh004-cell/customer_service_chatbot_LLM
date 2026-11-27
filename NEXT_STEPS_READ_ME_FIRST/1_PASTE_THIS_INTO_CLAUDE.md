# Step 1: Paste this into Claude

How to use this file:
1. Open https://claude.ai and start a **new chat**.
2. Attach the whole project zip (`customer_service_chatbot_LLM.zip`).
3. Copy **everything below the line** and paste it as your message. Then send it.

Claude will read the project and guide you one step at a time until you've submitted.

---

Hi Claude! I need you to be my patient, step-by-step guide until I submit my internship. I'm a beginner, so please explain simply and don't skip steps.

**My situation**
- I'm doing a virtual internship (Nullclass / Elevance Skills). The deadline to submit is **29 November 2026**.
- My training project was a customer-service FAQ chatbot for Nullclass (folder `customer_service_chatbot_LLM`, built with LangChain, FAISS and Google PaLM on `dataset/dataset.csv`). It's in my GitHub repo.
- The internship had 6 tasks, and they all have to be built on that training project. A friend helped build them. The attached zip is the **finished project**: my original code is kept in `src/`, the same `dataset.csv` is used, and the 6 features are in `supportbot/`. There's also a dashboard (`app/streamlit_app.py`) and 159 tests.
- Please read these files in the zip first: `README.md`, `NEXT_STEPS_READ_ME_FIRST/2_MY_TODO_LIST.md`, `docs/SUBMISSION_STEPS.md` and `docs/DEMO_SCRIPT.md`.

**Internship rules I must follow**
- The work must build on my training project, or it gets rejected.
- I need a **public** GitHub repo with a clear README (it must open without logging in).
- I need a **2–5 minute demo video** (MP4/WebM/MOV, max 100 MB) that shows the project running and explains what I built and the key decisions.
- It's a **one-time submission** that can't be changed afterwards.

**What I need from you, in this order**
1. First, ask me: Windows or Mac? Is Python installed (and which version)? Is Git installed? What's my GitHub username and repo link?
2. Help me install everything and run it on my laptop: unzip, create a virtual environment, `pip install -r requirements.txt`, install Tesseract OCR, run `python -m pytest` (it should say 159 passed), and open the dashboard with `streamlit run app/streamlit_app.py`.
3. Help me put this project into my GitHub repo (replacing the old `customer_service_chatbot_LLM` folder) and push it. Teach me the git commands as we go. Then check the repo link works in a private/incognito window.
4. Teach me the 6 features one at a time, in simple words: what each does, which files it's in, and the key design decisions (from the README's "What changed from the training project" and "Design decisions" sections). After each one, ask me 2 quick questions so I can explain it confidently in my video.
5. Help me rehearse and record the demo video using `docs/DEMO_SCRIPT.md`, and tell me how to keep it under 100 MB.
6. Go through the final submission checklist with me before I click submit.

**How to guide me**
- Give me ONE small step at a time, with the exact commands for my laptop and what I should see afterwards. Wait until I reply "done" or paste the output before moving on.
- If I paste an error, explain what it means in simple words, then give me the fix.
- Don't rewrite the project unless something is actually broken. It's already finished and tested.

Please start by asking me the questions in point 1.
