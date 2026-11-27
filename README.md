# Nullclass Customer Service Chatbot: Internship Extensions

> **New here? Open the [`NEXT_STEPS_READ_ME_FIRST`](NEXT_STEPS_READ_ME_FIRST/) folder first.** It has a to-do list and a prompt to paste into Claude for step-by-step help.

**Training project.** A question-and-answer chatbot for **Nullclass**, an e-learning company that sells data courses and virtual internships. It answers learner questions from the company's FAQ file `dataset/dataset.csv` (76 real FAQs). The original version used LangChain, FAISS, instructor embeddings, Google PaLM and Streamlit. Its code is kept unchanged in `src/` (`main.py`, `langchain_helper.py`), and its original README is in `docs/TRAINING_PROJECT_README.md`.

**Internship work.** The same chatbot, using the same `dataset.csv` as its knowledge base, extended with the six assigned features:

| # | Feature | Package |
|---|---------|---------|
| 1 | Production pipeline that updates and monitors the knowledge base. FAQ CSV rows and policy documents are processed incrementally, with duplicate checks, quarantine, versions, rollback, a quality gate, a scheduler and monitoring | `supportbot/kb_pipeline`, `supportbot/core/monitoring.py`, `supportbot/security` |
| 2 | Reading screenshots, course invoices, PDFs and images with OCR | `supportbot/multimodal` |
| 3 | Turning unresolved conversations into support tickets, with SLA tracking and routing | `supportbot/tickets`, `supportbot/core/calendar.py` |
| 4 | RAG knowledge assistant: metadata, authorised retrieval, policy dates, citations | `supportbot/rag` |
| 5 | Multilingual sentiment analysis, tone adjustment and escalation | `supportbot/sentiment` |
| 6 | Three extra languages (Hindi, Spanish, French), mixed-language messages and sessions | `supportbot/multilingual` |

`supportbot/core/chatbot.py` joins all six into one `SupportChatbot.handle()` call. A Streamlit dashboard (`app/streamlit_app.py`) shows every feature, keeping the Streamlit interface from the training project.

### What changed from the training project, and why

| Training project | Internship version | Reason |
|------------------|--------------------|--------|
| `CSVLoader` reads `dataset.csv` once | Each FAQ row becomes a versioned document with metadata (version, course, region, access level, effective and expiry dates). New FAQ CSVs are merged in by the update pipeline | Tasks 1 and 4 need versions, dates, access levels and incremental updates |
| FAISS with `hkunlp/instructor-large` embeddings | BM25 keyword retrieval with a phrase bonus, plus a near-exact FAQ question match | Runs offline with no 1.3 GB model download, gives the same result every time (needed for hidden evaluation), and shows which words matched |
| Google PaLM writes the answer | The answer is built from the retrieved FAQ or policy text with numbered citations. **Gemini (optional)** can rephrase it, using the same prompt as the training project, but every sentence is checked against the evidence first | Google has retired PaLM. Task 4 needs citations and detection of unsupported claims |
| "I don't know" when the context has no answer | Kept: weak or missing evidence is refused. Ambiguous questions get a clarifying question | Same principle, made measurable |

---

## Quick start

```bash
cd customer_service_chatbot_LLM
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**Install Tesseract OCR** (needed for Task 2 only; everything else works without it):

- Ubuntu: `sudo apt install tesseract-ocr`
- macOS: `brew install tesseract`
- Windows: run the installer from https://github.com/UB-Mannheim/tesseract/wiki. The default folder is detected automatically. For any other folder, set `TESSERACT_CMD` to the full path of `tesseract.exe`.

```bash
python -m pytest                       # 159 tests covering every hidden-evaluation scenario
python scripts/demo.py                 # console walkthrough of all 6 tasks (simulated clock)
streamlit run app/streamlit_app.py     # dashboard at http://localhost:8501
python scripts/run_scheduler.py        # long-running knowledge-base update scheduler (Task 1)
```

Optional: `pip install google-genai`, then copy `.env.example` to `.env` and add `GOOGLE_API_KEY`. Gemini will then phrase answers, and the citation and grounding checks still apply.

---

## Project layout

```
dataset/dataset.csv           Nullclass FAQ dataset from the training project (prompt,response)
src/                          training project code, unchanged (LangChain + FAISS + PaLM)
config/settings.yaml          every threshold, timing, rule, role, agent and SLA (runtime-changeable)
data/knowledge_base/          policy documents with metadata: refunds, EMI, certificates, internship,
                              payments (India / international), course access, troubleshooting, internal guides
data/eval/golden_qa.yaml      golden questions used as the quality gate (FAQ and policy questions)
data/orders.json              sample learners and course orders
supportbot/                   internship package (one sub-package per task + core + security)
app/streamlit_app.py          glassmorphism dashboard with a simulated clock
scripts/demo.py               scripted walkthrough for the demo video
tests/                        one test file per task + end-to-end integration tests
```

---

## Task 1: Knowledge-base update pipeline

**Version 1** is built from `data/knowledge_base/*.md` plus every row of `dataset/dataset.csv`, giving 92 documents.

**Updates.** Files placed in `data/kb_incoming/` are checked by SHA-256, so only new or modified files are processed. Two kinds of file are accepted:
- `.md`/`.txt` policy documents
- `.csv` FAQ batches in the same format as `dataset.csv`

Each FAQ row is handled on its own:
- A new question is added.
- An existing question with a new answer becomes the next version of that FAQ.
- An identical row is reported as a duplicate. Re-importing the whole dataset gives 76 duplicates.
- An empty row or a row containing a prompt injection is quarantined without blocking the rest of the batch.

**Checks on every file:**
- type, size, encoding, metadata and dates
- prompt-injection scan
- exact duplicates (by hash) and near-duplicates (by similarity)
- version conflicts

Invalid files go to `quarantine/` with a reason file.

**Versions and rollback.** Every update is stored as an immutable snapshot, and the active version is switched atomically. `rollback()` restores the previous good version.

**Quality gate.** The golden set runs against the candidate and the active version. The update is **rejected** if accuracy or grounding falls below the minimum, or if the candidate scores lower than the active version.

**Scheduler:**
- Builds at a configurable time.
- Retries a failed build after **15, 30 and 60 minutes**.
- Activates approved updates **only inside the maintenance window**.
- Runs health checks for **5 minutes** after activation and **rolls back automatically** if one fails.

**Security and monitoring:**
- Role-based access (`kb:update`, `kb:approve`, `kb:rollback`) with an audit log.
- Masked logs.
- Monitoring of latency (p50/p95), failure rate, confidence and escalation rate, with alerts.

Tests: `tests/test_task1_kb_pipeline.py`. They cover duplicate documents, failed updates, service outages, unauthorised access and simulated maintenance windows.

## Task 2: Messages, screenshots, invoices, PDFs and product images

**Upload safety.** Files are rejected when they are:
- disguised or double-extension files (`invoice.pdf.exe`)
- executables, SVG or HTML
- decompression bombs
- PDFs with JavaScript, launch actions or embedded files, or encrypted PDFs
- images with data hidden after the picture

**OCR.** Tesseract reads the file, with a confidence score per word. A second binarised pass catches faint hidden text.

**Quality gate.** Blur, low resolution and low OCR confidence make the bot ask for a clearer file.

**Extraction:**
- order IDs, dates and amounts (including the invoice total)
- course names and codes (`NC-DSB-01`)
- error codes (`ERR-502`)

**A value that isn't found stays empty. Nothing is invented.**

**Comparison.** Values in the file are compared with the learner's message *and* the order record. Any conflict means the bot lists both values and asks which is correct.

**Background queue.** Processing that takes longer than 30 s moves to a background queue, and the learner is notified when it finishes.

**Retention.** Uploads are deleted after the configured retention period. An expired file can't be used, and another learner can't read someone else's file.

**Masking.** Logs mask card numbers, CVV, emails, phone numbers, UPI IDs, Aadhaar, PAN and IFSC.

Tests: `tests/test_task2_files.py`. They cover blurred images, mismatched invoices, delayed processing, expired files and prompt injection hidden in images.

## Task 3: Unresolved conversations → tickets

**Extraction.** Each ticket gets the learner, order, course, issue, evidence and contact details. When required details are missing, the ticket waits in `pending_info` and the bot asks for them.

**Categories:** payment, refund, course access, certificate, internship, technical, account security, general.

**Priority** combines severity, sentiment, waiting time and impact (tier, order value, how many learners are affected). **SLA rules** set minimum priorities.

**SLA timing:**
- Deadlines are measured in **business time**, excluding configured weekends and holidays.
- A warning fires at **75%** of the allowed time, and the ticket is **escalated automatically** after a breach.
- Config is re-read on every check, so runtime changes apply immediately.

**Routing** considers skills, availability, workload and language:
- No suitable agent → fallback team, then the queue.
- After hours: P1 tickets go to on-call; the rest wait for the next business day.

**Duplicates and related issues:**
- A repeat request from the same learner is merged into the existing ticket.
- Different learners hitting the same error are grouped into one incident.
- Unrelated issues in one chat become separate, linked tickets.

**Handoff summary.** Names, contact details and card numbers are masked.

Tests: `tests/test_task3_tickets.py`. They cover duplicate tickets, unavailable teams, after-hours requests and runtime SLA changes.

## Task 4: RAG knowledge assistant

**Documents.** The FAQ rows and policy documents all carry `version, product (course), region, access_level, effective_date, expiry_date`.

**Answering pipeline:**
1. Block prompt-injection in the question.
2. Work out the policy date:
   - **Current questions** use today's date, so future and expired policies are ignored.
   - **Historical questions** use the policy active on the date the learner gives.
3. Filter documents by the user's role (public/customer/internal/restricted). Restricted content is never revealed.
4. **Pick the latest applicable policy** when documents conflict.
5. Retrieve with BM25, plus a near-exact FAQ match.
6. **Refuse** when evidence is missing ("Do you have javascript course?"). **Ask for clarification** when the answer depends on the course or region.
7. **Every factual sentence has a numbered source citation.**

**Unsupported claims.** Claims the evidence doesn't support are detected and removed, both in LLM drafts and in figures the learner states.

**Malicious instructions** inside documents or FAQ rows are stripped and never followed.

Tests: `tests/test_task4_rag.py`. They cover conflicting, restricted, expired, future-dated and prompt-injected policies.

## Task 5: Multilingual sentiment and escalation

**Labels:** positive, neutral, negative, frustrated, urgent, sarcastic. Lexicons cover English, Hindi, Hinglish, Spanish and French, with negation and sarcasm handling. Each result has a confidence score and probabilities per label. Conversation history is weighed in.

**Tone.** The bot's tone changes with the learner's mood, but **the policy text in the answer never changes**.

**Escalation conditions:**
- **High-risk issues escalate even when written calmly:** account compromise, duplicate payment, legal threat.
- 3 negative messages within the last 5.
- A negative conversation unresolved for **more than 15 minutes** (works with simulated time).

**Routing:**
- business hours → live agent
- after hours and urgent → **on-call queue**
- after hours and not urgent → **next working day**

Every escalation records the reason, the condition that fired, and a masked conversation summary.

Tests: `tests/test_task5_sentiment.py`. They cover sarcasm, calm high-risk complaints, after-hours requests and simulated time changes.

## Task 6: Three additional languages and sessions

**Languages:** English plus **Hindi, Spanish and French**. Romanised Hindi (Hinglish), mixed-language messages and switching language mid-conversation all work.

**Clarification.** Low language confidence → the bot asks which language to use. Low intent confidence → the bot asks for details.

**Entities.** Names, order IDs, dates and course codes are protected during processing and restored exactly.

**Understanding the message:**
- Spelling errors are corrected ("refnd", "cancle", "certifcate").
- Several requests in one message are each answered ("Do you provide internship and also do you offer EMI?").
- Corrections are applied ("sorry, I meant ORD-654321").
- Ambiguous follow-ups use the conversation context ("how do I get the certificate for it?").

**Sessions:**
- Each session is isolated. One learner can never see another learner's session or orders.
- At least 10 messages of context are kept.
- A session ends after **30 minutes** of inactivity.
- A learner who returns **within 24 hours** gets the conversation summary restored; after that, a new session starts.
- All of these settings are configurable.

Tests: `tests/test_task6_multilingual.py`. They cover unseen multilingual conversations, ambiguous follow-ups and session expiry.

---

## Design decisions

- **Built on the training project.** Same company, same FAQ dataset, same Streamlit front end and the same "answer only from the context, otherwise say you don't know" principle. The internship adds production features around it.
- **Deterministic and offline by default.** The rules, lexicons and BM25 retrieval are explainable and reproducible, and need no paid API. The LLM is an optional extra and can't add facts that aren't in the evidence.
- **Injectable clock.** All time-based logic can be simulated: retries, maintenance windows, SLA, 15-minute escalations, session expiry and file retention.
- **Everything configurable.** All of it lives in `config/settings.yaml`, and `Settings.set()` changes values at runtime.
- **Defence in depth against prompt injection.** Checks run on chat messages, document and FAQ ingestion, retrieval, and OCR text (including hidden text).
- **Known limitation.** The FAQ dataset and policies are in English. Learners writing in Hindi, Spanish or French get a localised intro, and the cited policy is quoted in English so the answer stays exactly grounded.
