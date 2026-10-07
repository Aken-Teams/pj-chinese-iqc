# -*- coding: utf-8 -*-
"""徐州待確認事項（兩頁）。Run: python scratchpad/build_xz_questions.py"""
import io
import sys

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

sys.stdout.reconfigure(encoding='utf-8')

OUT = 'docs/徐州-待確認事項-20261007.docx'
FONT = 'Microsoft JhengHei'
GRAY = RGBColor(0x80, 0x80, 0x80)
DARK = RGBColor(0x30, 0x30, 0x30)
ACCENT = RGBColor(0xC0, 0x5A, 0x2B)


def cjk(run):
    run.font.name = FONT
    rpr = run._element.get_or_add_rPr()
    rf = rpr.rFonts if rpr.rFonts is not None else rpr.get_or_add_rFonts()
    rf.set(qn('w:eastAsia'), FONT)
    return run


def runs(p, text, size=10.5, color=None, bold=False):
    """Render text, turning inline **bold** into real bold runs."""
    import re
    for seg in re.split(r'(\*\*.+?\*\*)', text):
        if not seg:
            continue
        b, t = bold, seg
        if seg.startswith('**') and seg.endswith('**'):
            t, b = seg[2:-2], True
        r = cjk(p.add_run(t))
        r.bold = b
        r.font.size = Pt(size)
        if color:
            r.font.color.rgb = color
    return p


def shade(p, fill, bar):
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear'); shd.set(qn('w:fill'), fill)
    pPr.append(shd)
    pbdr = OxmlElement('w:pBdr')
    left = OxmlElement('w:left')
    for k, v in (('w:val', 'single'), ('w:sz', '18'), ('w:space', '8'), ('w:color', bar)):
        left.set(qn(k), v)
    pbdr.append(left)
    pPr.append(pbdr)
    pf = p.paragraph_format
    pf.left_indent = Inches(0.1); pf.right_indent = Inches(0.06)
    pf.space_before = Pt(4); pf.space_after = Pt(4)


doc = Document()
st = doc.styles['Normal']
st.font.name = FONT
st.font.size = Pt(10.5)
st.element.rPr.rFonts.set(qn('w:eastAsia'), FONT)
st.paragraph_format.space_after = Pt(4)
st.paragraph_format.line_spacing = 1.12
for s in doc.sections:
    s.top_margin = s.bottom_margin = Inches(0.7)
    s.left_margin = s.right_margin = Inches(0.75)

p = doc.add_paragraph()
runs(p, 'PJXZ 晶圓 CP 審核系統　導入待確認事項', size=15, bold=True)
p = doc.add_paragraph()
runs(p, '2026-10-07　|　強茂 IQC × 磐集國際　|　共 9 項，其中 3 項需要徐州決定',
     size=9, color=GRAY)

p = doc.add_paragraph()
runs(p, 'XSW、JXW、JSX 三家的 CP 檔案已經可以正常解析與審核，解析結果與各檔案表頭自己的統計完全一致。'
        '以下是導入過程中發現、必須由徐州確認後才能定案的事項。', size=10)

# ── A ───────────────────────────────────────────────────────────────────
p = doc.add_paragraph()
runs(p, '一、判定邏輯（需要徐州決定）', size=12, bold=True, color=ACCENT)

p = doc.add_paragraph()
runs(p, '1　判定要以哪一層良率為準？', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, '系統現在可以由各廠區各自設定「判定基準」為 CP、TMTT 或特規。'
        '我們先替徐州設成**特規**，因為理解上徐州是以特規驗收。兩種做法在同一批貨上的差別：', size=10)

t = doc.add_table(rows=3, cols=3)
t.style = 'Table Grid'
rows = [('以特規為準（目前設定）', '判定讀特規良率', 'XRW / AQB400：特規 56.92% → 異常'),
        ('以 CP 為準', '判定讀 CP 良率，特規僅作為額外門檻', '同一批：CP 100% → 允收（但特規門檻仍會把它擋下）')]
for c, h in zip(t.rows[0].cells, ('做法', '判定讀什麼', '實例')):
    runs(c.paragraphs[0], h, size=9.5, bold=True)
for i, r in enumerate(rows, start=1):
    for c, v in zip(t.rows[i].cells, r):
        runs(c.paragraphs[0], v, size=9.5)

p = doc.add_paragraph()
runs(p, '**請確認：以特規為準，是否正確？**', size=10)
shade(p, 'FBF3E7', 'E8A849')

p = doc.add_paragraph()
runs(p, '2　沒有特規規格的產品，要怎麼判？', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, '例：捷捷微的 A061A（系統內已有 4 批資料）在管控標準表裡沒有任何上下限。'
        '目前系統的做法是**退回以 CP 判定**，並在判定列標示「此產品沒有該層級規格，改以 CP 判定」，'
        '不會因為量不到就把批次扣住。', size=10)
p = doc.add_paragraph()
runs(p, '**請確認：退回 CP 判定可以嗎？還是沒有特規規格的產品一律不給過？**', size=10)
shade(p, 'FBF3E7', 'E8A849')

p = doc.add_paragraph()
runs(p, '3　特規門檻的 WARN（偏低）值', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, '已依「CP coding test-MBU3.pptx」第 4 頁設定允收門檻：捷捷微特規 ≥ 97%、祥瑞微特規 ≥ 95%。'
        '但 PPT 沒有寫「偏低」要落在哪裡，我們暫定捷捷微 95%、祥瑞微 90%，低於即判異常。', size=10)
p = doc.add_paragraph()
runs(p, '**請確認：WARN 門檻要設多少？**', size=10)
shade(p, 'FBF3E7', 'E8A849')

# ── B ───────────────────────────────────────────────────────────────────
p = doc.add_paragraph()
runs(p, '二、規格資料的缺口', size=12, bold=True, color=ACCENT)

p = doc.add_paragraph()
runs(p, '4　兩份規格檔的數值不一致，以哪一份為準？（最要緊）', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, '「PJXZ晶片CP data审核管控标准.xlsx」與「CP coding test-MBU3_處理說明.xlsx」'
        '對同一個封裝型號、同一個項目（VTH @250uA）給的 CP 與 TMTT 上下限，'
        '**目前比對過的每一個型號都不一樣**。以下為部分範例：', size=10)

ex = [('PJA3401_R1_005A1', '-1.1 ~ -0.7', '-0.95 ~ -0.7', '-0.5 ~ -1.5', '-0.53 ~ -1.24'),
      ('PJA3404_R1_005A1', '1.5 ~ 1.9', '1.5 ~ 1.899', '1.2 ~ 2.1', '1.05 ~ 1.995'),
      ('PJA3412_R1_005A1', '0.5 ~ 0.9', '0.5 ~ 0.8', '0.5 ~ 1', '0.42 ~ 1.14'),
      ('PJA3422_R1_005A1', '0.55 ~ 1.15', '0.55 ~ 1', '0.4 ~ 1.5', '0.53 ~ 1.24'),
      ('PJA3441_R1_005A2', '-1.95 ~ -1.4', '-1.85 ~ -1.4', '-1 ~ -2.5', '-1.1 ~ -2.25')]
t = doc.add_table(rows=len(ex) + 2, cols=5)
t.style = 'Table Grid'
for c, h in zip(t.rows[0].cells, ('封裝型號（VTH @250uA）', '管控標準 CP', '管控標準 TMTT',
                                  '處理說明 CP', '處理說明 TMTT')):
    runs(c.paragraphs[0], h, size=9, bold=True)
for i, r in enumerate(ex, start=1):
    for c, v in zip(t.rows[i].cells, r):
        runs(c.paragraphs[0], v, size=9)
cells = t.rows[len(ex) + 1].cells
cells[0].merge(cells[4])
runs(t.rows[len(ex) + 1].cells[0].paragraphs[0],
     '另有 PJA65P03、PJA3407、PJA3407E、PJA3414、PJA3415、PJA3424E 六個型號只有「處理說明」有值，'
     '「管控標準」是空的。', size=9, color=GRAY)

p = doc.add_paragraph()
runs(p, '**請確認：系統要以哪一份為準？或兩份的用途不同（例如一份是晶圓廠管控、一份是本廠加嚴）？**', size=10)
shade(p, 'FBF3E7', 'E8A849')

p = doc.add_paragraph()
runs(p, '5　管控標準表有 6 個封裝型號沒有填 Product ID', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, 'PJA65P03_R1_005A1、PJA3407_R1_005A1、PJA3407E_R1_005A1、'
        'PJA3415_R1_005A1、PJA3414_R1_005A1、PJA3424E_R1_005A1。'
        'CP 檔案裡帶的是 Product ID（例如 J001A），沒有它就對不到規格，這幾個型號的 CP 檔案傳進來會無法判定。'
        '**請補上對應的 JJW Product ID。**', size=10)

p = doc.add_paragraph()
runs(p, '6　A061A 不在管控標準表裡', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, '系統裡已經有 4 批 A061A 的資料（批號 A670996 等），但管控標準表沒有這個 Product ID，'
        '所以 0 條規則、判不了。**請確認 A061A 是漏填，還是對應到表上某一個型號。**', size=10)

p = doc.add_paragraph()
runs(p, '7　祥瑞微的管控清單只有 1 個產品、1 個項目', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, '管控標準表的 XRW 分頁只有兩列：PJA138KA_R1_005A2（Product ID 4746）與 PJT138KA_R1_005A3（沒有 Product ID），'
        '管控項目只有 VTH1_250uA 一項。'
        '另外，4746 的特規上限是 1.06，而 AQB400 這一批 25 片實測特規良率 39.9%～68.8%（平均 56.92%），'
        '依門檻會判為異常。**請確認 1.06 是否正確，以及祥瑞微是否還有其他管控項目要納入。**', size=10)

# ── C ───────────────────────────────────────────────────────────────────
p = doc.add_paragraph()
runs(p, '三、檔案格式的小確認', size=12, bold=True, color=ACCENT)

p = doc.add_paragraph()
runs(p, '8　XSW、JXW、JSX 的中文廠商名稱', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, '目前系統內暫以代碼顯示。我們從檔案內容推測為芯世微、捷芯微、金氏芯，'
        '**請確認正式名稱**，以便與既有的捷捷微、祥瑞微一致呈現。', size=10)

p = doc.add_paragraph()
runs(p, '9　芯世微檔案中的「19 SOT_SOT」欄位', size=10.5, bold=True)
p = doc.add_paragraph()
runs(p, '這一欄列在電性項目那一行，但沒有上下限，數值為 0.515 秒至 97.32 秒，研判是**測試時間**而非電性量測。'
        '系統已改為不對這類沒有上下限的欄位做 AI 異常判讀（補上規格後會自動納入）。'
        '**請確認這一欄對徐州是否有意義，若無，下次提供檔案可以不用帶。**', size=10)

p = doc.add_paragraph()
runs(p, '　', size=6)
p = doc.add_paragraph()
runs(p, '以上第 1、2、3 項與第 4 項確認後，徐州的判定邏輯即可定案；'
        '第 5、6、7 項是資料補登，補齊後相關批次即可正常判定。', size=9.5, color=GRAY)

doc.save(OUT)
print('OK ->', OUT, '| paragraphs:', len(doc.paragraphs), '| tables:', len(doc.tables))
