#pragma once
#include <string>
#include <vector>
#include <map>
#include <windows.h>
#include "util.h"

struct Config {
    std::string manifest_url = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json";
    std::string assets_url   = "https://resources.download.minecraft.net";
    std::string paper_api    = "https://api.papermc.io/v2/projects/paper";
    std::map<int, std::string> java_urls;
};

struct Ctx {
    fs::path root;   // exe'nin klasörü
    fs::path mc;     // root/minecraft  (.minecraft ile aynı yapı)
    Config cfg;
};

struct ManifestVersion { std::string id, type, url, sha1; };

Ctx make_ctx();
bool refresh_manifest(Ctx& c);                                  // internet varsa günceller
std::vector<ManifestVersion> manifest_versions(Ctx& c);         // önbellekten
std::vector<std::string> local_versions(Ctx& c);
bool is_installed(Ctx& c, const std::string& id);
bool install_version(Ctx& c, const std::string& id, bool verify);
int  required_java(Ctx& c, const std::string& id);
fs::path find_java(Ctx& c, int major);
std::vector<std::pair<int, fs::path>> list_javas(Ctx& c);
bool install_java(Ctx& c, int major);
std::string offline_uuid(const std::string& name);
// serverAddr: "ip:port" ya da boş
bool launch_game(Ctx& c, const std::string& id, const std::string& player, int ramMB,
                 const std::string& serverAddr, std::string& err);
// Paper sunucusunu indirir/başlatır. Başarılıysa süreç handle'ı döner.
HANDLE start_server(Ctx& c, const std::string& ver, int ramMB, bool eulaAccepted, std::string& err);
