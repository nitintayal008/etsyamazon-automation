# Amazon Automation

## Setup

1. Clone the repository:
   ```bash
   git clone <repo-url>
   cd "amazon automation"
   ```

2. Create and activate a virtual environment:
   - Windows:
     ```bash
     python -m venv venv
     .\venv\Scripts\activate
     ```
   - macOS/Linux:
     ```bash
     python3 -m venv venv
     source venv/bin/activate
     ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Create local config files if needed:
   - `.env` for secrets or environment variables
   - `settings.json` only if the project requires it

5. Run the app:
   ```bash
   python app.py
   ```
6. To run in stremlit
venv\Scripts\python.exe -m streamlit run app.py
