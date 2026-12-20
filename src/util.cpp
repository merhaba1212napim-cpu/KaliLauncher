#include "util.h"
#include <winsock2.h>
#include <windows.h>
#include <wininet.h>
#include <bcrypt.h>
#include <fstream>
#include <sstream>
#include <functional>
#include <cstdlib>

fs::path exe_dir() {
    wchar_t buf[MAX_PATH * 4];
    GetModuleFileNameW(nullptr, buf, MAX_PATH * 4);
    return fs::path(buf).parent_path();
}

bool read_file(const fs::path& p, std::string& out) {
    std::ifstream f(p, std::ios::binary);
    if (!f) return false;
    std::stringstream ss; ss << f.rdbuf(); out = ss.str();
    return true;
}
bool write_file(const fs::path& p, const std::string& data) {
    std::error_code ec; fs::create_directories(p.parent_path(), ec);
    std::ofstream f(p, std::ios::binary | std::ios::trunc);
    if (!f) return false;
    f.write(data.data(), (std::streamsize)data.size());
    return (bool)f;
}

static bool fetch(const std::string& url, const std::function<bool(const char*, DWORD)>& sink) {
    HINTERNET in = InternetOpenA("MCLauncher/1.0", INTERNET_OPEN_TYPE_PRECONFIG, nullptr, nullptr, 0);
    if (!in) return false;
    HINTERNET u = InternetOpenUrlA(in, url.c_str(), nullptr, 0,
        INTERNET_FLAG_RELOAD | INTERNET_FLAG_NO_CACHE_WRITE | INTERNET_FLAG_KEEP_CONNECTION, 0);
    if (!u) { InternetCloseHandle(in); return false; }
    DWORD status = 0, len = sizeof(status);
    HttpQueryInfoA(u, HTTP_QUERY_STATUS_CODE | HTTP_QUERY_FLAG_NUMBER, &status, &len, nullptr);
    bool ok = (status == 200);
    if (ok) {
        static thread_local char buf[65536];
        DWORD n = 0; BOOL r;
        while ((r = InternetReadFile(u, buf, sizeof buf, &n)) && n > 0) {
            if (!sink(buf, n)) { ok = false; break; }
        }
        if (!r) ok = false;
    }
    InternetCloseHandle(u); InternetCloseHandle(in);
    return ok;
}

bool http_get(const std::string& url, std::string& out) {
    out.clear();
    return fetch(url, [&](const char* d, DWORD n) { out.append(d, n); return true; });
}

bool http_download(const std::string& url, const fs::path& dest) {
    std::error_code ec; fs::create_directories(dest.parent_path(), ec);
    fs::path tmp = dest; tmp += ".part";
    bool ok;
    {
        std::ofstream f(tmp, std::ios::binary | std::ios::trunc);
        if (!f) return false;
        ok = fetch(url, [&](const char* d, DWORD n) { f.write(d, n); return (bool)f; });
    }
    if (!ok) { fs::remove(tmp, ec); return false; }
    fs::remove(dest, ec);
    fs::rename(tmp, dest, ec);
    return !ec;
}

static std::vector<unsigned char> hash_stream(LPCWSTR alg, std::istream* in, const std::string* data) {
    BCRYPT_ALG_HANDLE a = nullptr; BCRYPT_HASH_HANDLE h = nullptr;
    std::vector<unsigned char> out;
    if (BCryptOpenAlgorithmProvider(&a, alg, nullptr, 0) < 0) return out;
    DWORD hl = 0, got = 0;
    BCryptGetProperty(a, BCRYPT_HASH_LENGTH, (PUCHAR)&hl, sizeof hl, &got, 0);
    if (BCryptCreateHash(a, &h, nullptr, 0, nullptr, 0, 0) >= 0) {
        if (in) {
            std::vector<char> buf(1 << 16);
            while (*in) {
                in->read(buf.data(), (std::streamsize)buf.size());
                std::streamsize n = in->gcount();
                if (n > 0) BCryptHashData(h, (PUCHAR)buf.data(), (ULONG)n, 0);
            }
        } else if (data) {
            BCryptHashData(h, (PUCHAR)data->data(), (ULONG)data->size(), 0);
        }
        out.resize(hl);
        if (BCryptFinishHash(h, out.data(), hl, 0) < 0) out.clear();
        BCryptDestroyHash(h);
    }
    BCryptCloseAlgorithmProvider(a, 0);
    return out;
}

std::string hash_file(const fs::path& p, bool sha256) {
    std::ifstream f(p, std::ios::binary);
    if (!f) return "";
    auto v = hash_stream(sha256 ? BCRYPT_SHA256_ALGORITHM : BCRYPT_SHA1_ALGORITHM, &f, nullptr);
    static const char* hx = "0123456789abcdef";
    std::string s;
    for (unsigned char c : v) { s += hx[c >> 4]; s += hx[c & 15]; }
    return s;
}

std::string md5_bytes_raw(const std::string& data) {
    auto v = hash_stream(BCRYPT_MD5_ALGORITHM, nullptr, &data);
    return std::string(v.begin(), v.end());
}

bool extract_zip(const fs::path& zip, const fs::path& dest) {
    std::error_code ec; fs::create_directories(dest, ec);
    std::wstring cmd = L"tar -xf \"" + zip.wstring() + L"\" -C \"" + dest.wstring() + L"\"";
    cmd = L"\"" + cmd + L"\"";   // cmd.exe tırnak kuralı
    return _wsystem(cmd.c_str()) == 0;
}

std::string replace_all(std::string s, const std::string& from, const std::string& to) {
    if (from.empty()) return s;
    size_t pos = 0;
    while ((pos = s.find(from, pos)) != std::string::npos) { s.replace(pos, from.size(), to); pos += to.size(); }
    return s;
}
std::vector<std::string> split(const std::string& s, char sep) {
    std::vector<std::string> r; std::string cur;
    for (char c : s) { if (c == sep) { r.push_back(cur); cur.clear(); } else cur += c; }
    r.push_back(cur);
    return r;
}
