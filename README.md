# HESCO Document Maker

Photo of handwritten page → Gemini reads it → you check it → DOCX + PDF.

Makes three documents:

| Type | Built from |
|---|---|
| **Noting Sheet** | your `NS-Nazeer_176.docx` (logo, margin lines, numbering, signatures kept) |
| **Labour Payment Hand Receipt** | built in code to match your Aftab / Rahbar receipts |
| **HESCO Hand Receipt (voucher / FS)** | your `FS_-Nazir-38.docx` |

All amounts, sub-totals, grand totals and "Rupees … Only" are **calculated by the code**. Gemini only reads the page and writes the wording.

---

## 1. Setup on your laptop (Windows)

1. Install **Python 3.11+** from python.org (tick *"Add Python to PATH"*).
2. Install **LibreOffice** from libreoffice.org (needed for the PDF; DOCX works without it).
3. Get a free Gemini key: https://aistudio.google.com/apikey
4. Double-click **`run_windows.bat`**. The first run installs everything (2–3 minutes) and creates a `.env` file.
5. Open `.env` in Notepad, paste your key after `GEMINI_API_KEY=`, save, and run `run_windows.bat` again.
6. The browser opens at http://localhost:8501.

On Linux or Mac, use `./run.sh` instead.

## 2. Daily use

1. Choose the document type.
2. Upload one or more photos (or use the camera), then press **Read with Gemini**.
3. Check everything on the review screen, especially names, quantities and rates. Yellow "Check:" boxes show what Gemini wasn't sure about.
4. Press **Make DOCX + PDF** and download. A copy is also saved in `output/<date>/`.
5. The `.json` file keeps the data, so you can reopen and change it later with *Open saved .json*.

Writing tips on the review screen:
- `**text**` makes text bold. `*text*` makes it italic.
- In notings, `{AMOUNT}` becomes `Rs. 16,500/- (Rupees Sixteen Thousand Five Hundred Only)` and `{AMOUNT_SHORT}` becomes `Rs. 16,500/- only`.
- Leave a blank line between paragraphs. Each paragraph is numbered automatically.
- Noting items and voucher bills: rows with the same *Section* or *Approval* text are grouped together (A, B, C… or one S. No.).
- Leave the CNIC, date or voucher no. empty to get a blank line to fill by hand.

## 3. Financial powers and the approvals register

- **`financial_powers.json`** holds the clauses: clause no., nature, per-case limit for each authority (`"full"` = Full Powers; leave an authority out if it has no power), and `yearly_budget` (`null` = no yearly limit). Add new clauses by copying an existing block.
- On the noting screen, choose the **Clause(s)**. The app picks the lowest authority whose limit covers the total, and you can override it. Paragraphs use `{CLAUSE}`, `{NATURE}` and `{AUTHORITY}`, which are filled in automatically. Gemini suggests the clause.
- A noting can cite **several clauses**. Choose them all; then, in the items table, set each item's *Clause* (e.g. 6.2 for purchased items, 10.20 for labour) so its amount counts under that clause only. Items left without a clause count under every clause (e.g. administrative approval and technical sanction of the same work). Each clause's share is checked against that clause's limits, the noting goes up to the highest authority any clause needs, and the register counts each share under its own clause.
- Each generated noting is added to **📒 Approvals register** (sidebar). Tick *Approved* once it is signed, or untick it. Only approved notings count against a clause's yearly budget (1 July – 30 June). The register is saved in `output/register.json`.

## 4. Teaching it your style

- **Extra instructions** box (sidebar): one-off instructions, e.g. *"authority is SDO Civil"*.
- **`examples/` folder**: Gemini copies the style of these finished examples. Add more good notings as JSON (the easiest way is to save one from the app with *Data (.json)* after you've corrected it, then put it in `examples/` and add its name to `KINDS` in `hescodocs/extract.py`).
- **Templates**: to change fonts, the header or the signature block, edit `templates/noting_template.docx` or `templates/hand_receipt_template.docx` in Word or LibreOffice. Keep the paragraph and table order the same, because the code fills them by position.

## 5. Moving to your VPS (Ubuntu)

**Updating** (the usual case): commit and `git push` on your laptop, then

```bash
ssh root@<VPS-IP> /opt/hesco-docs/deploy/update.sh
```

`.env` and `output/` (generated documents and `register.json`) live only on the VPS and are never in git. Back up `/opt/hesco-docs/output/`.

**First-time setup** on a fresh server:

```bash
sudo apt install -y python3-venv libreoffice-writer-nogui fonts-liberation
sudo useradd -m -s /bin/bash hesco
sudo git clone https://github.com/Abdul-Ahad9/hesco_docs.git /opt/hesco-docs && sudo chown -R hesco:hesco /opt/hesco-docs
cd /opt/hesco-docs && sudo -u hesco python3 -m venv .venv && sudo -u hesco .venv/bin/pip install -r requirements.txt
sudo -u hesco cp .env.example .env && sudo -u hesco nano .env      # key + APP_PASSWORD!
sudo cp deploy/hesco-docs.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now hesco-docs
```

The app is then at `http://<VPS-IP>:8501`. For a domain with HTTPS, see `deploy/Caddyfile`.

**Set `APP_PASSWORD` on the VPS.** These are official financial documents.
For the PDF to look the same as on Windows, install the Arial and Times New Roman fonts: `sudo apt install ttf-mscorefonts-installer`.

## 6. Privacy note

On Gemini's **free tier**, Google may use what you upload to improve its products. Don't upload anything you're not allowed to share outside HESCO, such as full CNIC numbers. You can leave the CNIC blank and write it by hand. The paid tier doesn't use your data.

## Files

```
app.py                     web app (Streamlit)
hescodocs/models.py        fields of each document
hescodocs/extract.py       Gemini prompts + reading photos
hescodocs/noting.py        noting generator
hescodocs/labour_receipt.py
hescodocs/hand_receipt.py  voucher generator
hescodocs/money.py         totals, "24,810/-", amount in words
templates/                 your DOCX templates
examples/                  example data (also used to teach Gemini your style)
generate_examples.py       python generate_examples.py → rebuilds all examples into output/
```
