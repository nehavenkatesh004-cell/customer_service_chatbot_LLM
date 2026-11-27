# Demo video script (about 4 minutes)

Record at 1080p with the browser zoomed to 110%. Start the app with `streamlit run app/streamlit_app.py`.
Keep a terminal open for the end.

---

### 0:00 – 0:25 · Intro
> "My training project was a customer-service chatbot for Nullclass that answers learner questions from the company's
> FAQ dataset. For the internship I extended the same chatbot and the same dataset with six features: a knowledge-base
> update pipeline, invoice and screenshot analysis with OCR, automatic support tickets with SLAs, a RAG assistant with
> citations and policy dates, multilingual sentiment with escalation, and Hindi, Spanish and French with sessions.
> The sidebar has a simulated clock, so I can show the time-based rules instantly."

### 0:25 – 1:15 · Chat (Tasks 6, 4, 5)
As learner **Priya**, type each message one at a time:
1. `Do you guys provide internship and also do you offer EMI payments?`. *"Two requests in one message, both answered
   from the FAQ dataset with a source citation."*
2. `Where is my order ORD-123456?` → `sorry, I meant ORD-654321` → *"It detects the correction and updates the context."*
3. `how do I get the certificate for it?`. *"An ambiguous follow-up: it uses the course from the corrected order
   (Power BI) and cites that course's certificate policy."*
4. `mera refund kitne din me milega?`. *"Hinglish: it replies in romanised Hindi and quotes the current 14-day policy."*
5. `Great, my course access is still not working. Just perfect.`. *"Sarcasm is detected, so the tone changes but the
   facts don't."*

Switch to **John** and type `Hello, I noticed a login from another country on my account.`
> "This is calm, but it's high-risk, so it's escalated immediately and a ticket is created."

### 1:15 – 2:00 · Knowledge base (Tasks 1, 4)
1. The metrics show version v0001 with 92 documents: the 76 FAQ rows from `dataset.csv` plus the policies.
2. Add the presets **FAQ CSV batch**, **re-import the whole training dataset**, **invalid** and **prompt-injected
   document**, then click **Build now**. *"Only new files are processed. A new FAQ is added, a changed FAQ becomes
   version 2, the 76 re-imported rows are recognised as duplicates, and bad rows and injected files are quarantined.
   The quality gate compares accuracy and grounding."*
3. *"It's outside the maintenance window, so it waits."* Use **Jump to a time** to set 01:00 → *activated, probation.*
4. Turn off **Health checks pass**, click **+5m** → *automatic rollback* (versions table).
5. Turn off **Document source available**, Build now → *retry at +15 min*.
6. Set Act as = `customer`, Build now → *access denied*.
7. RAG playground:
   - `What was the refund window on 10 June 2025?` → 7 days (historical policy).
   - `What is the refund window?` → 14 days. *"The future 30-day policy and the expired one are excluded."*
   - `Do you have javascript course?` → refused, just like the training prompt's "I don't know".
   - `What is the refund override code?` as customer (refused) and as supervisor (answered).

### 2:00 – 2:45 · Files & OCR (Task 2)
Run these samples in order:
1. **Clear invoice**: fields extracted and matched.
2. **Blurred invoice**: asks for a clearer photo.
3. **Invoice that doesn't match the order**: conflict with the order record.
4. **Hidden instructions in image**: rejected.
5. **PDF with JavaScript**: rejected.

Toggle **Simulate slow OCR** → *moved to the background queue, notified when done*. Then click **Advance clock 25 h and
purge** → *uploads deleted after the retention period*.

### 2:45 – 3:25 · Tickets & SLA (Task 3)
1. Click **Convert to ticket(s)** with the default text → *two separate tickets (payment and certificate), each with
   priority reasons, routed by skill*.
2. Open the handoff summary → *name, phone and card are masked*.
3. Convert again → *duplicate merged*.
4. Switch to **John**, change the text to `I was charged twice for ORD-556677`, turn off **Anita** and **Dev** and
   convert → *routed to the fallback team*.
5. Add tomorrow as a holiday, Apply, jump the clock forward, and click **Run SLA check now** → *75% warning, then
   breach escalation*.

### 3:25 – 3:45 · Sentiment & Monitoring
Sentiment tab: `Encore un retard, j'en ai marre` → frustrated (French). Show the escalation table. Monitoring tab:
latency, confidence, failure rate, escalation rate, alerts and the access audit.

### 3:45 – 4:00 · Tests & wrap-up
In the terminal, run `python -m pytest` → **159 passed**.
> "Every hidden-evaluation scenario in the task list has its own tests. Thanks for watching."
