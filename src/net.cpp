#include "net.h"
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <chrono>
#include <algorithm>
#include "util.h"

static const int PORT = 45678;
static unsigned long long now_ms() { return GetTickCount64(); }

std::string local_ip() {
    std::string r;
    SOCKET s = socket(AF_INET, SOCK_DGRAM, 0);
    sockaddr_in a{}; a.sin_family = AF_INET; a.sin_port = htons(53);
    inet_pton(AF_INET, "192.0.2.1", &a.sin_addr);
    if (s != INVALID_SOCKET) {
        if (connect(s, (sockaddr*)&a, sizeof a) == 0) {
            sockaddr_in l{}; int n = sizeof l; getsockname(s, (sockaddr*)&l, &n);
            char b[64]; inet_ntop(AF_INET, &l.sin_addr, b, 64); r = b;
        }
        closesocket(s);
    }
    if (r.empty() || r == "0.0.0.0") {
        char host[256]; r = "127.0.0.1";
        if (gethostname(host, sizeof host) == 0) {
            addrinfo hints{}, *res = nullptr; hints.ai_family = AF_INET;
            if (getaddrinfo(host, nullptr, &hints, &res) == 0) {
                for (auto p = res; p; p = p->ai_next) {
                    char b[64]; inet_ntop(AF_INET, &((sockaddr_in*)p->ai_addr)->sin_addr, b, 64);
                    if (std::string(b).rfind("127.", 0) != 0) { r = b; break; }
                }
                freeaddrinfo(res);
            }
        }
    }
    return r;
}

bool Net::start(const std::string& name) {
    WSADATA w; if (WSAStartup(MAKEWORD(2, 2), &w) != 0) return false;
    name_ = name; for (auto& ch : name_) if (ch == '|') ch = '_';
    ip_ = local_ip();
    MEMORYSTATUSEX ms{}; ms.dwLength = sizeof ms; GlobalMemoryStatusEx(&ms);
    SYSTEM_INFO si; GetSystemInfo(&si);
    score_ = (int)(ms.ullAvailPhys / (1024ull * 1024 * 16)) + (int)si.dwNumberOfProcessors * 40;
    run_ = true;
    t1_ = std::thread(&Net::send_loop, this);
    t2_ = std::thread(&Net::recv_loop, this);
    return true;
}
void Net::stop() {
    run_ = false;
    if (t1_.joinable()) t1_.join();
    if (t2_.joinable()) t2_.join();
}
void Net::set_host(const std::string& addr, const std::string& ver) {
    std::lock_guard<std::mutex> l(m_); mode_ = "host"; addr_ = addr; ver_ = ver;
}
void Net::clear_host() {
    std::lock_guard<std::mutex> l(m_); mode_ = "client"; addr_.clear(); ver_.clear();
}

void Net::send_loop() {
    SOCKET s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    BOOL yes = TRUE; setsockopt(s, SOL_SOCKET, SO_BROADCAST, (char*)&yes, sizeof yes);
    sockaddr_in dst{}; dst.sin_family = AF_INET; dst.sin_port = htons(PORT);
    dst.sin_addr.s_addr = INADDR_BROADCAST;
    while (run_) {
        std::string msg;
        { std::lock_guard<std::mutex> l(m_);
          msg = "MCL1|" + name_ + "|" + std::to_string(score_) + "|" + mode_ + "|" + addr_ + "|" + ver_; }
        sendto(s, msg.c_str(), (int)msg.size(), 0, (sockaddr*)&dst, sizeof dst);
        for (int i = 0; i < 20 && run_; ++i) Sleep(100);
    }
    closesocket(s);
}

void Net::recv_loop() {
    SOCKET s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    BOOL yes = TRUE; setsockopt(s, SOL_SOCKET, SO_REUSEADDR, (char*)&yes, sizeof yes);
    DWORD to = 1000; setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, (char*)&to, sizeof to);
    sockaddr_in me{}; me.sin_family = AF_INET; me.sin_port = htons(PORT); me.sin_addr.s_addr = INADDR_ANY;
    if (bind(s, (sockaddr*)&me, sizeof me) != 0) { closesocket(s); return; }
    char buf[1024];
    while (run_) {
        sockaddr_in from{}; int fl = sizeof from;
        int n = recvfrom(s, buf, sizeof buf - 1, 0, (sockaddr*)&from, &fl);
        if (n <= 0) continue;
        buf[n] = 0;
        char ipb[64]; inet_ntop(AF_INET, &from.sin_addr, ipb, 64);
        std::string ip = ipb;
        if (ip == ip_) continue;   // kendi paketimiz
        auto f = split(buf, '|');
        if (f.size() < 6 || f[0] != "MCL1") continue;
        Peer p; p.ip = ip; p.name = f[1]; p.score = std::atoi(f[2].c_str());
        p.mode = f[3]; p.addr = f[4]; p.version = f[5]; p.last = now_ms();
        std::lock_guard<std::mutex> l(m_); peers_[ip] = p;
    }
    closesocket(s);
}

std::vector<Peer> Net::peers() {
    std::vector<Peer> r; auto t = now_ms();
    std::lock_guard<std::mutex> l(m_);
    for (auto& [k, p] : peers_) if (t - p.last < 6000) r.push_back(p);
    return r;
}

static unsigned ip_num(const std::string& s) {
    in_addr a{}; inet_pton(AF_INET, s.c_str(), &a); return ntohl(a.s_addr);
}

std::string Net::leader_ip() {
    std::string best = ip_; int bs = score_;
    for (auto& p : peers()) {
        if (p.score > bs || (p.score == bs && ip_num(p.ip) < ip_num(best))) { best = p.ip; bs = p.score; }
    }
    return best;
}

std::string Net::host_addr() {
    { std::lock_guard<std::mutex> l(m_); if (mode_ == "host") return addr_; }
    for (auto& p : peers()) if (p.mode == "host" && !p.addr.empty()) return p.addr;
    return "";
}

bool Net::tcp_check(const std::string& ip, int port, int ms) {
    SOCKET s = socket(AF_INET, SOCK_STREAM, 0);
    if (s == INVALID_SOCKET) return false;
    u_long nb = 1; ioctlsocket(s, FIONBIO, &nb);
    sockaddr_in a{}; a.sin_family = AF_INET; a.sin_port = htons((u_short)port);
    if (inet_pton(AF_INET, ip.c_str(), &a.sin_addr) != 1) { closesocket(s); return false; }
    connect(s, (sockaddr*)&a, sizeof a);
    fd_set wr, ex; FD_ZERO(&wr); FD_ZERO(&ex); FD_SET(s, &wr); FD_SET(s, &ex);
    timeval tv{ms / 1000, (ms % 1000) * 1000};
    int r = select(0, nullptr, &wr, &ex, &tv);
    bool ok = (r > 0 && FD_ISSET(s, &wr) && !FD_ISSET(s, &ex));
    closesocket(s);
    return ok;
}
