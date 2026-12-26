#!/usr/bin/env python3
"""
make_blank_workbook.py — generate a blank CS2 investment workbook.

Creates "CS2 Inventory Book.xlsx" with the exact sheet structure the tracker
expects (headers only, no holdings). Standard-library only (no openpyxl).

Run once to get a fresh, empty book:  python make_blank_workbook.py
Then open it in Excel and add your items under the relevant sheet.
"""
import os
import zipfile

# Workbook belongs at the project root, where investments.py looks for it.
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   'CS2 Inventory Book.xlsx')

_ITEM = ['Category', 'Item Name', 'Quantity', 'Buy Price (£)', 'Total Invested (£)',
         'Quantity Sold', 'Sell Price (£)', 'Total Sold (£)', 'Profit / Loss (£)',
         'ROI %', 'Margin %', 'Sell Date', 'Notes', 'Source']

# (sheet name, header row). Order mirrors the original workbook.
SHEETS = [
    ('Dashboard', ['CS2 Investment Tracker',
                   'Add your items under the Skins & Knives / Stickers / Charms / '
                   'Containers / Sticker Capsules tabs. Items you list go to "For Sale"; '
                   'the app moves sold items to "Sold Items".']),
    ('Sold Items', ['Category', 'Item Name', 'Quantity', 'Buy Price (£)',
                    'Total Invested (£)', 'Quantity Sold', 'Sell Price (£)',
                    'Total Sold (£)', 'Profit / Loss (£)', 'Margin %', 'Sell Date', 'Source']),
    ('For Sale', _ITEM),
    ('Stickers', ['Category', 'Item Name', 'Quantity', 'Buy Price (£)',
                  'Total Invested (£)', 'Quantity Sold', 'Sell Price (£)',
                  'Total Sold (£)', 'Profit / Loss (£)', 'ROI %', 'Margin %']),
    ('Skins & Knives', ['Category', 'Item Name', 'Quantity', 'Buy Price (£)',
                        'Total Invested (£)', 'Quantity Sold', 'Sell Price (£)',
                        'Total Sold (£)', 'Profit / Loss (£)', 'ROI %', 'Margin %',
                        'Sell Date', 'Seed', 'Float Value']),
    ('Containers', _ITEM),
    ('Charms', _ITEM),
    ('Sticker Capsules', _ITEM),
]

_NS_MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_NS_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'


def _esc(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


def _col(idx):
    s = ''
    idx += 1
    while idx:
        idx, r = divmod(idx - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet_xml(headers):
    cells = ''.join(
        f'<c r="{_col(i)}1" t="inlineStr"><is><t xml:space="preserve">{_esc(h)}</t></is></c>'
        for i, h in enumerate(headers))
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<worksheet xmlns="{_NS_MAIN}"><sheetData><row r="1">{cells}</row></sheetData></worksheet>')


def build(path=OUT):
    n = len(SHEETS)
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + ''.join(f'<Override PartName="/xl/worksheets/sheet{i+1}.xml" '
                  f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                  for i in range(n))
        + '</Types>')
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>')
    sheets_xml = ''.join(f'<sheet name="{_esc(nm)}" sheetId="{i+1}" r:id="rId{i+1}"/>'
                         for i, (nm, _) in enumerate(SHEETS))
    workbook = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<workbook xmlns="{_NS_MAIN}" xmlns:r="{_NS_REL}"><sheets>{sheets_xml}</sheets></workbook>')
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + ''.join(f'<Relationship Id="rId{i+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                  f'Target="worksheets/sheet{i+1}.xml"/>' for i in range(n))
        + f'<Relationship Id="rId{n+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        + '</Relationships>')
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              f'<styleSheet xmlns="{_NS_MAIN}">'
              '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
              '<borders count="1"><border/></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
              '</styleSheet>')

    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', content_types)
        z.writestr('_rels/.rels', root_rels)
        z.writestr('xl/workbook.xml', workbook)
        z.writestr('xl/_rels/workbook.xml.rels', wb_rels)
        z.writestr('xl/styles.xml', styles)
        for i, (_, headers) in enumerate(SHEETS):
            z.writestr(f'xl/worksheets/sheet{i+1}.xml', _sheet_xml(headers))
    return path


if __name__ == '__main__':
    p = build()
    print(f'Wrote blank workbook: {p}')
