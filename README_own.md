
## Mənim qiymətlərim (öz siyahını yüklə və müqayisə et)

Sayt → **Mənim qiymətlərim** (`/muqayise`). Excel (.xlsx) və ya CSV yükləyirsiniz, sayt hər məhsulu rəqiblərdə tapıb
**Biz baha / Biz ucuz / Bərabər / Tapılmadı** göstərir, fərqi ₼ və % ilə verir, nəticəni Excel kimi yükləməyə imkan verir.

- **Sütunlar:** `Məhsulun adı`, `Satış qiyməti` (mütləq), `Barkod`, `Kod`, `Alış qiyməti` (ixtiyari: marja və "rəqib qiyməti zərərə düşür" xəbərdarlığı).
  Başlıqlar Azərbaycan/ingilis/rus dillərində tanınır. Nümunə: `/sablon.xlsx`.
- **CSV yükləyirsinizsə** Excel-də “CSV UTF-8” formatı seçin (köhnə “CSV (ANSI)” `ə` hərfini itirir). .xlsx həmişə təhlükəsizdir.
- **Uyğunlaşdırma:** əvvəl barkod (rəqib saytında varsa), sonra ad + qramaj. Adda qramaj olmalıdır (`450 qr`, `1 kq`, `1 L`),
  qramajı olmayan adlar yalnız qramajı da olmayan rəqib məhsulları ilə (sərt şərtlə) uyğunlaşır.
  Həssaslıq: Sərt (≥85%) / Normal (≥70%) / Geniş (≥50%: sizin qısa “Azərçay Buket 450 qr” adı rəqibin “Azərçay Buket Qara Çay 450 qr” adını da tapır). “Aşağı/Orta” uyğunluqları siyahıdakı rəqib adına baxıb yoxlayın.
- **Gizlilik:** fayl serverdə **saxlanmır**, repoya yazılmır. Hər yükləmədə oxunur, müqayisə olunur, cavab qaytarılır.
- **Parol:** Render → Environment → `UPLOAD_PASSWORD` yazsanız səhifə parolla (HTTP Basic, istifadəçi adı istənilən) qorunur.
- **Mütəmadi yükləmə / avtomatlaşdırma** (ERP-dən hər gün):
  ```bash
  curl -u user:PAROL -F file=@qiymetler.xlsx -F format=xlsx -F sens=normal https://SAYTINIZ.onrender.com/muqayise -o muqayise.xlsx
  ```
- Limitlər: 8 MB, 30 000 sətir. Ekranda ilk 1 500 sətir göstərilir, hamısı Excel nəticəsindədir.
