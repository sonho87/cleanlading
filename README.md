# CleanLading

Checks an exporter's shipment papers for mistakes before the goods leave.
Demo lane: garments, India to UK, by sea. All sample companies and numbers are made up.

## Step 1 (built): weights, cartons and quantities
Reads the commercial invoice, packing list and bill of lading as PDF or Excel files
(.xlsx, .xlsm, .xls), then checks:
- gross weight, net weight, cartons, quantity and volume agree between documents
- quantity per style agrees
- cartons x pieces per carton equals the quantity
- lines add up to the totals
- net weight is below gross weight

Any difference is an error, however small. A number that can't be read is shown as
"could not check", never as correct. The rules are plain arithmetic. No AI is used in this step.

PDF and Excel can be mixed. One Excel file can hold several papers, one per sheet.
Hidden sheets are ignored, and sheets that are not one of the three papers are listed as left out.

## Next steps
2. HS codes and goods descriptions
3. Names, addresses, origin, container, seal and reference numbers (adds the certificate of origin)
4. AI reading for scans and other layouts. The rules will still make the decisions.

## Limits
PDFs need selectable text, ruled boxes and labels like the samples. Scans are not read yet.
Excel sheets need common headings such as Style, Cartons, Qty, Net Weight and Gross Weight.
Only kilos, pieces, cartons and CBM are read. Other units are shown as "could not check".
Files are checked in memory and not saved. There is no login, so run it only on your own computer.

## Run
Double-click `Start CleanLading.command`, or:

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 4500

Open http://localhost:4500 and try one of the made-up shipments.

    .venv/bin/python -m unittest discover tests   # tests
    .venv/bin/python -m app.samples               # recreate the sample papers

## Fonts
Barlow and Barlow Condensed, under the SIL Open Font License (`app/static/fonts/LICENSE.txt`).
