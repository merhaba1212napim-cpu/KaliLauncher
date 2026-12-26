MC LAUNCHER 3.0
Güvenli · LAN odaklı · 2 dakikada tamir · Windows / Linux / macOS · x64 / ARM

BOZULDUYSA (hepsi bu kadar)
  Windows : TAMIR.bat'a çift tıkla            (PowerShell: .\TAMIR.ps1)
  Linux/Mac: ./TAMIR.sh
  Bu betik sistemi tarar, bozuk/eksik Java, oyun dosyası ve ayarları onarır. Dünyalarına dokunmaz.
  Hâlâ açılmıyorsa: mcl doctor  çıktısını (kopyala-yapıştır) birine göster; her satır sebebi söyler.

NASIL AÇILIR
  Arayüz   : MCLauncher.exe  (ya da python app.py)
             Windows/macOS: pencere. Linux/ARM/pencere açılamazsa: tarayıcıda otomatik açılır.
  CMD      : mcl.cmd doctor --fix
  PowerShell: .\mcl.ps1 doctor --fix
  Linux/Mac: ./mcl.sh doctor --fix
  Menü     : mcl menu   (numaralı basit metin menüsü)

KOMUTLAR   (mcl --help hepsini gösterir)
  mcl play 1.21.1 -a Ali [--join IP:PORT | --lan]   oyunu başlat
  mcl install 1.21.1 [--fabric]                     sürüm indir/doğrula
  mcl versions [--installed|--all]                  sürümler
  mcl java [list | install 21]                      Java'lar
  mcl account add|use|remove|list İSİM              hesaplar
  mcl doctor [--fix]    mcl repair [sürüm]          tara / onar
  mcl server 1.21.1 --eula                          Paper sunucusu
  mcl net                                           ağdaki launcher'lar + LAN dünyaları
  mcl room KOD                                      oda kodu (LAN güvenliği)
  mcl mods audit | sync IP | share                  mod denetimi / LAN mod eşitleme
  mcl pack | unpack DOSYA                           flash bellek paketi (SHA-256 doğrulamalı)
  mcl backup | clean | info | web | gui

PLATFORMLAR
  Windows x64 : pencere + Java ve OpenGL gömülü (release zip'te)
  Windows ARM64, Linux x64/ARM64, macOS ARM64 : tarayıcı arayüzü + tüm komutlar
  x86 / 32-bit ARM : kod çalışır, ama Mojang bu mimariler için resmi oyun kütüphanesi vermez;
                     oyun istemcisi açılmayabilir, sunucu ve komutlar çalışır (Doktor bunu söyler).
  Java: önce kendi Java'ları, JAVA_HOME ve sistemdeki java bulunur; yoksa Adoptium'dan
        işletim sistemi + işlemciye uygun paket SHA-256 doğrulamasıyla indirilir.
  Yazılım OpenGL: Windows'ta gömülü Mesa, Linux'ta sistemin Mesa'sı (LIBGL_ALWAYS_SOFTWARE).

KOD YAPISI (hangi sorun nerede?)
  app.py          giriş
  mcl/base.py     yollar, ayarlar, günlük, indirme, platform bilgisi   <- ayar/indirme sorunları
  mcl/java.py     Java bulma/indirme, yazılım OpenGL                    <- "Java bulunamadı"
  mcl/lan.py      keşif, oda kodu, sunucu, dünya+mod eşitleme           <- LAN/okul ağı sorunları
  mcl/game.py     sürüm kurma, oyunu başlatma, çökme analizi, Fabric    <- "oyun açılmıyor"
  mcl/doctor.py   tarama, onarım, yedek, paket
  mcl/api.py      arayüzün çağırdığı köprü (mantık yok)
  mcl/web.py      pencere ve tarayıcı modu    mcl/cli.py  komutlar
  ui/             arayüz (HTML/CSS/JS)

VERİ  (exe/uygulamanın yanında; yazılamazsa kullanıcı klasörüne; MCL_HOME ile değiştirilebilir)
  minecraft\  servers\  backups\  logs\  mods-yedek\  settings.json (+ .bak yedeği)

GÜVENLİK
  Oda kodu (HMAC imzalı LAN paketleri), SHA-256/512 doğrulamalı indirmeler, güvenli arşiv açma,
  tarayıcı modunda 127.0.0.1 + oturum anahtarı + Host/Origin denetimi, telemetri yok,
  hesap parolası/token saklanmaz (sadece offline hesap; Microsoft girişi yok).
