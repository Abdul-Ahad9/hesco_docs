# HESCO Document Maker

Describe a case or photograph the handwritten draft. Gemini reads the photo, GPT writes the document in official wording, you change anything on the page, and it comes out as PDF and Word.

| Document | Built from |
|---|---|
| **Noting sheet** | `NS-Nazeer_176.docx` (logo, margin line, numbering, signatures kept) |
| **Labour receipt** | built in code to match the Aftab / Rahbar receipts |
| **HESCO hand receipt (voucher)** | `FS_-Nazir-38.docx` |

Amounts, sub-totals, totals and "Rupees … Only" are always **calculated by the program**, never by the AI.

---

## 1. Setup on a laptop (Windows)

1. Install **Python 3.11+** from python.org (tick *"Add Python to PATH"*).
2. Install **LibreOffice** from libreoffice.org (needed for PDF and for counting pages).
3. Double-click **`run_windows.bat`**. The first run takes a few minutes; then the browser opens http://localhost:8501.
4. On the **Settings** page paste the two keys: OpenAI (https://platform.openai.com/api-keys, paid) and Gemini (https://aistudio.google.com/apikey, has a free tier). With only one key, that AI does both jobs. Without a key everything except the assistant works.

On Linux or Mac, use `./run.sh`.

## 2. Daily use

1. **Home**: choose the document, describe the case (English, Urdu or Roman Urdu), add photos if you have them, press **Write it for me**.
2. The document opens as it will print. **Click any text and type.** Rows, points, sections, approvals and vendors have their own add and delete buttons. In a point, Enter starts a new one; Ctrl+B makes text bold.
3. Or **tell the assistant** what to change: *"add one more point before the table that the residents complained twice"*, *"narrate it so that the XEN is accountable too if it is brought up in audit"*, *"shorten point 3"*. Point at a paragraph and press **Ask** to speak about that one.
4. Every change is marked on the page and listed with a tick. Untick what you don't want, or use Undo.
5. Buttons: **Improve everything** reads the document as the approving officer and as an auditor and gives suggestions to tick. **Fit on one page** appears when a noting is longer than a page: it shortens the wording, counts the printed pages, and tells you if the table alone is too long.
6. **Check** lists what is missing or doesn't add up. **Details** has the clause, approving authority and signing officers.
7. **Save**, then **PDF** or **Word**. Saved documents can be opened and changed at any time; earlier versions are kept. Unsaved work stays under *Not finished* for 14 days.

The assistant is told not to invent facts. What it doesn't know it writes as `[…]`, and figures that came from neither you nor the document are pointed out. Read the text before you sign it.

**HESCO hand receipt.** One approval is one S. No. and can have several vendors. Under **Details**, approved notings and saved labour receipts can be added with one click. The program warns when the bills exceed the approved amount or a bill was already claimed.

**Labour receipt.** The table prints when there is something to break down; a single lump sum is stated in the text only. Details → *Work table* overrides this.

Shaded text in a noting (amount, clause, authority) is filled in by the program and follows the table and the clause. In the data it is written `{AMOUNT}`, `{AMOUNT_SHORT}`, `{CLAUSE}`, `{NATURE}`, `{AUTHORITY}`.

## 3. Financial powers and the approvals register

- **`financial_powers.json`** holds the clauses: clause no., nature, per-case limit for each authority (`"full"` = Full Powers; leave an authority out if it has no power), and `yearly_budget` (`null` = no yearly limit). Add new clauses by copying an existing block.
- In a noting, choose the clause(s) under **Details**. The app picks the lowest authority whose limit covers the total, and you can override it. Paragraphs use `{CLAUSE}`, `{NATURE}` and `{AUTHORITY}`, which are filled in automatically. The assistant suggests the clause.
- A noting can cite **several clauses**. Choose them all; then, in the table, set the clause under each item (e.g. 6.2 for purchased items, 10.20 for labour) so its amount counts under that clause only. Items left without a clause count under every clause (e.g. administrative approval and technical sanction of the same work). Each clause's share is checked against that clause's limits, the noting goes up to the highest authority any clause needs, and the register counts each share under its own clause.
- Each generated noting is added to the **Register**. Tick *Approved* once it is signed. Only approved notings count against a clause's yearly budget (1 July – 30 June). The register is saved in `output/register.json`.

## 4. Teaching it your style

- **Standing instructions** on the Settings page apply to every document.
- The writer follows the style of your own saved notings that are closest to the case, approved ones first.
- **`examples/`** shows the reader finished documents. Add good ones as JSON and name them in `KINDS` in `hescodocs/extract.py`.
- The writing rules themselves are at the top of `hescodocs/writer.py`.
- **Templates**: change fonts, header or signature block in `templates/*.docx`. Keep the order of paragraphs and tables, because the code fills them by position.

## 5. Moving to your VPS (Ubuntu)

**Updating** (the usual case):

```bash
ssh root@<VPS-IP> /opt/hesco-docs/deploy/update.sh
```

Coming from the first (Streamlit) version, run it **twice**: the first run fetches the new program, the second one switches the server over to it.

`.env` and `output/` (documents, `register.json` and `settings.json`) live only on the VPS and are never in git. Back up `/opt/hesco-docs/output/`, or use *Download backup* on the Settings page.

**First-time setup** on a fresh server:

```bash
sudo apt install -y python3-venv libreoffice-writer-nogui fonts-liberation
sudo useradd -m -s /bin/bash hesco
sudo git clone https://github.com/Abdul-Ahad9/hesco_docs.git /opt/hesco-docs && sudo chown -R hesco:hesco /opt/hesco-docs
cd /opt/hesco-docs && sudo -u hesco python3 -m venv .venv && sudo -u hesco .venv/bin/pip install -r requirements.txt
sudo -u hesco cp .env.example .env && sudo -u hesco nano .env      # keys + APP_PASSWORD!
sudo apt install -y nginx && sudo cp deploy/nginx-hesco-docs.conf /etc/nginx/sites-available/hesco-docs
sudo ln -s /etc/nginx/sites-available/hesco-docs /etc/nginx/sites-enabled/ && sudo systemctl reload nginx
sudo cp deploy/hesco-docs.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now hesco-docs
```

The app is then at `http://<VPS-IP>:8501`. For a domain with HTTPS, see `deploy/Caddyfile`.

**Set `APP_PASSWORD` on the VPS.** These are official financial documents.
For the PDF to look the same as on Windows, install the Arial and Times New Roman fonts: `sudo apt install ttf-mscorefonts-installer`.

## 6. Privacy

Photos and text go to Google and OpenAI. On Gemini's **free tier** Google may use uploads to improve its products. Don't upload what may not leave HESCO, such as full CNIC numbers; leave the CNIC blank and write it by hand.

## Files

```
server.py                  web server: pages, sign-in, files
web/                       the interface (plain JavaScript, nothing to build)
hescodocs/writer.py        writing rules, edits by instruction, review, one-page fitting
hescodocs/llm.py           talks to GPT and Gemini
hescodocs/extract.py       reading photos
hescodocs/info.py          totals, authority and checks shown on the page
hescodocs/library.py       saved documents, versions, drafts
hescodocs/powers.py        financial powers and the register
hescodocs/wording.py       ready wording and the checks
hescodocs/models.py        fields of each document
hescodocs/noting.py  labour_receipt.py  hand_receipt.py     make the Word files
app.py                     only for servers still on the first version (see 5)
tests/                     python -m pytest tests   (needs: pip install pytest httpx)
generate_examples.py       rebuilds all examples into output/
```
