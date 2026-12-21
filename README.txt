MC LAUNCHER (Python + HTML/CSS/JS arayüz)

HIZLI ÇALIŞTIRMA (Python 3.10+ kuruluysa)
  run.bat'a çift tıkla. (pip install -r requirements.txt + python app.py)
  Windows 11'de arayüz için Edge WebView2 hazır gelir.

EXE ÜRETME (GitHub)
  Dosyaları repoya yükle -> Actions "Build Windows" çalışır -> Releases'ta MCLauncher-windows.zip çıkar.
  Zip'i aç, MCLauncher.exe'yi çalıştır. Klasörü flash belleğe aynen kopyalayabilirsin.

VERİLER (exe/app.py'nin yanında)
  minecraft\   -> versions, libraries, assets, java (resmi .minecraft ile aynı yapı)
  servers\     -> ortak sunucu
  settings.json

NOTLAR
- Sadece offline hesap var; Microsoft girişi yok (premium sunuculara girilemez).
- Kurulu sürümler internetsiz açılır. İlk indirme için internet gerekir.
- Ağ keşfi UDP 45678, sunucu TCP 25565. Güvenlik duvarı izni Ağ sayfasında.
