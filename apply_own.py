"""'Mənim qiymətlərim' funksiyasını mövcud layihəyə bağlayır. Repo kökündə:  python apply_own.py
(Əvvəl zip-i repo üstünə açın ki, own_compare.py, templates/own.html, tests/test_own.py yerinə düşsün.)
Təkrar işlətmək təhlükəsizdir."""
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent


def rd(path):
    p = pathlib.Path(path)
    if not p.exists():
        sys.exit(f"XƏTA: {path} tapılmadı. Skripti repo kökündə (app.py olan qovluqda) işlədin.")
    return p, p.read_text(encoding="utf-8").replace("\r\n", "\n")


def done(msg):
    print("  ✓", msg)


def need(path):
    if not pathlib.Path(path).exists():
        sys.exit(f"XƏTA: {path} yoxdur. Zip-i repo üstünə açdınızmı? (unzip -o ... && cp -r ...)")


for f in ("own_compare.py", "templates/own.html", "tests/test_own.py"):
    need(f)

# ---- app.py: funksiyanı qeydiyyatdan keçir
p, s = rd("app.py")
if "_register_own" in s:
    done("app.py (artıq bağlıdır)")
else:
    m = re.search(r'^if __name__ == "__main__":', s, re.M)
    if not m:
        sys.exit('XƏTA: app.py-da  if __name__ == "__main__":  tapılmadı. Əl ilə əlavə edin:\n'
                 "  from own_compare import register as _register_own\n  _register_own(app, get_data)")
    add = ("# Mənim qiymətlərim: Excel/CSV yüklə və rəqiblərlə müqayisə et\n"
           "from own_compare import register as _register_own  # noqa: E402\n\n"
           "_register_own(app, get_data)\n\n\n")
    p.write_text(s[:m.start()] + add + s[m.start():], encoding="utf-8")
    done("app.py")

# ---- base.html: başlığa keçid
p, s = rd("templates/base.html")
if "own_page" in s:
    done("templates/base.html (artıq var)")
else:
    link = '    <a class="navlink" href="{{ url_for(\'own_page\') }}">Mənim qiymətlərim</a>\n  '
    new, n = re.subn(r"</div>(\s*)</header>", lambda m: link + "</div>" + m.group(1) + "</header>", s, count=1)
    if n != 1:
        print("  ! templates/base.html-də </header> tapılmadı: keçidi əl ilə əlavə edin:", link.strip())
    else:
        p.write_text(new, encoding="utf-8")
        done("templates/base.html")

# ---- index.html: ana səhifədə çağırış qutusu
p, s = rd("templates/index.html")
if "class=\"cta\"" in s:
    done("templates/index.html (artıq var)")
else:
    cta = ('<aside class="cta">\n  <div><strong>Öz marketinizin qiymətlərini müqayisə edin</strong>\n'
           '    <p>Excel/CSV siyahınızı yükləyin: sayt hər məhsulu rəqiblərdə tapıb “biz baha / biz ucuz” göstərir.</p></div>\n'
           '  <a class="btn" href="{{ url_for(\'own_page\') }}">Siyahı yüklə</a>\n</aside>\n\n')
    i = s.find('<form class="filters"')
    if i < 0:
        print("  ! templates/index.html-də filtrlər tapılmadı: çağırış qutusu əlavə olunmadı (vacib deyil).")
    else:
        p.write_text(s[:i] + cta + s[i:], encoding="utf-8")
        done("templates/index.html")

# ---- CSS
p, s = rd("static/style.css")
if ".own-up" in s:
    done("static/style.css (artıq var)")
else:
    p.write_text(s.rstrip() + "\n" + (HERE / "own.css").read_text(encoding="utf-8"), encoding="utf-8")
    done("static/style.css")

# ---- requirements
p, s = rd("requirements.txt")
if "openpyxl" in s:
    done("requirements.txt (artıq var)")
else:
    p.write_text(s.rstrip("\n") + "\nopenpyxl==3.1.5\n", encoding="utf-8")
    done("requirements.txt")

# ---- render.yaml: parol dəyişəni
p = pathlib.Path("render.yaml")
if p.exists():
    s = p.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "UPLOAD_PASSWORD" in s:
        done("render.yaml (artıq var)")
    elif "envVars:" in s:
        p.write_text(s.rstrip("\n") + "\n      - key: UPLOAD_PASSWORD\n        sync: false   # Render-də özünüz yazın\n", encoding="utf-8")
        done("render.yaml")
    else:
        print("  ! render.yaml-da envVars yoxdur: Render panelində Environment → UPLOAD_PASSWORD əlavə edin.")

# ---- README
p = pathlib.Path("README.md")
if p.exists():
    s = p.read_text(encoding="utf-8")
    if "Mənim qiymətlərim" in s:
        done("README.md (artıq var)")
    else:
        p.write_text(s.rstrip("\n") + "\n" + (HERE / "README_own.md").read_text(encoding="utf-8"), encoding="utf-8")
        done("README.md")

print("\nHazırdır. Yoxlayın:  python -m pip install -r requirements.txt  və  python -m pytest -q")
