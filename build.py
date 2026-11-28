"""Costruisce index.html e stage.xlsx da data/stage.json.

Uso:  python build.py
Il JSON e' l'unica fonte: il sito e il foglio Excel si rigenerano da li'.
"""
import json
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).parent
DATA = json.loads((ROOT / "data" / "stage.json").read_text(encoding="utf-8"))
MESI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]


def build_html():
    tpl = (ROOT / "template.html").read_text(encoding="utf-8")
    ann_path = ROOT / "data" / "annunci.json"
    ann = json.loads(ann_path.read_text(encoding="utf-8")) if ann_path.exists() else {"annunci": []}
    payload = json.dumps({**DATA, "annunci": ann["annunci"], "bot_aggiornato": ann.get("aggiornato")},
                         ensure_ascii=False).replace("</", "<\\/")
    (ROOT / "index.html").write_text(tpl.replace("/*DATA*/", payload, 1), encoding="utf-8")


def to_date(s):
    if not s:
        return None
    p = [int(x) for x in s.split("-")]
    return date(p[0], p[1], p[2] if len(p) > 2 else 1)


def months(lst):
    return ", ".join(MESI[m - 1] for m in lst) if lst else ""


def build_xlsx():
    wb = Workbook()
    ws = wb.active
    ws.title = "Stage"
    head = ["Organizzazione", "Categoria", "Città", "Paese", "Programma", "Modalità",
            "Candidature aprono", "Candidature chiudono", "Stato oggi", "Giorni alla scadenza",
            "Periodo stage", "Durata", "Mesi candidatura", "Mesi stage", "Prossimo ciclo",
            "Prossimo = stima?", "Paga (tipo)", "Paga", "Costi", "Requisiti", "Come candidarsi",
            "Link ufficiale", "Fonte", "Sistema annunci", "Note", "Tipo di offerta"]
    base = Font(name="Arial", size=10)
    bold = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="194B91")
    thin = Side(style="thin", color="AEA99B")
    ws.append(head)
    for c in ws[1]:
        c.font, c.fill = bold, fill
        c.alignment = Alignment(vertical="center", wrap_text=True)

    for s in DATA["stage"]:
        p = s.get("prossimo")
        ws.append([
            s["org"], ", ".join(s["cat"]), s["citta"], s["paese"], s["programma"], s["modalita"],
            to_date(s["apre"]), to_date(s["chiude"]), None, None,
            s["periodo"], s["durata"], months(s["mesi_cand"]), months(s["mesi_stage"]),
            p["testo"] if p else "non reperito", ("sì" if p["stima"] else "no") if p else "",
            s["paga_tipo"], s["paga"], s["costi"], s["requisiti"], s["candidatura"],
            s["url"], s["fonte"], s["ats"], s["note"], s.get("offerta", ""),
        ])
        r = ws.max_row
        # Stato e giorni: formule, cosi' il foglio si aggiorna da solo ogni giorno che lo apri.
        ws[f"I{r}"] = (f'=IF(Z{r}="spontanea","Candidatura spontanea",IF(Z{r}="universita","Via università",IF(H{r}<>"",IF(AND(OR(G{r}="",G{r}<=TODAY()),H{r}>=TODAY()),"Aperto","Chiuso"),'
                       f'IF(F{r}="rolling","Rolling",IF(F{r}="posizione","Per posizione",'
                       f'IF(F{r}="universita","Via università","Chiuso"))))))')
        ws[f"J{r}"] = f'=IF(AND(H{r}<>"",H{r}>=TODAY()),H{r}-TODAY(),"")'
        for col in "GH":
            ws[f"{col}{r}"].number_format = "dd/mm/yyyy"
        ws[f"J{r}"].number_format = "0"
        if s["apre"] and len(s["apre"]) == 7:
            ws[f"G{r}"].comment = Comment("Data esatta non reperita: la fonte dice solo il mese.", "ArchiWorld")
        link = ws[f"V{r}"]
        link.hyperlink = s["url"]
        link.font = Font(name="Arial", size=10, color="194B91", underline="single")

    widths = [30, 22, 18, 14, 34, 11, 13, 13, 15, 11, 30, 16, 16, 22, 40, 10, 13, 36, 28, 44, 40, 40, 24, 20, 40, 16]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if c.column != 22:
                c.font = base
            c.alignment = Alignment(vertical="top", wrap_text=True)
            c.border = Border(bottom=thin)
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions
    ws.row_dimensions[1].height = 32

    lg = wb.create_sheet("Legenda")
    rows = [
        ("Come si legge", ""),
        ("Stato oggi", "Calcolato con TODAY(): si aggiorna da solo quando apri il file."),
        ("Modalità finestra", "Candidature con date fisse ogni anno (MoMA, ZHA, Heatherwick…)."),
        ("Rolling", "Candidature valutate man mano, senza una scadenza fissa: prima mandi, prima ti guardano."),
        ("Modalità posizione", "Escono annunci singoli durante l'anno."),
        ("Modalità universita", "Solo tramite il bando del proprio ateneo (es. Renzo Piano)."),
        ("Tipo di offerta", "bando = programma con date pubblicate · annuncio = posizione di stage pubblicata · "
                            "spontanea = mandi CV e portfolio senza un'offerta · universita = solo tramite il tuo ateneo"),
        ("Prossimo = stima", "'sì' = data dedotta dal ciclo precedente, non pubblicata."),
        ("non reperito", "Dato cercato e non trovato. Non è stato inventato."),
        ("Dati verificati il", DATA["verificato_il"]),
        ("Come aggiungere uno stage", "Si aggiunge in data/stage.json e si lancia build.py: sito ed Excel si rigenerano insieme."),
    ]
    for a, b in rows:
        lg.append([a, b])
    lg["A1"].font = Font(name="Arial", size=12, bold=True)
    for row in lg.iter_rows(min_row=2):
        row[0].font = Font(name="Arial", size=10, bold=True)
        row[1].font = base
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
    lg.column_dimensions["A"].width = 28
    lg.column_dimensions["B"].width = 90

    wb.save(ROOT / "stage.xlsx")


if __name__ == "__main__":
    build_html()
    build_xlsx()
    print("ok:", len(DATA["stage"]), "stage → index.html, stage.xlsx")
