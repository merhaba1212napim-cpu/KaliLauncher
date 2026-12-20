#pragma once
#include <string>
#include <vector>
#include <map>
#include <mutex>
#include <thread>
#include <atomic>

struct Peer {
    std::string ip, name, mode, addr, version;
    int score = 0;
    unsigned long long last = 0;   // ms
};

class Net {
public:
    bool start(const std::string& name);
    void stop();
    void set_host(const std::string& addr, const std::string& ver);
    void clear_host();
    std::vector<Peer> peers();            // son 6 sn içinde görülenler
    std::string self_ip() const { return ip_; }
    int self_score() const { return score_; }
    std::string leader_ip();              // en yüksek puan, eşitlikte küçük IP
    std::string host_addr();              // ağdaki canlı sunucu ("ip:port") ya da ""
    bool tcp_check(const std::string& ip, int port, int ms);
private:
    void send_loop();
    void recv_loop();
    std::atomic<bool> run_{false};
    std::thread t1_, t2_;
    std::mutex m_;
    std::map<std::string, Peer> peers_;
    std::string name_, ip_, mode_ = "client", addr_, ver_;
    int score_ = 0;
};
std::string local_ip();
