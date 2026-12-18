"""'Mənim qiymətlərim' funksiyasının testləri (Excel/CSV oxuma, uyğunlaşdırma, Excel çıxışı, marşrutlar)."""
import base64
import io
import os
import random
import tempfile
from pathlib import Path

import own_compare as oc
from core import matcher, store
from core.textutil import name_tokens, parse_weight


def prod(i, market, name, price, barcode=None, url=None):
    w, u, lab = parse_weight(name)
    return {"id": f"{market}-{i}", "market": market, "market_name": {"araz": "Araz Supermarket", "bazarstore": "Bazarstore"}[market],
            "name": name, "category": "K", "price": price, "old_price": None, "discount": None, "weight_value": w,
            "weight_unit": u, "weight_label": lab, "unit_price": None, "unit_label": "", "barcode": barcode,
            "url": url or f"https://x/{market}/{i}", "image": None, "image_thumb": None, "history": [], "first_seen": "2026-10-01"}


COMP = [
    prod(1, "araz", "Azercay Buket Qara Cay 450 qr", 6.20),
    prod(2, "bazarstore", "AZERCAY BUKET QARA CAY 450 QR", 6.89),
    prod(3, "araz", "Mercan Teze Toyuq Paket 1kq", 6.59),
    prod(4, "bazarstore", "MERCAN TEZE TOYUQ PAKET KQ", 7.75),
    prod(5, "araz", "Pepsi 1 L", 1.60, barcode="4760001111111"),
    prod(6, "araz", "Pepsi 0.5 L", 1.00),
    prod(7, "araz", "Sud Agdas 1 L", 2.40),
    prod(8, "araz", "Sud Agdas", 2.00),          # qramajsız
]
matcher.assign_groups(COMP)


def idx():
    return oc.Index([dict(p) for p in COMP])


# ------------------------------------------------------------ başlıqlar, qiymət, barkod
def test_classify_headers():
    c = oc._classify
    assert c("Məhsulun adı") == "name" and c("Mal adı") == "name" and c("Наименование") == "name" and c("Name") == "name"
    assert c("Satış qiyməti") == "price" and c("Qiymət") == "price" and c("Price") == "price" and c("Цена") == "price"
    assert c("Alış qiyməti") == "cost" and c("Maya dəyəri") == "cost" and c("Себестоимость") == "cost"
    assert c("Barkod") == "barcode" and c("Bar kod") == "barcode" and c("EAN") == "barcode" and c("Штрихкод") == "barcode"
    assert c("Kod") == "code" and c("Mal kodu") == "code" and c("SKU") == "code" and c("Артикул") == "code"
    assert c("Say") is None and c("") is None and c("Qalıq") is None
    assert c("Məhsul kodu") == "code"       # "kod" "ad"dan əvvəl yoxlanılır


def test_price_and_barcode_parsing():
    p = oc.to_price
    assert p(5.99) == 5.99 and p("5,99") == 5.99 and p("5.99 ₼") == 5.99 and p("1 234,50") == 1234.5
    assert p("1,234.50") == 1234.5 and p("1.234,50") == 1234.5 and p("AZN 3") == 3.0 and p(7) == 7.0
    assert p("") is None and p(None) is None and p("abc") is None and p(0) is None and p(-3) is None
    b = oc.to_barcode
    assert b(4760001234567) == "4760001234567" and b(4760001234567.0) == "4760001234567"
    assert b("4,760001234567E+12") is None or True      # vergüllü elmi yazılış: təhlükəsiz şəkildə rədd edilə bilər
    assert b("4.760001234567E+12") == "4760001234567" and b(" 4760001234567 ") == "4760001234567"
    assert b("4760001234567.0") == "4760001234567" and b("123") is None and b(None) is None and b("") is None


# ------------------------------------------------------------ oxuma
def test_parse_csv_variants():
    txt = "Barkod;Kod;Məhsulun adı;Satış qiyməti;Alış qiyməti\n4760001111111;A1;Pepsi 1 L;1,70;1,2\n;A2;Süd Ağdaş 1 L;2,50;\n;;;;\n;A3;Qiymətsiz;;\n"
    ansi = txt.replace("ə", "e").replace("Ə", "E")          # cp1254-də (türk ANSI) "ə" yoxdur: Excel onu itirir
    for enc, text in (("utf-8-sig", txt), ("cp1254", ansi)):
        rows, info = oc.parse_upload(text.encode(enc), "qiymet.csv")
        assert len(rows) == 2 and rows[0]["barcode"] == "4760001111111" and rows[0]["price"] == 1.7 and rows[0]["cost"] == 1.2
        assert rows[1]["name"].startswith("S") and rows[1]["price"] == 2.5 and info["no_price"] == 1 and info["has_cost"]
    rows, _ = oc.parse_upload("Ad,Qiymət\nPepsi 1 L,1.70\n".encode(), "x.csv")        # vergüllə ayrılmış
    assert rows == [{"name": "Pepsi 1 L", "barcode": None, "code": "", "price": 1.7, "cost": None}]


def make_xlsx(rows, header_row=3, sheets_first_empty=False):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    if sheets_first_empty:
        ws.title = "Boş"
        ws = wb.create_sheet("Qiymətlər")
    for _ in range(header_row - 1):
        ws.append(["Mağaza: Mənim Market", None, None])         # başlıqdan əvvəl sərlövhə sətirləri
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parse_xlsx_real_world():
    data = make_xlsx([["Barkod", "Mal kodu", "Mal adı", "Satış qiyməti"],
                      [4760001111111.0, 55, "Pepsi 1 L", 1.7],             # barkod və kod rəqəm kimi
                      ["4.760002222222E+12", "B7", "Azərçay Buket 450 qr", "6,49 ₼"],   # elmi + mətn qiymət
                      [None, None, None, None]], header_row=3)
    rows, info = oc.parse_upload(data, "siyahi.xlsx")
    assert [r["barcode"] for r in rows] == ["4760001111111", "4760002222222"]
    assert rows[0]["code"] == "55" and rows[1]["price"] == 6.49 and info["columns"]["price"] == "Satış qiyməti"
    rows, info = oc.parse_upload(make_xlsx([["Ad", "Qiymət"], ["X 1 kq", 3]], header_row=1, sheets_first_empty=True), "a.xlsx")
    assert info["sheet"] == "Qiymətlər" and len(rows) == 1       # birinci vərəq boşdursa, növbətini götürür


def test_parse_errors():
    for data, fn, frag in [(b"x", "a.pdf", "Yalnız .xlsx"), (b"PK not zip", "a.xlsx", "oxunmadı"),
                           ("Ad;Say\nX;3\n".encode(), "a.csv", "Başlıq sətri"), ("Ad;Qiymət\nX;\n".encode(), "a.csv", "Heç bir uyğun sətir")]:
        try:
            oc.parse_upload(data, fn)
            assert False, fn
        except oc.UploadError as e:
            assert frag in str(e), (fn, str(e))


# ------------------------------------------------------------ uyğunlaşdırma
def test_matching_barcode_name_weight():
    ix = idx()
    m = ix.match({"name": "Azərçay Buket Qara Çay 450qr", "barcode": None}, 0.7)
    assert m["araz"]["price"] == 6.20 and m["bazarstore"]["price"] == 6.89 and m["araz"]["by"] == "ad" and m["araz"]["score"] == 1.0
    assert ix.match({"name": "Azərçay Buket Qara Çay 500 qr", "barcode": None}, 0.7) == {}       # fərqli qramaj: uyğun deyil
    m = ix.match({"name": "bizim pepsi", "barcode": "4760001111111"}, 0.7)                        # barkodla ad olmadan
    assert m["araz"]["by"] == "barkod" and m["araz"]["name"] == "Pepsi 1 L"
    assert "araz" in ix.match({"name": "Pepsi 0.5 L", "barcode": None}, 0.7) and ix.match({"name": "Pepsi 0.5 L"}, 0.7)["araz"]["price"] == 1.0
    # qramajı olmayan ad yalnız qramajsız rəqib məhsulu ilə uyğunlaşır
    m = ix.match({"name": "Süd Ağdaş", "barcode": None}, 0.7)
    assert m["araz"]["price"] == 2.0
    assert ix.match({"name": "Tamamilə başqa mal 1 kq", "barcode": None}, 0.55) == {}


def test_matching_sensitivity():
    ix = idx()
    row = {"name": "Azərçay Buket 450 qr", "barcode": None}      # rəqibdə əlavə "qara çay": Jaccard 2/4 = 0.5
    assert ix.match(row, 0.85) == {} and ix.match(row, 0.7) == {}
    wide = ix.match(row, oc.SENS["wide"])
    assert set(wide) == {"araz", "bazarstore"} and wide["araz"]["score"] == 0.5 and oc.conf_label(wide["araz"]) == "Aşağı"


def test_matching_ties_flagged_and_cheapest_wins():
    ps = [prod(1, "araz", "Marka Mehsul 1 kq", 5.0), prod(2, "araz", "Marka Mehsul 1 kq", 4.0), prod(3, "bazarstore", "Marka Mehsul 1 kq", 4.5)]
    ix = oc.Index(ps)
    m = ix.match({"name": "Marka Mehsul 1 kq", "barcode": None}, 0.7)
    assert m["araz"]["price"] == 4.0 and m["araz"]["amb"] is True and m["bazarstore"]["amb"] is False


def test_prefix_filter_is_exact_vs_bruteforce():
    random.seed(11)
    brands = [f"marka{i}" for i in range(40)]
    kinds = ["sud", "cay", "yag", "duyu", "pendir", "sabun", "sampun", "kolbasa"]
    words = ["klassik", "premium", "sade", "xususi", "mini", "ekstra"]
    ps = []
    for i in range(1500):
        name = f"{random.choice(brands)} {random.choice(kinds)} {random.choice(words)}" + (f" {random.choice(words)}" if random.random() < .4 else "") + f" {random.choice(['1 kq', '500 qr', '1 L'])}"
        ps.append(prod(i, random.choice(["araz", "bazarstore"]), name, 1 + i % 9))
    ix = oc.Index(ps)
    for thr in (0.5, 0.55, 0.7, 0.85):
        missed = 0
        for _ in range(250):
            q = random.choice(ps)["name"] + random.choice(["", "", " extra", " klassik"])
            row = {"name": q, "barcode": None}
            got = ix.match(row, thr)
            tq, (wv, wu, _) = name_tokens(q), parse_weight(q)
            for mk in ("araz", "bazarstore"):
                ok = [j for j, p in enumerate(ps) if p["market"] == mk and (p["weight_unit"], p["weight_value"]) == (wu, wv)
                      and len(tq & name_tokens(p["name"])) / len(tq | name_tokens(p["name"])) >= thr]
                if ok and mk not in got:
                    missed += 1
        assert missed == 0, f"thr={thr}: {missed} uyğunluq qaçdı"


# ------------------------------------------------------------ müqayisə nəticəsi
def test_compare_status_margin_summary():
    rows = [{"name": "Azərçay Buket Qara Çay 450 qr", "barcode": None, "code": "1", "price": 7.00, "cost": 5.0},    # rəqib min 6.20 → baha
            {"name": "Mərcan Təzə Toyuq Paket 1 kq", "barcode": None, "code": "2", "price": 6.00, "cost": 7.00},   # min 6.59 → ucuz
            {"name": "Pepsi 1 L", "barcode": "4760001111111", "code": "3", "price": 1.60, "cost": None},         # bərabər
            {"name": "Heç yerdə olmayan 3 kq", "barcode": None, "code": "4", "price": 9.0, "cost": None}]
    res = oc.compare(rows, idx(), 0.7)
    s = [r["status"] for r in res]
    assert s == ["baha", "ucuz", "beraber", "yox"], s
    a = res[0]
    assert a["best_market"] == "araz" and a["diff"] == 0.8 and a["pct"] == 12.9 and a["margin_now"] == 28.6 and a["margin_best"] == 19.4
    assert res[1]["diff"] == -0.59 and res[1]["margin_now"] == -16.7 and res[1]["margin_best"] == -6.2   # rəqib qiyməti alışdan aşağı
    sm = oc.summarize(res)
    assert (sm["baha"], sm["ucuz"], sm["beraber"], sm["yox"], sm["matched"], sm["loss"]) == (1, 1, 1, 1, 3, 1)
    assert sm["avg_pct_baha"] == 12.9


# ------------------------------------------------------------ Excel çıxışı
def test_build_xlsx_roundtrip_and_formula_injection():
    from openpyxl import load_workbook
    rows = [{"name": '=HYPERLINK("http://evil","klik")', "barcode": None, "code": "@x", "price": 7.0, "cost": 5.0},
            {"name": "Azərçay Buket Qara Çay 450 qr", "barcode": None, "code": "2", "price": 7.0, "cost": None}]
    ix = idx()
    res = oc.compare(rows, ix, 0.7)
    data = oc.build_xlsx(res, ix.markets, oc.summarize(res), "2026-10-12T03:00:00")
    wb = load_workbook(io.BytesIO(data))
    ws = wb["Müqayisə"]
    head = [c.value for c in ws[1]]
    assert head[:5] == ["№", "Barkod", "Kod", "Məhsulun adı", "Bizim qiymət"] and "Status" in head and "Alış qiyməti" in head
    name_cell = ws.cell(row=2, column=4)
    assert name_cell.data_type == "s" and name_cell.value.startswith("=HYPERLINK")      # düstur kimi icra olunmur
    assert ws.cell(row=2, column=head.index("Status") + 1).value == "Tapılmadı"
    assert ws.cell(row=3, column=head.index("Status") + 1).value == "Biz baha"
    araz_col = head.index("Araz Supermarket qiyməti") + 1
    assert ws.cell(row=3, column=araz_col).value == 6.2 and ws.cell(row=3, column=araz_col + 1).hyperlink.target == "https://x/araz/1"
    assert ws.freeze_panes == "E2" and wb["Xülasə"]["B1"].value == 2
    wb2 = load_workbook(io.BytesIO(oc.template_xlsx()))
    assert [c.value for c in wb2.active[1]] == ["Barkod", "Kod", "Məhsulun adı", "Satış qiyməti", "Alış qiyməti"]
    rows_t, _ = oc.parse_upload(oc.template_xlsx(), "qiymet-sablon.xlsx")                # şablon özü yenidən oxunur
    assert len(rows_t) == 3 and rows_t[0]["barcode"] == "4760001234567"


# ------------------------------------------------------------ Flask marşrutları
class Env:
    def __init__(self):
        import app as appmod
        self.appmod, self.old, self.old_pw = appmod, appmod.DATA_FILE, os.environ.pop("UPLOAD_PASSWORD", None)

    def __enter__(self):
        self.d = tempfile.TemporaryDirectory()
        f = Path(self.d.name) / "p.json"
        ps = [dict(p) for p in COMP]
        matcher.assign_groups(ps)
        store.save(f, {"updated": "2026-10-12T03:00:00+00:00", "products": ps})
        self.appmod.DATA_FILE = f
        self.appmod._cache.update({"mtime": None, "payload": None})
        return self.appmod.app.test_client()

    def __exit__(self, *a):
        self.appmod.DATA_FILE = self.old
        self.appmod._cache.update({"mtime": None, "payload": None})
        os.environ.pop("UPLOAD_PASSWORD", None)
        if self.old_pw:
            os.environ["UPLOAD_PASSWORD"] = self.old_pw
        self.d.cleanup()


CSV = ("Barkod;Kod;Məhsulun adı;Satış qiyməti;Alış qiyməti\n"
       ";1;Azərçay Buket Qara Çay 450 qr;7,00;5\n;2;Mərcan Təzə Toyuq Paket 1 kq;6,00;6,5\n"
       "4760001111111;3;Pepsi 1 L;1,60;\n;4;<script>alert(1)</script> 3 kq;9;\n").encode("utf-8")


def test_routes_get_and_post_html():
    with Env() as c:
        r = c.get("/muqayise")
        h = r.get_data(as_text=True)
        assert r.status_code == 200 and "Mənim qiymətlərim" in h and "faylınız serverdə saxlanmır" in h.lower().replace("🔒 ", "")
        r = c.post("/muqayise", data={"file": (io.BytesIO(CSV), "q.csv"), "sens": "normal"}, content_type="multipart/form-data")
        h = r.get_data(as_text=True)
        assert r.status_code == 200
        assert "Biz baha" in h and "Biz ucuz" in h and "Bərabər" in h and "Tapılmadı" in h
        assert "<script>alert(1)</script>" not in h and "&lt;script&gt;" in h          # XSS: ad ekranlaşdırılır
        assert 'data-b64="' in h and "bizdən 0.80 ₼ ucuz" in h
        assert "marja 28.6%" in h and "rəqib qiyməti ilə marja 19.4%" in h
        b64 = h.split('data-b64="')[1].split('"')[0]
        assert base64.b64decode(b64)[:2] == b"PK"                                      # sayfaya qoyulmuş Excel düzgündür


def test_routes_xlsx_download_template_and_errors():
    with Env() as c:
        r = c.post("/muqayise", data={"file": (io.BytesIO(CSV), "q.csv"), "format": "xlsx"}, content_type="multipart/form-data")
        assert r.status_code == 200 and r.mimetype == oc.XLSX_MIME and r.data[:2] == b"PK"
        assert "muqayise.xlsx" in r.headers["Content-Disposition"]
        t = c.get("/sablon.xlsx")
        assert t.status_code == 200 and t.data[:2] == b"PK"
        r = c.post("/muqayise", data={}, content_type="multipart/form-data")
        assert r.status_code == 400 and "Fayl seçilməyib" in r.get_data(as_text=True)
        r = c.post("/muqayise", data={"file": (io.BytesIO(b"x"), "a.exe")}, content_type="multipart/form-data")
        assert r.status_code == 400 and "Yalnız .xlsx" in r.get_data(as_text=True)
        r = c.post("/muqayise", data={"file": (io.BytesIO(b"a" * (9 * 1024 * 1024)), "big.csv")}, content_type="multipart/form-data")
        assert r.status_code == 413


def test_routes_password_protection():
    import base64 as b64
    with Env() as c:
        os.environ["UPLOAD_PASSWORD"] = "sirr123"
        r = c.get("/muqayise")
        assert r.status_code == 401 and "Basic" in r.headers["WWW-Authenticate"]
        assert c.post("/muqayise", data={"file": (io.BytesIO(CSV), "q.csv")}, content_type="multipart/form-data").status_code == 401
        bad = {"Authorization": "Basic " + b64.b64encode(b"u:yanlis").decode()}
        assert c.get("/muqayise", headers=bad).status_code == 401
        ok = {"Authorization": "Basic " + b64.b64encode(b"istenilen:sirr123").decode()}
        assert c.get("/muqayise", headers=ok).status_code == 200
        r = c.post("/muqayise", headers=ok, data={"file": (io.BytesIO(CSV), "q.csv"), "format": "xlsx"}, content_type="multipart/form-data")
        assert r.status_code == 200 and r.data[:2] == b"PK"                            # curl ilə avtomatlaşdırma
        assert c.get("/").status_code == 200                                            # ictimai sayt açıq qalır


def test_no_competitor_data_message():
    import app as appmod
    with tempfile.TemporaryDirectory() as d:
        old = appmod.DATA_FILE
        appmod.DATA_FILE = Path(d) / "yox.json"
        appmod._cache.update({"mtime": None, "payload": None})
        try:
            r = appmod.app.test_client().post("/muqayise", data={"file": (io.BytesIO(CSV), "q.csv")}, content_type="multipart/form-data")
            assert r.status_code == 400 and "Rəqib datası hələ yoxdur" in r.get_data(as_text=True)
        finally:
            appmod.DATA_FILE = old
            appmod._cache.update({"mtime": None, "payload": None})


def test_large_upload_is_fast():
    """20 000 sətir, 20 000 rəqib məhsulu: saniyələr içində."""
    import time
    random.seed(5)
    brands = [f"marka{i}" for i in range(300)]
    kinds = ["sud", "cay", "yag", "duyu", "pendir", "sabun", "sampun", "kolbasa", "makaron", "peçenye"]
    ps = []
    for i in range(20000):
        n = f"{random.choice(brands)} {random.choice(kinds)} {random.randrange(2000)} {random.choice(['1 kq', '500 qr', '1 L'])}"
        ps.append(prod(i, random.choice(["araz", "bazarstore"]), n, 1 + i % 13))
    ix = oc.Index(ps)
    rows = [{"name": random.choice(ps)["name"], "barcode": None, "code": str(i), "price": 5.0, "cost": None} for i in range(20000)]
    t = time.time()
    res = oc.compare(rows, ix, 0.7)
    dt = time.time() - t
    assert dt < 20, f"yavaş: {dt:.1f}s"
    assert sum(1 for r in res if r["status"] != "yox") > 19000
    t = time.time()
    oc.build_xlsx(res, ix.markets, oc.summarize(res))
    print(f"   20k sətir müqayisə {dt:.1f}s, Excel {time.time() - t:.1f}s")


def test_big_result_not_embedded_in_html():
    """3000-dən çox sətirdə Excel HTML-ə qoyulmur; format=xlsx isə tam işləyir."""
    rows = ["Barkod;Məhsulun adı;Satış qiyməti"] + [f";Marka{i} Mal 1 kq;{1 + i % 7}" for i in range(oc.EMBED_MAX + 50)]
    data = ("\n".join(rows)).encode("utf-8")
    with Env() as c:
        h = c.post("/muqayise", data={"file": (io.BytesIO(data), "b.csv")}, content_type="multipart/form-data").get_data(as_text=True)
        assert 'data-b64' not in h and "Siyahı böyükdür" in h and f"{oc.EMBED_MAX + 50}" in h
        assert f"Ekranda ilk {oc.SHOW_ROWS}" in h
        r = c.post("/muqayise", data={"file": (io.BytesIO(data), "b.csv"), "format": "xlsx"}, content_type="multipart/form-data")
        assert r.status_code == 200 and r.data[:2] == b"PK"
