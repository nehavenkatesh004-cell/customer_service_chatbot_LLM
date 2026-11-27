# Submission steps

1. **Put the code in your repo.** Replace the `customer_service_chatbot_LLM` folder in your GitHub repo with this
   folder. Your original `src/` code and `dataset/dataset.csv` are already inside it.
2. **Run it once.** Follow the README: install the requirements and Tesseract, then run:
   - `python -m pytest`. It should say **159 passed**.
   - `streamlit run app/streamlit_app.py`. Click through each tab.
3. **Push it.** From the repo folder:
   ```bash
   git add .
   git commit -m "Internship: 6 production features on the customer service chatbot"
   git push
   ```
   Do not commit a `.env` file with an API key (`.gitignore` already blocks it).
4. **Check the repo is public.** Open the link in a private/incognito window and confirm it opens without logging in.
5. **Record the demo video.** Follow `docs/DEMO_SCRIPT.md`. Keep it 2–5 minutes, MP4 under 100 MB. Watch it once before
   uploading.
6. **Submit.** Go through the final checklist on the internship page before clicking submit. It's a one-time submission.
