#include <iostream>
#include <string>
#include <thread>
#include <atomic>
#include <nlohmann/json.hpp>
#include <winsock2.h>
#include <windows.h>
#include "mc.h"
#include "net.h"
using json = nlohmann::json;

struct Settings {
    std::vector<std::string> accounts;
    int selected = 0;
    int ram = 2048;
    std::string last_version, manual_server, auto_ver;
    bool auto_on = false;
};

static Ctx g_ctx;
static Net g_net;
static Settings g_set;
static HANDLE g_server = nullptr;
static std::string g_server_ver;
static std::atomic<bool> g_quit{false};

static void load_settings() {
    std::string s;
    if (!read_file(g_ctx.root / "settings.json", s)) return;
    json j = json::parse(s, nullptr, false);
    if (!j.is_object()) return;
    g_set.accounts = j.value("accounts", std::vector<std::string>{});
    g_set.selected = j.value("selected", 0);
    g_set.ram = j.value("ram", 2048);
    g_set.last_version = j.value("last_version", "");
    g_set.manual_server = j.value("manual_server", "");
    g_set.auto_ver = j.value("auto_ver", "");
    g_set.auto_on = j.value("auto_on", false);
}
static void save_settings() {
    json j = {{"accounts", g_set.accounts}, {"selected", g_set.selected}, {"ram", g_set.ram},
              {"last_version", g_set.last_version}, {"manual_server", g_set.manual_server},
              {"auto_ver", g_set.auto_ver}, {"auto_on", g_set.auto_on}};
    write_file(g_ctx.root / "settings.json", j.dump(2));
}

static std::string ask(const std::string& q) {
    std::cout << q; std::string s; std::getline(std::cin, s);
    while (!s.empty() && (s.back() == '\r' || s.back() == ' ')) s.pop_back();
    return s;
}
static bool yes(const std::string& q) { auto a = ask(q + " (e/h): "); return !a.empty() && (a[0] == 'e' || a[0] == 'E'); }

static std::string account() {
    if (g_set.accounts.empty()) return "";
    if (g_set.selected < 0 || g_set.selected >= (int)g_set.accounts.size()) g_set.selected = 0;
    return g_set.accounts[g_set.selected];
}

static bool server_alive() {
    return g_server && WaitForSingleObject(g_server, 0) == WAIT_TIMEOUT;
}

static bool begin_server(const std::string& ver, bool askEula) {
    bool eula = false;
    if (askEula) {
        std::cout << "  Minecraft sunucusu için Mojang EULA'sını (aka.ms/MinecraftEULA) kabul etmen gerekir.\n";
        eula = yes("  EULA'yı okudum ve kabul ediyorum");
        if (!eula) return false;
    } else eula = true;
    std::string err;
    HANDLE h = start_server(g_ctx, ver, g_set.ram, eula, err);
    if (!h) { std::cout << "  Hata: " << err << "\n"; return false; }
    g_server = h; g_server_ver = ver;
    g_net.set_host(g_net.self_ip() + ":25565", ver);
    std::cout << "  Sunucu başlatıldı: " << g_net.self_ip() << ":25565\n";
    return true;
}

// Otomatik devralma: ağda canlı sunucu yoksa ve lider bensem sunucuyu ben aç
static void failover_loop() {
    int missing = 0;
    while (!g_quit) {
        Sleep(3000);
        if (g_server && !server_alive()) { CloseHandle(g_server); g_server = nullptr; g_net.clear_host(); }
        if (!g_set.auto_on || g_set.auto_ver.empty() || server_alive()) { missing = 0; continue; }
        if (!g_net.host_addr().empty()) { missing = 0; continue; }
        if (++missing >= 3 && g_net.leader_ip() == g_net.self_ip()) {
            std::cout << "\n  [otomatik] Ağda sunucu yok, bu PC lider seçildi, sunucu açılıyor...\n";
            begin_server(g_set.auto_ver, false);
            missing = 0;
        }
    }
}

static void list_versions_menu(std::vector<std::string>& loc) {
    loc = local_versions(g_ctx);
    std::cout << "\n  Kurulu sürümler:\n";
    if (loc.empty()) std::cout << "   (yok)\n";
    for (size_t i = 0; i < loc.size(); ++i)
        std::cout << "   " << i + 1 << ") " << loc[i] << (is_installed(g_ctx, loc[i]) ? "" : "  [eksik dosya]") << "\n";
}

static std::string pick_version(const std::string& title) {
    std::vector<std::string> loc;
    list_versions_menu(loc);
    std::string in = ask("  " + title + " (numara ya da sürüm adı, örn 1.21.1; boş = " +
                         (g_set.last_version.empty() ? "-" : g_set.last_version) + "): ");
    if (in.empty()) return g_set.last_version;
    bool num = in.find_first_not_of("0123456789") == std::string::npos;
    if (num) { size_t n = std::stoul(in); if (n >= 1 && n <= loc.size()) return loc[n - 1]; return ""; }
    return in;
}

static void menu_play() {
    if (account().empty()) { std::cout << "  Önce bir hesap ekle (menü 3).\n"; return; }
    std::string v = pick_version("Sürüm");
    if (v.empty()) return;
    g_set.last_version = v; save_settings();
    if (!is_installed(g_ctx, v)) {
        std::cout << "  Dosyalar eksik. ";
        if (!yes("İndirilsin mi")) return;
        if (!install_version(g_ctx, v, false)) { std::cout << "  İndirme tamamlanamadı.\n"; return; }
    }
    int need = required_java(g_ctx, v);
    if (find_java(g_ctx, need).empty()) {
        std::cout << "  Java " << need << " gerekiyor ve bulunamadı. ";
        if (!yes("Şimdi indirilsin mi")) return;
        if (!install_java(g_ctx, need)) return;
    }
    std::string addr;
    std::string ha = g_net.host_addr();
    std::cout << "  1) Tek başıma  2) Ağdaki sunucuya katıl" << (ha.empty() ? " (sunucu yok)" : " (" + ha + ")") << "  3) IP gir\n";
    std::string m = ask("  Seçim [1]: ");
    if (m == "2" && !ha.empty()) addr = ha;
    else if (m == "3") {
        addr = ask("  IP:port (" + g_set.manual_server + "): ");
        if (addr.empty()) addr = g_set.manual_server;
        g_set.manual_server = addr; save_settings();
    }
    if (!addr.empty()) {
        auto hp = split(addr, ':'); int port = hp.size() > 1 ? std::atoi(hp[1].c_str()) : 25565;
        if (!g_net.tcp_check(hp[0], port, 2000)) {
            std::cout << "  " << addr << " şu an cevap vermiyor.\n";
            std::string alt = g_set.manual_server;
            if (!alt.empty() && alt != addr) {
                auto h2 = split(alt, ':'); int p2 = h2.size() > 1 ? std::atoi(h2[1].c_str()) : 25565;
                if (g_net.tcp_check(h2[0], p2, 2000)) { std::cout << "  Yedek adres kullanılıyor: " << alt << "\n"; addr = alt; }
            }
            if (!yes("  Yine de devam edilsin mi")) return;
        }
    }
    std::string err;
    if (launch_game(g_ctx, v, account(), g_set.ram, addr, err)) std::cout << "  Oyun başlatıldı (yeni bir konsol penceresi açıldı).\n";
    else std::cout << "  Hata: " << err << "\n";
}

static void menu_install() {
    std::string v = ask("  İndirilecek/doğrulanacak sürüm (örn 1.21.1; 'liste' = sürüm listesi): ");
    if (v == "liste") {
        std::cout << "  Sürüm listesi güncelleniyor...\n";
        if (!refresh_manifest(g_ctx)) std::cout << "  (internet yok, önbellek kullanılıyor)\n";
        int n = 0;
        for (auto& mv : manifest_versions(g_ctx)) if (mv.type == "release" && n++ < 25) std::cout << "   " << mv.id << "\n";
        v = ask("  Sürüm: ");
    }
    if (v.empty()) return;
    bool verify = fs::exists(g_ctx.mc / "versions" / v);
    if (install_version(g_ctx, v, verify)) { std::cout << "  Tamam.\n"; g_set.last_version = v; save_settings(); }
}

static void menu_accounts() {
    for (;;) {
        std::cout << "\n  Hesaplar:\n";
        for (size_t i = 0; i < g_set.accounts.size(); ++i)
            std::cout << "   " << i + 1 << ") " << g_set.accounts[i] << ((int)i == g_set.selected ? "  <- seçili" : "") << "\n";
        std::cout << "  Seçili: " << (account().empty() ? "-" : account()) << "\n";
        std::cout << "   a) Offline hesap ekle   s) Hesap seç   d) Sil   m) Microsoft girişi   0) Geri\n";
        std::string c = ask("  > ");
        if (c == "0" || c.empty()) return;
        if (c == "a") {
            std::string n = ask("  Kullanıcı adı (3-16 harf/rakam/_): ");
            if (n.size() < 3 || n.size() > 16 || n.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_") != std::string::npos)
                { std::cout << "  Geçersiz isim.\n"; continue; }
            g_set.accounts.push_back(n); g_set.selected = (int)g_set.accounts.size() - 1; save_settings();
        } else if (c == "s" || c == "d") {
            std::string k = ask("  Numara: "); size_t n = std::atoi(k.c_str());
            if (n < 1 || n > g_set.accounts.size()) continue;
            if (c == "s") g_set.selected = (int)n - 1;
            else { g_set.accounts.erase(g_set.accounts.begin() + (n - 1)); g_set.selected = 0; }
            save_settings();
        } else if (c == "m") {
            std::cout << "  Microsoft girişi bu sürümde yok (sonraki sürümde eklenecek).\n";
        }
    }
}

static void menu_java() {
    std::cout << "\n  Bulunan Java'lar:\n";
    auto v = list_javas(g_ctx);
    if (v.empty()) std::cout << "   (yok)\n";
    for (auto& p : v) std::cout << "   Java " << p.first << "  " << p.second.string() << "\n";
    std::string m = ask("  İndirilecek Java sürümü (8/17/21/25, boş = geri): ");
    if (m.empty()) return;
    int n = std::atoi(m.c_str());
    if (install_java(g_ctx, n)) std::cout << "  Java " << n << " hazır.\n";
}

static void menu_network() {
    for (;;) {
        std::cout << "\n  Bu PC: " << g_net.self_ip() << "  (uygunluk puanı " << g_net.self_score() << ")\n";
        auto ps = g_net.peers();
        std::cout << "  Ağdaki diğer launcher'lar:" << (ps.empty() ? " (yok; okul ağı broadcast'i engelliyor olabilir)" : "") << "\n";
        for (auto& p : ps) std::cout << "   " << p.ip << "  " << p.name << "  puan " << p.score << "  [" << p.mode << "] " << p.addr << " " << p.version << "\n";
        std::string L = g_net.leader_ip();
        std::cout << "  Önerilen sunucu PC: " << L << (L == g_net.self_ip() ? "  (bu PC)" : "") << "\n";
        std::cout << "  Sunucu: " << (server_alive() ? "ÇALIŞIYOR " + g_net.self_ip() + ":25565 (" + g_server_ver + ")" : std::string("kapalı"))
                  << "   Otomatik devralma: " << (g_set.auto_on ? "açık (" + g_set.auto_ver + ")" : std::string("kapalı")) << "\n";
        std::cout << "   1) Ortak sunucu başlat (Paper)   2) Sunucuyu durdur   3) Otomatik devralmayı ayarla\n"
                     "   4) Ana makineli LAN bilgisi   5) Güvenlik duvarı komutu   0) Geri\n";
        std::string c = ask("  > ");
        if (c == "0" || c.empty()) return;
        if (c == "1") {
            if (server_alive()) { std::cout << "  Zaten çalışıyor.\n"; continue; }
            std::string v = ask("  Sunucu sürümü (örn 1.21.1): ");
            if (!v.empty()) begin_server(v, true);
        } else if (c == "2") {
            if (server_alive()) { TerminateProcess(g_server, 0); CloseHandle(g_server); g_server = nullptr; g_net.clear_host(); std::cout << "  Durduruldu.\n"; }
        } else if (c == "3") {
            g_set.auto_ver = ask("  Otomatik açılacak sunucu sürümü (boş = kapat): ");
            g_set.auto_on = !g_set.auto_ver.empty();
            if (g_set.auto_on) std::cout << "  Not: dünya verisi her PC'de ayrı kalır (servers\\<sürüm>\\world). Devralan PC kendi kopyasıyla devam eder;\n"
                                            "  aynı dünyayı kullanmak için servers klasörünü flash bellekle eşitle.\n";
            save_settings();
        } else if (c == "4") {
            std::cout << "\n  Ana makineli LAN = Minecraft'ın kendi 'LAN'a Aç' özelliği.\n"
                         "  1) Bir PC tek başına oyuna girer, Esc > LAN'a Aç.\n"
                         "  2) Diğer PC'ler Çok Oyunculu ekranında otomatik görür. Görmezse IP girerek bağlanır:\n"
                         "     IP = " << g_net.self_ip() << "  Port = oyunun LAN'a açarken yazdığı sayı.\n"
                         "  Bu özellik oyunun içinden açılır, launcher dışarıdan tetikleyemez.\n";
        } else if (c == "5") {
            std::cout << "\n  Yönetici CMD'de (bir kez):\n"
                         "  netsh advfirewall firewall add rule name=\"MC Sunucu\" dir=in action=allow protocol=TCP localport=25565\n"
                         "  netsh advfirewall firewall add rule name=\"MC Launcher\" dir=in action=allow protocol=UDP localport=45678\n";
        }
    }
}

int main() {
    SetConsoleOutputCP(65001); SetConsoleCP(65001);
    g_ctx = make_ctx();
    load_settings();
    std::string who = account().empty() ? "PC" : account();
    g_net.start(who);
    std::thread fo(failover_loop);
    fo.detach();

    for (;;) {
        std::cout << "\n=== MC Launcher ===  Hesap: " << (account().empty() ? "-" : account())
                  << "  RAM: " << g_set.ram << " MB  Ağ: " << g_net.self_ip() << "\n"
                  << " 1) Oyna\n 2) Sürüm indir / doğrula\n 3) Hesaplar\n 4) Java\n 5) Ağ / Sunucu\n 6) RAM ayarı\n 0) Çıkış\n";
        std::string c = ask(" > ");
        if (c == "1") menu_play();
        else if (c == "2") menu_install();
        else if (c == "3") menu_accounts();
        else if (c == "4") menu_java();
        else if (c == "5") menu_network();
        else if (c == "6") { int r = std::atoi(ask("  RAM (MB, örn 2048): ").c_str()); if (r >= 512) { g_set.ram = r; save_settings(); } }
        else if (c == "0") break;
    }
    g_quit = true;
    g_net.stop();
    return 0;
}
