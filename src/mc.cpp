#include "mc.h"
#include <nlohmann/json.hpp>
#include <iostream>
#include <thread>
#include <atomic>
#include <mutex>
#include <set>
#include <algorithm>
using json = nlohmann::json;

// ---------- yardımcılar ----------
static json load_json(const fs::path& p) {
    std::string s;
    if (!read_file(p, s)) return json();
    json r = json::parse(s, nullptr, false);
    if (r.is_discarded()) return json();
    return r;
}

Ctx make_ctx() {
    Ctx c;
    c.root = exe_dir();
    c.mc = c.root / "minecraft";
    for (auto d : {"versions", "libraries", "assets", "java"}) {
        std::error_code ec; fs::create_directories(c.mc / d, ec);
    }
    json j = load_json(c.root / "config.json");
    if (j.is_object()) {
        c.cfg.manifest_url = j.value("version_manifest", c.cfg.manifest_url);
        c.cfg.assets_url   = j.value("assets_url", c.cfg.assets_url);
        c.cfg.paper_api    = j.value("paper_api", c.cfg.paper_api);
        if (j.contains("java") && j["java"].is_object())
            for (auto& [k, v] : j["java"].items())
                if (v.is_string()) c.cfg.java_urls[std::atoi(k.c_str())] = v.get<std::string>();
    }
    return c;
}

bool refresh_manifest(Ctx& c) {
    std::string s;
    if (!http_get(c.cfg.manifest_url, s)) return false;
    if (json::parse(s, nullptr, false).is_discarded()) return false;
    return write_file(c.mc / "version_manifest_v2.json", s);
}

std::vector<ManifestVersion> manifest_versions(Ctx& c) {
    std::vector<ManifestVersion> r;
    json j = load_json(c.mc / "version_manifest_v2.json");
    if (!j.contains("versions")) return r;
    for (auto& v : j["versions"])
        r.push_back({v.value("id", ""), v.value("type", ""), v.value("url", ""), v.value("sha1", "")});
    return r;
}

std::vector<std::string> local_versions(Ctx& c) {
    std::vector<std::string> r;
    std::error_code ec;
    for (auto& e : fs::directory_iterator(c.mc / "versions", ec))
        if (e.is_directory()) {
            std::string id = e.path().filename().string();
            if (fs::exists(e.path() / (id + ".json"))) r.push_back(id);
        }
    return r;
}

// ---------- kurallar ----------
static bool rule_match(const json& r) {
    if (r.contains("features")) return false;
    if (r.contains("os")) {
        auto& o = r["os"];
        if (o.contains("name") && o["name"] != "windows") return false;
        if (o.contains("arch") && o["arch"] == "x86") return false;
    }
    return true;
}
static bool rules_ok(const json& item) {
    if (!item.contains("rules")) return true;
    bool allow = false;
    for (auto& r : item["rules"])
        if (rule_match(r)) allow = (r.value("action", "allow") == "allow");
    return allow;
}

// ---------- sürüm json (inheritsFrom desteği) ----------
static json load_merged(Ctx& c, const std::string& id, int depth = 0) {
    json j = load_json(c.mc / "versions" / id / (id + ".json"));
    if (j.is_null()) return json();
    if (j.contains("inheritsFrom") && depth < 5) {
        std::string pid = j["inheritsFrom"];
        json p = load_merged(c, pid, depth + 1);
        if (p.is_null()) return json();
        json libs = j.value("libraries", json::array());
        for (auto& l : p.value("libraries", json::array())) libs.push_back(l);
        json m = p;
        for (auto& [k, v] : j.items())
            if (k != "libraries" && k != "arguments") m[k] = v;
        m["libraries"] = libs;
        json args = p.contains("arguments") ? p["arguments"] : json::object();
        if (j.contains("arguments"))
            for (auto key : {"game", "jvm"})
                if (j["arguments"].contains(key)) {
                    if (!args.contains(key)) args[key] = json::array();
                    for (auto& a : j["arguments"][key]) args[key].push_back(a);
                }
        if (!args.empty()) m["arguments"] = args;
        m["jarId"] = pid;
        m["id"] = id;
        return m;
    }
    j["jarId"] = id;
    return j;
}

// ---------- indirme listesi ----------
struct Dl { std::string url; fs::path path; std::string sha1; bool native = false; };

static std::string maven_path(const std::string& name) {
    std::string n = name, ext = "jar";
    size_t at = n.find('@');
    if (at != std::string::npos) { ext = n.substr(at + 1); n = n.substr(0, at); }
    auto p = split(n, ':');
    if (p.size() < 3) return "";
    std::string path = replace_all(p[0], ".", "/") + "/" + p[1] + "/" + p[2] + "/" + p[1] + "-" + p[2];
    if (p.size() > 3) path += "-" + p[3];
    return path + "." + ext;
}
static std::string lib_key(const std::string& name) {
    auto p = split(name, ':');
    if (p.size() < 3) return name;
    std::string k = p[0] + ":" + p[1];
    if (p.size() > 3) k += ":" + p[3];
    return k;
}

static std::vector<Dl> collect_libs(Ctx& c, const json& j) {
    std::vector<Dl> out;
    std::set<std::string> seen;
    for (auto& l : j.value("libraries", json::array())) {
        if (!rules_ok(l)) continue;
        std::string name = l.value("name", "");
        if (!name.empty()) { if (!seen.insert(lib_key(name)).second && !l.contains("natives")) continue; }
        if (l.contains("downloads")) {
            auto& d = l["downloads"];
            if (d.contains("artifact")) {
                auto& a = d["artifact"];
                std::string path = a.value("path", "");
                if (!path.empty())
                    out.push_back({a.value("url", ""), c.mc / "libraries" / path, a.value("sha1", ""), false});
            }
            if (l.contains("natives") && l["natives"].contains("windows") && d.contains("classifiers")) {
                std::string cls = replace_all(l["natives"]["windows"], "${arch}", "64");
                if (d["classifiers"].contains(cls)) {
                    auto& a = d["classifiers"][cls];
                    out.push_back({a.value("url", ""), c.mc / "libraries" / a.value("path", ""), a.value("sha1", ""), true});
                }
            }
        } else if (!name.empty()) {
            std::string path = maven_path(name);
            if (path.empty()) continue;
            std::string base = l.value("url", "https://libraries.minecraft.net/");
            if (!base.empty() && base.back() != '/') base += '/';
            out.push_back({base + path, c.mc / "libraries" / path, "", false});
        }
    }
    return out;
}

static fs::path jar_path(Ctx& c, const json& j) {
    std::string id = j.value("jarId", j.value("id", ""));
    return c.mc / "versions" / id / (id + ".jar");
}
static fs::path index_path(Ctx& c, const json& j) {
    return c.mc / "assets" / "indexes" / (j.value("assetIndex", json::object()).value("id", j.value("assets", "legacy")) + ".json");
}

static std::vector<Dl> collect_all(Ctx& c, const json& j, bool withAssets) {
    std::vector<Dl> out = collect_libs(c, j);
    if (j.contains("downloads") && j["downloads"].contains("client")) {
        auto& cl = j["downloads"]["client"];
        out.push_back({cl.value("url", ""), jar_path(c, j), cl.value("sha1", ""), false});
    }
    if (withAssets) {
        json idx = load_json(index_path(c, j));
        if (idx.contains("objects"))
            for (auto& [name, o] : idx["objects"].items()) {
                std::string h = o.value("hash", "");
                if (h.size() < 2) continue;
                out.push_back({c.cfg.assets_url + "/" + h.substr(0, 2) + "/" + h,
                               c.mc / "assets" / "objects" / h.substr(0, 2) / h, h, false});
            }
    }
    return out;
}

bool is_installed(Ctx& c, const std::string& id) {
    json j = load_merged(c, id);
    if (j.is_null()) return false;
    if (j.contains("assetIndex") && !fs::exists(index_path(c, j))) return false;
    for (auto& d : collect_all(c, j, true))
        if (!fs::exists(d.path)) return false;
    return true;
}

static std::mutex g_print;

static bool download_all(std::vector<Dl>& list, bool verify) {
    std::vector<Dl*> todo;
    for (auto& d : list) {
        if (!fs::exists(d.path)) { todo.push_back(&d); continue; }
        if (verify && !d.sha1.empty() && hash_file(d.path) != d.sha1) todo.push_back(&d);
    }
    if (todo.empty()) return true;
    std::atomic<size_t> idx{0}, done{0}, fail{0};
    size_t total = todo.size();
    auto worker = [&]() {
        for (;;) {
            size_t i = idx++;
            if (i >= total) return;
            Dl& d = *todo[i];
            bool ok = false;
            for (int t = 0; t < 3 && !ok; ++t) {
                if (d.url.empty()) break;
                ok = http_download(d.url, d.path);
                if (ok && !d.sha1.empty() && hash_file(d.path) != d.sha1) {
                    std::error_code ec; fs::remove(d.path, ec); ok = false;
                }
            }
            if (!ok) fail++;
            size_t n = ++done;
            std::lock_guard<std::mutex> lk(g_print);
            std::cout << "\r  indiriliyor: " << n << "/" << total << "   " << std::flush;
        }
    };
    std::vector<std::thread> th;
    for (int i = 0; i < 8; ++i) th.emplace_back(worker);
    for (auto& t : th) t.join();
    std::cout << "\n";
    if (fail) std::cout << "  " << fail.load() << " dosya indirilemedi.\n";
    return fail == 0;
}

static void extract_natives(Ctx& c, const std::string& id, const std::vector<Dl>& libs) {
    fs::path nd = c.mc / "versions" / id / "natives";
    std::error_code ec;
    bool any = false;
    for (auto& d : libs) if (d.native) any = true;
    if (!any) return;
    if (fs::exists(nd) && !fs::is_empty(nd, ec)) return;
    for (auto& d : libs) if (d.native && fs::exists(d.path)) extract_zip(d.path, nd);
}

bool install_version(Ctx& c, const std::string& id, bool verify) {
    fs::path vj = c.mc / "versions" / id / (id + ".json");
    if (!fs::exists(vj)) {
        auto vs = manifest_versions(c);
        if (vs.empty()) { refresh_manifest(c); vs = manifest_versions(c); }
        const ManifestVersion* mv = nullptr;
        for (auto& v : vs) if (v.id == id) mv = &v;
        if (!mv) { std::cout << "  Sürüm bulunamadı (internet yok ya da yanlış ad).\n"; return false; }
        std::cout << "  sürüm bilgisi indiriliyor...\n";
        if (!http_download(mv->url, vj)) { std::cout << "  Sürüm json'u indirilemedi.\n"; return false; }
    }
    json raw = load_json(vj);
    if (raw.contains("inheritsFrom")) {
        std::string pid = raw["inheritsFrom"];
        if (!fs::exists(c.mc / "versions" / pid / (pid + ".json")) || verify)
            if (!install_version(c, pid, verify)) return false;
    }
    json j = load_merged(c, id);
    if (j.is_null()) { std::cout << "  Sürüm json'u okunamadı.\n"; return false; }
    if (j.contains("assetIndex")) {
        auto& a = j["assetIndex"];
        fs::path ip = index_path(c, j);
        if (!fs::exists(ip) || (verify && hash_file(ip) != a.value("sha1", "")))
            if (!http_download(a.value("url", ""), ip)) { std::cout << "  Asset indeksi indirilemedi.\n"; return false; }
    }
    auto list = collect_all(c, j, true);
    std::cout << "  " << list.size() << " dosya kontrol ediliyor...\n";
    bool ok = download_all(list, verify);
    extract_natives(c, id, list);
    return ok;
}

// ---------- Java ----------
int required_java(Ctx& c, const std::string& id) {
    json j = load_merged(c, id);
    if (j.contains("javaVersion")) return j["javaVersion"].value("majorVersion", 8);
    return 8;
}

static int java_major(const fs::path& home) {
    std::string s;
    if (!read_file(home / "release", s)) return 0;
    size_t p = s.find("JAVA_VERSION=\"");
    if (p == std::string::npos) return 0;
    std::string v = s.substr(p + 14, s.find('"', p + 14) - (p + 14));
    if (v.rfind("1.", 0) == 0) return std::atoi(v.c_str() + 2);
    return std::atoi(v.c_str());
}

std::vector<std::pair<int, fs::path>> list_javas(Ctx& c) {
    std::vector<std::pair<int, fs::path>> r;
    std::error_code ec;
    auto consider = [&](const fs::path& home) {
        if (fs::exists(home / "bin" / "java.exe")) {
            int m = java_major(home);
            if (m > 0) r.push_back({m, home});
        }
    };
    for (auto& e : fs::directory_iterator(c.mc / "java", ec)) {
        if (!e.is_directory()) continue;
        consider(e.path());
        for (auto& e2 : fs::directory_iterator(e.path(), ec))
            if (e2.is_directory()) consider(e2.path());
    }
    if (const char* jh = std::getenv("JAVA_HOME")) consider(fs::path(jh));
    return r;
}

fs::path find_java(Ctx& c, int major) {
    auto v = list_javas(c);
    for (auto& p : v) if (p.first == major) return p.second / "bin" / "java.exe";
    int best = 1000; fs::path bp;
    for (auto& p : v) if (p.first > major && p.first < best) { best = p.first; bp = p.second; }
    if (!bp.empty()) return bp / "bin" / "java.exe";
    return {};
}

bool install_java(Ctx& c, int major) {
    auto it = c.cfg.java_urls.find(major);
    if (it == c.cfg.java_urls.end()) { std::cout << "  config.json'da bu Java için adres yok.\n"; return false; }
    fs::path zip = c.mc / "java" / ("jdk" + std::to_string(major) + ".zip");
    std::cout << "  Java " << major << " indiriliyor (50 MB civarı)...\n";
    if (!http_download(it->second, zip)) { std::cout << "  İndirme başarısız.\n"; return false; }
    std::cout << "  açılıyor...\n";
    bool ok = extract_zip(zip, c.mc / "java");
    std::error_code ec; fs::remove(zip, ec);
    return ok;
}

// ---------- oyun başlatma ----------
std::string offline_uuid(const std::string& name) {
    std::string h = md5_bytes_raw("OfflinePlayer:" + name);
    if (h.size() != 16) return "00000000-0000-0000-0000-000000000000";
    h[6] = (char)((h[6] & 0x0f) | 0x30);
    h[8] = (char)((h[8] & 0x3f) | 0x80);
    static const char* hx = "0123456789abcdef";
    std::string s;
    for (int i = 0; i < 16; ++i) {
        unsigned char b = (unsigned char)h[i];
        s += hx[b >> 4]; s += hx[b & 15];
        if (i == 3 || i == 5 || i == 7 || i == 9) s += '-';
    }
    return s;
}

static std::string subst(std::string s, const std::map<std::string, std::string>& ph) {
    for (auto& [k, v] : ph) s = replace_all(s, "${" + k + "}", v);
    return s;
}
static void process_args(const json& arr, const std::map<std::string, std::string>& ph, std::vector<std::string>& out) {
    for (auto& a : arr) {
        if (a.is_string()) { out.push_back(subst(a, ph)); continue; }
        if (!a.is_object() || !rules_ok(a)) continue;
        const json& v = a["value"];
        if (v.is_string()) out.push_back(subst(v, ph));
        else if (v.is_array()) for (auto& x : v) out.push_back(subst(x, ph));
    }
}
static std::string quote(const std::string& a) {
    if (!a.empty() && a.find_first_of(" \t\"") == std::string::npos) return a;
    std::string r = "\"";
    for (char ch : a) { if (ch == '"') r += "\\\""; else r += ch; }
    if (!r.empty() && r.back() == '\\') r += "\\";
    return r + "\"";
}

static HANDLE spawn(const std::vector<std::string>& argv, const fs::path& cwd) {
    std::string cmd;
    for (auto& a : argv) { if (!cmd.empty()) cmd += ' '; cmd += quote(a); }
    STARTUPINFOA si{}; si.cb = sizeof si;
    PROCESS_INFORMATION pi{};
    std::vector<char> buf(cmd.begin(), cmd.end()); buf.push_back(0);
    std::string wd = cwd.string();
    if (!CreateProcessA(nullptr, buf.data(), nullptr, nullptr, FALSE, CREATE_NEW_CONSOLE,
                        nullptr, wd.c_str(), &si, &pi)) return nullptr;
    CloseHandle(pi.hThread);
    return pi.hProcess;
}

bool launch_game(Ctx& c, const std::string& id, const std::string& player, int ramMB,
                 const std::string& serverAddr, std::string& err) {
    json j = load_merged(c, id);
    if (j.is_null()) { err = "Sürüm dosyaları bulunamadı."; return false; }
    int major = j.contains("javaVersion") ? (int)j["javaVersion"].value("majorVersion", 8) : 8;
    fs::path java = find_java(c, major);
    if (java.empty()) { err = "Java " + std::to_string(major) + " (veya üstü) bulunamadı. Menüden Java indir."; return false; }

    auto libs = collect_libs(c, j);
    std::string cp;
    for (auto& d : libs) if (!d.native) cp += d.path.string() + ";";
    cp += jar_path(c, j).string();

    fs::path natives = c.mc / "versions" / id / "natives";
    extract_natives(c, id, libs);
    std::error_code ec; fs::create_directories(natives, ec);

    std::map<std::string, std::string> ph = {
        {"auth_player_name", player}, {"version_name", id}, {"game_directory", c.mc.string()},
        {"assets_root", (c.mc / "assets").string()}, {"game_assets", (c.mc / "assets").string()},
        {"assets_index_name", j.value("assetIndex", json::object()).value("id", j.value("assets", "legacy"))},
        {"auth_uuid", offline_uuid(player)}, {"auth_access_token", "0"}, {"auth_session", "0"},
        {"clientid", "0"}, {"auth_xuid", "0"}, {"user_type", "legacy"}, {"user_properties", "{}"},
        {"version_type", "release"}, {"natives_directory", natives.string()},
        {"launcher_name", "MCLauncher"}, {"launcher_version", "1.0"}, {"classpath", cp},
        {"library_directory", (c.mc / "libraries").string()}, {"classpath_separator", ";"},
    };

    std::vector<std::string> argv = {java.string(), "-Xmx" + std::to_string(ramMB) + "M", "-Xms512M"};
    bool hasQuick = false;
    if (j.contains("arguments")) {
        if (j["arguments"].contains("jvm")) process_args(j["arguments"]["jvm"], ph, argv);
        else { argv.push_back("-Djava.library.path=" + natives.string()); argv.push_back("-cp"); argv.push_back(cp); }
        argv.push_back(j.value("mainClass", ""));
        if (j["arguments"].contains("game")) {
            for (auto& a : j["arguments"]["game"])
                if (a.is_object() && a.contains("rules"))
                    for (auto& r : a["rules"])
                        if (r.contains("features") && r["features"].contains("is_quick_play_multiplayer")) hasQuick = true;
            process_args(j["arguments"]["game"], ph, argv);
        }
    } else {
        argv.push_back("-Djava.library.path=" + natives.string());
        argv.push_back("-cp"); argv.push_back(cp);
        argv.push_back(j.value("mainClass", ""));
        for (auto& a : split(j.value("minecraftArguments", ""), ' ')) if (!a.empty()) argv.push_back(subst(a, ph));
    }
    if (!serverAddr.empty()) {
        if (hasQuick) { argv.push_back("--quickPlayMultiplayer"); argv.push_back(serverAddr); }
        else {
            auto hp = split(serverAddr, ':');
            argv.push_back("--server"); argv.push_back(hp[0]);
            argv.push_back("--port"); argv.push_back(hp.size() > 1 ? hp[1] : "25565");
        }
    }
    HANDLE h = spawn(argv, c.mc);
    if (!h) { err = "Süreç başlatılamadı (Java yolu: " + java.string() + ")"; return false; }
    CloseHandle(h);
    return true;
}

// ---------- Paper sunucusu ----------
static int guess_java_for(const std::string& ver) {
    auto p = split(ver, '.');
    int a = std::atoi(p[0].c_str());
    if (a != 1) return 25;
    int m = p.size() > 1 ? std::atoi(p[1].c_str()) : 0;
    int pt = p.size() > 2 ? std::atoi(p[2].c_str()) : 0;
    if (m > 20 || (m == 20 && pt >= 5)) return 21;
    if (m >= 17) return 17;
    return 8;
}

HANDLE start_server(Ctx& c, const std::string& ver, int ramMB, bool eula, std::string& err) {
    fs::path dir = c.root / "servers" / ver;
    std::error_code ec; fs::create_directories(dir, ec);
    fs::path jar = dir / "paper.jar";
    if (!fs::exists(jar)) {
        std::string s;
        if (!http_get(c.cfg.paper_api + "/versions/" + ver + "/builds", s)) { err = "Paper sürüm bilgisi alınamadı (internet?)."; return nullptr; }
        json b = json::parse(s, nullptr, false);
        if (b.is_discarded() || !b.contains("builds") || b["builds"].empty()) { err = "Bu sürüm için Paper yok."; return nullptr; }
        auto& last = b["builds"].back();
        std::string name = last["downloads"]["application"].value("name", "");
        std::string sha = last["downloads"]["application"].value("sha256", "");
        std::string url = c.cfg.paper_api + "/versions/" + ver + "/builds/" + std::to_string(last.value("build", 0)) + "/downloads/" + name;
        std::cout << "  Paper indiriliyor...\n";
        if (!http_download(url, jar)) { err = "Paper indirilemedi."; return nullptr; }
        if (!sha.empty() && hash_file(jar, true) != sha) { fs::remove(jar, ec); err = "Paper hash uyuşmadı, dosya silindi."; return nullptr; }
    }
    if (!fs::exists(dir / "server.properties"))
        write_file(dir / "server.properties", "online-mode=false\nenforce-secure-profile=false\nserver-port=25565\nmotd=MC Launcher\n");
    if (eula) write_file(dir / "eula.txt", "eula=true\n");
    int major = guess_java_for(ver);
    if (fs::exists(c.mc / "versions" / ver)) major = required_java(c, ver);
    fs::path java = find_java(c, major);
    if (java.empty()) { err = "Java " + std::to_string(major) + " bulunamadı. Önce Java indir."; return nullptr; }
    HANDLE h = spawn({java.string(), "-Xmx" + std::to_string(ramMB) + "M", "-jar", "paper.jar", "nogui"}, dir);
    if (!h) err = "Sunucu başlatılamadı.";
    return h;
}
