MC LAUNCHER (Windows 10, C++)
=============================

DERLEME (GitHub Actions)
1) Bu klasörün içeriğini GitHub reposuna yükle (.github klasörü dahil).
2) Actions sekmesi > "Build Windows" > Run workflow.
3) Bitince Artifacts > mc-launcher-windows indir. İçinde mc_launcher.exe, config.json ve minecraft\ klasörü var.
(Hazır derlenmiş test sürümü: prebuilt\mc_launcher.exe)

KLASÖR YAPISI (flash belleğe aynen kopyala)
  mc_launcher.exe
  config.json
  settings.json          (otomatik oluşur: hesaplar, RAM)
  minecraft\versions\    -> sürümler (<sürüm>\<sürüm>.json + .jar)
  minecraft\libraries\   -> .jar kütüphaneler
  minecraft\assets\      -> indexes\*.json ve objects\xx\<hash> (uzantısız)
  minecraft\java\        -> jdk klasörleri (jdk-21...\bin\java.exe)
  servers\<sürüm>\       -> ortak sunucu (otomatik oluşur)

OFFLINE KULLANIM
- Evde launcher'ı aç: 2) Sürüm indir, 4) Java, gerekirse 5) Sunucu.
- Tüm klasörü flash belleğe kopyala. Okulda internet olmadan açılır.
- Resmi launcher'dan kopyalamak istersen: %appdata%\.minecraft içindeki versions, libraries, assets klasörlerini minecraft\ içine at.

AĞ
- Aynı ağdaki launcher'lar UDP 45678 ile birbirini bulur, en yüksek puanlı PC "önerilen sunucu" olur.
- Ortak sunucu: Ağ > 1. Diğer PC'ler Oyna > "Ağdaki sunucuya katıl" der.
- Broadcast engelliyse Oyna > "IP gir".
- Güvenlik duvarı komutları: Ağ > 5.

BİLİNMESİ GEREKENLER
- Microsoft girişi bu sürümde YOK, sadece offline hesap. Online (premium) sunuculara girilemez.
- Offline mod için ortak sunucu online-mode=false ile açılır.
- 1.6 ve eski sürümler (virtual assets) desteklenmez.
- Sunucu EULA'sını kabul etmek sana kalmış; launcher sorar.
