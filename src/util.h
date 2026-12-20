#pragma once
#include <string>
#include <vector>
#include <filesystem>
namespace fs = std::filesystem;

fs::path exe_dir();
bool read_file(const fs::path& p, std::string& out);
bool write_file(const fs::path& p, const std::string& data);
bool http_get(const std::string& url, std::string& out);
bool http_download(const std::string& url, const fs::path& dest);
std::string hash_file(const fs::path& p, bool sha256 = false);   // hex, küçük harf
std::string md5_bytes_raw(const std::string& data);              // 16 byte ham
bool extract_zip(const fs::path& zip, const fs::path& dest);     // Windows 10 tar.exe
std::string replace_all(std::string s, const std::string& from, const std::string& to);
std::vector<std::string> split(const std::string& s, char sep);
