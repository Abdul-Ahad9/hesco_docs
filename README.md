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

1. **Make a document**: choose the type, then either upload photos (or an old PDF / Word document) and press **Read with Gemini**, or start from ready official wording and type it yourself.
2. Check everything, especially names, quantities and rates. *Things to check* on the right lists what is missing or does not add up.
3. **Preview** shows the pages as they will print. **Save and make files** makes the PDF and Word file.
4. Work that is not saved is kept as a draft for 14 days, even if the browser is closed.

**Old documents.** **Saved documents** lists everything ever made (also from before this page existed). Search by name, shop, item or amount, then download, edit or copy it, or tick several and download them as a ZIP. Editing replaces the document and keeps the earlier version; *Make a copy* starts a new case. Deleted documents can be restored from the bottom of the page.

**HESCO Hand Receipt.** One card = one approval = one S. No. List all its vendors (M/s) as rows of that card. An approval can be added straight from the approvals register and a labour payment from a saved labour receipt. The app warns when bills exceed the approved amount or a bill was already claimed in another voucher.

**Labour receipt.** The payment table is printed when there is something to break down; a single lump-sum payment is stated in the text only. Choose *Always* or *Never* to decide yourself. Rows can be labourers, masons, helpers… × days, or work paid by the job, trip, Rft (leave *Days* empty). A *Period* column appears if you fill in dates.

**Improve wording** lets Gemini correct grammar and make the text more formal. It may not change figures: a rewrite that does is rejected. *Undo improvement* brings your text back.

Writing tips:
- `**text**` makes text bold. `*text*` makes it italic. Leave a blank line between paragraphs; they are numbered automatically.
- In notings, `{AMOUNT}` becomes `Rs. 16,500/- (Rupees Sixteen Thousand Five Hundred Only)` and `{AMOUNT_SHORT}` becomes `Rs. 16,500/- only`.
- Leave the CNIC, date or voucher no. empty to get a blank line to fill in by hand.

## 3. Financial powers and the approvals register

- **`financial_powers.json`** holds the clauses: clause no., nature, per-case limit for each authority (`"full"` = Full Powers; leave an authority out if it has no power), and `yearly_budget` (`null` = no yearly limit). Add new clauses by copying an existing block.
- On the noting page, choose the **Clause(s)**. The app picks the lowest authority whose limit covers the total, and you can override it. Paragraphs use `{CLAUSE}`, `{NATURE}` and `{AUTHORITY}`, which are filled in automatically. Gemini suggests the clause.
- A noting can cite **several clauses**. Choose them all; then, in the items tables, set each item's *Clause* (e.g. 6.2 for purchased items, 10.20 for labour) so its amount counts under that clause only. Items left without a clause count under every clause (e.g. administrative approval and technical sanction of the same work). Each clause's share is checked against that clause's limits, the noting goes up to the highest authority any clause needs, and the register counts each share under its own clause.
- Each generated noting is added to the **Approvals register**. Tick *Approved* once it is signed, or untick it, then save. Only approved notings count against a clause's yearly budget (1 July – 30 June). The register is saved in `output/register.json`.

## 4. Teaching it your style

- **Instructions for Gemini**: one-off instructions next to the upload, e.g. *"authority is SDO Civil"*; for every document on the **Settings** page.
- **`examples/` folder**: Gemini copies the style of these finished examples. Add more good notings as JSON (the easiest way is to download its data file under **Saved documents** after you've corrected it, then put it in `examples/` and add its name to `KINDS` in `hescodocs/extract.py`).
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
app.py                     web app (Streamlit): start-up, password, pages
ui/editor.py               the 'Make a document' page
ui/pages.py                saved documents, register, financial powers, settings
hescodocs/library.py       saved documents, versions, drafts
hescodocs/wording.py       ready wording and the checks
hescodocs/models.py        fields of each document
hescodocs/extract.py       Gemini prompts + reading photos
hescodocs/noting.py        noting generator
hescodocs/labour_receipt.py
hescodocs/hand_receipt.py  voucher generator
hescodocs/money.py         totals, "24,810/-", amount in words
templates/                 your DOCX templates
examples/                  example data (also used to teach Gemini your style)
tests/                     python -m pytest tests   (needs: pip install pytest)
generate_examples.py       python generate_examples.py → rebuilds all examples into output/
```
