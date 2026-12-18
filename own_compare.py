"""Öz marketinizin qiymət siyahısını (Excel .xlsx / CSV) yükləyib rəqiblərlə müqayisə edir.

Gizlilik: yüklənən fayl serverdə SAXLANMIR. Hər yükləmə sorğunun içində oxunur, müqayisə olunur və cavab qaytarılır
(repo public olsa belə sizin qiymətləriniz heç yerə yazılmır). Giriş üçün isteğe bağlı parol: UPLOAD_PASSWORD."""
import base64
import csv
import hmac
import io
import os
import re
from collections import defaultdict
from math import ceil

from flask import Response, render_template, request

from core.textutil import fold, name_tokens, parse_weight

MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 30000
SHOW_ROWS = 1500
SENS = {"strict": 0.85, "normal": 0.7, "wide": 0.5}
EMBED_MAX = 3000        # bundan çox sətirdə Excel səhifəyə qoyulmur (HTML şişməsin)
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class UploadError(Exception):
    pass


# ============================================================ oxuma
def _classify(header):
    """Sütun başlığını sahəyə çevirir: name | barcode | code | price | cost."""
    h = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", fold(str(header)))).strip()
    if not h:
        return None
    words = set(h.split())
    if any(k in h for k in ("alis", "maya", "cost", "purchase", "закуп", "себестоим")):
        return "cost"
    if any(k in h for k in ("barkod", "bar kod", "barcode", "штрих", "shtrix")) or "ean" in words:
        return "barcode"
    if any(k in h for k in ("kod", "sku", "artikul", "артикул", "code")):
        return "code"
    if any(k in h for k in ("satis", "qiymet", "price", "цена", "tutar")):
        return "price"
    if words & {"ad", "adi"} or any(k in h for k in ("mal", "mehsul", "name", "product", "naimen", "наимен", "назван", "товар")):
        return "name"
    return None


def _map_headers(row):
    cmap = {}
    for ci, cell in enumerate(row):
        if cell is None:
            continue
        f = _classify(cell)
        if f and f not in cmap:
            cmap[f] = ci
    return cmap


def to_price(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        x = float(v)
    else:
        s = re.sub(r"[^\d,.\-]", "", str(v).replace("\u00a0", "").replace(" ", ""))
        if not s:
            return None
        if "," in s and "." in s:
            s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
        elif "," in s:
            s = s.replace(",", ".")
        try:
            x = float(s)
        except ValueError:
            return None
    return round(x, 2) if x > 0 else None


def to_barcode(v):
    """Excel barkodları çox vaxt rəqəm/elmi yazılışda saxlayır (4.76E+12, 4760012345678.0): hamısını düzəldir."""
    if v is None:
        return None
    if isinstance(v, float):
        v = int(v) if v.is_integer() else v
    s = str(v).strip()
    if re.fullmatch(r"\d+(\.\d+)?[eE]\+?\d+", s):
        try:
            s = str(int(float(s)))
        except ValueError:
            return None
    s = re.sub(r"\.0+$", "", s)
    s = re.sub(r"\D", "", s)
    return s if 8 <= len(s) <= 14 else None


def _s(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()[:200]


def _read_xlsx(data):
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise UploadError("Excel faylı oxunmadı. Fayl .xlsx formatında olmalıdır (köhnə .xls dəstəklənmir: Excel-də "
                          "'Fərqli saxla → Excel İş Kitabı (.xlsx)' seçin).")
    tables = []
    try:
        for ws in wb.worksheets:
            try:
                ws.reset_dimensions()
            except Exception:
                pass
            rows = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                rows.append(list(row))
                if i >= MAX_ROWS + 20:
                    break
            tables.append((ws.title, rows))
    finally:
        wb.close()
    return tables


def _read_csv(data):
    for enc in ("utf-8-sig", "cp1254", "cp1251"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise UploadError("CSV kodlaşdırması tanınmadı. Faylı UTF-8 ilə saxlayın.")
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = max(";,\t|", key=first.count) if first else ";"
    return [("CSV", [list(r) for r in csv.reader(io.StringIO(text), delimiter=delim)])]


def parse_upload(data, filename):
    """(sətirlər, məlumat) qaytarır. Sətir: dict(name, barcode, code, price, cost)."""
    fn = (filename or "").lower()
    if fn.endswith((".xlsx", ".xlsm")):
        tables = _read_xlsx(data)
    elif fn.endswith((".csv", ".txt")):
        tables = _read_csv(data)
    else:
        raise UploadError("Yalnız .xlsx və ya .csv fayl yükləyin.")
    seen_headers = []
    for sheet, table in tables:
        for hi, row in enumerate(table[:15]):
            cmap = _map_headers(row)
            if "price" in cmap and ("name" in cmap or "barcode" in cmap):
                return _rows_from_table(table, hi, cmap, sheet)
            if cmap:
                seen_headers.append(", ".join(f"{k}={row[v]}" for k, v in cmap.items()))
    raise UploadError("Başlıq sətri tapılmadı. Faylın birinci sətrində sütun adları olmalıdır: "
                      "Məhsulun adı, Barkod, Kod, Satış qiyməti (Alış qiyməti ixtiyaridir). "
                      "Nümunə şablonu yükləyə bilərsiniz.")


def _rows_from_table(table, hi, cmap, sheet):
    rows, no_price, no_id, empty = [], 0, 0, 0
    truncated = False
    for r in table[hi + 1:]:
        def cell(f):
            ci = cmap.get(f)
            return r[ci] if ci is not None and ci < len(r) else None
        name, bc, code = _s(cell("name")), to_barcode(cell("barcode")), _s(cell("code"))
        price, cost = to_price(cell("price")), to_price(cell("cost"))
        if not (name or bc or code or cell("price") not in (None, "")):
            empty += 1
            continue
        if price is None:
            no_price += 1
            continue
        if not name and not bc:
            no_id += 1
            continue
        if len(rows) >= MAX_ROWS:
            truncated = True
            break
        rows.append({"name": name, "barcode": bc, "code": code, "price": price, "cost": cost})
    if not rows:
        raise UploadError(f"Heç bir uyğun sətir tapılmadı ({no_price} sətirdə qiymət yoxdur). Sütunları yoxlayın.")
    info = {"sheet": sheet, "columns": {k: str(table[hi][v]) for k, v in cmap.items()},
            "no_price": no_price, "no_id": no_id, "truncated": truncated, "has_cost": any(x["cost"] for x in rows)}
    return rows, info


# ============================================================ uyğunlaşdırma
class Index:
    """Rəqib məhsullarının tərs indeksi (söz → məhsullar). Sayt datası dəyişəndə yenidən qurulur."""

    def __init__(self, products):
        self.products = products
        self.toks = [name_tokens(p["name"]) for p in products]
        self.wk = [(p.get("weight_unit"), p.get("weight_value")) for p in products]
        self.post = defaultdict(list)
        for i, ts in enumerate(self.toks):
            for t in ts:
                self.post[t].append(i)
        self.bar = defaultdict(list)
        for i, p in enumerate(products):
            if p.get("barcode"):
                self.bar[p["barcode"]].append(i)
        self.markets = []
        seen = set()
        for p in products:
            if p["market"] not in seen:
                seen.add(p["market"])
                self.markets.append((p["market"], p.get("market_name") or p["market"]))

    def _hit(self, j, score, by):
        p = self.products[j]
        return {"id": p["id"], "name": p["name"], "price": p["price"], "url": p.get("url"),
                "score": round(score, 2), "by": by, "weight": p.get("weight_label", "")}

    def match(self, row, min_score):
        """{market: uyğun gələn məhsul}. Əvvəl barkod, sonra ad + qramaj."""
        out = {}
        if row.get("barcode") and row["barcode"] in self.bar:
            for j in self.bar[row["barcode"]]:
                mk = self.products[j]["market"]
                if mk not in out or self.products[j]["price"] < out[mk]["price"]:
                    out[mk] = self._hit(j, 1.0, "barkod")
        name = row.get("name") or ""
        q = name_tokens(name)
        if not q:
            return out
        wv, wu, _ = parse_weight(name)
        wkey = (wu, wv)
        thr = min_score if wu else max(min_score, 0.8)       # qramajı bilinməyənlər üçün daha sərt
        # prefix-filter: Jaccard >= thr olan hər məhsul sorğunun ən nadir (|q|-ceil(thr*|q|)+1) sözündən birini ehtiva edir
        ordered = sorted(q, key=lambda t: (len(self.post.get(t, ())), t))
        plen = len(q) - ceil(thr * len(q) - 1e-9) + 1
        cand = set()
        for t in ordered[:plen]:
            cand.update(self.post.get(t, ()))
        best = {}      # market -> [xal, qiymət, j, eyni xallı namizəd sayı]
        for j in cand:
            mk = self.products[j]["market"]
            if mk in out or self.wk[j] != wkey:                    # barkodla tapılıb / qramaj eyni deyil
                continue
            tj = self.toks[j]
            score = len(q & tj) / len(q | tj)
            if score < thr:
                continue
            price = self.products[j]["price"]
            cur = best.get(mk)
            if cur is None or score > cur[0] + 1e-9:
                best[mk] = [score, price, j, 1]
            elif abs(score - cur[0]) <= 1e-9:
                cur[3] += 1
                if price < cur[1]:
                    cur[1], cur[2] = price, j
        for mk, (score, _price, j, ties) in best.items():
            h = self._hit(j, score, "ad")
            h["amb"] = ties > 1                                    # eyni xalla bir neçə namizəd var: yoxlayın
            out[mk] = h
        return out


def conf_label(m):
    if not m:
        return ""
    if m["by"] == "barkod":
        return "Barkod"
    return "Yüksək" if m["score"] >= 0.85 else "Orta" if m["score"] >= 0.7 else "Aşağı"


def compare(rows, index, min_score=0.7):
    out = []
    for n, r in enumerate(rows, 1):
        m = index.match(r, min_score)
        best_mk = min(m, key=lambda k: m[k]["price"]) if m else None
        row = {"n": n, **r, "m": m, "best_market": None, "best_price": None, "best_name": None, "best_url": None,
               "diff": None, "pct": None, "status": "yox", "conf": "", "margin_now": None, "margin_best": None,
               "q": fold(f'{r["name"]} {r["barcode"] or ""} {r["code"]}')}
        if best_mk:
            b = m[best_mk]
            diff = round(r["price"] - b["price"], 2)
            row.update(best_market=best_mk, best_price=b["price"], best_name=b["name"], best_url=b["url"], diff=diff,
                       pct=round(diff / b["price"] * 100, 1),
                       status="beraber" if abs(diff) < 0.005 else ("baha" if diff > 0 else "ucuz"),
                       conf=conf_label(b))
        if r.get("cost"):
            row["margin_now"] = round((r["price"] - r["cost"]) / r["price"] * 100, 1)
            if row["best_price"]:
                row["margin_best"] = round((row["best_price"] - r["cost"]) / row["best_price"] * 100, 1)
        out.append(row)
    return out


def summarize(results):
    s = {"total": len(results), "baha": 0, "ucuz": 0, "beraber": 0, "yox": 0}
    for r in results:
        s[r["status"]] += 1
    s["matched"] = s["total"] - s["yox"]
    pricey = [r["pct"] for r in results if r["status"] == "baha"]
    s["avg_pct_baha"] = round(sum(pricey) / len(pricey), 1) if pricey else 0
    s["loss"] = sum(1 for r in results if r["margin_best"] is not None and r["margin_best"] < 0)
    return s


# ============================================================ Excel çıxışı
def _put(ws, row, col, value, **kw):
    c = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str) and value[:1] in "=+-@":
        c.data_type = "s"                    # düstur inyeksiyasının qarşısı: mətn kimi saxla
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def build_xlsx(results, markets, summary, updated=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Müqayisə"
    has_cost = any(r["cost"] for r in results)
    head = ["№", "Barkod", "Kod", "Məhsulun adı", "Bizim qiymət"]
    if has_cost:
        head += ["Alış qiyməti", "Marja % (indi)"]
    for _, mname in markets:
        head += [f"{mname} qiyməti", f"{mname} məhsulu"]
    head += ["Ən ucuz rəqib", "Ən ucuz qiymət", "Fərq ₼ (biz - rəqib)", "Fərq %", "Status", "Uyğunluq"]
    if has_cost:
        head += ["Marja % (rəqib qiyməti ilə)"]
    bold, fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0F1B2D")
    for ci, h in enumerate(head, 1):
        _put(ws, 1, ci, h, font=bold, fill=fill, alignment=Alignment(wrap_text=True, vertical="center"))
    colors = {"baha": "FDE2E2", "ucuz": "DDF4E9", "beraber": "FFF3C4", "yox": "EEEEEE"}
    labels = {"baha": "Biz baha", "ucuz": "Biz ucuz", "beraber": "Bərabər", "yox": "Tapılmadı"}
    mnames = dict(markets)
    for ri, r in enumerate(results, 2):
        vals = [r["n"], r["barcode"] or "", r["code"], r["name"], r["price"]]
        if has_cost:
            vals += [r["cost"], r["margin_now"]]
        links = {}
        for mk, _ in markets:
            m = r["m"].get(mk)
            vals += [m["price"] if m else None, m["name"] if m else ""]
            if m and m.get("url"):
                links[len(vals)] = m["url"]
        vals += [mnames.get(r["best_market"], ""), r["best_price"], r["diff"], r["pct"], labels[r["status"]], r["conf"]]
        if has_cost:
            vals += [r["margin_best"]]
        for ci, v in enumerate(vals, 1):
            c = _put(ws, ri, ci, v)
            if ci in links:
                c.hyperlink = links[ci]
        st = head.index("Status") + 1
        ws.cell(row=ri, column=st).fill = PatternFill("solid", fgColor=colors[r["status"]])
    for ci, h in enumerate(head, 1):
        ws.column_dimensions[get_column_letter(ci)].width = 46 if "məhsulu" in h or h == "Məhsulun adı" else 16
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = ws.dimensions

    s2 = wb.create_sheet("Xülasə")
    rows = [("Cəmi məhsul", summary["total"]), ("Rəqiblərdə tapıldı", summary["matched"]),
            ("Biz baha", summary["baha"]), ("Biz ucuz", summary["ucuz"]), ("Bərabər", summary["beraber"]),
            ("Tapılmadı", summary["yox"]), ("Baha olanlarda orta fərq %", summary["avg_pct_baha"]),
            ("Rəqib qiyməti zərərə düşən (alış qiyməti ilə)", summary["loss"]), ("Rəqib datasının tarixi", updated or "-")]
    for i, (k, v) in enumerate(rows, 1):
        _put(s2, i, 1, k, font=Font(bold=True))
        _put(s2, i, 2, v)
    s2.column_dimensions["A"].width = 46
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def template_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Qiymətlər"
    ws.append(["Barkod", "Kod", "Məhsulun adı", "Satış qiyməti", "Alış qiyməti"])
    ws.append(["4760001234567", "A-1001", "Azərçay Buket Qara Çay 450 qr", 6.49, 5.10])
    ws.append(["", "A-1002", "Təzə toyuq bütöv 1 kq", 6.20, 5.40])
    ws.append(["", "A-1003", "Süd 1 L", 2.10, 1.70])
    for c in ws[1]:
        c.font = Font(bold=True)
    for col, w in zip("ABCDE", (18, 12, 44, 14, 14)):
        ws.column_dimensions[col].width = w
    ws["A6"] = "Qeyd: Barkod və Alış qiyməti ixtiyaridir. Məhsulun adında qramaj yazın (450 qr, 1 kq, 1 L)."
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============================================================ Flask
def register(app, get_data):
    """app.py-dan çağırılır: register(app, get_data)."""
    app.config["MAX_CONTENT_LENGTH"] = MAX_BYTES + 100_000
    cache = {"key": None, "idx": None}

    def get_index():
        d = get_data()
        key = (id(d["products"]), len(d["products"]), d.get("updated"))
        if cache["key"] != key:
            cache["idx"], cache["key"] = Index(d["products"]), key
        return cache["idx"]

    def auth_ok():
        pw = os.environ.get("UPLOAD_PASSWORD")
        if not pw:
            return True
        a = request.authorization
        return bool(a and a.password and hmac.compare_digest(a.password.encode(), pw.encode()))

    def challenge():
        return Response("Giriş tələb olunur", 401, {"WWW-Authenticate": 'Basic realm="Qiymetgez"'})

    def page_ctx(**kw):
        d = get_data()
        return dict(d=d, protected=bool(os.environ.get("UPLOAD_PASSWORD")), sens=SENS, **kw)

    @app.route("/muqayise", methods=["GET", "POST"], endpoint="own_page")
    def own_page():
        if not auth_ok():
            return challenge()
        if request.method == "GET":
            return render_template("own.html", **page_ctx())
        f = request.files.get("file")
        if not f or not f.filename:
            return render_template("own.html", **page_ctx(error="Fayl seçilməyib.")), 400
        data = f.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return render_template("own.html", **page_ctx(error="Fayl 8 MB-dan böyükdür.")), 413
        try:
            rows, info = parse_upload(data, f.filename)
        except UploadError as e:
            return render_template("own.html", **page_ctx(error=str(e))), 400
        idx = get_index()
        if not idx.products:
            return render_template("own.html", **page_ctx(error="Rəqib datası hələ yoxdur. Əvvəl botu işə salın.")), 400
        sens = request.form.get("sens", "normal")
        results = compare(rows, idx, SENS.get(sens, SENS["normal"]))
        summary = summarize(results)
        d = get_data()
        if request.form.get("format") == "xlsx":
            xlsx = build_xlsx(results, idx.markets, summary, d.get("updated"))
            return Response(xlsx, mimetype=XLSX_MIME,
                            headers={"Content-Disposition": 'attachment; filename="muqayise.xlsx"'})
        # kiçik/orta siyahıda Excel səhifənin içinə qoyulur (ikinci yükləmə lazım olmasın); böyükdə yox
        xlsx_b64 = base64.b64encode(build_xlsx(results, idx.markets, summary, d.get("updated"))).decode() \
            if len(results) <= EMBED_MAX else ""
        return render_template("own.html", **page_ctx(
            results=results[:SHOW_ROWS], shown=min(len(results), SHOW_ROWS), summary=summary, info=info,
            markets=idx.markets, xlsx_b64=xlsx_b64, filename=f.filename, sens_key=sens))

    @app.route("/sablon.xlsx", endpoint="own_template")
    def own_template():
        return Response(template_xlsx(), mimetype=XLSX_MIME,
                        headers={"Content-Disposition": 'attachment; filename="qiymet-sablon.xlsx"'})

    @app.errorhandler(413)
    def too_big(_):
        return render_template("own.html", **page_ctx(error="Fayl çox böyükdür (maksimum 8 MB).")), 413
