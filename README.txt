MC LAUNCHER 2.1  -  Güvenli · LAN odaklı · Onarması kolay · Her şey açık (sade arayüz)

GÜVENLİK
- Oda kodu: LAN paketleri imzalanır (HMAC), sahte sunucu duyurusu ve yabancı odalar reddedilir.
- Java indirmeleri SHA-256 ile doğrulanır; zip içindeki güvensiz yollar engellenir.
- Mod denetimi: modların SHA-512'si Modrinth ile karşılaştırılır.
- Hesap şifresi/token saklanmaz (offline hesap). Telemetri yok.

ŞEFFAFLIK (Güvenlik sayfası)
- Launcher'ın yaptığı her internet isteği canlı listelenir; açık portlar ve başlatma komutu görünür.

ONARIM (Doktor sayfası)
- Tara -> tek tıkla onar: bozuk Java, eksik/bozuk oyun dosyası, bozuk ayarlar, disk, güvenlik duvarı.
- Çökme olunca nedeni Türkçe açıklanır (Java uyumsuzluğu, RAM, OpenGL, bozuk dosya, mod uyumsuzluğu).
- settings.json bozulursa .bad.json olarak saklanır, yedekten geri yüklenir.

LAN
- Launcher'lar birbirini bulur, en güçlü PC sunucu olur, düşerse devralınır, dünya oda koduyla eşitlenir.
- Oyunun kendi "LAN'a Aç" dünyaları Ağ sayfasında listelenir, tek tıkla katılınır.

ÇALIŞTIRMA: run.bat (Python 3.10+)  ya da GitHub Actions ile exe (Java + Mesa gömülü).
Kısayollar: Ctrl+1..7 sayfalar, Enter = oyna, Esc = günlüğü kapat.
Verilen veriler exe'nin yanında: minecraft\ servers\ backups\ logs\ settings.json
