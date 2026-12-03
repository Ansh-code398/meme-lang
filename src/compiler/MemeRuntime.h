#ifndef MEME_RUNTIME_H
#define MEME_RUNTIME_H

#include <iostream>
#include <vector>
#include <string>
#include <chrono>
#include <memory>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <unordered_map>
#include <functional>
#include <sstream>
#include <iomanip>
#include <variant>
#include <algorithm>
#include <stdexcept>
#include <fstream>
#include <filesystem>
#include <cstdlib>
#include <cstdio>
#include <thread>
#include <mutex>
#include <atomic>
#include <condition_variable>
#include <random>
#include <limits>
#include <numeric>

#if defined(__APPLE__)
#include <crt_externs.h>
#define meme_environ (*_NSGetEnviron())
#elif !defined(_WIN32)
#include <unistd.h>
extern "C" { extern char **environ; }
#define meme_environ environ
#else
#define meme_environ _environ
#endif

#if !defined(_WIN32)
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <fcntl.h>
#include <poll.h>
#include <netdb.h>
inline void meme_ensure_wsa() {}
inline void meme_close_sock(int fd) {
    if (fd >= 0) ::close(fd);
}
#else
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
inline void meme_ensure_wsa() {
    static std::once_flag once;
    std::call_once(once, []() {
        WSADATA wsa{};
        WSAStartup(MAKEWORD(2, 2), &wsa);
    });
}
inline void meme_close_sock(int fd) {
    if (fd >= 0) ::closesocket(static_cast<SOCKET>(fd));
}
#endif

#include "../platform/MemeNativeApis.h"

// ==========================================
// 0. RAII ScopeGuard & Signals
// ==========================================

template <typename F>
class ScopeGuard {
    F func;
    bool active = true;
public:
    explicit ScopeGuard(F f) : func(std::move(f)) {}
    ~ScopeGuard() {
        if (active) {
            try { func(); } catch (...) {}
        }
    }
    ScopeGuard(const ScopeGuard &) = delete;
    ScopeGuard &operator=(const ScopeGuard &) = delete;
    ScopeGuard(ScopeGuard &&other) noexcept : func(std::move(other.func)), active(other.active) {
        other.active = false;
    }
    void dismiss() { active = false; }
};

template <typename F>
inline ScopeGuard<F> make_scope_guard(F f) {
    return ScopeGuard<F>(std::move(f));
}

class MemeValue;

struct MemeReturnSignal {
    std::shared_ptr<MemeValue> value;
    explicit MemeReturnSignal(const MemeValue &v);
};

// ==========================================
// 0.1 Call Depth Tracking & Stack Safety
// ==========================================

#if defined(MEME_NO_DEPTH_GUARD)
struct MemeCallDepthGuard {
    explicit MemeCallDepthGuard(const char * = nullptr) noexcept {}
    ~MemeCallDepthGuard() noexcept = default;
    MemeCallDepthGuard(const MemeCallDepthGuard &) = delete;
    MemeCallDepthGuard &operator=(const MemeCallDepthGuard &) = delete;
};
#else
inline thread_local size_t meme_current_call_depth = 0;
inline size_t meme_max_call_depth = 10000;

struct MemeCallDepthGuard {
    explicit MemeCallDepthGuard(const char *funcName = "function") {
        if (++meme_current_call_depth > meme_max_call_depth) {
            --meme_current_call_depth;
            throw std::runtime_error(std::string("Stack overflow ho gaya! Maximum recursion depth (") +
                                     std::to_string(meme_max_call_depth) + ") exceed ho gayi in '" +
                                     funcName + "'!");
        }
    }
    ~MemeCallDepthGuard() {
        if (meme_current_call_depth > 0) --meme_current_call_depth;
    }
    MemeCallDepthGuard(const MemeCallDepthGuard &) = delete;
    MemeCallDepthGuard &operator=(const MemeCallDepthGuard &) = delete;
};
#endif

// ==========================================
// 0.1 String List Helper (sys.args, file.lines)
// ==========================================

struct MemeStringList : public std::vector<std::string> {
    using std::vector<std::string>::vector;
    MemeStringList() = default;
    MemeStringList(const std::vector<std::string> &v) : std::vector<std::string>(v) {}
    MemeStringList(std::vector<std::string> &&v) : std::vector<std::string>(std::move(v)) {}

    size_t length() const { return size(); }
    size_t lambai() const { return size(); }

    std::string &operator[](size_t idx);
    const std::string &operator[](size_t idx) const;
    std::string &operator[](int idx);
    const std::string &operator[](int idx) const;
    std::string &operator[](long idx);
    const std::string &operator[](long idx) const;
    std::string &operator[](long long idx);
    const std::string &operator[](long long idx) const;
#if !defined(_WIN32)
    std::string &operator[](unsigned long long idx);
    const std::string &operator[](unsigned long long idx) const;
#endif
    std::string &operator[](const MemeValue &idx);
    const std::string &operator[](const MemeValue &idx) const;
    std::string &operator[](MemeValue &idx);
    const std::string &operator[](MemeValue &idx) const;

    std::string to_string() const {
        std::string res = "[";
        for (size_t idx = 0; idx < size(); ++idx) {
            if (idx > 0) res += ", ";
            res += "\"" + (*this)[idx] + "\"";
        }
        res += "]";
        return res;
    }
};

inline std::ostream &operator<<(std::ostream &os, const MemeStringList &l) {
    os << l.to_string();
    return os;
}

// ==========================================
// 1. Dynamic Polymorphic MemeValue
// ==========================================

struct MemeThreadHandle;
struct MemeMutex;
struct MemeSocket;
struct MemeServerSocket;
class MemeValue;

struct StringHash {
    using is_transparent = void;
    size_t operator()(std::string_view sv) const noexcept {
        return std::hash<std::string_view>{}(sv);
    }
    size_t operator()(const std::string &s) const noexcept {
        return std::hash<std::string_view>{}(s);
    }
    size_t operator()(const char *s) const noexcept {
        return std::hash<std::string_view>{}(s ? s : "");
    }
};

struct StringEqual {
    using is_transparent = void;
    bool operator()(std::string_view a, std::string_view b) const noexcept {
        return a == b;
    }
};

struct MemeMapData {
    std::unordered_map<std::string, MemeValue, StringHash, StringEqual> map_val;
    std::vector<std::string> map_keys;
};

inline std::string meme_format_float(double v) {
    if (std::isnan(v)) return "nan";
    if (std::isinf(v)) return v < 0 ? "-inf" : "inf";
    std::string s = std::to_string(v);
    if (s.find('.') != std::string::npos) {
        while (s.size() > 1 && s.back() == '0') {
            s.pop_back();
        }
        if (s.back() == '.') {
            s.push_back('0');
        }
    }
    return s;
}

class MemeValue {
public:
    enum Type : uint8_t {
        TYPE_NALLA = 0,
        TYPE_INT = 1,
        TYPE_FLOAT = 2,
        TYPE_BOOL = 3,
        TYPE_STRING = 4,
        TYPE_LIST = 5,
        TYPE_POINTER = 6,
        TYPE_OBJECT = 7,
        TYPE_MAP = 8,
        TYPE_OPTION = 9,
        TYPE_RESULT = 10,
        TYPE_BYTES = 11
    };

    Type type = TYPE_NALLA;
    int64_t i_val = 0;
    double f_val = 0.0;
    bool b_val = false;
    std::string s_val = "";
    mutable std::shared_ptr<std::vector<MemeValue>> list_data = nullptr;
    void ensure_list() const {
        if (!list_data) {
            list_data = std::make_shared<std::vector<MemeValue>>();
        }
    }
    mutable std::shared_ptr<MemeMapData> map_data = nullptr;
    void ensure_map() const {
        if (!map_data) {
            map_data = std::make_shared<MemeMapData>();
        }
    }
    void *ptr_val = nullptr;
    std::shared_ptr<void> obj_val = nullptr;
    bool opt_res_flag = false;
    mutable std::shared_ptr<MemeValue> inner_val = nullptr;
    mutable std::shared_ptr<std::vector<std::shared_ptr<MemeValue>>> inner_ring = nullptr;
    mutable size_t inner_ring_idx = 0;
    std::shared_ptr<MemeValue> alloc_inner_slot() const {
        if (!inner_ring) {
            inner_ring = std::make_shared<std::vector<std::shared_ptr<MemeValue>>>(64);
        }
        size_t slot = inner_ring_idx;
        inner_ring_idx = (inner_ring_idx + 1) & 63;
        auto p = std::make_shared<MemeValue>();
        (*inner_ring)[slot] = p;
        return p;
    }
    std::shared_ptr<MemeMutex> mtx_val = nullptr;
    std::shared_ptr<MemeThreadHandle> th_val = nullptr;
    std::shared_ptr<MemeSocket> sock_val = nullptr;
    std::shared_ptr<MemeServerSocket> srv_sock_val = nullptr;
    mutable std::shared_ptr<std::vector<uint8_t>> bytes_val = nullptr;
    mutable std::shared_ptr<std::vector<uint8_t>> ref_buf = nullptr;
    size_t ref_idx = 0;

    MemeValue (*fn0_val)() = nullptr;
    std::shared_ptr<std::function<MemeValue(const std::vector<MemeValue> &)>> fn_var = nullptr;

    MemeValue(const MemeMutex &mtx);
    MemeValue(const MemeThreadHandle &th);
    MemeValue(const MemeSocket &sock);
    MemeValue(const MemeServerSocket &srv);
    MemeValue(MemeValue (*fn)()) : type(TYPE_OBJECT), fn0_val(fn) {}
    MemeValue(std::function<MemeValue(const std::vector<MemeValue> &)> f)
        : type(TYPE_OBJECT),
          fn_var(f ? std::make_shared<std::function<MemeValue(const std::vector<MemeValue> &)>>(std::move(f)) : nullptr) {}

    int64_t send(const MemeValue &data) const;
    int64_t send(const std::string &data) const;
    MemeValue recv(int64_t max_bytes = 4096, int64_t timeout_ms = -1) const;
    MemeValue recv(const MemeValue &mb) const;
    MemeValue recv(const MemeValue &mb, const MemeValue &to) const;
    MemeValue accept(int64_t timeout_ms = -1) const;
    MemeValue accept(const MemeValue &to) const;
    bool close() const;
    bool is_valid() const;
    bool is_closed() const;
    void set_nonblocking(bool nb) const;
    void set_nonblocking(const MemeValue &nb) const;
    void set_timeout(int64_t ms) const;
    void set_timeout(const MemeValue &ms) const;

    MemeValue pop(int64_t idx = -1) const;
    MemeValue pop(const MemeValue &idx) const;

    int64_t get_fd() const;
    std::string get_peer_ip() const;
    int64_t get_peer_port() const;

    void lock() const;
    void unlock() const;
    void pakad() const { lock(); }
    void chhod() const { unlock(); }
    void band() const { lock(); }
    bool try_lock() const;
    bool koshish() const { return try_lock(); }

    template<typename F>
    auto surakshit(F &&f) const;
    template<typename F>
    auto with_lock(F &&f) const;

    MemeValue join() const;
    MemeValue rok() const { return join(); }
    MemeValue jod() const { return join(); }
    MemeValue wait() const { return join(); }
    bool is_done() const;
    bool khatam() const { return is_done(); }
    bool chal_raha() const { return !is_done(); }
    bool is_alive() const { return !is_done(); }

    bool is_callable() const {
        if ((fn_var && *fn_var) || (fn0_val != nullptr)) return true;
        if (type == TYPE_MAP && map_data) {
            return map_data->map_val.find("__call__") != map_data->map_val.end();
        }
        return false;
    }

    MemeValue call_args(const std::vector<MemeValue> &args) const {
        if (fn_var && *fn_var) {
            auto fnCopy = fn_var;
            return (*fnCopy)(args);
        }
        if (fn0_val) {
            auto fn0Copy = fn0_val;
            return fn0Copy();
        }
        if (type == TYPE_MAP && map_data) {
            auto it = map_data->map_val.find("__call__");
            if (it != map_data->map_val.end()) return it->second.call_args(args);
        }
        return *this;
    }

    MemeValue operator()() const {
        if (fn_var && *fn_var) {
            auto fnCopy = fn_var;
            return (*fnCopy)({});
        }
        if (fn0_val) {
            auto fn0Copy = fn0_val;
            return fn0Copy();
        }
        if (type == TYPE_MAP && map_data) {
            auto it = map_data->map_val.find("__call__");
            if (it != map_data->map_val.end()) return it->second.call_args({});
        }
        return *this;
    }

    template <typename... Args>
    requires (sizeof...(Args) >= 1)
    MemeValue operator()(Args&&... args) const {
        if (fn_var && *fn_var) {
            auto fnCopy = fn_var;
            std::vector<MemeValue> argv{MemeValue(std::forward<Args>(args))...};
            return (*fnCopy)(argv);
        }
        if (fn0_val) {
            auto fn0Copy = fn0_val;
            return fn0Copy();
        }
        if (type == TYPE_MAP && map_data) {
            auto it = map_data->map_val.find("__call__");
            if (it != map_data->map_val.end()) {
                std::vector<MemeValue> argv{MemeValue(std::forward<Args>(args))...};
                return it->second.call_args(argv);
            }
        }
        return *this;
    }

    MemeValue() : type(TYPE_NALLA) {}
    MemeValue(std::nullptr_t) : type(TYPE_NALLA) {}
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue(IntT v) : type(TYPE_INT), i_val(static_cast<int64_t>(v)) {}
    MemeValue(double v) : type(TYPE_FLOAT), f_val(v) {}
    MemeValue(float v) : type(TYPE_FLOAT), f_val(static_cast<double>(v)) {}
    MemeValue(bool v) : type(TYPE_BOOL), b_val(v) {}
    MemeValue(const char *s) : type(TYPE_STRING), s_val(s ? s : "") {}
    MemeValue(const std::string &s) : type(TYPE_STRING), s_val(s) {}
    MemeValue(std::vector<MemeValue> l)
        : type(TYPE_LIST), list_data(std::make_shared<std::vector<MemeValue>>(std::move(l))) {}
    MemeValue(std::shared_ptr<std::vector<MemeValue>> l)
        : type(TYPE_LIST), list_data(std::move(l)) {}
    MemeValue(void *p) : type(TYPE_POINTER), ptr_val(p) {}
    MemeValue(std::shared_ptr<void> obj) : type(TYPE_OBJECT), obj_val(std::move(obj)) {}
    template <typename T>
    requires (!std::is_same_v<std::decay_t<T>, void> && !std::is_same_v<std::decay_t<T>, MemeValue> && !std::is_same_v<std::decay_t<T>, std::vector<MemeValue>> && !std::is_same_v<std::decay_t<T>, std::vector<uint8_t>>)
    MemeValue(const std::shared_ptr<T> &obj) : type(TYPE_OBJECT), obj_val(std::static_pointer_cast<void>(obj)) {}
    MemeValue(const std::vector<uint8_t> &b)
        : type(TYPE_BYTES), bytes_val(std::make_shared<std::vector<uint8_t>>(b)) {}
    MemeValue(std::vector<uint8_t> &&b)
        : type(TYPE_BYTES), bytes_val(std::make_shared<std::vector<uint8_t>>(std::move(b))) {}
    MemeValue(std::shared_ptr<std::vector<uint8_t>> b)
        : type(TYPE_BYTES), bytes_val(std::move(b)) {}

    void ensure_bytes() const {
        if (!bytes_val) {
            bytes_val = std::make_shared<std::vector<uint8_t>>();
        }
    }

    MemeValue(const MemeValue &other)
        : type(other.type),
          i_val(other.i_val),
          f_val(other.f_val),
          b_val(other.b_val),
          s_val(other.s_val),
          list_data(other.list_data),
          map_data(other.map_data),
          ptr_val(other.ptr_val),
          obj_val(other.obj_val),
          opt_res_flag(other.opt_res_flag),
          inner_val(other.inner_val),
          mtx_val(other.mtx_val),
          th_val(other.th_val),
          sock_val(other.sock_val),
          srv_sock_val(other.srv_sock_val),
          bytes_val(other.bytes_val),
          ref_buf(nullptr),
          ref_idx(0),
          fn0_val(other.fn0_val),
          fn_var(other.fn_var) {}

    MemeValue(MemeValue &&other) noexcept
        : type(other.type),
          i_val(other.i_val),
          f_val(other.f_val),
          b_val(other.b_val),
          s_val(std::move(other.s_val)),
          list_data(std::move(other.list_data)),
          map_data(std::move(other.map_data)),
          ptr_val(other.ptr_val),
          obj_val(std::move(other.obj_val)),
          opt_res_flag(other.opt_res_flag),
          inner_val(std::move(other.inner_val)),
          mtx_val(std::move(other.mtx_val)),
          th_val(std::move(other.th_val)),
          sock_val(std::move(other.sock_val)),
          srv_sock_val(std::move(other.srv_sock_val)),
          bytes_val(std::move(other.bytes_val)),
          ref_buf(std::move(other.ref_buf)),
          ref_idx(other.ref_idx),
          fn0_val(std::move(other.fn0_val)),
          fn_var(std::move(other.fn_var)) {}

    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue &operator=(IntT v) {
        if (ref_buf && ref_idx < ref_buf->size()) {
            (*ref_buf)[ref_idx] = static_cast<uint8_t>(static_cast<int64_t>(v) & 0xFF);
            i_val = static_cast<int64_t>((*ref_buf)[ref_idx]);
            type = TYPE_INT;
            return *this;
        }
        type = TYPE_INT;
        i_val = static_cast<int64_t>(v);
        return *this;
    }

    MemeValue &operator=(double v) {
        type = TYPE_FLOAT;
        f_val = v;
        return *this;
    }

    MemeValue &operator=(bool v) {
        type = TYPE_BOOL;
        b_val = v;
        return *this;
    }

    MemeValue &operator=(const char *s) {
        type = TYPE_STRING;
        s_val = s ? s : "";
        return *this;
    }

    MemeValue &operator=(const std::string &s) {
        type = TYPE_STRING;
        s_val = s;
        return *this;
    }

    MemeValue &operator=(std::nullptr_t) {
        type = TYPE_NALLA;
        return *this;
    }

    MemeValue &operator=(void *p) {
        type = TYPE_POINTER;
        ptr_val = p;
        return *this;
    }

    MemeValue &operator=(const MemeValue &other) {
        if (ref_buf && ref_idx < ref_buf->size()) {
            (*ref_buf)[ref_idx] = static_cast<uint8_t>(other.as_int() & 0xFF);
            i_val = static_cast<int64_t>((*ref_buf)[ref_idx]);
            type = TYPE_INT;
            return *this;
        }
        type = other.type;
        i_val = other.i_val;
        f_val = other.f_val;
        b_val = other.b_val;
        s_val = other.s_val;
        list_data = other.list_data;
        map_data = other.map_data;
        ptr_val = other.ptr_val;
        obj_val = other.obj_val;
        opt_res_flag = other.opt_res_flag;
        inner_val = other.inner_val;
        mtx_val = other.mtx_val;
        th_val = other.th_val;
        sock_val = other.sock_val;
        srv_sock_val = other.srv_sock_val;
        bytes_val = other.bytes_val;
        fn0_val = other.fn0_val;
        fn_var = other.fn_var;
        ref_buf = nullptr;
        ref_idx = 0;
        return *this;
    }

    MemeValue &operator=(MemeValue &&other) noexcept {
        if (ref_buf && ref_idx < ref_buf->size()) {
            (*ref_buf)[ref_idx] = static_cast<uint8_t>(other.as_int() & 0xFF);
            i_val = static_cast<int64_t>((*ref_buf)[ref_idx]);
            type = TYPE_INT;
            return *this;
        }
        type = other.type;
        i_val = other.i_val;
        f_val = other.f_val;
        b_val = other.b_val;
        s_val = std::move(other.s_val);
        list_data = std::move(other.list_data);
        map_data = std::move(other.map_data);
        ptr_val = other.ptr_val;
        obj_val = std::move(other.obj_val);
        opt_res_flag = other.opt_res_flag;
        inner_val = std::move(other.inner_val);
        mtx_val = std::move(other.mtx_val);
        th_val = std::move(other.th_val);
        sock_val = std::move(other.sock_val);
        srv_sock_val = std::move(other.srv_sock_val);
        bytes_val = std::move(other.bytes_val);
        fn0_val = std::move(other.fn0_val);
        fn_var = std::move(other.fn_var);
        ref_buf = nullptr;
        ref_idx = 0;
        return *this;
    }
    MemeValue(std::unordered_map<std::string, MemeValue, StringHash, StringEqual> m)
        : type(TYPE_MAP), map_data(std::make_shared<MemeMapData>()) {
        map_data->map_val = std::move(m);
        for (const auto &pair : map_data->map_val) {
            map_data->map_keys.push_back(pair.first);
        }
    }
    MemeValue(std::initializer_list<std::pair<std::string, MemeValue>> init)
        : type(TYPE_MAP), map_data(std::make_shared<MemeMapData>()) {
        for (const auto &pair : init) {
            if (map_data->map_val.find(pair.first) == map_data->map_val.end()) {
                map_data->map_keys.push_back(pair.first);
            }
            map_data->map_val[pair.first] = pair.second;
        }
    }
    MemeValue(const std::vector<std::string> &vec) : type(TYPE_LIST) {
        ensure_list();
        list_data->reserve(vec.size());
        for (const auto &s : vec) {
            list_data->push_back(MemeValue(s));
        }
    }
    MemeValue(const MemeStringList &vec) : type(TYPE_LIST) {
        ensure_list();
        list_data->reserve(vec.size());
        for (const auto &s : vec) {
            list_data->push_back(MemeValue(s));
        }
    }

    // Resilient pointer operator
    MemeValue *operator->() { return this; }
    const MemeValue *operator->() const { return this; }

    // Range-for iterability
    auto begin() { ensure_list(); return list_data->begin(); }
    auto end() { ensure_list(); return list_data->end(); }
    auto begin() const {
        static const std::vector<MemeValue> empty_list;
        return list_data ? list_data->begin() : empty_list.begin();
    }
    auto end() const {
        static const std::vector<MemeValue> empty_list;
        return list_data ? list_data->end() : empty_list.end();
    }

    operator std::string() const {
        return to_string();
    }

    // Truthiness
    bool is_truthy() const {
        switch (type) {
        case TYPE_NALLA: return false;
        case TYPE_INT: return i_val != 0;
        case TYPE_FLOAT: return f_val != 0.0;
        case TYPE_BOOL: return b_val;
        case TYPE_STRING: return !s_val.empty();
        case TYPE_LIST: return list_data && !list_data->empty();
        case TYPE_MAP: return map_data && !map_data->map_val.empty();
        case TYPE_OPTION: return opt_res_flag;
        case TYPE_RESULT: return opt_res_flag;
        case TYPE_POINTER: return ptr_val != nullptr;
        case TYPE_OBJECT: return obj_val != nullptr || mtx_val != nullptr || th_val != nullptr || sock_val != nullptr || srv_sock_val != nullptr;
        case TYPE_BYTES: return bytes_val && !bytes_val->empty();
        }
        return false;
    }

    operator bool() const {
        return is_truthy();
    }

    operator int64_t() const {
        return as_int();
    }

    operator double() const {
        return as_double();
    }

    // Number conversions
    int64_t as_int() const {
        switch (type) {
        case TYPE_INT: return i_val;
        case TYPE_FLOAT: return static_cast<int64_t>(f_val);
        case TYPE_BOOL: return b_val ? 1 : 0;
        case TYPE_STRING: {
            try { return std::stoll(s_val); } catch (...) { return 0; }
        }
        default: return 0;
        }
    }

    double as_double() const {
        switch (type) {
        case TYPE_FLOAT: return f_val;
        case TYPE_INT: return static_cast<double>(i_val);
        case TYPE_BOOL: return b_val ? 1.0 : 0.0;
        case TYPE_STRING: {
            try { return std::stod(s_val); } catch (...) { return 0.0; }
        }
        default: return 0.0;
        }
    }

    std::string to_string() const {
        switch (type) {
        case TYPE_NALLA: return "nalla";
        case TYPE_INT: return std::to_string(i_val);
        case TYPE_FLOAT: {
            return meme_format_float(f_val);
        }
        case TYPE_BOOL: return b_val ? "han" : "nhi";
        case TYPE_STRING: return s_val;
        case TYPE_LIST: {
            std::string res = "[";
            if (list_data) {
                for (size_t idx = 0; idx < list_data->size(); ++idx) {
                    if (idx > 0) res += ", ";
                    res += (*list_data)[idx].to_string();
                }
            }
            res += "]";
            return res;
        }
        case TYPE_MAP: {
            std::string res = "{";
            if (map_data) {
                for (size_t idx = 0; idx < map_data->map_keys.size(); ++idx) {
                    if (idx > 0) res += ", ";
                    const auto &k = map_data->map_keys[idx];
                    res += "\"" + k + "\": ";
                    auto it = map_data->map_val.find(k);
                    if (it != map_data->map_val.end()) {
                        if (it->second.type == TYPE_STRING) {
                            res += "\"" + it->second.s_val + "\"";
                        } else {
                            res += it->second.to_string();
                        }
                    } else {
                        res += "nalla";
                    }
                }
            }
            res += "}";
            return res;
        }
        case TYPE_OPTION:
            return opt_res_flag ? ("Some(" + (inner_val ? inner_val->to_string() : "nalla") + ")") : "None";
        case TYPE_RESULT:
            return opt_res_flag ? ("Ok(" + (inner_val ? inner_val->to_string() : "nalla") + ")")
                                : ("Err(" + (inner_val ? inner_val->to_string() : "nalla") + ")");
        case TYPE_POINTER: return "<patta " + std::to_string(reinterpret_cast<uintptr_t>(ptr_val)) + ">";
        case TYPE_OBJECT: {
            if (sock_val) return "<socket>";
            if (srv_sock_val) return "<server_socket>";
            if (mtx_val) return "<tala/mutex>";
            if (th_val) return "<dhaga>";
            if (fn0_val || (fn_var && *fn_var)) return "<function>";
            return "<object>";
        }
        case TYPE_BYTES: {
            if (!bytes_val || bytes_val->empty()) return "";
            return std::string(reinterpret_cast<const char*>(bytes_val->data()), bytes_val->size());
        }
        }
        return "nalla";
    }

    std::string repr() const {
        if (type == TYPE_BYTES) {
            if (!bytes_val) return "b\"\"";
            std::string result = "b\"";
            for (uint8_t b : *bytes_val) {
                if (b == '\\') result += "\\\\";
                else if (b == '"') result += "\\\"";
                else if (b == '\n') result += "\\n";
                else if (b == '\r') result += "\\r";
                else if (b == '\t') result += "\\t";
                else if (b >= 32 && b <= 126) result += static_cast<char>(b);
                else {
                    char buf[8];
                    snprintf(buf, sizeof(buf), "\\x%02x", b);
                    result += buf;
                }
            }
            result += "\"";
            return result;
        }
        return to_string();
    }

    // Arithmetic operators
    MemeValue operator-() const {
        if (type == TYPE_INT) return MemeValue(-i_val);
        if (type == TYPE_FLOAT) return MemeValue(-f_val);
        return MemeValue(-as_double());
    }

    MemeValue operator+() const {
        if (type == TYPE_INT) return MemeValue(i_val);
        if (type == TYPE_FLOAT) return MemeValue(f_val);
        return MemeValue(as_double());
    }

    int64_t as_bitwise_int(const char *opName) const {
        if (type == TYPE_INT) return i_val;
        if (type == TYPE_BOOL) return b_val ? 1 : 0;
        throw std::runtime_error(std::string("Bitwise '") + opName + "' sirf integer numbers par chal sakta hai!");
    }

    MemeValue operator~() const {
        return MemeValue(~as_bitwise_int("~"));
    }

    MemeValue operator&(const MemeValue &other) const {
        return MemeValue(as_bitwise_int("&") & other.as_bitwise_int("&"));
    }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator&(IntT v) const {
        return MemeValue(as_bitwise_int("&") & static_cast<int64_t>(v));
    }

    MemeValue operator|(const MemeValue &other) const {
        return MemeValue(as_bitwise_int("|") | other.as_bitwise_int("|"));
    }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator|(IntT v) const {
        return MemeValue(as_bitwise_int("|") | static_cast<int64_t>(v));
    }

    MemeValue operator^(const MemeValue &other) const {
        return MemeValue(as_bitwise_int("^") ^ other.as_bitwise_int("^"));
    }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator^(IntT v) const {
        return MemeValue(as_bitwise_int("^") ^ static_cast<int64_t>(v));
    }

    MemeValue operator<<(const MemeValue &other) const {
        int64_t val = as_bitwise_int("<<");
        int64_t shift = other.as_bitwise_int("<<");
        if (shift < 0) throw std::runtime_error("Bitwise '<<' mein negative shift allowed nahi hai!");
        if (shift >= 64) return MemeValue(static_cast<int64_t>(0));
        return MemeValue(static_cast<int64_t>(static_cast<uint64_t>(val) << shift));
    }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator<<(IntT v) const {
        int64_t val = as_bitwise_int("<<");
        int64_t shift = static_cast<int64_t>(v);
        if (shift < 0) throw std::runtime_error("Bitwise '<<' mein negative shift allowed nahi hai!");
        if (shift >= 64) return MemeValue(static_cast<int64_t>(0));
        return MemeValue(static_cast<int64_t>(static_cast<uint64_t>(val) << shift));
    }

    MemeValue operator>>(const MemeValue &other) const {
        int64_t val = as_bitwise_int(">>");
        int64_t shift = other.as_bitwise_int(">>");
        if (shift < 0) throw std::runtime_error("Bitwise '>>' mein negative shift allowed nahi hai!");
        if (shift >= 64) return MemeValue(static_cast<int64_t>(val < 0 ? -1 : 0));
        return MemeValue(val >> shift);
    }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator>>(IntT v) const {
        int64_t val = as_bitwise_int(">>");
        int64_t shift = static_cast<int64_t>(v);
        if (shift < 0) throw std::runtime_error("Bitwise '>>' mein negative shift allowed nahi hai!");
        if (shift >= 64) return MemeValue(static_cast<int64_t>(val < 0 ? -1 : 0));
        return MemeValue(val >> shift);
    }

    template <typename R>
    MemeValue &operator+=(const R &rhs) { *this = (*this + rhs); return *this; }
    template <typename R>
    MemeValue &operator-=(const R &rhs) { *this = (*this - rhs); return *this; }
    template <typename R>
    MemeValue &operator*=(const R &rhs) { *this = (*this * rhs); return *this; }
    template <typename R>
    MemeValue &operator/=(const R &rhs) { *this = (*this / rhs); return *this; }
    template <typename R>
    MemeValue &operator%=(const R &rhs) { *this = (*this % rhs); return *this; }
    template <typename R>
    MemeValue &operator&=(const R &rhs) { *this = (*this & rhs); return *this; }
    template <typename R>
    MemeValue &operator|=(const R &rhs) { *this = (*this | rhs); return *this; }
    template <typename R>
    MemeValue &operator^=(const R &rhs) { *this = (*this ^ rhs); return *this; }
    template <typename R>
    MemeValue &operator<<=(const R &rhs) { *this = (*this << rhs); return *this; }
    template <typename R>
    MemeValue &operator>>=(const R &rhs) { *this = (*this >> rhs); return *this; }

    MemeValue operator+(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) {
            return MemeValue(i_val + other.i_val);
        }
        if (type == TYPE_STRING || other.type == TYPE_STRING) {
            return MemeValue(to_string() + other.to_string());
        }
        if ((type == TYPE_INT || type == TYPE_FLOAT) && (other.type == TYPE_INT || other.type == TYPE_FLOAT)) {
            return MemeValue(as_double() + other.as_double());
        }
        if (type == TYPE_LIST && other.type == TYPE_LIST) {
            auto combined = std::make_shared<std::vector<MemeValue>>();
            if (list_data) combined->insert(combined->end(), list_data->begin(), list_data->end());
            if (other.list_data) combined->insert(combined->end(), other.list_data->begin(), other.list_data->end());
            return MemeValue(combined);
        }
        return MemeValue();
    }

    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator+(IntT v) const {
        if (type == TYPE_INT) return MemeValue(i_val + static_cast<int64_t>(v));
        if (type == TYPE_STRING) return MemeValue(s_val + std::to_string(static_cast<int64_t>(v)));
        return MemeValue(as_double() + static_cast<double>(v));
    }

    MemeValue operator+(double v) const {
        if (type == TYPE_STRING) return MemeValue(s_val + MemeValue(v).to_string());
        return MemeValue(as_double() + v);
    }

    MemeValue operator-(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) {
            return MemeValue(i_val - other.i_val);
        }
        return MemeValue(as_double() - other.as_double());
    }

    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator-(IntT v) const {
        if (type == TYPE_INT) return MemeValue(i_val - static_cast<int64_t>(v));
        return MemeValue(as_double() - static_cast<double>(v));
    }

    MemeValue operator-(double v) const {
        return MemeValue(as_double() - v);
    }

    MemeValue operator*(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) {
            return MemeValue(i_val * other.i_val);
        }
        return MemeValue(as_double() * other.as_double());
    }

    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator*(IntT v) const {
        if (type == TYPE_INT) return MemeValue(i_val * static_cast<int64_t>(v));
        return MemeValue(as_double() * static_cast<double>(v));
    }

    MemeValue operator*(double v) const {
        return MemeValue(as_double() * v);
    }

    MemeValue operator/(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) {
            if (other.i_val == 0) throw std::runtime_error("Kya coder banega re tu? 0 se divide karke brahmand khatam karega kya!");
            return MemeValue(i_val / other.i_val);
        }
        double div = other.as_double();
        if (div == 0.0) throw std::runtime_error("Kya coder banega re tu? 0 se divide karke brahmand khatam karega kya!");
        return MemeValue(as_double() / div);
    }

    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator/(IntT v) const {
        int64_t iv = static_cast<int64_t>(v);
        if (iv == 0) throw std::runtime_error("Kya coder banega re tu? 0 se divide karke brahmand khatam karega kya!");
        if (type == TYPE_INT) return MemeValue(i_val / iv);
        return MemeValue(as_double() / static_cast<double>(v));
    }

    MemeValue operator/(double v) const {
        if (v == 0.0) throw std::runtime_error("Kya coder banega re tu? 0 se divide karke brahmand khatam karega kya!");
        return MemeValue(as_double() / v);
    }

    MemeValue operator%(const MemeValue &other) const {
        int64_t m = other.as_int();
        if (m == 0) throw std::runtime_error("0 se modulo (%) karne chale ho? Maths teacher ko heart attack aa jayega!");
        return MemeValue(as_int() % m);
    }

    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    MemeValue operator%(IntT m) const {
        int64_t im = static_cast<int64_t>(m);
        if (im == 0) throw std::runtime_error("0 se modulo (%) karne chale ho? Maths teacher ko heart attack aa jayega!");
        return MemeValue(as_int() % im);
    }

    // Comparisons
    bool operator==(std::nullptr_t) const { return type == TYPE_NALLA; }
    bool operator!=(std::nullptr_t) const { return type != TYPE_NALLA; }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    bool operator==(IntT v) const { int64_t iv = static_cast<int64_t>(v); return type == TYPE_INT ? i_val == iv : as_double() == static_cast<double>(v); }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    bool operator!=(IntT v) const { return !(*this == v); }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    bool operator<(IntT v) const { int64_t iv = static_cast<int64_t>(v); return type == TYPE_INT ? i_val < iv : as_double() < static_cast<double>(v); }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    bool operator<=(IntT v) const { int64_t iv = static_cast<int64_t>(v); return type == TYPE_INT ? i_val <= iv : as_double() <= static_cast<double>(v); }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    bool operator>(IntT v) const { int64_t iv = static_cast<int64_t>(v); return type == TYPE_INT ? i_val > iv : as_double() > static_cast<double>(v); }
    template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
    bool operator>=(IntT v) const { int64_t iv = static_cast<int64_t>(v); return type == TYPE_INT ? i_val >= iv : as_double() >= static_cast<double>(v); }
    bool operator==(double v) const { return as_double() == v; }
    bool operator!=(double v) const { return !(*this == v); }
    bool operator<(double v) const { return as_double() < v; }
    bool operator<=(double v) const { return as_double() <= v; }
    bool operator>(double v) const { return as_double() > v; }
    bool operator>=(double v) const { return as_double() >= v; }
    bool operator==(bool v) const { return is_truthy() == v; }
    bool operator!=(bool v) const { return is_truthy() != v; }
    bool operator==(const std::string &v) const { return type == TYPE_STRING && s_val == v; }
    bool operator!=(const std::string &v) const { return !(*this == v); }
    bool operator==(const char *v) const { return v != nullptr && type == TYPE_STRING && s_val == v; }
    bool operator!=(const char *v) const { return !(*this == v); }

    bool operator==(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) return i_val == other.i_val;
        if (type == TYPE_FLOAT && other.type == TYPE_FLOAT) return f_val == other.f_val;
        if (type == TYPE_BOOL && other.type == TYPE_BOOL) return b_val == other.b_val;
        if (type == TYPE_STRING && other.type == TYPE_STRING) return s_val == other.s_val;
        if (type == TYPE_NALLA && other.type == TYPE_NALLA) return true;
        if (type == TYPE_MAP && other.type == TYPE_MAP) {
            if (map_data == other.map_data) return true;
            if (!map_data || !other.map_data) {
                size_t sz1 = map_data ? map_data->map_val.size() : 0;
                size_t sz2 = other.map_data ? other.map_data->map_val.size() : 0;
                return sz1 == sz2;
            }
            if (map_data->map_val.size() != other.map_data->map_val.size()) return false;
            for (const auto &pair : map_data->map_val) {
                auto it = other.map_data->map_val.find(pair.first);
                if (it == other.map_data->map_val.end() || it->second != pair.second) {
                    return false;
                }
            }
            return true;
        }
        if (type == TYPE_OPTION && other.type == TYPE_OPTION) {
            if (opt_res_flag != other.opt_res_flag) return false;
            if (!opt_res_flag) return true;
            if (inner_val && other.inner_val) return *inner_val == *other.inner_val;
            return inner_val == other.inner_val;
        }
        if (type == TYPE_RESULT && other.type == TYPE_RESULT) {
            if (opt_res_flag != other.opt_res_flag) return false;
            if (inner_val && other.inner_val) return *inner_val == *other.inner_val;
            return inner_val == other.inner_val;
        }
        if (type == TYPE_LIST && other.type == TYPE_LIST) {
            if (list_data == other.list_data) return true;
            size_t s1 = list_data ? list_data->size() : 0;
            size_t s2 = other.list_data ? other.list_data->size() : 0;
            if (s1 != s2) return false;
            for (size_t i = 0; i < s1; ++i) {
                if ((*list_data)[i] != (*other.list_data)[i]) return false;
            }
            return true;
        }
        if (type == TYPE_BYTES && other.type == TYPE_BYTES) {
            if (bytes_val == other.bytes_val) return true;
            if (!bytes_val || !other.bytes_val) return false;
            return *bytes_val == *other.bytes_val;
        }
        if (type == TYPE_OBJECT && other.type == TYPE_OBJECT) {
            if (sock_val && other.sock_val) return sock_val == other.sock_val;
            if (srv_sock_val && other.srv_sock_val) return srv_sock_val == other.srv_sock_val;
            if (mtx_val && other.mtx_val) return mtx_val == other.mtx_val;
            if (th_val && other.th_val) return th_val == other.th_val;
            return obj_val == other.obj_val;
        }
        if ((type == TYPE_INT || type == TYPE_FLOAT) && (other.type == TYPE_INT || other.type == TYPE_FLOAT)) {
            return as_double() == other.as_double();
        }
        return false;
    }

    bool operator!=(const MemeValue &other) const { return !(*this == other); }

    bool operator<(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) return i_val < other.i_val;
        return as_double() < other.as_double();
    }

    bool operator<=(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) return i_val <= other.i_val;
        return as_double() <= other.as_double();
    }

    bool operator>(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) return i_val > other.i_val;
        return as_double() > other.as_double();
    }

    bool operator>=(const MemeValue &other) const {
        if (type == TYPE_INT && other.type == TYPE_INT) return i_val >= other.i_val;
        return as_double() >= other.as_double();
    }

    // Indexing
    MemeValue &operator[](size_t index) {
        if (type != TYPE_LIST) {
            type = TYPE_LIST;
        }
        ensure_list();
        if (index >= list_data->size()) {
            list_data->resize(index + 1);
        }
        return (*list_data)[index];
    }

    MemeValue &operator[](size_t index) const {
        return const_cast<MemeValue *>(this)->operator[](index);
    }

    MemeValue &operator[](int index) {
        return (*this)[static_cast<long long>(index)];
    }

    MemeValue &operator[](int index) const {
        return (*const_cast<MemeValue *>(this))[static_cast<long long>(index)];
    }

    MemeValue &operator[](unsigned int index) {
        return (*this)[static_cast<long long>(index)];
    }

    MemeValue &operator[](unsigned int index) const {
        return (*const_cast<MemeValue *>(this))[static_cast<long long>(index)];
    }

    MemeValue &operator[](long index) {
        return (*this)[static_cast<long long>(index)];
    }

    MemeValue &operator[](long index) const {
        return (*const_cast<MemeValue *>(this))[static_cast<long long>(index)];
    }

    MemeValue &operator[](long long index) {
        if (type == TYPE_MAP) {
            return (*this)[std::to_string(index)];
        }
        if (type == TYPE_BYTES) {
            int64_t origIdx = index;
            int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
            if (index < 0) index += sz;
            if (index < 0 || static_cast<size_t>(index) >= (bytes_val ? bytes_val->size() : 0)) {
                throw std::runtime_error("Aukaat ke bahar! Index " + std::to_string(origIdx) + 
                                         " maang rahe ho par bytes length sirf " + std::to_string(sz) + " hai!");
            }
            auto slot = alloc_inner_slot();
            slot->type = TYPE_INT;
            slot->i_val = static_cast<int64_t>((*bytes_val)[static_cast<size_t>(index)]);
            slot->ref_buf = bytes_val;
            slot->ref_idx = static_cast<size_t>(index);
            return *slot;
        }
        if (type == TYPE_STRING) {
            int64_t origIdx = index;
            int64_t sz = static_cast<int64_t>(s_val.size());
            if (index < 0) index += sz;
            if (index < 0 || static_cast<size_t>(index) >= s_val.size()) {
                throw std::runtime_error("Aukaat ke bahar! Index " + std::to_string(origIdx) + 
                                         " maang rahe ho par string length sirf " + std::to_string(sz) + " hai!");
            }
            auto slot = alloc_inner_slot();
            slot->type = TYPE_STRING;
            slot->s_val = std::string(1, s_val[static_cast<size_t>(index)]);
            return *slot;
        }
        if (type != TYPE_LIST) {
            type = TYPE_LIST;
        }
        ensure_list();
        int64_t origIdx = index;
        int64_t sz = static_cast<int64_t>(list_data->size());
        if (index < 0) index += sz;
        if (index < 0 || static_cast<size_t>(index) >= list_data->size()) {
            throw std::runtime_error("Aukaat ke bahar! Index " + std::to_string(origIdx) + 
                                     " maang rahe ho par size sirf " + std::to_string(sz) + " hai!");
        }
        return (*list_data)[static_cast<size_t>(index)];
    }

    MemeValue &operator[](long long index) const {
        return const_cast<MemeValue *>(this)->operator[](index);
    }

#if !defined(_WIN32)
    MemeValue &operator[](unsigned long long index) {
        return (*this)[static_cast<long long>(index)];
    }

    const MemeValue &operator[](unsigned long long index) const {
        return (*this)[static_cast<long long>(index)];
    }
#endif

    MemeValue &operator[](const std::string &key);
    MemeValue &operator[](const std::string &key) const;
    MemeValue &operator[](const char *key);
    MemeValue &operator[](const char *key) const;

    MemeValue &operator[](const MemeValue &index) {
        if (type == TYPE_MAP || index.type == TYPE_STRING) {
            return (*this)[index.to_string()];
        }
        return (*this)[index.as_int()];
    }

    MemeValue &operator[](const MemeValue &index) const {
        return const_cast<MemeValue *>(this)->operator[](index);
    }

    // Methods
    void push(const MemeValue &val) const {
        if (type == TYPE_BYTES) {
            ensure_bytes();
            if (val.type == TYPE_BYTES && val.bytes_val) {
                bytes_val->insert(bytes_val->end(), val.bytes_val->begin(), val.bytes_val->end());
            } else if (val.type == TYPE_INT || val.type == TYPE_FLOAT || val.type == TYPE_BOOL) {
                bytes_val->push_back(static_cast<uint8_t>(val.as_int() & 0xFF));
            } else if (val.type == TYPE_STRING) {
                bytes_val->insert(bytes_val->end(), val.s_val.begin(), val.s_val.end());
            }
            return;
        }
        if (type != TYPE_LIST) {
            const_cast<MemeValue *>(this)->type = TYPE_LIST;
        }
        ensure_list();
        list_data->push_back(val);
    }
    void push(int64_t val) const {
        if (type == TYPE_BYTES) {
            ensure_bytes();
            bytes_val->push_back(static_cast<uint8_t>(val & 0xFF));
            return;
        }
        push(MemeValue(val));
    }

    void push_back(const MemeValue &val) const { push(val); }
    void push_back(int64_t val) const { push(val); }
    void jod(const MemeValue &val) const { push(val); }
    void jod(int64_t val) const { push(val); }
    void append(const MemeValue &val) const { push(val); }
    void append(int64_t val) const { push(val); }

    void clear() const {
        if (type == TYPE_BYTES) {
            if (bytes_val) bytes_val->clear();
            return;
        }
        if (type == TYPE_LIST) {
            if (list_data) list_data->clear();
        }
        else if (type == TYPE_MAP) {
            if (map_data) {
                map_data->map_val.clear();
                map_data->map_keys.clear();
            }
        }
    }

    size_t size() const {
        if (type == TYPE_LIST) return list_data ? list_data->size() : 0;
        if (type == TYPE_STRING) return s_val.size();
        if (type == TYPE_MAP) return map_data ? map_data->map_val.size() : 0;
        if (type == TYPE_BYTES) return bytes_val ? bytes_val->size() : 0;
        return 0;
    }

    size_t length() const {
        return size();
    }

    size_t lambai() const {
        return size();
    }

    // Endian Read / Write Methods
#if defined(__GNUC__) || defined(__clang__)
    [[noreturn]] __attribute__((noinline)) static void throwBytesTypeErr(const char *msg) {
        throw std::runtime_error(msg);
    }
    [[noreturn]] __attribute__((noinline)) static void throwBytesOobErr(const char *op, int64_t origOffset, int64_t sz) {
        throw std::runtime_error(std::string("Aukaat ke bahar! ") + op + " offset " + std::to_string(origOffset) +
                                 " out of bounds (length " + std::to_string(sz) + ")");
    }
#else
    [[noreturn]] static inline void throwBytesTypeErr(const char *msg) {
        throw std::runtime_error(msg);
    }
    [[noreturn]] static inline void throwBytesOobErr(const char *op, int64_t origOffset, int64_t sz) {
        throw std::runtime_error(std::string("Aukaat ke bahar! ") + op + " offset " + std::to_string(origOffset) +
                                 " out of bounds (length " + std::to_string(sz) + ")");
    }
#endif

    int64_t read_u8(int64_t offset) const {
        if (__builtin_expect(type != TYPE_BYTES, 0)) throwBytesTypeErr("read_u8 sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (__builtin_expect(offset < 0, 0)) offset += sz;
        if (__builtin_expect(offset < 0 || offset >= sz, 0)) throwBytesOobErr("read_u8", origOffset, sz);
        return static_cast<int64_t>((*bytes_val)[static_cast<size_t>(offset)]);
    }
    int64_t read_u8(const MemeValue &offset) const { return read_u8(offset.as_int()); }

    void write_u8(int64_t offset, int64_t val) const {
        if (__builtin_expect(type != TYPE_BYTES, 0)) throwBytesTypeErr("write_u8 sirf bytes par kaam karta hai!");
        if (__builtin_expect(!bytes_val, 0)) ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (__builtin_expect(offset < 0, 0)) offset += sz;
        if (__builtin_expect(offset < 0 || offset >= sz, 0)) throwBytesOobErr("write_u8", origOffset, sz);
        (*bytes_val)[static_cast<size_t>(offset)] = static_cast<uint8_t>(val & 0xFF);
    }
    void write_u8(const MemeValue &offset, const MemeValue &val) const { write_u8(offset.as_int(), val.as_int()); }
    void write_u8(int64_t offset, const MemeValue &val) const { write_u8(offset, val.as_int()); }
    void write_u8(const MemeValue &offset, int64_t val) const { write_u8(offset.as_int(), val); }

    int64_t read_u16_be(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_u16_be sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 2 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_u16_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint16_t val = (static_cast<uint16_t>((*bytes_val)[idx]) << 8) |
                        static_cast<uint16_t>((*bytes_val)[idx + 1]);
        return static_cast<int64_t>(val);
    }
    int64_t read_u16_be(const MemeValue &offset) const { return read_u16_be(offset.as_int()); }

    int64_t read_u16_le(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_u16_le sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 2 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_u16_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint16_t val = static_cast<uint16_t>((*bytes_val)[idx]) |
                       (static_cast<uint16_t>((*bytes_val)[idx + 1]) << 8);
        return static_cast<int64_t>(val);
    }
    int64_t read_u16_le(const MemeValue &offset) const { return read_u16_le(offset.as_int()); }

    void write_u16_be(int64_t offset, int64_t val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_u16_be sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 2 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_u16_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint32_t u = static_cast<uint32_t>(val);
        (*bytes_val)[idx]     = static_cast<uint8_t>((u >> 8) & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>(u & 0xFF);
    }
    void write_u16_be(const MemeValue &offset, const MemeValue &val) const { write_u16_be(offset.as_int(), val.as_int()); }
    void write_u16_be(int64_t offset, const MemeValue &val) const { write_u16_be(offset, val.as_int()); }
    void write_u16_be(const MemeValue &offset, int64_t val) const { write_u16_be(offset.as_int(), val); }

    void write_u16_le(int64_t offset, int64_t val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_u16_le sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 2 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_u16_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint32_t u = static_cast<uint32_t>(val);
        (*bytes_val)[idx]     = static_cast<uint8_t>(u & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>((u >> 8) & 0xFF);
    }
    void write_u16_le(const MemeValue &offset, const MemeValue &val) const { write_u16_le(offset.as_int(), val.as_int()); }
    void write_u16_le(int64_t offset, const MemeValue &val) const { write_u16_le(offset, val.as_int()); }
    void write_u16_le(const MemeValue &offset, int64_t val) const { write_u16_le(offset.as_int(), val); }

    int64_t read_u32_be(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_u32_be sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 4 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_u32_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint32_t b0 = (*bytes_val)[idx];
        uint32_t b1 = (*bytes_val)[idx + 1];
        uint32_t b2 = (*bytes_val)[idx + 2];
        uint32_t b3 = (*bytes_val)[idx + 3];
        return static_cast<int64_t>((b0 << 24) | (b1 << 16) | (b2 << 8) | b3);
    }
    int64_t read_u32_be(const MemeValue &offset) const { return read_u32_be(offset.as_int()); }

    int64_t read_u32_le(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_u32_le sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 4 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_u32_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint32_t b0 = (*bytes_val)[idx];
        uint32_t b1 = (*bytes_val)[idx + 1];
        uint32_t b2 = (*bytes_val)[idx + 2];
        uint32_t b3 = (*bytes_val)[idx + 3];
        return static_cast<int64_t>(b0 | (b1 << 8) | (b2 << 16) | (b3 << 24));
    }
    int64_t read_u32_le(const MemeValue &offset) const { return read_u32_le(offset.as_int()); }

    void write_u32_be(int64_t offset, int64_t val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_u32_be sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 4 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_u32_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t u = static_cast<uint64_t>(val);
        (*bytes_val)[idx]     = static_cast<uint8_t>((u >> 24) & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>((u >> 16) & 0xFF);
        (*bytes_val)[idx + 2] = static_cast<uint8_t>((u >> 8) & 0xFF);
        (*bytes_val)[idx + 3] = static_cast<uint8_t>(u & 0xFF);
    }
    void write_u32_be(const MemeValue &offset, const MemeValue &val) const { write_u32_be(offset.as_int(), val.as_int()); }
    void write_u32_be(int64_t offset, const MemeValue &val) const { write_u32_be(offset, val.as_int()); }
    void write_u32_be(const MemeValue &offset, int64_t val) const { write_u32_be(offset.as_int(), val); }

    void write_u32_le(int64_t offset, int64_t val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_u32_le sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 4 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_u32_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t u = static_cast<uint64_t>(val);
        (*bytes_val)[idx]     = static_cast<uint8_t>(u & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>((u >> 8) & 0xFF);
        (*bytes_val)[idx + 2] = static_cast<uint8_t>((u >> 16) & 0xFF);
        (*bytes_val)[idx + 3] = static_cast<uint8_t>((u >> 24) & 0xFF);
    }
    void write_u32_le(const MemeValue &offset, const MemeValue &val) const { write_u32_le(offset.as_int(), val.as_int()); }
    void write_u32_le(int64_t offset, const MemeValue &val) const { write_u32_le(offset, val.as_int()); }
    void write_u32_le(const MemeValue &offset, int64_t val) const { write_u32_le(offset.as_int(), val); }

    // FLOAT64 Read/Write
    double read_f64_be(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_f64_be sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 8 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_f64_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t val = (static_cast<uint64_t>((*bytes_val)[idx]) << 56) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 1]) << 48) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 2]) << 40) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 3]) << 32) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 4]) << 24) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 5]) << 16) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 6]) << 8) |
                        static_cast<uint64_t>((*bytes_val)[idx + 7]);
        double d;
        std::memcpy(&d, &val, sizeof(d));
        return d;
    }
    double read_f64_be(const MemeValue &offset) const { return read_f64_be(offset.as_int()); }

    double read_f64_le(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_f64_le sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 8 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_f64_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t val =  static_cast<uint64_t>((*bytes_val)[idx]) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 1]) << 8) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 2]) << 16) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 3]) << 24) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 4]) << 32) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 5]) << 40) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 6]) << 48) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 7]) << 56);
        double d;
        std::memcpy(&d, &val, sizeof(d));
        return d;
    }
    double read_f64_le(const MemeValue &offset) const { return read_f64_le(offset.as_int()); }

    void write_f64_be(int64_t offset, double val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_f64_be sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 8 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_f64_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t bits;
        std::memcpy(&bits, &val, sizeof(bits));
        (*bytes_val)[idx]     = static_cast<uint8_t>((bits >> 56) & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>((bits >> 48) & 0xFF);
        (*bytes_val)[idx + 2] = static_cast<uint8_t>((bits >> 40) & 0xFF);
        (*bytes_val)[idx + 3] = static_cast<uint8_t>((bits >> 32) & 0xFF);
        (*bytes_val)[idx + 4] = static_cast<uint8_t>((bits >> 24) & 0xFF);
        (*bytes_val)[idx + 5] = static_cast<uint8_t>((bits >> 16) & 0xFF);
        (*bytes_val)[idx + 6] = static_cast<uint8_t>((bits >> 8) & 0xFF);
        (*bytes_val)[idx + 7] = static_cast<uint8_t>(bits & 0xFF);
    }
    void write_f64_be(const MemeValue &offset, const MemeValue &val) const { write_f64_be(offset.as_int(), val.as_double()); }
    void write_f64_be(int64_t offset, const MemeValue &val) const { write_f64_be(offset, val.as_double()); }
    void write_f64_be(const MemeValue &offset, double val) const { write_f64_be(offset.as_int(), val); }

    void write_f64_le(int64_t offset, double val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_f64_le sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 8 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_f64_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t bits;
        std::memcpy(&bits, &val, sizeof(bits));
        (*bytes_val)[idx]     = static_cast<uint8_t>(bits & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>((bits >> 8) & 0xFF);
        (*bytes_val)[idx + 2] = static_cast<uint8_t>((bits >> 16) & 0xFF);
        (*bytes_val)[idx + 3] = static_cast<uint8_t>((bits >> 24) & 0xFF);
        (*bytes_val)[idx + 4] = static_cast<uint8_t>((bits >> 32) & 0xFF);
        (*bytes_val)[idx + 5] = static_cast<uint8_t>((bits >> 40) & 0xFF);
        (*bytes_val)[idx + 6] = static_cast<uint8_t>((bits >> 48) & 0xFF);
        (*bytes_val)[idx + 7] = static_cast<uint8_t>((bits >> 56) & 0xFF);
    }
    void write_f64_le(const MemeValue &offset, const MemeValue &val) const { write_f64_le(offset.as_int(), val.as_double()); }
    void write_f64_le(int64_t offset, const MemeValue &val) const { write_f64_le(offset, val.as_double()); }
    void write_f64_le(const MemeValue &offset, double val) const { write_f64_le(offset.as_int(), val); }

    // UINT64 Read/Write
    int64_t read_u64_be(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_u64_be sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 8 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_u64_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t val = (static_cast<uint64_t>((*bytes_val)[idx]) << 56) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 1]) << 48) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 2]) << 40) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 3]) << 32) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 4]) << 24) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 5]) << 16) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 6]) << 8) |
                        static_cast<uint64_t>((*bytes_val)[idx + 7]);
        return static_cast<int64_t>(val);
    }
    int64_t read_u64_be(const MemeValue &offset) const { return read_u64_be(offset.as_int()); }

    int64_t read_u64_le(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_u64_le sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 8 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_u64_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t val =  static_cast<uint64_t>((*bytes_val)[idx]) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 1]) << 8) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 2]) << 16) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 3]) << 24) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 4]) << 32) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 5]) << 40) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 6]) << 48) |
                       (static_cast<uint64_t>((*bytes_val)[idx + 7]) << 56);
        return static_cast<int64_t>(val);
    }
    int64_t read_u64_le(const MemeValue &offset) const { return read_u64_le(offset.as_int()); }

    void write_u64_be(int64_t offset, int64_t val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_u64_be sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 8 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_u64_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t u = static_cast<uint64_t>(val);
        (*bytes_val)[idx]     = static_cast<uint8_t>((u >> 56) & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>((u >> 48) & 0xFF);
        (*bytes_val)[idx + 2] = static_cast<uint8_t>((u >> 40) & 0xFF);
        (*bytes_val)[idx + 3] = static_cast<uint8_t>((u >> 32) & 0xFF);
        (*bytes_val)[idx + 4] = static_cast<uint8_t>((u >> 24) & 0xFF);
        (*bytes_val)[idx + 5] = static_cast<uint8_t>((u >> 16) & 0xFF);
        (*bytes_val)[idx + 6] = static_cast<uint8_t>((u >> 8) & 0xFF);
        (*bytes_val)[idx + 7] = static_cast<uint8_t>(u & 0xFF);
    }
    void write_u64_be(const MemeValue &offset, const MemeValue &val) const { write_u64_be(offset.as_int(), val.as_int()); }
    void write_u64_be(int64_t offset, const MemeValue &val) const { write_u64_be(offset, val.as_int()); }
    void write_u64_be(const MemeValue &offset, int64_t val) const { write_u64_be(offset.as_int(), val); }

    void write_u64_le(int64_t offset, int64_t val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_u64_le sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 8 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_u64_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint64_t u = static_cast<uint64_t>(val);
        (*bytes_val)[idx]     = static_cast<uint8_t>(u & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>((u >> 8) & 0xFF);
        (*bytes_val)[idx + 2] = static_cast<uint8_t>((u >> 16) & 0xFF);
        (*bytes_val)[idx + 3] = static_cast<uint8_t>((u >> 24) & 0xFF);
        (*bytes_val)[idx + 4] = static_cast<uint8_t>((u >> 32) & 0xFF);
        (*bytes_val)[idx + 5] = static_cast<uint8_t>((u >> 40) & 0xFF);
        (*bytes_val)[idx + 6] = static_cast<uint8_t>((u >> 48) & 0xFF);
        (*bytes_val)[idx + 7] = static_cast<uint8_t>((u >> 56) & 0xFF);
    }
    void write_u64_le(const MemeValue &offset, const MemeValue &val) const { write_u64_le(offset.as_int(), val.as_int()); }
    void write_u64_le(int64_t offset, const MemeValue &val) const { write_u64_le(offset, val.as_int()); }
    void write_u64_le(const MemeValue &offset, int64_t val) const { write_u64_le(offset.as_int(), val); }

    // INT32 Signed Read/Write
    int64_t read_i32_be(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_i32_be sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 4 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_i32_be offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint32_t b0 = (*bytes_val)[idx];
        uint32_t b1 = (*bytes_val)[idx + 1];
        uint32_t b2 = (*bytes_val)[idx + 2];
        uint32_t b3 = (*bytes_val)[idx + 3];
        return static_cast<int64_t>(static_cast<int32_t>((b0 << 24) | (b1 << 16) | (b2 << 8) | b3));
    }
    int64_t read_i32_be(const MemeValue &offset) const { return read_i32_be(offset.as_int()); }

    int64_t read_i32_le(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_i32_le sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 4 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_i32_le offset " + std::to_string(origOffset) + 
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint32_t b0 = (*bytes_val)[idx];
        uint32_t b1 = (*bytes_val)[idx + 1];
        uint32_t b2 = (*bytes_val)[idx + 2];
        uint32_t b3 = (*bytes_val)[idx + 3];
        return static_cast<int64_t>(static_cast<int32_t>(b0 | (b1 << 8) | (b2 << 16) | (b3 << 24)));
    }
    int64_t read_i32_le(const MemeValue &offset) const { return read_i32_le(offset.as_int()); }

    void write_i32_be(int64_t offset, int64_t val) const {
        write_u32_be(offset, val);
    }
    void write_i32_be(const MemeValue &offset, const MemeValue &val) const { write_i32_be(offset.as_int(), val.as_int()); }
    void write_i32_be(int64_t offset, const MemeValue &val) const { write_i32_be(offset, val.as_int()); }
    void write_i32_be(const MemeValue &offset, int64_t val) const { write_i32_be(offset.as_int(), val); }

    void write_i32_le(int64_t offset, int64_t val) const {
        write_u32_le(offset, val);
    }
    void write_i32_le(const MemeValue &offset, const MemeValue &val) const { write_i32_le(offset.as_int(), val.as_int()); }
    void write_i32_le(int64_t offset, const MemeValue &val) const { write_i32_le(offset, val.as_int()); }
    void write_i32_le(const MemeValue &offset, int64_t val) const { write_i32_le(offset.as_int(), val); }

    // FLOAT32 Little-Endian Read/Write & Fast Packing Helpers
    float read_f32_le(int64_t offset) const {
        if (type != TYPE_BYTES) throw std::runtime_error("read_f32_le sirf bytes par kaam karta hai!");
        int64_t origOffset = offset;
        int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 4 > sz) {
            throw std::runtime_error("Aukaat ke bahar! read_f32_le offset " + std::to_string(origOffset) +
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        uint32_t bits = static_cast<uint32_t>((*bytes_val)[idx]) |
                       (static_cast<uint32_t>((*bytes_val)[idx + 1]) << 8) |
                       (static_cast<uint32_t>((*bytes_val)[idx + 2]) << 16) |
                       (static_cast<uint32_t>((*bytes_val)[idx + 3]) << 24);
        float f;
        std::memcpy(&f, &bits, sizeof(f));
        return f;
    }
    float read_f32_le(const MemeValue &offset) const { return read_f32_le(offset.as_int()); }

    void write_f32_le(int64_t offset, double val) const {
        if (type != TYPE_BYTES) throw std::runtime_error("write_f32_le sirf bytes par kaam karta hai!");
        ensure_bytes();
        int64_t origOffset = offset;
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (offset < 0) offset += sz;
        if (offset < 0 || offset + 4 > sz) {
            throw std::runtime_error("Aukaat ke bahar! write_f32_le offset " + std::to_string(origOffset) +
                                     " out of bounds (length " + std::to_string(sz) + ")");
        }
        size_t idx = static_cast<size_t>(offset);
        float f = static_cast<float>(val);
        uint32_t bits;
        std::memcpy(&bits, &f, sizeof(bits));
        (*bytes_val)[idx]     = static_cast<uint8_t>(bits & 0xFF);
        (*bytes_val)[idx + 1] = static_cast<uint8_t>((bits >> 8) & 0xFF);
        (*bytes_val)[idx + 2] = static_cast<uint8_t>((bits >> 16) & 0xFF);
        (*bytes_val)[idx + 3] = static_cast<uint8_t>((bits >> 24) & 0xFF);
    }
    void write_f32_le(const MemeValue &offset, const MemeValue &val) const { write_f32_le(offset.as_int(), val.as_double()); }
    void write_f32_le(int64_t offset, const MemeValue &val) const { write_f32_le(offset, val.as_double()); }
    void write_f32_le(const MemeValue &offset, double val) const { write_f32_le(offset.as_int(), val); }

    const MemeValue &push_u16_le(int64_t val) const {
        if (__builtin_expect(type != TYPE_BYTES, 0)) throwBytesTypeErr("push_u16_le sirf bytes par kaam karta hai!");
        if (__builtin_expect(!bytes_val, 0)) ensure_bytes();
        uint16_t u = static_cast<uint16_t>(val);
        uint8_t buf[2] = {static_cast<uint8_t>(u & 0xFF), static_cast<uint8_t>((u >> 8) & 0xFF)};
        bytes_val->insert(bytes_val->end(), buf, buf + 2);
        return *this;
    }
    const MemeValue &push_u16_le(const MemeValue &val) const { return push_u16_le(val.as_int()); }

    const MemeValue &push_u32_le(int64_t val) const {
        if (__builtin_expect(type != TYPE_BYTES, 0)) throwBytesTypeErr("push_u32_le sirf bytes par kaam karta hai!");
        if (__builtin_expect(!bytes_val, 0)) ensure_bytes();
        uint32_t u = static_cast<uint32_t>(val);
        uint8_t buf[4] = {
            static_cast<uint8_t>(u & 0xFF),
            static_cast<uint8_t>((u >> 8) & 0xFF),
            static_cast<uint8_t>((u >> 16) & 0xFF),
            static_cast<uint8_t>((u >> 24) & 0xFF)
        };
        bytes_val->insert(bytes_val->end(), buf, buf + 4);
        return *this;
    }
    const MemeValue &push_u32_le(const MemeValue &val) const { return push_u32_le(val.as_int()); }

    const MemeValue &push_f32_le(double val) const {
        if (__builtin_expect(type != TYPE_BYTES, 0)) throwBytesTypeErr("push_f32_le sirf bytes par kaam karta hai!");
        if (__builtin_expect(!bytes_val, 0)) ensure_bytes();
        float f = static_cast<float>(val);
        uint32_t bits;
        std::memcpy(&bits, &f, sizeof(bits));
        uint8_t buf[4] = {
            static_cast<uint8_t>(bits & 0xFF),
            static_cast<uint8_t>((bits >> 8) & 0xFF),
            static_cast<uint8_t>((bits >> 16) & 0xFF),
            static_cast<uint8_t>((bits >> 24) & 0xFF)
        };
        bytes_val->insert(bytes_val->end(), buf, buf + 4);
        return *this;
    }
    const MemeValue &push_f32_le(const MemeValue &val) const { return push_f32_le(val.as_double()); }

    void reserve(int64_t cap) const {
        if (type != TYPE_BYTES) throw std::runtime_error("reserve sirf bytes par kaam karta hai!");
        if (cap < 0) throw std::runtime_error("reserve: negative capacity allowed nahi hai!");
        ensure_bytes();
        bytes_val->reserve(static_cast<size_t>(cap));
    }
    void reserve(const MemeValue &cap) const { reserve(cap.as_int()); }

    void fill(int64_t byteVal, int64_t start = 0, int64_t end = INT64_MIN) const {
        if (type != TYPE_BYTES) throw std::runtime_error("fill sirf bytes par kaam karta hai!");
        ensure_bytes();
        uint8_t b = static_cast<uint8_t>(byteVal & 0xFF);
        int64_t sz = static_cast<int64_t>(bytes_val->size());
        if (start < 0) start += sz;
        if (start < 0) start = 0;
        if (start > sz) start = sz;
        if (end == INT64_MIN) {
            end = sz;
        } else {
            if (end < 0) end += sz;
            if (end < 0) end = 0;
            if (end > sz) end = sz;
        }
        if (start < end) {
            std::fill(bytes_val->begin() + start, bytes_val->begin() + end, b);
        }
    }
    void fill(const MemeValue &byteVal) const { fill(byteVal.as_int(), 0, INT64_MIN); }
    void fill(const MemeValue &byteVal, const MemeValue &start) const { fill(byteVal.as_int(), start.as_int(), INT64_MIN); }
    void fill(const MemeValue &byteVal, const MemeValue &start, const MemeValue &end) const { fill(byteVal.as_int(), start.as_int(), end.as_int()); }
    void fill(int64_t byteVal, const MemeValue &start) const { fill(byteVal, start.as_int(), INT64_MIN); }
    void fill(int64_t byteVal, const MemeValue &start, const MemeValue &end) const { fill(byteVal, start.as_int(), end.as_int()); }

    // Hex conversions
    MemeValue to_hex() const {
        if (type != TYPE_BYTES || !bytes_val || bytes_val->empty()) return MemeValue("");
        std::string out;
        out.reserve(bytes_val->size() * 2);
        static const char hexChars[] = "0123456789abcdef";
        for (uint8_t b : *bytes_val) {
            out.push_back(hexChars[(b >> 4) & 0x0F]);
            out.push_back(hexChars[b & 0x0F]);
        }
        return MemeValue(out);
    }
    MemeValue hex() const { return to_hex(); }

    static MemeValue from_hex(const std::string &hexStr) {
        std::vector<uint8_t> data;
        std::string clean;
        for (char c : hexStr) {
            if (std::isxdigit(static_cast<unsigned char>(c))) clean += c;
        }
        if (clean.size() % 2 != 0) clean = "0" + clean;
        data.reserve(clean.size() / 2);
        for (size_t i = 0; i < clean.size(); i += 2) {
            std::string byteStr = clean.substr(i, 2);
            uint8_t byteVal = static_cast<uint8_t>(std::strtoul(byteStr.c_str(), nullptr, 16));
            data.push_back(byteVal);
        }
        return MemeValue(std::move(data));
    }
    static MemeValue from_hex(const MemeValue &hexVal) {
        return from_hex(hexVal.to_string());
    }

    // Map methods
    bool has(int64_t target) const {
        if (type == TYPE_BYTES) {
            if (!bytes_val) return false;
            uint8_t tb = static_cast<uint8_t>(target & 0xFF);
            for (uint8_t b : *bytes_val) {
                if (b == tb) return true;
            }
            return false;
        }
        if (type == TYPE_MAP) {
            return map_data && map_data->map_val.find(std::to_string(target)) != map_data->map_val.end();
        }
        return false;
    }
    bool has(const std::string &key) const {
        if (type == TYPE_MAP) {
            return map_data && map_data->map_val.find(key) != map_data->map_val.end();
        }
        if (type == TYPE_STRING) {
            return s_val.find(key) != std::string::npos;
        }
        return false;
    }
    bool has(const MemeValue &key) const {
        if (type == TYPE_BYTES) return has(key.as_int());
        return has(key.to_string());
    }
    bool has(const char *key) const {
        if (!key) return false;
        if (type == TYPE_MAP) {
            return map_data && map_data->map_val.find(key) != map_data->map_val.end();
        }
        if (type == TYPE_STRING) {
            return s_val.find(key) != std::string::npos;
        }
        return false;
    }
    bool hai_kya(const std::string &key) const { return has(key); }
    bool hai_kya(const MemeValue &key) const { return has(key); }
    bool contains(const std::string &key) const { return has(key); }
    bool contains(const MemeValue &key) const { return has(key); }

    MemeValue keys() const {
        std::vector<MemeValue> res;
        if (type == TYPE_MAP && map_data) {
            res.reserve(map_data->map_keys.size());
            for (const auto &k : map_data->map_keys) {
                res.push_back(MemeValue(k));
            }
        }
        return MemeValue(res);
    }
    MemeValue chaabi() const { return keys(); }

    MemeValue values() const {
        std::vector<MemeValue> res;
        if (type == TYPE_MAP && map_data) {
            res.reserve(map_data->map_keys.size());
            for (const auto &k : map_data->map_keys) {
                auto it = map_data->map_val.find(k);
                if (it != map_data->map_val.end()) {
                    res.push_back(it->second);
                }
            }
        }
        return MemeValue(res);
    }
    MemeValue maal() const { return values(); }

    bool remove(const std::string &key) {
        if (type != TYPE_MAP || !map_data) return false;
        auto it = map_data->map_val.find(key);
        if (it == map_data->map_val.end()) return false;
        map_data->map_val.erase(it);
        for (auto kit = map_data->map_keys.begin(); kit != map_data->map_keys.end(); ++kit) {
            if (*kit == key) {
                map_data->map_keys.erase(kit);
                break;
            }
        }
        return true;
    }
    bool remove(const char *key) {
        if (!key || type != TYPE_MAP || !map_data) return false;
        auto it = map_data->map_val.find(key);
        if (it == map_data->map_val.end()) return false;
        map_data->map_val.erase(it);
        for (auto kit = map_data->map_keys.begin(); kit != map_data->map_keys.end(); ++kit) {
            if (*kit == key) {
                map_data->map_keys.erase(kit);
                break;
            }
        }
        return true;
    }
    bool remove(const MemeValue &key) { return remove(key.to_string()); }
    bool hata(const std::string &key) { return remove(key); }
    bool hata(const char *key) { return remove(key); }
    bool hata(const MemeValue &key) { return remove(key); }

    MemeValue get(const std::string &key, const MemeValue &def = MemeValue()) const {
        if (type != TYPE_MAP || !map_data) return def;
        auto it = map_data->map_val.find(key);
        if (it != map_data->map_val.end()) return it->second;
        return def;
    }
    MemeValue get(const char *key, const MemeValue &def = MemeValue()) const {
        if (!key || type != TYPE_MAP || !map_data) return def;
        auto it = map_data->map_val.find(key);
        if (it != map_data->map_val.end()) return it->second;
        return def;
    }
    MemeValue get(const MemeValue &key, const MemeValue &def = MemeValue()) const {
        return get(key.to_string(), def);
    }
    MemeValue la(const std::string &key, const MemeValue &def = MemeValue()) const {
        return get(key, def);
    }
    MemeValue la(const char *key, const MemeValue &def = MemeValue()) const {
        return get(key, def);
    }
    MemeValue la(const MemeValue &key, const MemeValue &def = MemeValue()) const {
        return get(key, def);
    }

    // String utility methods
    MemeValue charAt(int64_t i) const {
        if (type != TYPE_STRING) return MemeValue("");
        int64_t sz = static_cast<int64_t>(s_val.size());
        if (i < 0) i += sz;
        if (i < 0 || i >= sz) {
            throw std::runtime_error("Aukaat ke bahar! Index " + std::to_string(i) + " string ki lambai se bahar hai!");
        }
        return MemeValue(std::string(1, s_val[static_cast<size_t>(i)]));
    }
    MemeValue charAt(const MemeValue &idx) const { return charAt(idx.as_int()); }
    MemeValue akshar(int64_t i) const { return charAt(i); }
    MemeValue akshar(const MemeValue &idx) const { return charAt(idx.as_int()); }

    MemeValue chars() const {
        std::vector<MemeValue> res;
        if (type == TYPE_STRING) {
            res.reserve(s_val.size());
            for (char ch : s_val) {
                res.push_back(MemeValue(std::string(1, ch)));
            }
        }
        return MemeValue(res);
    }
    MemeValue akshar_list() const { return chars(); }

    MemeValue slice(int64_t start, int64_t end = INT64_MIN) const {
        if (type == TYPE_BYTES) {
            int64_t sz = bytes_val ? static_cast<int64_t>(bytes_val->size()) : 0;
            if (start < 0) start += sz;
            if (start < 0) start = 0;
            if (start > sz) start = sz;

            if (end == INT64_MIN) {
                end = sz;
            } else {
                if (end < 0) end += sz;
                if (end < 0) end = 0;
                if (end > sz) end = sz;
            }

            std::vector<uint8_t> out;
            if (start < end && bytes_val) {
                out.assign(bytes_val->begin() + start, bytes_val->begin() + end);
            }
            return MemeValue(std::move(out));
        }
        if (type != TYPE_STRING) return MemeValue("");
        int64_t sz = static_cast<int64_t>(s_val.size());
        if (start < 0) start += sz;
        if (start < 0) start = 0;
        if (start > sz) start = sz;

        if (end == INT64_MIN) {
            end = sz;
        } else {
            if (end < 0) end += sz;
            if (end < 0) end = 0;
            if (end > sz) end = sz;
        }

        if (start >= end) return MemeValue("");
        return MemeValue(s_val.substr(static_cast<size_t>(start), static_cast<size_t>(end - start)));
    }
    MemeValue slice(const MemeValue &start) const { return slice(start.as_int()); }
    MemeValue slice(const MemeValue &start, const MemeValue &end) const { return slice(start.as_int(), end.as_int()); }
    MemeValue kaat(int64_t start, int64_t end = INT64_MIN) const { return slice(start, end); }
    MemeValue kaat(const MemeValue &start) const { return slice(start); }
    MemeValue kaat(const MemeValue &start, const MemeValue &end) const { return slice(start, end); }
    MemeValue substring(int64_t start, int64_t end = INT64_MIN) const { return slice(start, end); }
    MemeValue substring(const MemeValue &start, const MemeValue &end) const { return slice(start, end); }

    bool starts_with(const std::string &prefix) const {
        if (type != TYPE_STRING) return false;
        return s_val.rfind(prefix, 0) == 0;
    }
    bool starts_with(const MemeValue &prefix) const { return starts_with(prefix.to_string()); }
    bool startsWith(const std::string &prefix) const { return starts_with(prefix); }
    bool startsWith(const MemeValue &prefix) const { return starts_with(prefix.to_string()); }
    bool shuru_hota(const std::string &prefix) const { return starts_with(prefix); }
    bool shuru_hota(const MemeValue &prefix) const { return starts_with(prefix.to_string()); }

    bool ends_with(const std::string &suffix) const {
        if (type != TYPE_STRING) return false;
        if (suffix.size() > s_val.size()) return false;
        return s_val.compare(s_val.size() - suffix.size(), suffix.size(), suffix) == 0;
    }
    bool ends_with(const MemeValue &suffix) const { return ends_with(suffix.to_string()); }
    bool endsWith(const std::string &suffix) const { return ends_with(suffix); }
    bool endsWith(const MemeValue &suffix) const { return ends_with(suffix.to_string()); }
    bool khatam_hota(const std::string &suffix) const { return ends_with(suffix); }
    bool khatam_hota(const MemeValue &suffix) const { return ends_with(suffix.to_string()); }

    int64_t find(const std::string &sub) const {
        if (type != TYPE_STRING) return -1LL;
        size_t pos = s_val.find(sub);
        return pos == std::string::npos ? -1LL : static_cast<int64_t>(pos);
    }
    int64_t find(const MemeValue &sub) const { return find(sub.to_string()); }
    int64_t dhund(const std::string &sub) const { return find(sub); }
    int64_t dhund(const MemeValue &sub) const { return find(sub.to_string()); }
    int64_t indexOf(const std::string &sub) const { return find(sub); }
    int64_t indexOf(const MemeValue &sub) const { return find(sub.to_string()); }
    int64_t kahan(const std::string &sub) const { return find(sub); }
    int64_t kahan(const MemeValue &sub) const { return find(sub.to_string()); }

    MemeValue split(const std::string &sep) const {
        std::vector<MemeValue> res;
        if (type != TYPE_STRING) return MemeValue(res);
        if (sep.empty()) {
            for (char ch : s_val) {
                res.push_back(MemeValue(std::string(1, ch)));
            }
        } else {
            size_t start = 0;
            size_t pos = 0;
            while ((pos = s_val.find(sep, start)) != std::string::npos) {
                res.push_back(MemeValue(s_val.substr(start, pos - start)));
                start = pos + sep.length();
            }
            res.push_back(MemeValue(s_val.substr(start)));
        }
        return MemeValue(res);
    }
    MemeValue split(const MemeValue &sep) const { return split(sep.to_string()); }
    MemeValue tod(const std::string &sep) const { return split(sep); }
    MemeValue tod(const MemeValue &sep) const { return split(sep.to_string()); }

    MemeValue replace(const std::string &old_str, const std::string &new_str) const {
        if (type != TYPE_STRING) return *this;
        if (old_str.empty()) return *this;
        std::string res = s_val;
        size_t pos = 0;
        while ((pos = res.find(old_str, pos)) != std::string::npos) {
            res.replace(pos, old_str.length(), new_str);
            pos += new_str.length();
        }
        return MemeValue(res);
    }
    MemeValue replace(const MemeValue &o, const MemeValue &n) const {
        return replace(o.to_string(), n.to_string());
    }
    MemeValue badal(const std::string &o, const std::string &n) const { return replace(o, n); }
    MemeValue badal(const MemeValue &o, const MemeValue &n) const { return replace(o, n); }

    MemeValue trim() const {
        if (type != TYPE_STRING) return *this;
        size_t first = s_val.find_first_not_of(" \t\r\n");
        if (first == std::string::npos) return MemeValue("");
        size_t last = s_val.find_last_not_of(" \t\r\n");
        return MemeValue(s_val.substr(first, last - first + 1));
    }
    MemeValue saaf() const {
        if (type == TYPE_BYTES) {
            clear();
            return *this;
        }
        return trim();
    }
    MemeValue strip() const { return trim(); }

    MemeValue to_upper() const {
        if (type != TYPE_STRING) return *this;
        std::string res = s_val;
        for (char &c : res) c = std::toupper(static_cast<unsigned char>(c));
        return MemeValue(res);
    }
    MemeValue upper() const { return to_upper(); }
    MemeValue chilla() const { return to_upper(); }

    MemeValue to_lower() const {
        if (type != TYPE_STRING) return *this;
        std::string res = s_val;
        for (char &c : res) c = std::tolower(static_cast<unsigned char>(c));
        return MemeValue(res);
    }
    MemeValue lower() const { return to_lower(); }
    MemeValue dheere_bol() const { return to_lower(); }

    int64_t to_int() const {
        if (type == TYPE_INT) return i_val;
        if (type == TYPE_FLOAT) return static_cast<int64_t>(f_val);
        if (type == TYPE_BOOL) return b_val ? 1 : 0;
        if (type == TYPE_STRING) {
            try { return std::stoll(s_val); } catch (...) { return 0LL; }
        }
        return 0LL;
    }
    int64_t toInt() const { return to_int(); }

    double to_float() const {
        if (type == TYPE_FLOAT) return f_val;
        if (type == TYPE_INT) return static_cast<double>(i_val);
        if (type == TYPE_BOOL) return b_val ? 1.0 : 0.0;
        if (type == TYPE_STRING) {
            try { return std::stod(s_val); } catch (...) { return 0.0; }
        }
        return 0.0;
    }
    double toFloat() const { return to_float(); }

    MemeValue pad_left(int64_t target_len, const std::string &pad_char = " ") const {
        std::string s = to_string();
        if (static_cast<int64_t>(s.size()) >= target_len) return MemeValue(s);
        std::string p = pad_char.empty() ? " " : pad_char;
        std::string res;
        while (static_cast<int64_t>(res.size() + s.size()) < target_len) {
            res += p;
        }
        if (static_cast<int64_t>(res.size() + s.size()) > target_len) {
            res = res.substr(0, target_len - s.size());
        }
        res += s;
        return MemeValue(res);
    }
    MemeValue pad_left(const MemeValue &len) const { return pad_left(len.to_int()); }
    MemeValue pad_left(const MemeValue &len, const MemeValue &pad) const { return pad_left(len.to_int(), pad.to_string()); }

    MemeValue pad_right(int64_t target_len, const std::string &pad_char = " ") const {
        std::string s = to_string();
        if (static_cast<int64_t>(s.size()) >= target_len) return MemeValue(s);
        std::string p = pad_char.empty() ? " " : pad_char;
        std::string res = s;
        while (static_cast<int64_t>(res.size()) < target_len) {
            res += p;
        }
        if (static_cast<int64_t>(res.size()) > target_len) {
            res = res.substr(0, target_len);
        }
        return MemeValue(res);
    }
    MemeValue pad_right(const MemeValue &len) const { return pad_right(len.to_int()); }
    MemeValue pad_right(const MemeValue &len, const MemeValue &pad) const { return pad_right(len.to_int(), pad.to_string()); }

    // Option / Result methods
    bool is_some() const { return type == TYPE_OPTION && opt_res_flag; }
    bool is_none() const { return type == TYPE_OPTION && !opt_res_flag; }
    bool isSome() const { return is_some(); }
    bool isNone() const { return is_none(); }

    bool is_ok() const { return type == TYPE_RESULT && opt_res_flag; }
    bool is_err() const { return type == TYPE_RESULT && !opt_res_flag; }
    bool isOk() const { return is_ok(); }
    bool isErr() const { return is_err(); }
    bool sahi_hai() const { return is_ok() || is_some(); }
    bool galat_hai() const { return is_err() || is_none(); }

    MemeValue unwrap() const {
        if (type == TYPE_OPTION) {
            if (!opt_res_flag || !inner_val) throw std::runtime_error("Option is None!");
            return *inner_val;
        }
        if (type == TYPE_RESULT) {
            if (!opt_res_flag || !inner_val) {
                throw std::runtime_error("Result is Err: " + (inner_val ? inner_val->to_string() : ""));
            }
            return *inner_val;
        }
        return *this;
    }
    MemeValue khol() const {
        if (type == TYPE_OBJECT && mtx_val) {
            unlock();
            return MemeValue();
        }
        return unwrap();
    }

    MemeValue unwrap_err() const {
        if (type == TYPE_RESULT) {
            if (opt_res_flag) throw std::runtime_error("Result is Ok!");
            return inner_val ? *inner_val : MemeValue();
        }
        throw std::runtime_error("Not a Result type!");
    }
    MemeValue khol_galat() const { return unwrap_err(); }

    MemeValue unwrap_or(const MemeValue &def) const {
        if (type == TYPE_OPTION) {
            return (opt_res_flag && inner_val) ? *inner_val : def;
        }
        if (type == TYPE_RESULT) {
            return (opt_res_flag && inner_val) ? *inner_val : def;
        }
        return *this;
    }
    MemeValue khol_ya_fir(const MemeValue &def) const { return unwrap_or(def); }
};

inline std::string &MemeStringList::operator[](size_t idx) {
    if (idx >= this->size()) {
        thread_local std::string empty;
        empty.clear();
        return empty;
    }
    return std::vector<std::string>::operator[](idx);
}

inline const std::string &MemeStringList::operator[](size_t idx) const {
    if (idx >= this->size()) {
        static const std::string empty = "";
        return empty;
    }
    return std::vector<std::string>::operator[](idx);
}

inline std::string &MemeStringList::operator[](long long idx) {
    int64_t sz = static_cast<int64_t>(this->size());
    if (idx < 0) idx += sz;
    if (idx < 0 || static_cast<size_t>(idx) >= this->size()) {
        thread_local std::string empty;
        empty.clear();
        return empty;
    }
    return std::vector<std::string>::operator[](static_cast<size_t>(idx));
}

inline const std::string &MemeStringList::operator[](long long idx) const {
    int64_t sz = static_cast<int64_t>(this->size());
    if (idx < 0) idx += sz;
    if (idx < 0 || static_cast<size_t>(idx) >= this->size()) {
        static const std::string empty = "";
        return empty;
    }
    return std::vector<std::string>::operator[](static_cast<size_t>(idx));
}

inline std::string &MemeStringList::operator[](int idx) {
    return (*this)[static_cast<long long>(idx)];
}

inline const std::string &MemeStringList::operator[](int idx) const {
    return (*this)[static_cast<long long>(idx)];
}

inline std::string &MemeStringList::operator[](long idx) {
    return (*this)[static_cast<long long>(idx)];
}

inline const std::string &MemeStringList::operator[](long idx) const {
    return (*this)[static_cast<long long>(idx)];
}

#if !defined(_WIN32)
inline std::string &MemeStringList::operator[](unsigned long long idx) {
    if (idx >= this->size()) {
        thread_local std::string empty;
        empty.clear();
        return empty;
    }
    return std::vector<std::string>::operator[](static_cast<size_t>(idx));
}

inline const std::string &MemeStringList::operator[](unsigned long long idx) const {
    if (idx >= this->size()) {
        static const std::string empty = "";
        return empty;
    }
    return std::vector<std::string>::operator[](static_cast<size_t>(idx));
}
#endif

inline std::string &MemeStringList::operator[](const MemeValue &idx) {
    return (*this)[idx.as_int()];
}

inline const std::string &MemeStringList::operator[](const MemeValue &idx) const {
    return (*this)[idx.as_int()];
}

inline std::string &MemeStringList::operator[](MemeValue &idx) {
    return (*this)[idx.as_int()];
}

inline const std::string &MemeStringList::operator[](MemeValue &idx) const {
    return (*this)[idx.as_int()];
}
inline MemeReturnSignal::MemeReturnSignal(const MemeValue &v)
    : value(std::make_shared<MemeValue>(v)) {}

inline MemeValue Some(const MemeValue &v) {
    MemeValue val;
    val.type = MemeValue::TYPE_OPTION;
    val.opt_res_flag = true;
    val.inner_val = std::make_shared<MemeValue>(v);
    return val;
}
inline MemeValue Kuch(const MemeValue &v) { return Some(v); }

inline MemeValue Ok(const MemeValue &v) {
    MemeValue val;
    val.type = MemeValue::TYPE_RESULT;
    val.opt_res_flag = true;
    val.inner_val = std::make_shared<MemeValue>(v);
    return val;
}
inline MemeValue Sahi(const MemeValue &v) { return Ok(v); }

inline MemeValue Err(const MemeValue &v) {
    MemeValue val;
    val.type = MemeValue::TYPE_RESULT;
    val.opt_res_flag = false;
    val.inner_val = std::make_shared<MemeValue>(v);
    return val;
}
inline MemeValue Galat(const MemeValue &v) { return Err(v); }

struct NoneVal : public MemeValue {
    NoneVal() {
        type = TYPE_OPTION;
        opt_res_flag = false;
        inner_val = nullptr;
    }
    MemeValue operator()() const {
        return *this;
    }
};
inline const NoneVal None;
inline const NoneVal Khali;

inline MemeValue make_map(std::initializer_list<std::pair<std::string, MemeValue>> entries = {}) {
    return MemeValue(entries);
}
inline MemeValue make_map(const std::vector<std::pair<std::string, MemeValue>> &entries) {
    auto mdata = std::make_shared<MemeMapData>();
    for (const auto &p : entries) {
        if (mdata->map_val.find(p.first) == mdata->map_val.end()) {
            mdata->map_keys.push_back(p.first);
        }
        mdata->map_val[p.first] = p.second;
    }
    MemeValue res;
    res.type = MemeValue::TYPE_MAP;
    res.map_data = mdata;
    return res;
}

// Standalone String Utilities
inline std::string meme_charAt(const std::string &str, int64_t i) {
    int64_t sz = static_cast<int64_t>(str.size());
    if (i < 0) i += sz;
    if (i < 0 || i >= sz) {
        throw std::runtime_error("Aukaat ke bahar! Index " + std::to_string(i) + " string ki lambai se bahar hai!");
    }
    return std::string(1, str[static_cast<size_t>(i)]);
}
inline MemeValue meme_charAt(const MemeValue &val, int64_t i) { return val.charAt(i); }

inline std::vector<std::string> meme_chars(const std::string &str) {
    std::vector<std::string> res;
    res.reserve(str.size());
    for (char ch : str) {
        res.push_back(std::string(1, ch));
    }
    return res;
}
inline MemeValue meme_chars(const MemeValue &val) { return val.chars(); }

inline std::string meme_slice(const std::string &str, int64_t start, int64_t end = INT64_MIN) {
    int64_t sz = static_cast<int64_t>(str.size());
    if (start < 0) start += sz;
    if (start < 0) start = 0;
    if (start > sz) start = sz;

    if (end == INT64_MIN) {
        end = sz;
    } else {
        if (end < 0) end += sz;
        if (end < 0) end = 0;
        if (end > sz) end = sz;
    }

    if (start >= end) return "";
    return str.substr(static_cast<size_t>(start), static_cast<size_t>(end - start));
}
inline MemeValue meme_slice(const MemeValue &val, int64_t start, int64_t end = INT64_MIN) { return val.slice(start, end); }

inline bool meme_starts_with(const std::string &str, const std::string &prefix) {
    return str.rfind(prefix, 0) == 0;
}
inline bool meme_starts_with(const MemeValue &val, const std::string &prefix) { return val.starts_with(prefix); }

inline bool meme_ends_with(const std::string &str, const std::string &suffix) {
    if (suffix.size() > str.size()) return false;
    return str.compare(str.size() - suffix.size(), suffix.size(), suffix) == 0;
}
inline bool meme_ends_with(const MemeValue &val, const std::string &suffix) { return val.ends_with(suffix); }

inline int64_t meme_find(const std::string &str, const std::string &sub) {
    size_t pos = str.find(sub);
    return pos == std::string::npos ? -1LL : static_cast<int64_t>(pos);
}
inline int64_t meme_find(const MemeValue &val, const std::string &sub) { return val.find(sub); }

inline size_t meme_length(const std::string &str) { return str.size(); }
inline size_t meme_length(const MemeValue &val) { return val.length(); }
template <typename T>
inline size_t meme_length(const std::vector<T> &v) { return v.size(); }

inline std::string akshar_bana(int64_t code) {
    return std::string(1, static_cast<char>(code & 0xFF));
}
inline std::string akshar_bana(const MemeValue &code) {
    return akshar_bana(code.as_int());
}
inline std::string chr(int64_t code) { return akshar_bana(code); }
inline std::string chr(const MemeValue &code) { return akshar_bana(code); }
inline int64_t code_de(const std::string &s) {
    return s.empty() ? 0 : static_cast<unsigned char>(s[0]);
}
inline int64_t code_de(const MemeValue &v) { return code_de(v.to_string()); }
inline int64_t ord(const std::string &s) { return code_de(s); }
inline int64_t ord(const MemeValue &v) { return code_de(v); }

inline std::string meme_trim(const std::string &str) {
    size_t first = str.find_first_not_of(" \t\r\n");
    if (first == std::string::npos) return "";
    size_t last = str.find_last_not_of(" \t\r\n");
    return str.substr(first, last - first + 1);
}
inline MemeValue meme_trim(const MemeValue &val) { return val.trim(); }

inline std::ostream &operator<<(std::ostream &os, const MemeValue &v) {
    os << v.to_string();
    return os;
}

template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator+(IntT a, const MemeValue &b) { return MemeValue(a) + b; }
inline MemeValue operator+(double a, const MemeValue &b) { return MemeValue(a) + b; }
inline std::string operator+(const std::string &a, const MemeValue &b) { return a + b.to_string(); }
inline std::string operator+(const MemeValue &a, const std::string &b) { return a.to_string() + b; }
inline std::string operator+(const char *a, const MemeValue &b) { return std::string(a ? a : "") + b.to_string(); }
inline std::string operator+(const MemeValue &a, const char *b) { return a.to_string() + std::string(b ? b : ""); }

template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool> && !std::is_same_v<IntT, char>, int> = 0>
inline std::string operator+(const std::string &a, IntT b) { return a + std::to_string(static_cast<int64_t>(b)); }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool> && !std::is_same_v<IntT, char>, int> = 0>
inline std::string operator+(IntT a, const std::string &b) { return std::to_string(static_cast<int64_t>(a)) + b; }
inline std::string operator+(const std::string &a, double b) { return a + std::to_string(b); }
inline std::string operator+(double a, const std::string &b) { return std::to_string(a) + b; }
inline std::string operator+(const std::string &a, bool b) { return a + (b ? "sahi" : "galat"); }
inline std::string operator+(bool a, const std::string &b) { return (a ? "sahi" : "galat") + b; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator-(IntT a, const MemeValue &b) { return MemeValue(a) - b; }
inline MemeValue operator-(double a, const MemeValue &b) { return MemeValue(a) - b; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator*(IntT a, const MemeValue &b) { return MemeValue(a) * b; }
inline MemeValue operator*(double a, const MemeValue &b) { return MemeValue(a) * b; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator/(IntT a, const MemeValue &b) { return MemeValue(a) / b; }
inline MemeValue operator/(double a, const MemeValue &b) { return MemeValue(a) / b; }

template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline bool operator==(IntT a, const MemeValue &b) { return b == a; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline bool operator!=(IntT a, const MemeValue &b) { return b != a; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline bool operator<(IntT a, const MemeValue &b) { return b > a; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline bool operator<=(IntT a, const MemeValue &b) { return b >= a; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline bool operator>(IntT a, const MemeValue &b) { return b < a; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline bool operator>=(IntT a, const MemeValue &b) { return b <= a; }

inline bool operator==(double a, const MemeValue &b) { return b == a; }
inline bool operator!=(double a, const MemeValue &b) { return b != a; }
inline bool operator<(double a, const MemeValue &b) { return b > a; }
inline bool operator<=(double a, const MemeValue &b) { return b >= a; }
inline bool operator>(double a, const MemeValue &b) { return b < a; }
inline bool operator>=(double a, const MemeValue &b) { return b <= a; }
inline bool operator==(const std::string &a, const MemeValue &b) { return b == a; }
inline bool operator!=(const std::string &a, const MemeValue &b) { return b != a; }
inline bool operator==(const char *a, const MemeValue &b) { return b == a; }
inline bool operator!=(const char *a, const MemeValue &b) { return b != a; }

// Global truthiness helper
template <typename T>
inline bool is_truthy(const T &val) {
    if constexpr (std::is_same_v<T, MemeValue>) {
        return val.is_truthy();
    } else if constexpr (std::is_same_v<T, bool>) {
        return val;
    } else if constexpr (std::is_pointer_v<T>) {
        return val != nullptr;
    } else if constexpr (std::is_arithmetic_v<T>) {
        return val != 0;
    } else {
        return static_cast<bool>(val);
    }
}

template <typename Target, typename Source>
inline Target meme_cast(Source &&src) {
    if constexpr (std::is_same_v<std::decay_t<Target>, std::decay_t<Source>>) {
        return std::forward<Source>(src);
    } else if constexpr (std::is_same_v<std::decay_t<Target>, std::string> && std::is_same_v<std::decay_t<Source>, MemeValue>) {
        return src.to_string();
    } else if constexpr (std::is_integral_v<Target> && std::is_same_v<std::decay_t<Source>, MemeValue>) {
        return static_cast<Target>(src.as_int());
    } else if constexpr (std::is_floating_point_v<Target> && std::is_same_v<std::decay_t<Source>, MemeValue>) {
        return static_cast<Target>(src.as_double());
    } else {
        return static_cast<Target>(std::forward<Source>(src));
    }
}

template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator&(IntT a, const MemeValue &b) { return MemeValue(static_cast<int64_t>(a)) & b; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator|(IntT a, const MemeValue &b) { return MemeValue(static_cast<int64_t>(a)) | b; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator^(IntT a, const MemeValue &b) { return MemeValue(static_cast<int64_t>(a)) ^ b; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator<<(IntT a, const MemeValue &b) { return MemeValue(static_cast<int64_t>(a)) << b; }
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue operator>>(IntT a, const MemeValue &b) { return MemeValue(static_cast<int64_t>(a)) >> b; }

template <typename T, typename U>
inline T &meme_assign(T &lhs, U &&rhs) {
    if constexpr (std::is_same_v<T, std::string> && std::is_same_v<std::decay_t<U>, MemeValue>) {
        lhs = rhs.to_string();
        return lhs;
    } else if constexpr (std::is_integral_v<T> && std::is_same_v<std::decay_t<U>, MemeValue>) {
        lhs = static_cast<T>(rhs.as_int());
        return lhs;
    } else if constexpr (std::is_floating_point_v<T> && std::is_same_v<std::decay_t<U>, MemeValue>) {
        lhs = static_cast<T>(rhs.as_double());
        return lhs;
    } else if constexpr (std::is_arithmetic_v<T> && std::is_arithmetic_v<std::decay_t<U>>) {
        lhs = static_cast<T>(rhs);
        return lhs;
    } else {
        lhs = std::forward<U>(rhs);
        return lhs;
    }
}

template <typename T>
inline int64_t meme_to_bitwise_int(const T &val, const char *opName) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        return val.as_bitwise_int(opName);
    } else if constexpr (std::is_same_v<std::decay_t<T>, bool>) {
        return val ? 1 : 0;
    } else if constexpr (std::is_integral_v<std::decay_t<T>> && !std::is_same_v<std::decay_t<T>, char>) {
        return static_cast<int64_t>(val);
    } else {
        throw std::runtime_error(std::string("Bitwise '") + opName + "' sirf integer numbers par chal sakta hai!");
    }
}

template <typename T>
inline auto meme_bit_not(const T &a) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        return MemeValue(~a.as_bitwise_int("~"));
    } else if constexpr (std::is_same_v<std::decay_t<T>, uint8_t>) {
        return static_cast<uint8_t>(~a);
    } else if constexpr (std::is_same_v<std::decay_t<T>, int32_t>) {
        return static_cast<int32_t>(~a);
    } else if constexpr (std::is_integral_v<std::decay_t<T>> && !std::is_same_v<std::decay_t<T>, bool> && !std::is_same_v<std::decay_t<T>, char>) {
        return static_cast<int64_t>(~static_cast<int64_t>(a));
    } else if constexpr (requires { a->__bnot__(); }) {
        return a->__bnot__();
    } else {
        throw std::runtime_error("Bitwise '~' sirf integer numbers par chal sakta hai!");
    }
}

template <typename A, typename B>
inline auto meme_add(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
        return static_cast<uint8_t>(a + b);
    } else {
        return (a + b);
    }
}
template <typename A, typename B>
inline auto meme_sub(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
        return static_cast<uint8_t>(a - b);
    } else {
        return (a - b);
    }
}
template <typename A, typename B>
inline auto meme_mul(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
        return static_cast<uint8_t>(a * b);
    } else {
        return (a * b);
    }
}
template <typename A, typename B>
inline auto meme_div(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
        return static_cast<uint8_t>(a / b);
    } else {
        return (a / b);
    }
}
template <typename A, typename B>
inline auto meme_mod(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
        return static_cast<uint8_t>(a % b);
    } else {
        return (a % b);
    }
}

template <typename A, typename B>
inline auto meme_bit_and(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (requires { a->__band__(b); }) {
        return a->__band__(b);
    } else if constexpr (std::is_same_v<DA, MemeValue> || std::is_same_v<DB, MemeValue>) {
        return MemeValue(meme_to_bitwise_int(a, "&") & meme_to_bitwise_int(b, "&"));
    } else if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
        return static_cast<uint8_t>(a & b);
    } else if constexpr ((std::is_same_v<DA, uint8_t> || std::is_same_v<DA, int32_t>) &&
                         (std::is_same_v<DB, uint8_t> || std::is_same_v<DB, int32_t>)) {
        return static_cast<int32_t>(static_cast<int32_t>(a) & static_cast<int32_t>(b));
    } else {
        return static_cast<int64_t>(meme_to_bitwise_int(a, "&") & meme_to_bitwise_int(b, "&"));
    }
}

template <typename A, typename B>
inline auto meme_bit_or(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (requires { a->__bor__(b); }) {
        return a->__bor__(b);
    } else if constexpr (std::is_same_v<DA, MemeValue> || std::is_same_v<DB, MemeValue>) {
        return MemeValue(meme_to_bitwise_int(a, "|") | meme_to_bitwise_int(b, "|"));
    } else if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
        return static_cast<uint8_t>(a | b);
    } else if constexpr ((std::is_same_v<DA, uint8_t> || std::is_same_v<DA, int32_t>) &&
                         (std::is_same_v<DB, uint8_t> || std::is_same_v<DB, int32_t>)) {
        return static_cast<int32_t>(static_cast<int32_t>(a) | static_cast<int32_t>(b));
    } else {
        return static_cast<int64_t>(meme_to_bitwise_int(a, "|") | meme_to_bitwise_int(b, "|"));
    }
}

template <typename A, typename B>
inline auto meme_bit_xor(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (requires { a->__bxor__(b); }) {
        return a->__bxor__(b);
    } else if constexpr (std::is_same_v<DA, MemeValue> || std::is_same_v<DB, MemeValue>) {
        return MemeValue(meme_to_bitwise_int(a, "^") ^ meme_to_bitwise_int(b, "^"));
    } else if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
        return static_cast<uint8_t>(a ^ b);
    } else if constexpr ((std::is_same_v<DA, uint8_t> || std::is_same_v<DA, int32_t>) &&
                         (std::is_same_v<DB, uint8_t> || std::is_same_v<DB, int32_t>)) {
        return static_cast<int32_t>(static_cast<int32_t>(a) ^ static_cast<int32_t>(b));
    } else {
        return static_cast<int64_t>(meme_to_bitwise_int(a, "^") ^ meme_to_bitwise_int(b, "^"));
    }
}

template <typename A, typename B>
inline auto meme_bit_shl(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (requires { a->__bshl__(b); }) {
        return a->__bshl__(b);
    } else {
        int64_t va = meme_to_bitwise_int(a, "<<");
        int64_t shift = meme_to_bitwise_int(b, "<<");
        if (shift < 0) throw std::runtime_error("Bitwise '<<' mein negative shift allowed nahi hai!");
        if constexpr (std::is_same_v<DA, MemeValue> || std::is_same_v<DB, MemeValue>) {
            if (shift >= 64) return MemeValue(static_cast<int64_t>(0));
            return MemeValue(static_cast<int64_t>(static_cast<uint64_t>(va) << shift));
        } else if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
            if (shift >= 8) return static_cast<uint8_t>(0);
            return static_cast<uint8_t>((static_cast<unsigned>(a) << shift) & 0xFF);
        } else if constexpr ((std::is_same_v<DA, uint8_t> || std::is_same_v<DA, int32_t>) &&
                             (std::is_same_v<DB, uint8_t> || std::is_same_v<DB, int32_t>)) {
            if (shift >= 32) return static_cast<int32_t>(0);
            return static_cast<int32_t>(static_cast<uint32_t>(static_cast<int32_t>(a)) << shift);
        } else {
            if (shift >= 64) return static_cast<int64_t>(0);
            return static_cast<int64_t>(static_cast<uint64_t>(va) << shift);
        }
    }
}

template <typename A, typename B>
inline auto meme_bit_shr(const A &a, const B &b) {
    using DA = std::decay_t<A>;
    using DB = std::decay_t<B>;
    if constexpr (requires { a->__bshr__(b); }) {
        return a->__bshr__(b);
    } else {
        int64_t va = meme_to_bitwise_int(a, ">>");
        int64_t shift = meme_to_bitwise_int(b, ">>");
        if (shift < 0) throw std::runtime_error("Bitwise '>>' mein negative shift allowed nahi hai!");
        if constexpr (std::is_same_v<DA, MemeValue> || std::is_same_v<DB, MemeValue>) {
            if (shift >= 64) return MemeValue(static_cast<int64_t>(va < 0 ? -1 : 0));
            return MemeValue(va >> shift);
        } else if constexpr (std::is_same_v<DA, uint8_t> && std::is_same_v<DB, uint8_t>) {
            if (shift >= 8) return static_cast<uint8_t>(0);
            return static_cast<uint8_t>(a >> shift);
        } else if constexpr ((std::is_same_v<DA, uint8_t> || std::is_same_v<DA, int32_t>) &&
                             (std::is_same_v<DB, uint8_t> || std::is_same_v<DB, int32_t>)) {
            int32_t i32 = static_cast<int32_t>(a);
            if (shift >= 32) return static_cast<int32_t>(i32 < 0 ? -1 : 0);
            return static_cast<int32_t>(i32 >> shift);
        } else {
            if (shift >= 64) return static_cast<int64_t>(va < 0 ? -1 : 0);
            return static_cast<int64_t>(va >> shift);
        }
    }
}

template <typename L, typename R>
inline L meme_compound_bit_and(L &lhs, const R &rhs) {
    meme_assign(lhs, meme_bit_and(lhs, rhs));
    return lhs;
}
template <typename L, typename R>
inline L meme_compound_bit_or(L &lhs, const R &rhs) {
    meme_assign(lhs, meme_bit_or(lhs, rhs));
    return lhs;
}
template <typename L, typename R>
inline L meme_compound_bit_xor(L &lhs, const R &rhs) {
    meme_assign(lhs, meme_bit_xor(lhs, rhs));
    return lhs;
}
template <typename L, typename R>
inline L meme_compound_shl(L &lhs, const R &rhs) {
    meme_assign(lhs, meme_bit_shl(lhs, rhs));
    return lhs;
}
template <typename L, typename R>
inline L meme_compound_shr(L &lhs, const R &rhs) {
    meme_assign(lhs, meme_bit_shr(lhs, rhs));
    return lhs;
}
template <typename L, typename R>
inline L meme_compound_add(L &lhs, const R &rhs) {
    if constexpr (std::is_same_v<L, std::vector<MemeValue>> && std::is_same_v<std::decay_t<R>, std::vector<MemeValue>>) {
        lhs.insert(lhs.end(), rhs.begin(), rhs.end());
        return lhs;
    } else if constexpr (std::is_same_v<L, std::vector<MemeValue>> && std::is_same_v<std::decay_t<R>, MemeValue>) {
        if (rhs.type == MemeValue::TYPE_LIST && rhs.list_data) {
            lhs.insert(lhs.end(), rhs.list_data->begin(), rhs.list_data->end());
        }
        return lhs;
    } else {
        meme_assign(lhs, lhs + rhs);
        return lhs;
    }
}
template <typename L, typename R>
inline L meme_compound_sub(L &lhs, const R &rhs) {
    meme_assign(lhs, lhs - rhs);
    return lhs;
}
template <typename L, typename R>
inline L meme_compound_mul(L &lhs, const R &rhs) {
    meme_assign(lhs, lhs * rhs);
    return lhs;
}
template <typename L, typename R>
inline L meme_compound_div(L &lhs, const R &rhs) {
    if constexpr (!std::is_same_v<L, MemeValue> && !std::is_same_v<std::decay_t<R>, MemeValue>) {
        if (rhs == 0) throw std::runtime_error("Kya coder banega re tu? 0 se divide karke brahmand khatam karega kya!");
    }
    meme_assign(lhs, lhs / rhs);
    return lhs;
}
template <typename L, typename R>
inline L meme_compound_mod(L &lhs, const R &rhs) {
    if constexpr (std::is_same_v<L, MemeValue> || std::is_same_v<std::decay_t<R>, MemeValue>) {
        meme_assign(lhs, lhs % rhs);
    } else if constexpr (std::is_integral_v<L> && std::is_integral_v<std::decay_t<R>>) {
        int64_t r = static_cast<int64_t>(rhs);
        if (r == 0) throw std::runtime_error("0 se modulo (%) karne chale ho? Maths teacher ko heart attack aa jayega!");
        lhs = static_cast<L>(static_cast<int64_t>(lhs) % r);
    } else {
        throw std::runtime_error("Modulo (%) sirf integer numbers ke beech hota hai!");
    }
    return lhs;
}

// ==========================================
// 1.5 Safe Subscript Helper (meme_index)
// ==========================================

// Strings
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline std::string meme_index(const std::string &s, IntT rawIdx) {
    int64_t idx = static_cast<int64_t>(rawIdx);
    int64_t origIdx = idx;
    int64_t sz = static_cast<int64_t>(s.size());
    if (idx < 0) idx += sz;
    if (idx < 0 || static_cast<size_t>(idx) >= s.size()) {
        throw std::runtime_error("Aukaat ke bahar! Index " + std::to_string(origIdx) + 
                                 " maang rahe ho par string length sirf " + std::to_string(sz) + " hai!");
    }
    return std::string(1, s[static_cast<size_t>(idx)]);
}
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline std::string meme_index(std::string &s, IntT idx) {
    return meme_index(static_cast<const std::string &>(s), idx);
}
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline std::string meme_index(std::string &&s, IntT idx) {
    return meme_index(static_cast<const std::string &>(s), idx);
}
inline std::string meme_index(const std::string &s, const MemeValue &idx) {
    return meme_index(s, idx.as_int());
}
inline std::string meme_index(std::string &s, const MemeValue &idx) {
    return meme_index(s, idx.as_int());
}
inline std::string meme_index(std::string &&s, const MemeValue &idx) {
    return meme_index(static_cast<const std::string &>(s), idx.as_int());
}
inline std::string meme_index(const std::string &s, MemeValue &idx) {
    return meme_index(s, idx.as_int());
}
inline std::string meme_index(std::string &s, MemeValue &idx) {
    return meme_index(s, idx.as_int());
}
inline std::string meme_index(std::string &&s, MemeValue &idx) {
    return meme_index(static_cast<const std::string &>(s), idx.as_int());
}

template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline std::string meme_index(const char *s, IntT idx) {
    return meme_index(std::string(s ? s : ""), static_cast<int64_t>(idx));
}
inline std::string meme_index(const char *s, const MemeValue &idx) {
    return meme_index(std::string(s ? s : ""), idx.as_int());
}
inline std::string meme_index(const char *s, MemeValue &idx) {
    return meme_index(std::string(s ? s : ""), idx.as_int());
}

// Vector
template <typename T, typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline T &meme_index(std::vector<T> &v, IntT rawIdx) {
    int64_t idx = static_cast<int64_t>(rawIdx);
#if defined(MEME_NO_DEPTH_GUARD)
    if (__builtin_expect(idx < 0, 0)) idx += static_cast<int64_t>(v.size());
    return v[static_cast<size_t>(idx)];
#else
    int64_t origIdx = idx;
    int64_t sz = static_cast<int64_t>(v.size());
    if (idx < 0) idx += sz;
    if (idx < 0 || static_cast<size_t>(idx) >= v.size()) {
        throw std::runtime_error("Aukaat ke bahar! Index " + std::to_string(origIdx) + 
                                 " maang rahe ho par size sirf " + std::to_string(sz) + " hai!");
    }
    return v[static_cast<size_t>(idx)];
#endif
}

template <typename T, typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline const T &meme_index(const std::vector<T> &v, IntT rawIdx) {
    int64_t idx = static_cast<int64_t>(rawIdx);
#if defined(MEME_NO_DEPTH_GUARD)
    if (__builtin_expect(idx < 0, 0)) idx += static_cast<int64_t>(v.size());
    return v[static_cast<size_t>(idx)];
#else
    int64_t origIdx = idx;
    int64_t sz = static_cast<int64_t>(v.size());
    if (idx < 0) idx += sz;
    if (idx < 0 || static_cast<size_t>(idx) >= v.size()) {
        throw std::runtime_error("Aukaat ke bahar! Index " + std::to_string(origIdx) + 
                                 " maang rahe ho par size sirf " + std::to_string(sz) + " hai!");
    }
    return v[static_cast<size_t>(idx)];
#endif
}
template <typename T>
inline T &meme_index(std::vector<T> &v, const MemeValue &idx) {
    return meme_index(v, idx.as_int());
}
template <typename T>
inline const T &meme_index(const std::vector<T> &v, const MemeValue &idx) {
    return meme_index(v, idx.as_int());
}
template <typename T>
inline T &meme_index(std::vector<T> &v, MemeValue &idx) {
    return meme_index(v, idx.as_int());
}
template <typename T>
inline const T &meme_index(const std::vector<T> &v, MemeValue &idx) {
    return meme_index(v, idx.as_int());
}

// MemeValue
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue &meme_index(MemeValue &val, IntT idx) {
    return val[static_cast<long long>(idx)];
}
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline MemeValue &meme_index(const MemeValue &val, IntT idx) {
    return const_cast<MemeValue &>(val)[static_cast<long long>(idx)];
}
inline MemeValue &meme_index(MemeValue &val, const std::string &key) {
    return val[key];
}
inline MemeValue &meme_index(const MemeValue &val, const std::string &key) {
    return const_cast<MemeValue &>(val)[key];
}
inline MemeValue &meme_index(MemeValue &val, const char *key) {
    return val[key];
}
inline MemeValue &meme_index(const MemeValue &val, const char *key) {
    return const_cast<MemeValue &>(val)[key];
}
inline MemeValue &meme_index(MemeValue &val, const MemeValue &key) {
    return val[key];
}
inline MemeValue &meme_index(const MemeValue &val, const MemeValue &key) {
    return const_cast<MemeValue &>(val)[key];
}
inline MemeValue &meme_index(MemeValue &val, MemeValue &key) {
    return val[key];
}
inline MemeValue &meme_index(const MemeValue &val, MemeValue &key) {
    return const_cast<MemeValue &>(val)[key];
}

// MemeStringList
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline std::string &meme_index(MemeStringList &list, IntT idx) {
    return list[static_cast<int64_t>(idx)];
}
template <typename IntT, std::enable_if_t<std::is_integral_v<IntT> && !std::is_same_v<IntT, bool>, int> = 0>
inline const std::string &meme_index(const MemeStringList &list, IntT idx) {
    return list[static_cast<int64_t>(idx)];
}
inline std::string &meme_index(MemeStringList &list, const MemeValue &idx) {
    return list[idx];
}
inline const std::string &meme_index(const MemeStringList &list, const MemeValue &idx) {
    return list[idx];
}
inline std::string &meme_index(MemeStringList &list, MemeValue &idx) {
    return list[idx];
}
inline const std::string &meme_index(const MemeStringList &list, MemeValue &idx) {
    return list[idx];
}

// Fallback template for map and custom types
template <typename T>
struct is_std_vector : std::false_type {};

template <typename T, typename Alloc>
struct is_std_vector<std::vector<T, Alloc>> : std::true_type {};

template <typename T>
inline constexpr bool is_std_vector_v = is_std_vector<std::remove_cvref_t<T>>::value;

template <typename T>
concept MemeIndexExcluded = 
    is_std_vector_v<T> ||
    std::is_same_v<std::remove_cvref_t<T>, std::string> ||
    std::is_same_v<std::remove_cvref_t<T>, MemeValue> ||
    std::is_same_v<std::remove_cvref_t<T>, MemeStringList> ||
    std::is_same_v<std::remove_cvref_t<T>, const char *> ||
    std::is_same_v<std::remove_cvref_t<T>, char *>;

template <typename T, typename K>
requires (!MemeIndexExcluded<T>)
inline decltype(auto) meme_index(T &&target, K &&key) {
    return std::forward<T>(target)[std::forward<K>(key)];
}

template <typename T, typename K>
inline auto meme_index_read(const T &target, K &&key) {
    return meme_index(target, std::forward<K>(key));
}

template <typename F1, typename F2>
inline auto meme_ternary_eval(bool cond, F1 &&fa, F2 &&fb) {
    using TA = std::decay_t<std::invoke_result_t<F1>>;
    using TB = std::decay_t<std::invoke_result_t<F2>>;
    if constexpr (std::is_same_v<TA, TB>) {
        return cond ? fa() : fb();
    } else if constexpr (std::is_same_v<TA, MemeValue> || std::is_same_v<TB, MemeValue>) {
        if constexpr (std::is_constructible_v<MemeValue, TA> && std::is_constructible_v<MemeValue, TB>) {
            return cond ? MemeValue(fa()) : MemeValue(fb());
        } else {
            return cond ? MemeValue(fa()) : MemeValue(fb());
        }
    } else if constexpr ((std::is_same_v<TA, const char *> && std::is_same_v<TB, std::string>) ||
                         (std::is_same_v<TA, std::string> && std::is_same_v<TB, const char *>)) {
        return cond ? std::string(fa()) : std::string(fb());
    } else if constexpr (std::is_same_v<TA, std::nullptr_t> && std::is_constructible_v<TB, std::nullptr_t>) {
        return cond ? ((void)fa(), TB(nullptr)) : fb();
    } else if constexpr (std::is_same_v<TB, std::nullptr_t> && std::is_constructible_v<TA, std::nullptr_t>) {
        return cond ? fa() : ((void)fb(), TA(nullptr));
    } else if constexpr (requires { cond ? fa() : fb(); }) {
        return cond ? fa() : fb();
    } else {
        return cond ? MemeValue(fa()) : MemeValue(fb());
    }
}

#define MEME_TERNARY(cond, a, b) \
    meme_ternary_eval(is_truthy((cond)), [&]() { return (a); }, [&]() { return (b); })

// Map & container membership helper (meme_has)
template <typename M, typename K>
inline bool meme_has(const M &map, const K &key) {
    if constexpr (std::is_same_v<std::decay_t<M>, MemeValue>) {
        if (map.type == MemeValue::TYPE_MAP && map.map_data) {
            auto it = map.map_data->map_val.find("has");
            if (it != map.map_data->map_val.end() && it->second.is_callable()) {
                return it->second.call_args({MemeValue(key)}).is_truthy();
            }
        }
        return map.has(key);
    } else if constexpr (std::is_same_v<std::decay_t<K>, MemeValue>) {
        if constexpr (requires { map.contains(key.as_int()); }) {
            return map.contains(key.as_int());
        } else if constexpr (requires { map.contains(key.to_string()); }) {
            return map.contains(key.to_string());
        } else if constexpr (requires { map.count(key.as_int()); }) {
            return map.count(key.as_int()) > 0;
        } else if constexpr (requires { map.count(key.to_string()); }) {
            return map.count(key.to_string()) > 0;
        } else if constexpr (requires { const_cast<M &>(map).has(key); }) {
            return const_cast<M &>(map).has(key);
        } else if constexpr (requires { const_cast<M &>(map).exists(key); }) {
            return const_cast<M &>(map).exists(key);
        } else {
            return false;
        }
    } else {
        if constexpr (requires { map.contains(key); }) {
            return map.contains(key);
        } else if constexpr (requires { map.count(key); }) {
            return map.count(key) > 0;
        } else if constexpr (requires { const_cast<M &>(map).has(key); }) {
            return const_cast<M &>(map).has(key);
        } else if constexpr (requires { const_cast<M &>(map).exists(key); }) {
            return const_cast<M &>(map).exists(key);
        } else if constexpr (requires { map.find(key); }) {
            return map.find(key) != map.end();
        } else {
            return false;
        }
    }
}

// Map key removal helper (meme_remove)
template <typename M, typename K, typename... Rest>
inline auto meme_remove(M &&map, const K &key, const Rest &...rest) {
    if constexpr (std::is_same_v<std::decay_t<M>, MemeValue>) {
        if (map.type == MemeValue::TYPE_MAP && map.map_data) {
            auto it = map.map_data->map_val.find("remove");
            if (it != map.map_data->map_val.end() && it->second.is_callable()) {
                return it->second.call_args({MemeValue(key), MemeValue(rest)...}).is_truthy();
            }
        }
        if constexpr (sizeof...(Rest) == 0) {
            return const_cast<MemeValue &>(map).remove(key);
        } else {
            return false;
        }
    } else if constexpr (sizeof...(Rest) == 0) {
        if constexpr (std::is_same_v<std::decay_t<K>, MemeValue>) {
            if constexpr (requires { map.erase(key.as_int()); }) {
                return map.erase(key.as_int());
            } else if constexpr (requires { map.erase(key.to_string()); }) {
                return map.erase(key.to_string());
            }
        } else {
            if constexpr (requires { map.erase(key); }) {
                return map.erase(key);
            } else if constexpr (requires { map.remove(key); }) {
                return map.remove(key);
            }
        }
    }
}

// Vector & collection push helper (meme_push)
template <typename V, typename T>
inline void meme_push(V &vec, T &&item) {
    if constexpr (requires { vec.push_back(std::forward<T>(item)); }) {
        vec.push_back(std::forward<T>(item));
    } else if constexpr (requires { vec.push_back(item.get()); }) {
        vec.push_back(item.get());
    } else if constexpr (requires { vec.push(std::forward<T>(item)); }) {
        vec.push(std::forward<T>(item));
    } else {
        vec.push_back(std::forward<T>(item));
    }
}

// Empty list assignment helper
template <typename T>
inline decltype(auto) meme_assign_empty_list(T &target) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        target = MemeValue(std::vector<MemeValue>{});
        return target;
    } else {
        target = {};
        return target;
    }
}

// Empty map assignment helper
template <typename T>
inline decltype(auto) meme_assign_empty_map(T &target) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        target = make_map({});
        return target;
    } else {
        target = {};
        return target;
    }
}

// ==========================================
// 2. Standard Modules & Builtins
// ==========================================

namespace MemeRuntimeJson {

inline std::string stringify(const MemeValue &val) {
    switch (val.type) {
    case MemeValue::TYPE_NALLA: return "null";
    case MemeValue::TYPE_BOOL: return val.b_val ? "true" : "false";
    case MemeValue::TYPE_INT: return std::to_string(val.i_val);
    case MemeValue::TYPE_FLOAT: {
        std::ostringstream oss;
        oss << val.f_val;
        return oss.str();
    }
    case MemeValue::TYPE_STRING: {
        std::string out = "\"";
        for (char c : val.s_val) {
            if (c == '"') out += "\\\"";
            else if (c == '\\') out += "\\\\";
            else if (c == '\b') out += "\\b";
            else if (c == '\f') out += "\\f";
            else if (c == '\n') out += "\\n";
            else if (c == '\r') out += "\\r";
            else if (c == '\t') out += "\\t";
            else out += c;
        }
        out += "\"";
        return out;
    }
    case MemeValue::TYPE_LIST: {
        std::string out = "[";
        if (val.list_data) {
            for (size_t i = 0; i < val.list_data->size(); ++i) {
                if (i > 0) out += ", ";
                out += stringify((*val.list_data)[i]);
            }
        }
        out += "]";
        return out;
    }
    case MemeValue::TYPE_MAP: {
        std::string out = "{";
        if (val.map_data) {
            for (size_t i = 0; i < val.map_data->map_keys.size(); ++i) {
                if (i > 0) out += ", ";
                const auto &k = val.map_data->map_keys[i];
                out += "\"" + k + "\": ";
                auto it = val.map_data->map_val.find(k);
                out += (it != val.map_data->map_val.end()) ? stringify(it->second) : "null";
            }
        }
        out += "}";
        return out;
    }
    default: return "null";
    }
}

class Parser {
    const std::string &src;
    size_t pos = 0;

    void skipWhitespace() {
        while (pos < src.size() && (src[pos] == ' ' || src[pos] == '\t' || src[pos] == '\r' || src[pos] == '\n'))
            pos++;
    }
    char peek() { skipWhitespace(); return pos < src.size() ? src[pos] : '\0'; }
    char get() { skipWhitespace(); return pos < src.size() ? src[pos++] : '\0'; }

public:
    explicit Parser(const std::string &src) : src(src) {}

    MemeValue parseValue() {
        char c = peek();
        if (c == 'n') {
            if (pos + 4 <= src.size() && src.substr(pos, 4) == "null") { pos += 4; return MemeValue(); }
        }
        if (c == 't') {
            if (pos + 4 <= src.size() && src.substr(pos, 4) == "true") { pos += 4; return MemeValue(true); }
        }
        if (c == 'f') {
            if (pos + 5 <= src.size() && src.substr(pos, 5) == "false") { pos += 5; return MemeValue(false); }
        }
        if (c == '"') return parseString();
        if (c == '[') return parseArray();
        if (c == '{') return parseObject();
        if (c == '-' || (c >= '0' && c <= '9')) return parseNumber();
        throw std::runtime_error("JSON kharab hai! Unexpected character at position " + std::to_string(pos));
    }

    MemeValue parseString() {
        get(); // consume opening quote
        std::string s;
        while (pos < src.size()) {
            char c = src[pos++];
            if (c == '"') return MemeValue(s);
            if (c == '\\' && pos < src.size()) {
                char esc = src[pos++];
                if (esc == '"') s += '"';
                else if (esc == '\\') s += '\\';
                else if (esc == '/') s += '/';
                else if (esc == 'b') s += '\b';
                else if (esc == 'f') s += '\f';
                else if (esc == 'n') s += '\n';
                else if (esc == 'r') s += '\r';
                else if (esc == 't') s += '\t';
                else s += esc;
            } else {
                s += c;
            }
        }
        throw std::runtime_error("JSON string adhura reh gaya!");
    }

    MemeValue parseArray() {
        get(); // consume '['
        std::vector<MemeValue> list;
        if (peek() == ']') { get(); return MemeValue(list); }
        while (true) {
            list.push_back(parseValue());
            char c = peek();
            if (c == ',') { get(); continue; }
            if (c == ']') { get(); break; }
            throw std::runtime_error("JSON array format galat hai! Expected ',' ya ']' mila: '" + std::string(1, c) + "'");
        }
        return MemeValue(list);
    }

    MemeValue parseObject() {
        get(); // consume '{'
        MemeValue mapVal = make_map({});
        if (peek() == '}') { get(); return mapVal; }
        while (true) {
            if (peek() != '"') throw std::runtime_error("JSON object mein key string honi chahiye!");
            MemeValue keyVal = parseString();
            std::string k = keyVal.s_val;
            if (get() != ':') throw std::runtime_error("JSON key ke baad ':' lagao!");
            MemeValue v = parseValue();
            mapVal[k] = std::move(v);
            char c = peek();
            if (c == ',') { get(); continue; }
            if (c == '}') { get(); break; }
            throw std::runtime_error("JSON object format galat hai! Expected ',' ya '}' mila: '" + std::string(1, c) + "'");
        }
        return mapVal;
    }

    MemeValue parseNumber() {
        skipWhitespace();
        size_t start = pos;
        if (pos < src.size() && src[pos] == '-') pos++;
        bool isFloat = false;
        while (pos < src.size() && ((src[pos] >= '0' && src[pos] <= '9') || src[pos] == '.' || src[pos] == 'e' || src[pos] == 'E' || src[pos] == '+' || src[pos] == '-')) {
            if (src[pos] == '.' || src[pos] == 'e' || src[pos] == 'E') isFloat = true;
            pos++;
        }
        std::string numStr = src.substr(start, pos - start);
        try {
            if (isFloat) return MemeValue(std::stod(numStr));
            return MemeValue(static_cast<int64_t>(std::stoll(numStr)));
        } catch (...) {
            throw std::runtime_error("JSON number samajh nahi aaya: '" + numStr + "'");
        }
    }
};

} // namespace MemeRuntimeJson

namespace MemeRuntimeCsv {

inline std::vector<std::string> parseCsvLine(const std::string &line) {
    std::vector<std::string> fields;
    std::string field;
    bool inQuotes = false;
    for (size_t i = 0; i < line.size(); ++i) {
        char c = line[i];
        if (inQuotes) {
            if (c == '"') {
                if (i + 1 < line.size() && line[i + 1] == '"') {
                    field += '"';
                    i++;
                } else {
                    inQuotes = false;
                }
            } else {
                field += c;
            }
        } else {
            if (c == '"') {
                inQuotes = true;
            } else if (c == ',') {
                fields.push_back(field);
                field.clear();
            } else {
                field += c;
            }
        }
    }
    fields.push_back(field);
    return fields;
}

inline std::string escapeCsvField(const std::string &f) {
    if (f.find(',') != std::string::npos || f.find('"') != std::string::npos || f.find('\n') != std::string::npos || f.find('\r') != std::string::npos) {
        std::string res = "\"";
        for (char c : f) {
            if (c == '"') res += "\"\"";
            else res += c;
        }
        res += "\"";
        return res;
    }
    return f;
}

inline MemeValue parse(const std::string &text, bool hasHeader = true) {
    std::stringstream ss(text);
    std::string line;
    std::vector<MemeValue> list;
    std::vector<std::string> headers;
    bool isFirst = true;

    while (std::getline(ss, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) continue;
        auto row = parseCsvLine(line);
        if (hasHeader && isFirst) {
            headers = row;
            isFirst = false;
            continue;
        }
        if (hasHeader) {
            MemeValue rowMap = make_map({});
            for (size_t i = 0; i < headers.size() && i < row.size(); ++i) {
                rowMap[headers[i]] = MemeValue(row[i]);
            }
            list.push_back(rowMap);
        } else {
            std::vector<MemeValue> rowList;
            rowList.reserve(row.size());
            for (const auto &cell : row) rowList.push_back(MemeValue(cell));
            list.push_back(MemeValue(rowList));
        }
    }
    return MemeValue(list);
}

inline std::string stringify(const MemeValue &rowsVal, const MemeValue &headersVal = MemeValue()) {
    if (rowsVal.type != MemeValue::TYPE_LIST || !rowsVal.list_data) throw std::runtime_error("csv.stringify ko list chahiye!");
    if (rowsVal.list_data->empty()) return "";

    std::ostringstream ss;
    std::vector<std::string> headers;
    if (headersVal.type == MemeValue::TYPE_LIST && headersVal.list_data) {
        for (const auto &h : *headersVal.list_data) headers.push_back(h.to_string());
    }

    const MemeValue &first = (*rowsVal.list_data)[0];
    if (first.type == MemeValue::TYPE_MAP) {
        if (headers.empty() && first.map_data) headers = first.map_data->map_keys;
        for (size_t i = 0; i < headers.size(); ++i) {
            if (i > 0) ss << ",";
            ss << escapeCsvField(headers[i]);
        }
        ss << "\n";
        for (const auto &rowElem : *rowsVal.list_data) {
            if (rowElem.type == MemeValue::TYPE_MAP && rowElem.map_data) {
                for (size_t i = 0; i < headers.size(); ++i) {
                    if (i > 0) ss << ",";
                    auto it = rowElem.map_data->map_val.find(headers[i]);
                    std::string cell = (it != rowElem.map_data->map_val.end()) ? it->second.to_string() : "";
                    ss << escapeCsvField(cell);
                }
                ss << "\n";
            }
        }
    } else if (first.type == MemeValue::TYPE_LIST) {
        if (!headers.empty()) {
            for (size_t i = 0; i < headers.size(); ++i) {
                if (i > 0) ss << ",";
                ss << escapeCsvField(headers[i]);
            }
            ss << "\n";
        }
        for (const auto &rowElem : *rowsVal.list_data) {
            if (rowElem.type == MemeValue::TYPE_LIST && rowElem.list_data) {
                for (size_t i = 0; i < rowElem.list_data->size(); ++i) {
                    if (i > 0) ss << ",";
                    ss << escapeCsvField((*rowElem.list_data)[i].to_string());
                }
                ss << "\n";
            }
        }
    }
    return ss.str();
}

} // namespace MemeRuntimeCsv

struct JsonModule {
    JsonModule *operator->() { return this; }
    const JsonModule *operator->() const { return this; }

    MemeValue parse(const std::string &s) { MemeRuntimeJson::Parser p(s); return p.parseValue(); }
    MemeValue parse(const MemeValue &v) { return parse(v.to_string()); }
    MemeValue samajh(const std::string &s) { return parse(s); }
    MemeValue samajh(const MemeValue &v) { return parse(v); }
    MemeValue padh(const std::string &s) { return parse(s); }
    MemeValue padh(const MemeValue &v) { return parse(v); }

    std::string stringify(const MemeValue &v) { return MemeRuntimeJson::stringify(v); }
    std::string likh(const MemeValue &v) { return stringify(v); }
    std::string bana(const MemeValue &v) { return stringify(v); }
};

struct CsvModule {
    CsvModule *operator->() { return this; }
    const CsvModule *operator->() const { return this; }

    MemeValue parse(const std::string &t, bool hasHeader = true) { return MemeRuntimeCsv::parse(t, hasHeader); }
    MemeValue parse(const MemeValue &v, bool hasHeader = true) { return parse(v.to_string(), hasHeader); }
    MemeValue parse(const MemeValue &v, const MemeValue &h) { return parse(v.to_string(), h.is_truthy()); }
    MemeValue padh(const std::string &t, bool hasHeader = true) { return parse(t, hasHeader); }
    MemeValue padh(const MemeValue &v, bool hasHeader = true) { return parse(v, hasHeader); }
    MemeValue padh(const MemeValue &v, const MemeValue &h) { return parse(v, h); }

    std::string stringify(const MemeValue &rows, const MemeValue &headersVal = MemeValue()) {
        return MemeRuntimeCsv::stringify(rows, headersVal);
    }
    std::string likh(const MemeValue &rows, const MemeValue &headersVal = MemeValue()) {
        return stringify(rows, headersVal);
    }
};

inline JsonModule json;
inline CsvModule csv;

struct FileModule {
    FileModule *operator->() { return this; }
    const FileModule *operator->() const { return this; }

    std::string read(const std::string &path) {
        std::ifstream f(path);
        if (!f.is_open()) {
            throw std::runtime_error("File gayab ho gayi! Path: '" + path + "'");
        }
        std::stringstream ss;
        ss << f.rdbuf();
        return ss.str();
    }
    std::string read(const MemeValue &path) { return read(path.to_string()); }
    std::string padh(const std::string &path) { return read(path); }
    std::string padh(const MemeValue &path) { return read(path); }

    MemeValue read_bytes(const std::string &path) {
        std::ifstream f(path, std::ios::binary);
        if (!f.is_open()) {
            throw std::runtime_error("File gayab ho gayi! Path: '" + path + "'");
        }
        f.seekg(0, std::ios::end);
        std::streamsize size = f.tellg();
        f.seekg(0, std::ios::beg);
        std::vector<uint8_t> data;
        if (size > 0) {
            data.resize(static_cast<size_t>(size));
            if (!f.read(reinterpret_cast<char*>(data.data()), size)) {
                throw std::runtime_error("File padhne mein lafda ho gaya! Path: '" + path + "'");
            }
        }
        return MemeValue(std::move(data));
    }
    MemeValue read_bytes(const MemeValue &path) { return read_bytes(path.to_string()); }
    MemeValue padh_bytes(const std::string &path) { return read_bytes(path); }
    MemeValue padh_bytes(const MemeValue &path) { return read_bytes(path); }

    bool write(const std::string &path, const std::string &content) {
        std::ofstream f(path, std::ios::trunc);
        if (!f.is_open()) {
            throw std::runtime_error("File kholne mein lafda ho gaya! Path: '" + path + "'");
        }
        f << content;
        return true;
    }
    bool write(const MemeValue &path, const MemeValue &content) {
        return write(path.to_string(), content.to_string());
    }
    bool write(const std::string &path, const MemeValue &content) {
        return write(path, content.to_string());
    }
    bool write(const MemeValue &path, const std::string &content) {
        return write(path.to_string(), content);
    }
    bool likh(const std::string &path, const std::string &content) { return write(path, content); }
    bool likh(const MemeValue &path, const MemeValue &content) { return write(path, content); }
    bool likh(const std::string &path, const MemeValue &content) { return write(path, content); }
    bool likh(const MemeValue &path, const std::string &content) { return write(path, content); }

    bool write_bytes(const std::string &path, const MemeValue &data) {
        std::ofstream f(path, std::ios::binary | std::ios::trunc);
        if (!f.is_open()) {
            throw std::runtime_error("File kholne mein lafda ho gaya! Path: '" + path + "'");
        }
        if (data.type == MemeValue::TYPE_BYTES && data.bytes_val && !data.bytes_val->empty()) {
            f.write(reinterpret_cast<const char*>(data.bytes_val->data()), data.bytes_val->size());
        } else if (data.type == MemeValue::TYPE_LIST) {
            std::vector<uint8_t> buf;
            if (data.list_data) {
                buf.reserve(data.list_data->size());
                for (const auto &elem : *data.list_data) {
                    buf.push_back(static_cast<uint8_t>(elem.as_int() & 0xFF));
                }
            }
            if (!buf.empty()) {
                f.write(reinterpret_cast<const char*>(buf.data()), buf.size());
            }
        } else if (data.type == MemeValue::TYPE_STRING) {
            f.write(data.s_val.data(), data.s_val.size());
        }
        return true;
    }
    bool write_bytes(const MemeValue &path, const MemeValue &data) { return write_bytes(path.to_string(), data); }
    bool likh_bytes(const std::string &path, const MemeValue &data) { return write_bytes(path, data); }
    bool likh_bytes(const MemeValue &path, const MemeValue &data) { return write_bytes(path, data); }

    bool append(const std::string &path, const std::string &content) {
        std::ofstream f(path, std::ios::app);
        if (!f.is_open()) {
            throw std::runtime_error("File kholne mein lafda ho gaya! Path: '" + path + "'");
        }
        f << content;
        return true;
    }
    bool append(const MemeValue &path, const MemeValue &content) {
        return append(path.to_string(), content.to_string());
    }
    bool append(const std::string &path, const MemeValue &content) {
        return append(path, content.to_string());
    }
    bool append(const MemeValue &path, const std::string &content) {
        return append(path.to_string(), content);
    }
    bool jod(const std::string &path, const std::string &content) { return append(path, content); }
    bool jod(const MemeValue &path, const MemeValue &content) { return append(path, content); }
    bool jod(const std::string &path, const MemeValue &content) { return append(path, content); }
    bool jod(const MemeValue &path, const std::string &content) { return append(path, content); }

    bool exists(const std::string &path) {
        std::error_code ec;
        if (std::filesystem::exists(path, ec)) return true;
#if defined(__EMSCRIPTEN__)
        if (::access(path.c_str(), F_OK) == 0) return true;
        if (FILE *f = std::fopen(path.c_str(), "rb")) {
            std::fclose(f);
            return true;
        }
#endif
        return false;
    }
    bool exists(const char *path) { return path ? exists(std::string(path)) : false; }
    bool exists(const MemeValue &path) { return exists(path.to_string()); }
    bool hai_kya(const std::string &path) { return exists(path); }
    bool hai_kya(const char *path) { return exists(path); }
    bool hai_kya(const MemeValue &path) { return exists(path); }
    bool has(const std::string &path) { return exists(path); }
    bool has(const char *path) { return exists(path); }
    bool has(const MemeValue &path) { return exists(path); }

    MemeStringList lines(const std::string &path) {
        std::ifstream f(path);
        if (!f.is_open()) {
            throw std::runtime_error("File gayab ho gayi! Path: '" + path + "'");
        }
        MemeStringList res;
        std::string line;
        while (std::getline(f, line)) {
            if (!line.empty() && line.back() == '\r') line.pop_back();
            res.push_back(line);
        }
        return res;
    }
    MemeStringList lines(const MemeValue &path) { return lines(path.to_string()); }
    MemeStringList read_lines(const std::string &path) { return lines(path); }
    MemeStringList read_lines(const MemeValue &path) { return lines(path); }

    bool remove(const std::string &path) {
        std::error_code ec;
        return std::filesystem::remove(path, ec);
    }
    bool remove(const MemeValue &path) { return remove(path.to_string()); }
    bool hatao(const std::string &path) { return remove(path); }
    bool hatao(const MemeValue &path) { return remove(path); }

    bool copy(const std::string &src, const std::string &dst) {
        std::error_code ec;
        return std::filesystem::copy_file(src, dst, std::filesystem::copy_options::overwrite_existing, ec);
    }
    bool copy(const MemeValue &src, const MemeValue &dst) {
        return copy(src.to_string(), dst.to_string());
    }
    bool nakal(const std::string &src, const std::string &dst) { return copy(src, dst); }
    bool nakal(const MemeValue &src, const MemeValue &dst) { return copy(src, dst); }

    bool rename(const std::string &src, const std::string &dst) {
        std::error_code ec;
        std::filesystem::rename(src, dst, ec);
        return !ec;
    }
    bool rename(const MemeValue &src, const MemeValue &dst) {
        return rename(src.to_string(), dst.to_string());
    }
    bool badlo(const std::string &src, const std::string &dst) { return rename(src, dst); }
    bool badlo(const MemeValue &src, const MemeValue &dst) { return rename(src, dst); }

    MemeValue padh_json(const std::string &path) { return json.parse(read(path)); }
    MemeValue padh_json(const MemeValue &path) { return padh_json(path.to_string()); }
    MemeValue read_json(const std::string &path) { return padh_json(path); }
    MemeValue read_json(const MemeValue &path) { return padh_json(path); }

    bool likh_json(const std::string &path, const MemeValue &val) { return write(path, json.stringify(val)); }
    bool likh_json(const MemeValue &path, const MemeValue &val) { return likh_json(path.to_string(), val); }
    bool write_json(const std::string &path, const MemeValue &val) { return likh_json(path, val); }
    bool write_json(const MemeValue &path, const MemeValue &val) { return likh_json(path, val); }

    MemeValue padh_csv(const std::string &path, bool hasHeader = true) { return csv.parse(read(path), hasHeader); }
    MemeValue padh_csv(const MemeValue &path, bool hasHeader = true) { return padh_csv(path.to_string(), hasHeader); }
    MemeValue padh_csv(const MemeValue &path, const MemeValue &hasHeader) { return padh_csv(path.to_string(), hasHeader.is_truthy()); }
    MemeValue read_csv(const std::string &path, bool hasHeader = true) { return padh_csv(path, hasHeader); }
    MemeValue read_csv(const MemeValue &path, bool hasHeader = true) { return padh_csv(path, hasHeader); }

    bool likh_csv(const std::string &path, const MemeValue &val, const MemeValue &headersVal = MemeValue()) {
        return write(path, csv.stringify(val, headersVal));
    }
    bool likh_csv(const MemeValue &path, const MemeValue &val, const MemeValue &headersVal = MemeValue()) {
        return likh_csv(path.to_string(), val, headersVal);
    }
    bool write_csv(const std::string &path, const MemeValue &val, const MemeValue &headersVal = MemeValue()) {
        return likh_csv(path, val, headersVal);
    }
    bool write_csv(const MemeValue &path, const MemeValue &val, const MemeValue &headersVal = MemeValue()) {
        return likh_csv(path, val, headersVal);
    }
};

struct SystummModule {
    SystummModule *operator->() { return this; }
    const SystummModule *operator->() const { return this; }

    MemeStringList args;

    void init(int argc, char *argv[]) {
        args.clear();
        for (int i = 0; i < argc; ++i) {
            args.push_back(argv[i] ? argv[i] : "");
        }
    }

    std::string exec(const std::string &cmd) {
        if (std::getenv("MEME_HEADLESS")) {
            return "[HEADLESS: executed " + cmd + "]";
        }
        FILE *pipe = popen(cmd.c_str(), "r");
        if (!pipe) {
            throw std::runtime_error("Systumm hang ho gaya! Command run nahi hui: " + cmd);
        }
        char buffer[256];
        std::string result;
        while (fgets(buffer, sizeof(buffer), pipe) != nullptr) {
            result += buffer;
        }
        pclose(pipe);
        return result;
    }
    std::string exec(const MemeValue &cmd) { return exec(cmd.to_string()); }
    std::string chala(const std::string &cmd) { return exec(cmd); }
    std::string chala(const MemeValue &cmd) { return exec(cmd); }

    std::string cwd() {
        return std::filesystem::current_path().string();
    }
    std::string kahan() { return cwd(); }

    std::string platform() {
        return MemeNative::defaultPlatformName();
    }
    std::string kaun() { return platform(); }

    std::string os_version() {
        return MemeNative::getDeviceInfo().osVersion;
    }
    std::string locale() {
        return MemeNative::getDeviceInfo().locale;
    }
    bool copy(const std::string &txt) {
        return MemeNative::clipboardSet(txt);
    }
    bool copy(const MemeValue &txt) { return copy(txt.to_string()); }
    std::string paste() {
        return MemeNative::clipboardGet();
    }

    void exit(int code = 0) {
        std::exit(code);
    }
    void exit(const MemeValue &code) {
        std::exit(static_cast<int>(code.as_int()));
    }
    void nikal(int code = 0) { exit(code); }
    void nikal(const MemeValue &code) { exit(code); }

    std::string env(const std::string &key, const std::string &def = "") {
        const char *v = std::getenv(key.c_str());
        return v ? std::string(v) : def;
    }
    std::string env(const MemeValue &key, const MemeValue &def = MemeValue("")) {
        return env(key.to_string(), def.to_string());
    }

    bool set_env(const std::string &key, const std::string &val) {
#ifdef _WIN32
        return _putenv_s(key.c_str(), val.c_str()) == 0;
#else
        return setenv(key.c_str(), val.c_str(), 1) == 0;
#endif
    }
    bool set_env(const MemeValue &key, const MemeValue &val) {
        return set_env(key.to_string(), val.to_string());
    }

    bool chdir(const std::string &path) {
        std::error_code ec;
        std::filesystem::current_path(path, ec);
        if (ec) {
            throw std::runtime_error("Rasta bhatak gaye! Directory change nahi ho saki: " + path);
        }
        return true;
    }
    bool chdir(const MemeValue &path) { return chdir(path.to_string()); }
    bool jao(const std::string &path) { return chdir(path); }
    bool jao(const MemeValue &path) { return chdir(path); }
};

inline FileModule file;
inline FileModule dastavez;
inline FileModule &fs = file;
inline SystummModule sys;
inline SystummModule os;
inline SystummModule systumm;

// ==========================================
// 12. Multithreading (dhaga / thread)
// ==========================================

struct MemeThreadHandle {
    std::shared_ptr<std::thread> th;
    std::shared_ptr<MemeValue> result = std::make_shared<MemeValue>();
    std::shared_ptr<std::atomic<bool>> done = std::make_shared<std::atomic<bool>>(false);
    std::shared_ptr<std::atomic<bool>> joined = std::make_shared<std::atomic<bool>>(false);
    std::string threadId;

    MemeThreadHandle *operator->() { return this; }
    const MemeThreadHandle *operator->() const { return this; }

    MemeValue join() {
        if (th && th->joinable() && !joined->exchange(true)) {
            th->join();
        }
        return *result;
    }
    MemeValue rok() { return join(); }
    MemeValue jod() { return join(); }
    MemeValue wait() { return join(); }

    void detach() {
        if (th && th->joinable() && !joined->exchange(true)) {
            th->detach();
        }
    }

    bool is_done() const {
        return done->load();
    }
    bool khatam() const { return is_done(); }
    bool chal_raha() const { return !is_done(); }
    bool is_alive() const { return !is_done(); }
};

struct MemeMutex {
    std::shared_ptr<std::recursive_mutex> m = std::make_shared<std::recursive_mutex>();

    MemeMutex *operator->() { return this; }
    const MemeMutex *operator->() const { return this; }

    void lock() { m->lock(); }
    void pakad() { lock(); }
    void band() { lock(); }

    void unlock() { m->unlock(); }
    void chhod() { unlock(); }
    void khol() { unlock(); }

    bool try_lock() { return m->try_lock(); }
    bool koshish() { return try_lock(); }

    template<typename F>
    auto surakshit(F &&f) {
        std::lock_guard<std::recursive_mutex> g(*m);
        return f();
    }
    template<typename F>
    auto with_lock(F &&f) {
        return surakshit(std::forward<F>(f));
    }
};

struct DhagaModule {
    DhagaModule *operator->() { return this; }
    const DhagaModule *operator->() const { return this; }

    int64_t cores() const {
        return static_cast<int64_t>(std::max(1u, std::thread::hardware_concurrency()));
    }
    int64_t aukaat() const { return cores(); }

    void sleep(int64_t ms) const {
        if (ms > 0) std::this_thread::sleep_for(std::chrono::milliseconds(ms));
    }
    void sleep(const MemeValue &ms) const { sleep(ms.as_int()); }
    void so_ja(int64_t ms) const { sleep(ms); }
    void so_ja(const MemeValue &ms) const { sleep(ms); }

    template<typename Callable, typename... Args>
    MemeThreadHandle chala(Callable &&fn, Args&&... args) {
        static std::atomic<uint64_t> threadCounter{1};
        MemeThreadHandle h;
        h.threadId = "dhaga-" + std::to_string(threadCounter++);
        auto resPtr = h.result;
        auto donePtr = h.done;

        h.th = std::shared_ptr<std::thread>(
            new std::thread([fn, resPtr, donePtr, ...fArgs = std::forward<Args>(args)]() mutable {
                try {
                    if constexpr (std::is_invocable_v<Callable, Args...>) {
                        if constexpr (std::is_same_v<std::invoke_result_t<Callable, Args...>, void>) {
                            fn(fArgs...);
                            *resPtr = MemeValue();
                        } else {
                            *resPtr = MemeValue(fn(fArgs...));
                        }
                    } else if constexpr (std::is_invocable_v<Callable>) {
                        if constexpr (std::is_same_v<std::invoke_result_t<Callable>, void>) {
                            fn();
                            *resPtr = MemeValue();
                        } else {
                            *resPtr = MemeValue(fn());
                        }
                    }
                } catch (const std::exception &e) {
                    std::cerr << "[DHAGA EXCEPTION] " << e.what() << std::endl;
                } catch (...) {
                    std::cerr << "[DHAGA UNKNOWN EXCEPTION]" << std::endl;
                }
                donePtr->store(true);
            }),
            [](std::thread *t) {
                if (t) {
                    if (t->joinable()) {
                        try { t->detach(); } catch (...) {}
                    }
                    delete t;
                }
            }
        );

        return h;
    }

    template<typename Callable, typename... Args>
    MemeThreadHandle spawn(Callable &&fn, Args&&... args) {
        return chala(std::forward<Callable>(fn), std::forward<Args>(args)...);
    }

    template<typename ListType>
    MemeValue sab(const ListType &fnList) {
        std::vector<MemeThreadHandle> handles;
        for (const auto &fn : fnList) {
            handles.push_back(chala(fn));
        }
        std::vector<MemeValue> results;
        for (auto &h : handles) {
            results.push_back(h.join());
        }
        return MemeValue(results);
    }

    template<typename ListType>
    MemeValue all(const ListType &fnList) {
        return sab(fnList);
    }

    MemeMutex tala() {
        return MemeMutex();
    }
    MemeMutex mutex() { return tala(); }
};

inline DhagaModule dhaga;
inline DhagaModule thread;

// ==========================================
// Socket Primitives & Net Module
// ==========================================

struct MemeSocket {
    std::shared_ptr<int> fd_ptr;
    std::string peer_ip;
    int peer_port = 0;
    mutable bool is_closed = false;

    MemeSocket() = default;
    MemeSocket(int fd, std::string ip, int port)
        : fd_ptr(std::shared_ptr<int>(new int(fd), [](int *p) {
            if (p) {
                if (*p >= 0) meme_close_sock(*p);
                delete p;
            }
        })), peer_ip(std::move(ip)), peer_port(port), is_closed(fd < 0) {}

    int get_fd() const { return (fd_ptr && !is_closed) ? *fd_ptr : -1; }

    int64_t send(const std::string &data) const {
        int fd = get_fd();
        if (fd < 0) return -1LL;
#ifdef _WIN32
        int n = ::send(static_cast<SOCKET>(fd), data.data(), static_cast<int>(data.size()), 0);
#else
        ssize_t n = ::send(fd, data.data(), data.size(), 0);
#endif
        return static_cast<int64_t>(n);
    }
    int64_t send(const MemeValue &val) const;

    std::string recv(int64_t max_bytes = 4096, int64_t timeout_ms = -1) const {
        int fd = get_fd();
        if (fd < 0 || max_bytes <= 0) return "";
        if (timeout_ms >= 0) {
#ifdef _WIN32
            fd_set rfds;
            FD_ZERO(&rfds);
            FD_SET(static_cast<SOCKET>(fd), &rfds);
            struct timeval tv;
            tv.tv_sec = static_cast<long>(timeout_ms / 1000);
            tv.tv_usec = static_cast<long>((timeout_ms % 1000) * 1000);
            int ret = ::select(0, &rfds, nullptr, nullptr, &tv);
            if (ret <= 0) return "";
#else
            struct pollfd pfd;
            pfd.fd = fd;
            pfd.events = POLLIN;
            int ret = ::poll(&pfd, 1, static_cast<int>(timeout_ms));
            if (ret <= 0) return "";
            if (pfd.revents & (POLLHUP | POLLERR)) {
                is_closed = true;
                return "";
            }
            if (!(pfd.revents & POLLIN)) {
                return "";
            }
#endif
        }
        std::vector<char> buf(static_cast<size_t>(max_bytes));
#ifdef _WIN32
        int n = ::recv(static_cast<SOCKET>(fd), buf.data(), static_cast<int>(buf.size()), 0);
        if (n <= 0) {
            int err = WSAGetLastError();
            if (n == 0 || (err != WSAEWOULDBLOCK && err != WSAEINTR)) {
                is_closed = true;
            }
            return "";
        }
#else
        ssize_t n = ::recv(fd, buf.data(), buf.size(), 0);
        if (n <= 0) {
            if (n == 0 || (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
                is_closed = true;
            }
            return "";
        }
#endif
        return std::string(buf.data(), static_cast<size_t>(n));
    }
    std::string recv(const MemeValue &mb) const;
    std::string recv(const MemeValue &mb, const MemeValue &to) const;

    bool close() const {
        if (!is_closed && fd_ptr && *fd_ptr >= 0) {
            meme_close_sock(*fd_ptr);
            *fd_ptr = -1;
            is_closed = true;
            return true;
        }
        is_closed = true;
        return false;
    }

    bool is_valid() const {
        return !is_closed && get_fd() >= 0;
    }

    bool is_closed_fn() const {
        return is_closed || get_fd() < 0;
    }

    void set_nonblocking(bool nb) {
        int fd = get_fd();
        if (fd < 0) return;
#ifdef _WIN32
        u_long mode = nb ? 1UL : 0UL;
        ::ioctlsocket(static_cast<SOCKET>(fd), FIONBIO, &mode);
#else
        int flags = fcntl(fd, F_GETFL, 0);
        if (flags < 0) return;
        if (nb) flags |= O_NONBLOCK;
        else flags &= ~O_NONBLOCK;
        fcntl(fd, F_SETFL, flags);
#endif
    }

    void set_timeout(int64_t ms) {
        int fd = get_fd();
        if (fd < 0) return;
#ifdef _WIN32
        DWORD tv = static_cast<DWORD>(ms);
        setsockopt(static_cast<SOCKET>(fd), SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&tv), sizeof(tv));
        setsockopt(static_cast<SOCKET>(fd), SOL_SOCKET, SO_SNDTIMEO, reinterpret_cast<const char*>(&tv), sizeof(tv));
#else
        struct timeval tv;
        tv.tv_sec = ms / 1000;
        tv.tv_usec = (ms % 1000) * 1000;
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
#endif
    }
};

struct MemeServerSocket {
    std::shared_ptr<int> fd_ptr;
    int port = 0;
    mutable bool is_closed = false;

    MemeServerSocket() = default;
    MemeServerSocket(int fd, int p)
        : fd_ptr(std::shared_ptr<int>(new int(fd), [](int *ptr) {
            if (ptr) {
                if (*ptr >= 0) meme_close_sock(*ptr);
                delete ptr;
            }
        })), port(p), is_closed(fd < 0) {}

    int get_fd() const { return (fd_ptr && !is_closed) ? *fd_ptr : -1; }

    MemeValue accept(int64_t timeout_ms = -1) const;
    MemeValue accept(const MemeValue &to) const;

    bool close() const {
        if (!is_closed && fd_ptr && *fd_ptr >= 0) {
            meme_close_sock(*fd_ptr);
            *fd_ptr = -1;
            is_closed = true;
            return true;
        }
        is_closed = true;
        return false;
    }

    bool is_valid() const {
        return !is_closed && get_fd() >= 0;
    }

    bool is_closed_fn() const {
        return is_closed || get_fd() < 0;
    }
};

inline MemeValue::MemeValue(const MemeSocket &sock) : type(TYPE_OBJECT), sock_val(std::make_shared<MemeSocket>(sock)) {}
inline MemeValue::MemeValue(const MemeServerSocket &srv) : type(TYPE_OBJECT), srv_sock_val(std::make_shared<MemeServerSocket>(srv)) {}

inline int64_t MemeValue::send(const MemeValue &data) const {
    if (sock_val) return sock_val->send(data.to_string());
    return -1LL;
}
inline int64_t MemeValue::send(const std::string &data) const {
    if (sock_val) return sock_val->send(data);
    return -1LL;
}
inline MemeValue MemeValue::recv(int64_t max_bytes, int64_t timeout_ms) const {
    if (sock_val) return MemeValue(sock_val->recv(max_bytes, timeout_ms));
    return MemeValue("");
}
inline MemeValue MemeValue::recv(const MemeValue &mb) const {
    if (sock_val) return MemeValue(sock_val->recv(mb.to_int(), -1));
    return MemeValue("");
}
inline MemeValue MemeValue::recv(const MemeValue &mb, const MemeValue &to) const {
    if (sock_val) return MemeValue(sock_val->recv(mb.to_int(), to.to_int()));
    return MemeValue("");
}
inline MemeValue MemeValue::accept(int64_t timeout_ms) const {
    if (srv_sock_val) return srv_sock_val->accept(timeout_ms);
    return MemeValue();
}
inline MemeValue MemeValue::accept(const MemeValue &to) const {
    if (srv_sock_val) return srv_sock_val->accept(to.to_int());
    return MemeValue();
}
inline bool MemeValue::close() const {
    if (sock_val) return sock_val->close();
    if (srv_sock_val) return srv_sock_val->close();
    return false;
}

template <typename T>
inline T meme_pop(std::vector<T> &vec, int64_t idx = -1) {
    if (vec.empty()) return T();
    if (idx < 0) idx += static_cast<int64_t>(vec.size());
    if (idx < 0 || static_cast<size_t>(idx) >= vec.size()) {
        idx = static_cast<int64_t>(vec.size()) - 1;
    }
    T item = std::move(vec[static_cast<size_t>(idx)]);
    vec.erase(vec.begin() + static_cast<size_t>(idx));
    return item;
}

template <typename T>
inline T meme_pop(std::vector<T> *vec, int64_t idx = -1) {
    if (!vec) return T();
    return meme_pop(*vec, idx);
}

template <typename T>
inline T meme_pop(std::shared_ptr<std::vector<T>> &vecPtr, int64_t idx = -1) {
    if (!vecPtr) return T();
    return meme_pop(*vecPtr, idx);
}

template <typename T>
inline T meme_pop(const std::shared_ptr<std::vector<T>> &vecPtr, int64_t idx = -1) {
    if (!vecPtr) return T();
    return meme_pop(*vecPtr, idx);
}

inline MemeValue MemeValue::pop(int64_t idx) const {
    if (type == TYPE_LIST && list_data && !list_data->empty()) {
        return meme_pop(*list_data, idx);
    }
    return MemeValue();
}
inline MemeValue MemeValue::pop(const MemeValue &idx) const {
    return pop(idx.to_int());
}

inline MemeValue meme_pop(MemeValue &val, int64_t idx = -1) {
    return val.pop(idx);
}

inline MemeValue meme_pop(const MemeValue &val, int64_t idx = -1) {
    return val.pop(idx);
}
inline bool MemeValue::is_valid() const {
    if (sock_val) return sock_val->is_valid();
    if (srv_sock_val) return srv_sock_val->is_valid();
    return type != TYPE_NALLA;
}
inline bool MemeValue::is_closed() const {
    if (sock_val) return sock_val->is_closed_fn();
    if (srv_sock_val) return srv_sock_val->is_closed_fn();
    return true;
}
inline void MemeValue::set_nonblocking(bool nb) const {
    if (sock_val) sock_val->set_nonblocking(nb);
}
inline void MemeValue::set_nonblocking(const MemeValue &nb) const {
    if (sock_val) sock_val->set_nonblocking(nb.is_truthy());
}
inline void MemeValue::set_timeout(int64_t ms) const {
    if (sock_val) sock_val->set_timeout(ms);
}
inline void MemeValue::set_timeout(const MemeValue &ms) const {
    if (sock_val) sock_val->set_timeout(ms.to_int());
}
inline int64_t MemeValue::get_fd() const {
    if (sock_val) return sock_val->get_fd();
    if (srv_sock_val) return srv_sock_val->get_fd();
    return -1LL;
}
inline std::string MemeValue::get_peer_ip() const {
    if (sock_val) return sock_val->peer_ip;
    return "";
}
inline int64_t MemeValue::get_peer_port() const {
    if (sock_val) return sock_val->peer_port;
    if (srv_sock_val) return srv_sock_val->port;
    return 0LL;
}

inline int64_t MemeSocket::send(const MemeValue &val) const {
    return send(val.to_string());
}
inline std::string MemeSocket::recv(const MemeValue &mb) const {
    return recv(mb.to_int(), -1);
}
inline std::string MemeSocket::recv(const MemeValue &mb, const MemeValue &to) const {
    return recv(mb.to_int(), to.to_int());
}
inline MemeValue MemeServerSocket::accept(const MemeValue &to) const {
    return accept(to.to_int());
}

inline MemeValue MemeServerSocket::accept(int64_t timeout_ms) const {
    int sfd = get_fd();
    if (sfd < 0) return MemeValue();
    if (timeout_ms >= 0) {
#ifdef _WIN32
        fd_set rfds;
        FD_ZERO(&rfds);
        FD_SET(static_cast<SOCKET>(sfd), &rfds);
        struct timeval tv;
        tv.tv_sec = static_cast<long>(timeout_ms / 1000);
        tv.tv_usec = static_cast<long>((timeout_ms % 1000) * 1000);
        int ret = ::select(0, &rfds, nullptr, nullptr, &tv);
        if (ret <= 0) {
            return MemeValue();
        }
#else
        struct pollfd pfd;
        pfd.fd = sfd;
        pfd.events = POLLIN;
        int ret = ::poll(&pfd, 1, static_cast<int>(timeout_ms));
        if (ret <= 0 || !(pfd.revents & POLLIN)) {
            return MemeValue();
        }
#endif
    }
    sockaddr_in csin;
    socklen_t clen = sizeof(csin);
#ifdef _WIN32
    SOCKET csock = ::accept(static_cast<SOCKET>(sfd), (sockaddr*)&csin, &clen);
    if (csock == INVALID_SOCKET) {
        return MemeValue();
    }
    int cfd = static_cast<int>(csock);
    int flag = 1;
    setsockopt(csock, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&flag), sizeof(flag));
#else
    int cfd = ::accept(sfd, (sockaddr*)&csin, &clen);
    if (cfd < 0) {
        return MemeValue();
    }
    int flag = 1;
    setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, &flag, sizeof(flag));
#endif

    char ipStr[INET_ADDRSTRLEN] = "127.0.0.1";
    inet_ntop(AF_INET, &csin.sin_addr, ipStr, sizeof(ipStr));
    int cport = ntohs(csin.sin_port);

    return MemeValue(MemeSocket(cfd, std::string(ipStr), cport));
}

struct NetModule {
    NetModule *operator->() { return this; }
    const NetModule *operator->() const { return this; }

    MemeValue listen(const std::string &host, int64_t port, int64_t backlog = 128) {
        meme_ensure_wsa();
#ifdef _WIN32
        SOCKET ssock = ::socket(AF_INET, SOCK_STREAM, 0);
        if (ssock == INVALID_SOCKET) {
            throw std::runtime_error("Socket create fail ho gaya!");
        }
        int sfd = static_cast<int>(ssock);
        int opt = 1;
        setsockopt(ssock, SOL_SOCKET, SO_REUSEADDR, reinterpret_cast<const char*>(&opt), sizeof(opt));
#else
        int sfd = ::socket(AF_INET, SOCK_STREAM, 0);
        if (sfd < 0) {
            throw std::runtime_error("Socket create fail ho gaya!");
        }
        int opt = 1;
        setsockopt(sfd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));
#ifdef SO_REUSEPORT
        setsockopt(sfd, SOL_SOCKET, SO_REUSEPORT, &opt, sizeof(opt));
#endif
#endif
        sockaddr_in sin;
        std::memset(&sin, 0, sizeof(sin));
        sin.sin_family = AF_INET;
        sin.sin_port = htons(static_cast<uint16_t>(port));
        if (host.empty() || host == "0.0.0.0" || host == "localhost") {
            sin.sin_addr.s_addr = (host == "localhost") ? inet_addr("127.0.0.1") : INADDR_ANY;
        } else {
            inet_pton(AF_INET, host.c_str(), &sin.sin_addr);
        }

        if (::bind(sfd, (sockaddr*)&sin, sizeof(sin)) != 0) {
            meme_close_sock(sfd);
            throw std::runtime_error("Port " + std::to_string(port) + " bind fail ho gaya!");
        }
        if (::listen(sfd, static_cast<int>(backlog)) != 0) {
            meme_close_sock(sfd);
            throw std::runtime_error("Port " + std::to_string(port) + " listen fail ho gaya!");
        }

        return MemeValue(MemeServerSocket(sfd, static_cast<int>(port)));
    }
    MemeValue listen(int64_t port, const std::string &host = "0.0.0.0", int64_t backlog = 128) {
        return listen(host, port, backlog);
    }
    MemeValue listen(const MemeValue &a, const MemeValue &b) {
        if (a.type == MemeValue::TYPE_INT || a.type == MemeValue::TYPE_FLOAT) {
            return listen(b.to_string(), a.to_int(), 128);
        }
        return listen(a.to_string(), b.to_int(), 128);
    }
    MemeValue listen(const MemeValue &a) {
        if (a.type == MemeValue::TYPE_INT || a.type == MemeValue::TYPE_FLOAT) {
            return listen("0.0.0.0", a.to_int(), 128);
        }
        return listen(a.to_string(), 8080, 128);
    }
    MemeValue listen(const MemeValue &a, const MemeValue &b, const MemeValue &c) {
        if (a.type == MemeValue::TYPE_INT || a.type == MemeValue::TYPE_FLOAT) {
            return listen(b.to_string(), a.to_int(), c.to_int());
        }
        return listen(a.to_string(), b.to_int(), c.to_int());
    }

    MemeValue connect(const std::string &host, int64_t port, int64_t timeout_ms = 5000) {
        meme_ensure_wsa();
#ifdef _WIN32
        SOCKET csock = ::socket(AF_INET, SOCK_STREAM, 0);
        if (csock == INVALID_SOCKET) {
            throw std::runtime_error("Client socket create fail ho gaya!");
        }
        int cfd = static_cast<int>(csock);
        int flag = 1;
        setsockopt(csock, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&flag), sizeof(flag));
#else
        int cfd = ::socket(AF_INET, SOCK_STREAM, 0);
        if (cfd < 0) {
            throw std::runtime_error("Client socket create fail ho gaya!");
        }
        int flag = 1;
        setsockopt(cfd, IPPROTO_TCP, TCP_NODELAY, &flag, sizeof(flag));
#endif

        sockaddr_in sin;
        std::memset(&sin, 0, sizeof(sin));
        sin.sin_family = AF_INET;
        sin.sin_port = htons(static_cast<uint16_t>(port));

        std::string targetHost = (host == "localhost") ? "127.0.0.1" : host;
        if (inet_pton(AF_INET, targetHost.c_str(), &sin.sin_addr) <= 0) {
            struct hostent *he = gethostbyname(targetHost.c_str());
            if (!he || !he->h_addr_list[0]) {
                meme_close_sock(cfd);
                throw std::runtime_error("Host resolve fail: " + host);
            }
            std::memcpy(&sin.sin_addr, he->h_addr_list[0], he->h_length);
        }

        if (timeout_ms > 0) {
#ifdef _WIN32
            u_long mode = 1UL;
            ::ioctlsocket(static_cast<SOCKET>(cfd), FIONBIO, &mode);
            int res = ::connect(static_cast<SOCKET>(cfd), (sockaddr*)&sin, sizeof(sin));
            if (res == SOCKET_ERROR) {
                int werr = WSAGetLastError();
                if (werr == WSAEWOULDBLOCK || werr == WSAEINPROGRESS) {
                    fd_set wfds, efds;
                    FD_ZERO(&wfds);
                    FD_ZERO(&efds);
                    FD_SET(static_cast<SOCKET>(cfd), &wfds);
                    FD_SET(static_cast<SOCKET>(cfd), &efds);
                    struct timeval tv;
                    tv.tv_sec = static_cast<long>(timeout_ms / 1000);
                    tv.tv_usec = static_cast<long>((timeout_ms % 1000) * 1000);
                    int pret = ::select(0, nullptr, &wfds, &efds, &tv);
                    if (pret <= 0 || FD_ISSET(static_cast<SOCKET>(cfd), &efds)) {
                        meme_close_sock(cfd);
                        throw std::runtime_error("Connect timeout ho gaya: " + host + ":" + std::to_string(port));
                    }
                    int err = 0;
                    socklen_t elen = sizeof(err);
                    getsockopt(static_cast<SOCKET>(cfd), SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&err), &elen);
                    if (err != 0) {
                        meme_close_sock(cfd);
                        throw std::runtime_error("Connection reject ho gaya: " + host + ":" + std::to_string(port));
                    }
                } else {
                    meme_close_sock(cfd);
                    throw std::runtime_error("Connect fail ho gaya: " + host + ":" + std::to_string(port));
                }
            }
            mode = 0UL;
            ::ioctlsocket(static_cast<SOCKET>(cfd), FIONBIO, &mode);
#else
            int flags = fcntl(cfd, F_GETFL, 0);
            fcntl(cfd, F_SETFL, flags | O_NONBLOCK);
            int res = ::connect(cfd, (sockaddr*)&sin, sizeof(sin));
            if (res < 0 && errno == EINPROGRESS) {
                struct pollfd pfd;
                pfd.fd = cfd;
                pfd.events = POLLOUT;
                int pret = ::poll(&pfd, 1, static_cast<int>(timeout_ms));
                if (pret <= 0) {
                    meme_close_sock(cfd);
                    throw std::runtime_error("Connect timeout ho gaya: " + host + ":" + std::to_string(port));
                }
                int err = 0;
                socklen_t elen = sizeof(err);
                getsockopt(cfd, SOL_SOCKET, SO_ERROR, &err, &elen);
                if (err != 0) {
                    meme_close_sock(cfd);
                    throw std::runtime_error("Connection reject ho gaya: " + host + ":" + std::to_string(port));
                }
            } else if (res < 0) {
                meme_close_sock(cfd);
                throw std::runtime_error("Connect fail ho gaya: " + host + ":" + std::to_string(port));
            }
            fcntl(cfd, F_SETFL, flags);
#endif
        } else {
            if (::connect(cfd, (sockaddr*)&sin, sizeof(sin)) != 0) {
                meme_close_sock(cfd);
                throw std::runtime_error("Connect fail ho gaya: " + host + ":" + std::to_string(port));
            }
        }

        return MemeValue(MemeSocket(cfd, targetHost, static_cast<int>(port)));
    }
    MemeValue connect(const MemeValue &h, const MemeValue &p) {
        return connect(h.to_string(), p.to_int(), 5000);
    }
    MemeValue connect(const MemeValue &h, const MemeValue &p, const MemeValue &t) {
        return connect(h.to_string(), p.to_int(), t.to_int());
    }
};

inline NetModule net;
inline NetModule m_socket;

inline MemeValue &MemeValue::operator[](const std::string &key) {
    if (sock_val) {
        inner_val = std::make_shared<MemeValue>();
        if (key == "fd") {
            inner_val->type = TYPE_INT;
            inner_val->i_val = sock_val->get_fd();
        } else if (key == "peer_ip") {
            inner_val->type = TYPE_STRING;
            inner_val->s_val = sock_val->peer_ip;
        } else if (key == "peer_port") {
            inner_val->type = TYPE_INT;
            inner_val->i_val = sock_val->peer_port;
        } else if (key == "is_closed") {
            inner_val->type = TYPE_BOOL;
            inner_val->b_val = sock_val->is_closed_fn();
        }
        return *inner_val;
    }
    if (srv_sock_val) {
        inner_val = std::make_shared<MemeValue>();
        if (key == "fd") {
            inner_val->type = TYPE_INT;
            inner_val->i_val = srv_sock_val->get_fd();
        } else if (key == "port") {
            inner_val->type = TYPE_INT;
            inner_val->i_val = srv_sock_val->port;
        } else if (key == "is_closed") {
            inner_val->type = TYPE_BOOL;
            inner_val->b_val = srv_sock_val->is_closed_fn();
        }
        return *inner_val;
    }
    if (type != TYPE_MAP) {
        type = TYPE_MAP;
    }
    ensure_map();
    auto it = map_data->map_val.find(key);
    if (it != map_data->map_val.end()) {
        return it->second;
    }
    map_data->map_keys.push_back(key);
    return map_data->map_val[key];
}

inline MemeValue &MemeValue::operator[](const std::string &key) const {
    return const_cast<MemeValue *>(this)->operator[](key);
}

inline MemeValue &MemeValue::operator[](const char *key) {
    return (*this)[std::string(key ? key : "")];
}

inline MemeValue &MemeValue::operator[](const char *key) const {
    return const_cast<MemeValue *>(this)->operator[](std::string(key ? key : ""));
}

inline MemeValue::MemeValue(const MemeMutex &mtx) : type(TYPE_OBJECT), mtx_val(std::make_shared<MemeMutex>(mtx)) {}
inline void MemeValue::lock() const { if (mtx_val) mtx_val->lock(); }
inline void MemeValue::unlock() const { if (mtx_val) mtx_val->unlock(); }
inline bool MemeValue::try_lock() const { return mtx_val ? mtx_val->try_lock() : false; }

inline MemeValue::MemeValue(const MemeThreadHandle &th) : type(TYPE_OBJECT), th_val(std::make_shared<MemeThreadHandle>(th)) {}
inline MemeValue MemeValue::join() const { return th_val ? th_val->join() : MemeValue(); }
inline bool MemeValue::is_done() const { return th_val ? th_val->is_done() : true; }

template<typename F>
auto MemeValue::surakshit(F &&f) const {
    if (mtx_val) return mtx_val->surakshit(std::forward<F>(f));
    return f();
}
template<typename F>
auto MemeValue::with_lock(F &&f) const {
    return surakshit(std::forward<F>(f));
}

inline std::vector<std::pair<std::string, std::string>> parseDotEnvLines(const std::string &content)
{
    std::vector<std::pair<std::string, std::string>> result;
    std::istringstream stream(content);
    std::string line;
    std::unordered_map<std::string, std::string> localVars;

    while (std::getline(stream, line))
    {
        if (!line.empty() && line.back() == '\r') line.pop_back();

        size_t start = line.find_first_not_of(" \t");
        if (start == std::string::npos) continue;
        if (line[start] == '#') continue;

        if (line.compare(start, 7, "export ") == 0)
        {
            start += 7;
            start = line.find_first_not_of(" \t", start);
            if (start == std::string::npos) continue;
        }

        size_t eq = line.find('=', start);
        if (eq == std::string::npos) continue;

        std::string key = line.substr(start, eq - start);
        size_t keyEnd = key.find_last_not_of(" \t");
        if (keyEnd == std::string::npos) continue;
        key = key.substr(0, keyEnd + 1);

        std::string rawVal = line.substr(eq + 1);
        size_t valStart = rawVal.find_first_not_of(" \t");
        std::string val = "";

        if (valStart != std::string::npos)
        {
            char firstChar = rawVal[valStart];
            if (firstChar == '"')
            {
                size_t i = valStart + 1;
                while (i < rawVal.size())
                {
                    if (rawVal[i] == '\\' && i + 1 < rawVal.size())
                    {
                        char next = rawVal[i + 1];
                        if (next == 'n') val += '\n';
                        else if (next == 't') val += '\t';
                        else if (next == 'r') val += '\r';
                        else if (next == '"') val += '"';
                        else if (next == '\\') val += '\\';
                        else { val += '\\'; val += next; }
                        i += 2;
                    }
                    else if (rawVal[i] == '"')
                    {
                        break;
                    }
                    else
                    {
                        val += rawVal[i++];
                    }
                }
            }
            else if (firstChar == '\'')
            {
                size_t closeQuote = rawVal.find('\'', valStart + 1);
                if (closeQuote != std::string::npos)
                {
                    val = rawVal.substr(valStart + 1, closeQuote - (valStart + 1));
                }
                else
                {
                    val = rawVal.substr(valStart + 1);
                }
            }
            else
            {
                std::string sub = rawVal.substr(valStart);
                size_t hashPos = std::string::npos;
                for (size_t i = 0; i < sub.size(); ++i)
                {
                    if (sub[i] == '#' && (i > 0 && (sub[i - 1] == ' ' || sub[i - 1] == '\t')))
                    {
                        hashPos = i - 1;
                        break;
                    }
                }
                if (hashPos != std::string::npos)
                {
                    sub = sub.substr(0, hashPos);
                }
                size_t lastNonSpace = sub.find_last_not_of(" \t");
                if (lastNonSpace != std::string::npos)
                {
                    val = sub.substr(0, lastNonSpace + 1);
                }
                else
                {
                    val = "";
                }
            }
        }

        std::string expanded = "";
        for (size_t i = 0; i < val.size(); ++i)
        {
            if (val[i] == '$' && i + 1 < val.size())
            {
                if (val[i + 1] == '{')
                {
                    size_t closeBrace = val.find('}', i + 2);
                    if (closeBrace != std::string::npos)
                    {
                        std::string varName = val.substr(i + 2, closeBrace - (i + 2));
                        if (localVars.find(varName) != localVars.end())
                        {
                            expanded += localVars[varName];
                        }
                        else
                        {
                            const char *envVal = std::getenv(varName.c_str());
                            if (envVal) expanded += envVal;
                        }
                        i = closeBrace;
                        continue;
                    }
                }
                else if (std::isalpha(static_cast<unsigned char>(val[i + 1])) || val[i + 1] == '_')
                {
                    size_t varEnd = i + 1;
                    while (varEnd < val.size() && (std::isalnum(static_cast<unsigned char>(val[varEnd])) || val[varEnd] == '_'))
                    {
                        varEnd++;
                    }
                    std::string varName = val.substr(i + 1, varEnd - (i + 1));
                    if (localVars.find(varName) != localVars.end())
                    {
                        expanded += localVars[varName];
                    }
                    else
                    {
                        const char *envVal = std::getenv(varName.c_str());
                        if (envVal) expanded += envVal;
                    }
                    i = varEnd - 1;
                    continue;
                }
            }
            expanded += val[i];
        }

        localVars[key] = expanded;
        result.push_back({key, expanded});
    }

    return result;
}

struct EnvModule {
    EnvModule *operator->() { return this; }
    const EnvModule *operator->() const { return this; }

    std::string get(const std::string &key, const std::string &def = "") const {
        const char *v = std::getenv(key.c_str());
        return v ? std::string(v) : def;
    }
    std::string get(const char *key, const char *def = "") const {
        return get(std::string(key ? key : ""), std::string(def ? def : ""));
    }
    MemeValue get(const MemeValue &key, const MemeValue &def = MemeValue("")) const {
        return MemeValue(get(key.to_string(), def.to_string()));
    }
    std::string la(const std::string &key, const std::string &def = "") const { return get(key, def); }
    std::string la(const char *key, const char *def = "") const { return get(key, def); }
    MemeValue la(const MemeValue &key, const MemeValue &def = MemeValue("")) const { return get(key, def); }

    std::string operator()(const std::string &key, const std::string &def = "") const { return get(key, def); }
    std::string operator()(const char *key, const char *def = "") const { return get(key, def); }
    MemeValue operator()(const MemeValue &key, const MemeValue &def = MemeValue("")) const { return get(key, def); }

    bool set(const std::string &key, const std::string &val) {
#ifdef _WIN32
        return _putenv_s(key.c_str(), val.c_str()) == 0;
#else
        return setenv(key.c_str(), val.c_str(), 1) == 0;
#endif
    }
    bool set(const char *key, const char *val) {
        return set(std::string(key ? key : ""), std::string(val ? val : ""));
    }
    bool set(const MemeValue &key, const MemeValue &val) {
        return set(key.to_string(), val.to_string());
    }
    bool rakh(const std::string &key, const std::string &val) { return set(key, val); }
    bool rakh(const char *key, const char *val) { return set(key, val); }
    bool rakh(const MemeValue &key, const MemeValue &val) { return set(key, val); }

    bool has(const std::string &key) const {
        return std::getenv(key.c_str()) != nullptr;
    }
    bool has(const char *key) const { return has(std::string(key ? key : "")); }
    bool has(const MemeValue &key) const { return has(key.to_string()); }
    bool hai(const std::string &key) const { return has(key); }
    bool hai(const char *key) const { return has(key); }
    bool hai(const MemeValue &key) const { return has(key); }
    bool contains(const std::string &key) const { return has(key); }
    bool contains(const char *key) const { return has(key); }
    bool contains(const MemeValue &key) const { return has(key); }

    bool del(const std::string &key) {
#ifdef _WIN32
        return _putenv((key + "=").c_str()) == 0;
#else
        return unsetenv(key.c_str()) == 0;
#endif
    }
    bool del(const char *key) { return del(std::string(key ? key : "")); }
    bool del(const MemeValue &key) { return del(key.to_string()); }
    bool m_delete(const std::string &key) { return del(key); }
    bool m_delete(const char *key) { return del(key); }
    bool m_delete(const MemeValue &key) { return del(key); }
    bool hatao(const std::string &key) { return del(key); }
    bool hatao(const char *key) { return del(key); }
    bool hatao(const MemeValue &key) { return del(key); }
    bool unset(const std::string &key) { return del(key); }
    bool unset(const char *key) { return del(key); }
    bool unset(const MemeValue &key) { return del(key); }

    MemeValue all() const {
        MemeValue res;
        res.type = MemeValue::TYPE_MAP;
#if !defined(__EMSCRIPTEN__)
        char **curEnv = meme_environ;
        if (curEnv) {
            for (char **c = curEnv; *c; ++c) {
                std::string s(*c);
                size_t eq = s.find('=');
                if (eq != std::string::npos) {
                    res[s.substr(0, eq)] = MemeValue(s.substr(eq + 1));
                }
            }
        }
#endif
        return res;
    }
    MemeValue sab() const { return all(); }

    static MemeValue parse(const std::string &content) {
        auto pairs = parseDotEnvLines(content);
        MemeValue res;
        res.type = MemeValue::TYPE_MAP;
        for (const auto &p : pairs) {
            res[p.first] = MemeValue(p.second);
        }
        return res;
    }
    static MemeValue parse(const MemeValue &content) { return parse(content.to_string()); }
    static MemeValue samajh(const std::string &content) { return parse(content); }
    static MemeValue samajh(const MemeValue &content) { return parse(content); }

    MemeValue load(const std::string &path = ".env", bool overwrite = false) {
        std::filesystem::path p = path;
        if (!std::filesystem::exists(p)) {
            std::filesystem::path check = std::filesystem::current_path();
            while (!check.empty()) {
                if (std::filesystem::exists(check / path)) {
                    p = check / path;
                    break;
                }
                if (!check.has_relative_path() || check == check.parent_path()) break;
                check = check.parent_path();
            }
        }
        MemeValue res;
        res.type = MemeValue::TYPE_MAP;
        if (!std::filesystem::exists(p)) {
            return res;
        }
        std::ifstream f(p);
        if (!f.is_open()) {
            return res;
        }
        std::stringstream ss;
        ss << f.rdbuf();
        auto pairs = parseDotEnvLines(ss.str());
        for (const auto &kv : pairs) {
            bool shouldSet = overwrite || (std::getenv(kv.first.c_str()) == nullptr);
            if (shouldSet) {
#ifdef _WIN32
                _putenv_s(kv.first.c_str(), kv.second.c_str());
#else
                setenv(kv.first.c_str(), kv.second.c_str(), overwrite ? 1 : 0);
#endif
            }
            res[kv.first] = MemeValue(kv.second);
        }
        return res;
    }
    MemeValue load(const MemeValue &path, const MemeValue &overwrite = MemeValue(false)) {
        return load(path.to_string(), overwrite.is_truthy());
    }
    MemeValue chadhau(const std::string &path = ".env", bool overwrite = false) { return load(path, overwrite); }
    MemeValue chadhau(const MemeValue &path, const MemeValue &overwrite = MemeValue(false)) {
        return load(path.to_string(), overwrite.is_truthy());
    }

    void auto_load() {
        if (std::filesystem::exists(".env")) {
            load(".env", false);
        }
    }

    std::string operator[](const char *key) const { return get(std::string(key ? key : "")); }
    std::string operator[](const std::string &key) const { return get(key); }
    MemeValue operator[](const MemeValue &key) const { return get(key); }
};

inline EnvModule env;
inline EnvModule paryavaran;
inline EnvModule dotenv;

struct SamayModule {
    double ab() {
        return std::chrono::duration<double>(
            std::chrono::high_resolution_clock::now().time_since_epoch()).count();
    }
    double now() { return ab(); }
};

struct ItertoolsModule {
    ItertoolsModule *operator->() { return this; }
    const ItertoolsModule *operator->() const { return this; }

    template <typename N>
    auto repeat(bool val, N count) {
        std::vector<uint8_t> vec(static_cast<size_t>(count), val ? 1 : 0);
        return vec;
    }

    template <typename T, typename N>
    auto repeat(const T &val, N count) {
        std::vector<T> vec;
        vec.reserve(static_cast<size_t>(count));
        for (N i = 0; i < count; ++i) {
            vec.push_back(val);
        }
        return vec;
    }
};

struct RandomModule {
    mutable std::mutex mtx;
    mutable std::mt19937 gen{std::random_device{}()};

    double random() const {
        std::lock_guard<std::mutex> lock(mtx);
        std::uniform_real_distribution<double> dist(0.0, 1.0);
        return dist(gen);
    }
    double tukka() const { return random(); }

    template <typename A, typename B>
    int64_t randint(const A &a, const B &b) const {
        int64_t mn = static_cast<int64_t>(a);
        int64_t mx = static_cast<int64_t>(b);
        if (mn > mx) std::swap(mn, mx);
        std::lock_guard<std::mutex> lock(mtx);
        std::uniform_int_distribution<int64_t> dist(mn, mx);
        return dist(gen);
    }
    template <typename A, typename B>
    int64_t tukka_num(const A &a, const B &b) const { return randint(a, b); }

    template <typename A, typename B>
    double uniform(const A &a, const B &b) const {
        double mn = static_cast<double>(a);
        double mx = static_cast<double>(b);
        if (mn > mx) std::swap(mn, mx);
        std::lock_guard<std::mutex> lock(mtx);
        std::uniform_real_distribution<double> dist(mn, mx);
        return dist(gen);
    }

    std::string choice(const std::string &s) const {
        if (s.empty()) throw std::runtime_error("choice() cannot pick from an empty string!");
        std::lock_guard<std::mutex> lock(mtx);
        std::uniform_int_distribution<size_t> dist(0, s.size() - 1);
        return std::string(1, s[dist(gen)]);
    }
    template <typename T>
    T choice(const std::vector<T> &v) const {
        if (v.empty()) throw std::runtime_error("choice() cannot pick from an empty list!");
        std::lock_guard<std::mutex> lock(mtx);
        std::uniform_int_distribution<size_t> dist(0, v.size() - 1);
        return v[dist(gen)];
    }
    MemeValue choice(const MemeValue &v) const {
        if (v.type == MemeValue::TYPE_LIST) {
            if (!v.list_data || v.list_data->empty()) throw std::runtime_error("choice() cannot pick from an empty list!");
            std::lock_guard<std::mutex> lock(mtx);
            std::uniform_int_distribution<size_t> dist(0, v.list_data->size() - 1);
            return (*v.list_data)[dist(gen)];
        }
        if (v.type == MemeValue::TYPE_STRING) {
            return MemeValue(choice(v.s_val));
        }
        throw std::runtime_error("choice() requires a list or string!");
    }
    template <typename T>
    auto chun(const T &seq) const { return choice(seq); }

    template <typename T>
    std::vector<T> &shuffle(std::vector<T> &v) const {
        std::lock_guard<std::mutex> lock(mtx);
        std::shuffle(v.begin(), v.end(), gen);
        return v;
    }
    MemeValue shuffle(const MemeValue &v) const {
        if (v.type != MemeValue::TYPE_LIST || !v.list_data) {
            throw std::runtime_error("shuffle() requires a list!");
        }
        std::lock_guard<std::mutex> lock(mtx);
        std::shuffle(v.list_data->begin(), v.list_data->end(), gen);
        return v;
    }
    template <typename T>
    decltype(auto) phent(T &&v) const { return shuffle(std::forward<T>(v)); }

    template <typename T, typename K>
    std::vector<T> sample(const std::vector<T> &v, const K &kVal) const {
        int64_t k = static_cast<int64_t>(kVal);
        if (k < 0) throw std::runtime_error("sample count cannot be negative!");
        if (static_cast<size_t>(k) > v.size()) throw std::runtime_error("sample larger than population!");
        std::vector<T> pool = v;
        std::lock_guard<std::mutex> lock(mtx);
        std::shuffle(pool.begin(), pool.end(), gen);
        pool.resize(static_cast<size_t>(k));
        return pool;
    }
    template <typename K>
    MemeValue sample(const MemeValue &v, const K &kVal) const {
        int64_t k = static_cast<int64_t>(kVal);
        if (k < 0) throw std::runtime_error("sample count cannot be negative!");
        if (v.type != MemeValue::TYPE_LIST || !v.list_data) {
            throw std::runtime_error("sample() requires a list!");
        }
        if (static_cast<size_t>(k) > v.list_data->size()) throw std::runtime_error("sample larger than population!");
        auto out = std::make_shared<std::vector<MemeValue>>(*v.list_data);
        std::lock_guard<std::mutex> lock(mtx);
        std::shuffle(out->begin(), out->end(), gen);
        out->resize(static_cast<size_t>(k));
        return MemeValue(out);
    }
    template <typename T, typename K>
    auto namoona(const T &v, const K &k) const { return sample(v, k); }

    template <typename S>
    void seed(const S &s) const {
        uint32_t seedVal = static_cast<uint32_t>(static_cast<uint64_t>(static_cast<int64_t>(s)));
        std::lock_guard<std::mutex> lock(mtx);
        gen.seed(seedVal);
    }
    template <typename S>
    void beej(const S &s) const { seed(s); }
};

inline RandomModule m_random;
inline RandomModule &tukka = m_random;

struct MathModule {
    double pi = 3.14159265358979323846;
    double e = 2.71828182845904523536;
    double tau = 6.28318530717958647692;
    double inf = std::numeric_limits<double>::infinity();
    double nan = std::numeric_limits<double>::quiet_NaN();

    template <typename T> double sqrt(const T &x) const {
        double d = static_cast<double>(x);
        if (d < 0.0) throw std::runtime_error("Negative number ka square root nikaaloge? Math fail ho gaya!");
        return std::sqrt(d);
    }
    template <typename T> double jadd(const T &x) const { return sqrt(x); }
    template <typename T> double cbrt(const T &x) const { return std::cbrt(static_cast<double>(x)); }
    template <typename T, typename U> double pow(const T &b, const U &ex) const { return std::pow(static_cast<double>(b), static_cast<double>(ex)); }
    template <typename T, typename U> double taqat(const T &b, const U &ex) const { return pow(b, ex); }
    template <typename T> double exp(const T &x) const { return std::exp(static_cast<double>(x)); }
    template <typename T> double log(const T &x) const {
        double d = static_cast<double>(x);
        if (d <= 0.0) throw std::runtime_error("log sirf positive numbers ka nikalta hai!");
        return std::log(d);
    }
    template <typename T, typename U> double log(const T &x, const U &base) const {
        double d = static_cast<double>(x);
        double b = static_cast<double>(base);
        if (d <= 0.0) throw std::runtime_error("log sirf positive numbers ka nikalta hai!");
        if (b <= 0.0 || b == 1.0) throw std::runtime_error("Invalid log base!");
        return std::log(d) / std::log(b);
    }
    template <typename T> double ln(const T &x) const { return log(x); }
    template <typename T> double log2(const T &x) const {
        double d = static_cast<double>(x);
        if (d <= 0.0) throw std::runtime_error("log2 sirf positive numbers ka nikalta hai!");
        return std::log2(d);
    }
    template <typename T> double log10(const T &x) const {
        double d = static_cast<double>(x);
        if (d <= 0.0) throw std::runtime_error("log10 sirf positive numbers ka nikalta hai!");
        return std::log10(d);
    }
    template <typename T> double sin(const T &x) const { return std::sin(static_cast<double>(x)); }
    template <typename T> double cos(const T &x) const { return std::cos(static_cast<double>(x)); }
    template <typename T> double tan(const T &x) const { return std::tan(static_cast<double>(x)); }
    template <typename T> double asin(const T &x) const { return std::asin(static_cast<double>(x)); }
    template <typename T> double acos(const T &x) const { return std::acos(static_cast<double>(x)); }
    template <typename T> double atan(const T &x) const { return std::atan(static_cast<double>(x)); }
    template <typename T, typename U> double atan2(const T &y, const U &x) const { return std::atan2(static_cast<double>(y), static_cast<double>(x)); }
    template <typename T> double sinh(const T &x) const { return std::sinh(static_cast<double>(x)); }
    template <typename T> double cosh(const T &x) const { return std::cosh(static_cast<double>(x)); }
    template <typename T> double tanh(const T &x) const { return std::tanh(static_cast<double>(x)); }
    template <typename T> double asinh(const T &x) const { return std::asinh(static_cast<double>(x)); }
    template <typename T> double acosh(const T &x) const { return std::acosh(static_cast<double>(x)); }
    template <typename T> double atanh(const T &x) const { return std::atanh(static_cast<double>(x)); }
    template <typename T> double degrees(const T &x) const { return static_cast<double>(x) * (180.0 / 3.14159265358979323846); }
    template <typename T> double degree_bana(const T &x) const { return degrees(x); }
    template <typename T> double radians(const T &x) const { return static_cast<double>(x) * (3.14159265358979323846 / 180.0); }
    template <typename T> double radian_bana(const T &x) const { return radians(x); }
    template <typename T, typename U> double hypot(const T &a, const U &b) const { return std::hypot(static_cast<double>(a), static_cast<double>(b)); }

    template <typename T> auto abs(const T &x) const {
        if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
            if (x.type == MemeValue::TYPE_INT) return MemeValue(std::abs(x.i_val));
            return MemeValue(std::abs(x.as_double()));
        } else if constexpr (std::is_same_v<std::decay_t<T>, uint8_t>) {
            return x;
        } else {
            return std::abs(x);
        }
    }
    template <typename T> auto positive(const T &x) const { return abs(x); }

    template <typename T> int64_t round(const T &x) const { return static_cast<int64_t>(std::round(static_cast<double>(x))); }
    template <typename T, typename D> double round(const T &x, const D &digits) const {
        double factor = std::pow(10.0, static_cast<int>(static_cast<int64_t>(digits)));
        return std::round(static_cast<double>(x) * factor) / factor;
    }
    template <typename T> int64_t gol(const T &x) const { return round(x); }
    template <typename T, typename D> double gol(const T &x, const D &digits) const { return round(x, digits); }

    template <typename T> int64_t floor(const T &x) const { return static_cast<int64_t>(std::floor(static_cast<double>(x))); }
    template <typename T> int64_t niche(const T &x) const { return floor(x); }
    template <typename T> int64_t ceil(const T &x) const { return static_cast<int64_t>(std::ceil(static_cast<double>(x))); }
    template <typename T> int64_t upar(const T &x) const { return ceil(x); }
    template <typename T> int64_t trunc(const T &x) const { return static_cast<int64_t>(std::trunc(static_cast<double>(x))); }
    template <typename T> int64_t kaat(const T &x) const { return trunc(x); }

    template <typename A, typename B>
    auto min(const A &a, const B &b) const {
        using DA = std::decay_t<A>;
        using DB = std::decay_t<B>;
        if constexpr (std::is_integral_v<DA> && !std::is_same_v<DA, bool> &&
                      std::is_integral_v<DB> && !std::is_same_v<DB, bool>) {
            return std::min(static_cast<int64_t>(a), static_cast<int64_t>(b));
        } else if constexpr (std::is_same_v<DA, MemeValue> || std::is_same_v<DB, MemeValue>) {
            MemeValue va(a), vb(b);
            if (va.type == MemeValue::TYPE_INT && vb.type == MemeValue::TYPE_INT) {
                return MemeValue(std::min(va.i_val, vb.i_val));
            }
            return MemeValue(std::min(va.as_double(), vb.as_double()));
        } else {
            return std::min(static_cast<double>(a), static_cast<double>(b));
        }
    }
    template <typename A, typename B> auto halka(const A &a, const B &b) const { return min(a, b); }

    template <typename A, typename B>
    auto max(const A &a, const B &b) const {
        using DA = std::decay_t<A>;
        using DB = std::decay_t<B>;
        if constexpr (std::is_integral_v<DA> && !std::is_same_v<DA, bool> &&
                      std::is_integral_v<DB> && !std::is_same_v<DB, bool>) {
            return std::max(static_cast<int64_t>(a), static_cast<int64_t>(b));
        } else if constexpr (std::is_same_v<DA, MemeValue> || std::is_same_v<DB, MemeValue>) {
            MemeValue va(a), vb(b);
            if (va.type == MemeValue::TYPE_INT && vb.type == MemeValue::TYPE_INT) {
                return MemeValue(std::max(va.i_val, vb.i_val));
            }
            return MemeValue(std::max(va.as_double(), vb.as_double()));
        } else {
            return std::max(static_cast<double>(a), static_cast<double>(b));
        }
    }
    template <typename A, typename B> auto bhaari(const A &a, const B &b) const { return max(a, b); }

    template <typename V, typename Lo, typename Hi>
    auto clamp(const V &v, const Lo &mn, const Hi &mx) const {
        if constexpr (std::is_same_v<std::decay_t<V>, MemeValue> ||
                      std::is_same_v<std::decay_t<Lo>, MemeValue> ||
                      std::is_same_v<std::decay_t<Hi>, MemeValue>) {
            MemeValue mv(v), mmn(mn), mmx(mx);
            if (mv.type == MemeValue::TYPE_INT && mmn.type == MemeValue::TYPE_INT && mmx.type == MemeValue::TYPE_INT) {
                int64_t lo = mmn.i_val, hi = mmx.i_val;
                if (lo > hi) std::swap(lo, hi);
                return MemeValue(std::clamp(mv.i_val, lo, hi));
            }
            double lo = mmn.as_double(), hi = mmx.as_double();
            if (lo > hi) std::swap(lo, hi);
            return MemeValue(std::clamp(mv.as_double(), lo, hi));
        } else if constexpr (std::is_integral_v<std::decay_t<V>> &&
                             std::is_integral_v<std::decay_t<Lo>> &&
                             std::is_integral_v<std::decay_t<Hi>>) {
            int64_t lo = static_cast<int64_t>(mn), hi = static_cast<int64_t>(mx);
            if (lo > hi) std::swap(lo, hi);
            return static_cast<int64_t>(std::clamp(static_cast<int64_t>(v), lo, hi));
        } else {
            double lo = static_cast<double>(mn), hi = static_cast<double>(mx);
            if (lo > hi) std::swap(lo, hi);
            return std::clamp(static_cast<double>(v), lo, hi);
        }
    }

    template <typename A, typename B>
    int64_t gcd(const A &a, const B &b) const { return std::gcd(static_cast<int64_t>(a), static_cast<int64_t>(b)); }
    template <typename A, typename B> int64_t mahatam(const A &a, const B &b) const { return gcd(a, b); }

    template <typename A, typename B>
    int64_t lcm(const A &a, const B &b) const { return std::lcm(static_cast<int64_t>(a), static_cast<int64_t>(b)); }
    template <typename A, typename B> int64_t laghutam(const A &a, const B &b) const { return lcm(a, b); }

    template <typename N>
    int64_t factorial(const N &nVal) const {
        int64_t n = static_cast<int64_t>(nVal);
        if (n < 0) throw std::runtime_error("Negative number ka factorial nahi hota!");
        if (n > 20) throw std::runtime_error("Factorial overflow! (n <= 20)");
        int64_t res = 1;
        for (int64_t i = 2; i <= n; ++i) res *= i;
        return res;
    }
    template <typename N> int64_t kramgunan(const N &n) const { return factorial(n); }

    template <typename N, typename K>
    int64_t comb(const N &nVal, const K &kVal) const {
        int64_t n = static_cast<int64_t>(nVal);
        int64_t k = static_cast<int64_t>(kVal);
        if (k < 0 || k > n) return 0;
        if (k == 0 || k == n) return 1;
        if (k > n / 2) k = n - k;
        int64_t res = 1;
        for (int64_t i = 1; i <= k; ++i) res = res * (n - i + 1) / i;
        return res;
    }

    template <typename N, typename K>
    int64_t perm(const N &nVal, const K &kVal) const {
        int64_t n = static_cast<int64_t>(nVal);
        int64_t k = static_cast<int64_t>(kVal);
        if (k < 0 || k > n) return 0;
        int64_t res = 1;
        for (int64_t i = 0; i < k; ++i) res *= (n - i);
        return res;
    }

    template <typename T> bool is_nan(const T &x) const { return std::isnan(static_cast<double>(x)); }
    template <typename T> bool is_inf(const T &x) const { return std::isinf(static_cast<double>(x)); }
    template <typename T> bool is_finite(const T &x) const { return std::isfinite(static_cast<double>(x)); }

    double dist(const MemeValue &p1, const MemeValue &p2) const {
        if (p1.type != MemeValue::TYPE_LIST || !p1.list_data ||
            p2.type != MemeValue::TYPE_LIST || !p2.list_data ||
            p1.list_data->size() != p2.list_data->size() || p1.list_data->empty()) {
            throw std::runtime_error("dist requires two lists of equal non-zero dimensions!");
        }
        double sum = 0.0;
        for (size_t i = 0; i < p1.list_data->size(); ++i) {
            double d = (*p1.list_data)[i].as_double() - (*p2.list_data)[i].as_double();
            sum += d * d;
        }
        return std::sqrt(sum);
    }

    double tukka() const { return m_random.tukka(); }
    template <typename A, typename B>
    int64_t tukka_num(const A &a, const B &b) const { return m_random.tukka_num(a, b); }

    template <typename T> double sqrt_fn(const T &x) const { return sqrt(x); }
    template <typename T, typename U> double pow_fn(const T &b, const U &ex) const { return pow(b, ex); }
    template <typename T> double sin_fn(const T &x) const { return sin(x); }
    template <typename T> double cos_fn(const T &x) const { return cos(x); }
    template <typename T> double tan_fn(const T &x) const { return tan(x); }
    template <typename T> auto abs_fn(const T &x) const { return abs(x); }
    template <typename T> int64_t floor_fn(const T &x) const { return floor(x); }
    template <typename T> int64_t ceil_fn(const T &x) const { return ceil(x); }
};

inline SamayModule samay;
inline ItertoolsModule itertools;
inline MathModule math;
inline MathModule &hisab = math;

inline MemeValue meme_make_fn(std::function<MemeValue(const std::vector<MemeValue> &)> f) {
    return MemeValue(std::move(f));
}

inline MemeValue math_export(const std::string &name) {
    if (name == "pi") return MemeValue(math.pi);
    if (name == "e") return MemeValue(math.e);
    if (name == "tau") return MemeValue(math.tau);
    if (name == "inf") return MemeValue(math.inf);
    if (name == "nan") return MemeValue(math.nan);
    if (name == "abs" || name == "positive") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return a.empty() ? MemeValue(0LL) : math.abs(a[0]); });
    if (name == "round" || name == "gol") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue {
        if (a.size() > 1) return MemeValue(math.round(a[0], a[1]));
        return MemeValue(math.round(a.empty() ? MemeValue(0.0) : a[0]));
    });
    if (name == "floor" || name == "niche") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.floor(a[0])); });
    if (name == "ceil" || name == "upar") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.ceil(a[0])); });
    if (name == "trunc" || name == "kaat") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.trunc(a[0])); });
    if (name == "sqrt" || name == "jadd") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.sqrt(a[0])); });
    if (name == "cbrt") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.cbrt(a[0])); });
    if (name == "pow" || name == "taqat") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.pow(a[0], a[1])); });
    if (name == "exp") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.exp(a[0])); });
    if (name == "log" || name == "ln") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return a.size() > 1 ? MemeValue(math.log(a[0], a[1])) : MemeValue(math.log(a[0])); });
    if (name == "log2") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.log2(a[0])); });
    if (name == "log10") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.log10(a[0])); });
    if (name == "sin") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.sin(a[0])); });
    if (name == "cos") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.cos(a[0])); });
    if (name == "tan") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.tan(a[0])); });
    if (name == "asin") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.asin(a[0])); });
    if (name == "acos") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.acos(a[0])); });
    if (name == "atan") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.atan(a[0])); });
    if (name == "atan2") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.atan2(a[0], a[1])); });
    if (name == "sinh") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.sinh(a[0])); });
    if (name == "cosh") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.cosh(a[0])); });
    if (name == "tanh") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.tanh(a[0])); });
    if (name == "asinh") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.asinh(a[0])); });
    if (name == "acosh") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.acosh(a[0])); });
    if (name == "atanh") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.atanh(a[0])); });
    if (name == "degrees" || name == "degree_bana") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.degrees(a[0])); });
    if (name == "radians" || name == "radian_bana") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.radians(a[0])); });
    if (name == "hypot") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.hypot(a[0], a[1])); });
    if (name == "dist") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.dist(a[0], a[1])); });
    if (name == "min" || name == "halka") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return math.min(a[0], a[1]); });
    if (name == "max" || name == "bhaari") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return math.max(a[0], a[1]); });
    if (name == "clamp") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.clamp(a[0], a[1], a[2])); });
    if (name == "gcd" || name == "mahatam") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.gcd(a[0], a[1])); });
    if (name == "lcm" || name == "laghutam") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.lcm(a[0], a[1])); });
    if (name == "factorial" || name == "kramgunan") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.factorial(a[0])); });
    if (name == "comb") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.comb(a[0], a[1])); });
    if (name == "perm") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.perm(a[0], a[1])); });
    if (name == "is_nan") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.is_nan(a[0])); });
    if (name == "is_inf") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.is_inf(a[0])); });
    if (name == "is_finite") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.is_finite(a[0])); });
    if (name == "tukka") return meme_make_fn([](const std::vector<MemeValue> &) -> MemeValue { return MemeValue(math.tukka()); });
    if (name == "tukka_num") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(math.tukka_num(a[0], a[1])); });
    return MemeValue();
}

inline MemeValue random_export(const std::string &name) {
    if (name == "random" || name == "tukka") return meme_make_fn([](const std::vector<MemeValue> &) -> MemeValue { return MemeValue(m_random.random()); });
    if (name == "randint" || name == "tukka_num") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(m_random.randint(a[0], a[1])); });
    if (name == "uniform") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return MemeValue(m_random.uniform(a[0], a[1])); });
    if (name == "choice" || name == "chun") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return m_random.choice(a[0]); });
    if (name == "shuffle" || name == "phent") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return m_random.shuffle(a[0]); });
    if (name == "sample" || name == "namoona") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { return m_random.sample(a[0], a[1]); });
    if (name == "seed" || name == "beej") return meme_make_fn([](const std::vector<MemeValue> &a) -> MemeValue { m_random.seed(a[0]); return MemeValue(); });
    return MemeValue();
}

template <typename T, std::enable_if_t<std::is_arithmetic_v<std::decay_t<T>>, int> = 0>
inline double point_wala(T v) { return static_cast<double>(v); }
inline double point_wala(const std::string &s) {
    try { return std::stod(s); } catch (...) { return 0.0; }
}
inline double point_wala(const MemeValue &v) { return v.as_double(); }

template <typename T, std::enable_if_t<std::is_arithmetic_v<std::decay_t<T>>, int> = 0>
inline std::string point_wala(T v, int precision) {
    std::ostringstream ss;
    ss << std::fixed << std::setprecision(precision) << static_cast<double>(v);
    return ss.str();
}

inline std::string point_wala(const MemeValue &v, int precision) {
    return point_wala(v.as_double(), precision);
}

template <typename T, std::enable_if_t<std::is_arithmetic_v<std::decay_t<T>>, int> = 0>
inline int64_t bina_point(T v) { return static_cast<int64_t>(v); }
inline int64_t bina_point(const std::string &s) {
    try { return std::stoll(s); } catch (...) { return 0; }
}
inline int64_t bina_point(const MemeValue &v) { return v.as_int(); }

// Typed numeric conversion builtins
template <typename T, std::enable_if_t<std::is_arithmetic_v<std::decay_t<T>>, int> = 0>
inline uint8_t byte(T v) { return static_cast<uint8_t>(static_cast<int64_t>(v) & 0xFF); }
inline uint8_t byte(const std::string &s) { return static_cast<uint8_t>(std::stoll(s) & 0xFF); }
inline uint8_t byte(const MemeValue &v) { return static_cast<uint8_t>(v.as_int() & 0xFF); }
template <typename T> inline uint8_t chota_ank(const T &v) { return byte(v); }
template <typename T> inline uint8_t u8(const T &v) { return byte(v); }

template <typename T, std::enable_if_t<std::is_arithmetic_v<std::decay_t<T>>, int> = 0>
inline int32_t int32(T v) { return static_cast<int32_t>(v); }
inline int32_t int32(const std::string &s) { return static_cast<int32_t>(std::stoll(s)); }
inline int32_t int32(const MemeValue &v) { return static_cast<int32_t>(v.as_int()); }
template <typename T> inline int32_t ank32(const T &v) { return int32(v); }
template <typename T> inline int32_t i32(const T &v) { return int32(v); }

template <typename T, std::enable_if_t<std::is_arithmetic_v<std::decay_t<T>>, int> = 0>
inline float float32(T v) { return static_cast<float>(v); }
inline float float32(const std::string &s) { return std::stof(s); }
inline float float32(const MemeValue &v) { return static_cast<float>(v.as_double()); }
template <typename T> inline float f32(const T &v) { return float32(v); }

template <typename T> inline int64_t ank(const T &v) { return bina_point(v); }
template <typename T> inline int64_t sankhya(const T &v) { return bina_point(v); }
template <typename T> inline int64_t m_int(const T &v) { return bina_point(v); }
template <typename T> inline int64_t m_long(const T &v) { return bina_point(v); }
template <typename T> inline int64_t bada_ank(const T &v) { return bina_point(v); }
template <typename T> inline double point(const T &v) { return point_wala(v); }
template <typename T> inline double dashamlav(const T &v) { return point_wala(v); }
template <typename T> inline double m_double(const T &v) { return point_wala(v); }
template <typename T> inline float m_float(const T &v) { return float32(v); }

template <typename T>
inline auto nakal(const T &x) {
    return x; // C++ copy semantics
}

template <typename T>
inline void khatam(T &&) {
    // Explicit drop
}

// ==========================================
// Rich text formatting and printing support
// ==========================================

inline std::string strip_ansi_runtime(const std::string &str) {
    std::string result;
    size_t i = 0;
    while (i < str.size()) {
        if (str[i] == '\033' && i + 1 < str.size() && str[i + 1] == '[') {
            size_t j = i + 2;
            while (j < str.size() && (std::isdigit(static_cast<unsigned char>(str[j])) || str[j] == ';')) {
                j++;
            }
            if (j < str.size() && str[j] == 'm') {
                i = j + 1;
                continue;
            }
        }
        result += str[i++];
    }
    return result;
}

inline bool rt_parseHexColor(const std::string &str, int &r, int &g, int &b) {
    if (str.empty() || str[0] != '#') return false;
    if (str.size() == 7) {
        for (size_t i = 1; i < 7; ++i) {
            if (!std::isxdigit(static_cast<unsigned char>(str[i]))) return false;
        }
        r = std::stoi(str.substr(1, 2), nullptr, 16);
        g = std::stoi(str.substr(3, 2), nullptr, 16);
        b = std::stoi(str.substr(5, 2), nullptr, 16);
        return true;
    } else if (str.size() == 4) {
        for (size_t i = 1; i < 4; ++i) {
            if (!std::isxdigit(static_cast<unsigned char>(str[i]))) return false;
        }
        r = std::stoi(std::string(2, str[1]), nullptr, 16);
        g = std::stoi(std::string(2, str[2]), nullptr, 16);
        b = std::stoi(std::string(2, str[3]), nullptr, 16);
        return true;
    }
    return false;
}

inline bool rt_parseRgbColor(const std::string &str, int &r, int &g, int &b) {
    if (str.size() < 7) return false;
    if (str.rfind("rgb(", 0) != 0 || str.back() != ')') return false;
    std::string inner = str.substr(4, str.size() - 5);
    std::stringstream ss(inner);
    std::string p1, p2, p3;
    if (!std::getline(ss, p1, ',') || !std::getline(ss, p2, ',') || !std::getline(ss, p3, ',')) return false;
    try {
        r = std::stoi(p1);
        g = std::stoi(p2);
        b = std::stoi(p3);
    } catch (...) {
        return false;
    }
    return (r >= 0 && r <= 255 && g >= 0 && g <= 255 && b >= 0 && b <= 255);
}

inline bool rt_parse256Color(const std::string &str, int &code) {
    if (str.empty()) return false;
    for (char c : str) {
        if (!std::isdigit(static_cast<unsigned char>(c))) return false;
    }
    try {
        code = std::stoi(str);
    } catch (...) {
        return false;
    }
    return (code >= 0 && code <= 255);
}

inline bool rt_isBadgeTag(const std::string &w, std::string &outBadge) {
    if (w == "success" || w == "theek") {
        outBadge = "\033[1;32m[SUCCESS]\033[0m";
        return true;
    }
    if (w == "error" || w == "galat" || w == "gadbad") {
        outBadge = "\033[1;31m[ERROR]\033[0m";
        return true;
    }
    if (w == "warn" || w == "warning" || w == "chetavni") {
        outBadge = "\033[1;33m[WARN]\033[0m";
        return true;
    }
    if (w == "info" || w == "suchna" || w == "jankari") {
        outBadge = "\033[1;36m[INFO]\033[0m";
        return true;
    }
    return false;
}

inline bool rt_resolveRichWord(const std::string &w, std::string &outAnsi, bool allowStatusAliases = true) {
    static const std::unordered_map<std::string, std::string> RICH_TAGS = {
        {"laal", "\033[31m"}, {"red", "\033[31m"},
        {"hara", "\033[32m"}, {"green", "\033[32m"},
        {"peela", "\033[33m"}, {"yellow", "\033[33m"},
        {"neela", "\033[34m"}, {"blue", "\033[34m"},
        {"gulabi", "\033[35m"}, {"pink", "\033[35m"}, {"magenta", "\033[35m"},
        {"asmani", "\033[36m"}, {"cyan", "\033[36m"},
        {"safed", "\033[37m"}, {"white", "\033[37m"},
        {"kala", "\033[30m"}, {"black", "\033[30m"},
        {"gray", "\033[90m"}, {"grey", "\033[90m"}, {"dhundhla", "\033[90m"},
        {"orange", "\033[38;5;208m"}, {"santre", "\033[38;5;208m"},
        {"purple", "\033[38;5;129m"}, {"jamuni", "\033[38;5;129m"},
        {"bright_red", "\033[91m"}, {"bright_laal", "\033[91m"}, {"chamkila_laal", "\033[91m"},
        {"bright_green", "\033[92m"}, {"bright_hara", "\033[92m"}, {"chamkila_hara", "\033[92m"},
        {"bright_yellow", "\033[93m"}, {"bright_peela", "\033[93m"}, {"chamkila_peela", "\033[93m"},
        {"bright_blue", "\033[94m"}, {"bright_neela", "\033[94m"}, {"chamkila_neela", "\033[94m"},
        {"bright_magenta", "\033[95m"}, {"bright_pink", "\033[95m"}, {"chamkila_gulabi", "\033[95m"},
        {"bright_cyan", "\033[96m"}, {"bright_asmani", "\033[96m"}, {"chamkila_asmani", "\033[96m"},
        {"bright_white", "\033[97m"}, {"bright_safed", "\033[97m"}, {"chamkila_safed", "\033[97m"},
        {"mota", "\033[1m"}, {"bold", "\033[1m"},
        {"halka", "\033[2m"}, {"dim", "\033[2m"},
        {"tedha", "\033[3m"}, {"italic", "\033[3m"},
        {"line", "\033[4m"}, {"underline", "\033[4m"},
        {"blink", "\033[5m"}, {"chamak", "\033[5m"},
        {"ulta", "\033[7m"}, {"reverse", "\033[7m"}, {"invert", "\033[7m"},
        {"kata", "\033[9m"}, {"strikethrough", "\033[9m"}, {"strike", "\033[9m"},
        {"/", "\033[0m"}, {"reset", "\033[0m"}, {"saaf", "\033[0m"}
    };

    auto it = RICH_TAGS.find(w);
    if (it != RICH_TAGS.end()) {
        outAnsi = it->second;
        return true;
    }

    if (allowStatusAliases) {
        if (w == "success" || w == "theek") { outAnsi = "\033[1;32m"; return true; }
        if (w == "error" || w == "galat" || w == "gadbad") { outAnsi = "\033[1;31m"; return true; }
        if (w == "warn" || w == "warning" || w == "chetavni") { outAnsi = "\033[1;33m"; return true; }
        if (w == "info" || w == "suchna" || w == "jankari") { outAnsi = "\033[1;36m"; return true; }
    }

    if (w.rfind("#", 0) == 0) {
        int r, g, b;
        if (rt_parseHexColor(w, r, g, b)) {
            outAnsi = "\033[38;2;" + std::to_string(r) + ";" + std::to_string(g) + ";" + std::to_string(b) + "m";
            return true;
        }
    } else if (w.rfind("fg:#", 0) == 0) {
        int r, g, b;
        if (rt_parseHexColor(w.substr(3), r, g, b)) {
            outAnsi = "\033[38;2;" + std::to_string(r) + ";" + std::to_string(g) + ";" + std::to_string(b) + "m";
            return true;
        }
    } else if (w.rfind("bg:#", 0) == 0) {
        int r, g, b;
        if (rt_parseHexColor(w.substr(3), r, g, b)) {
            outAnsi = "\033[48;2;" + std::to_string(r) + ";" + std::to_string(g) + ";" + std::to_string(b) + "m";
            return true;
        }
    }

    if (w.rfind("rgb(", 0) == 0) {
        int r, g, b;
        if (rt_parseRgbColor(w, r, g, b)) {
            outAnsi = "\033[38;2;" + std::to_string(r) + ";" + std::to_string(g) + ";" + std::to_string(b) + "m";
            return true;
        }
    } else if (w.rfind("fg:rgb(", 0) == 0) {
        int r, g, b;
        if (rt_parseRgbColor(w.substr(3), r, g, b)) {
            outAnsi = "\033[38;2;" + std::to_string(r) + ";" + std::to_string(g) + ";" + std::to_string(b) + "m";
            return true;
        }
    } else if (w.rfind("bg:rgb(", 0) == 0) {
        int r, g, b;
        if (rt_parseRgbColor(w.substr(3), r, g, b)) {
            outAnsi = "\033[48;2;" + std::to_string(r) + ";" + std::to_string(g) + ";" + std::to_string(b) + "m";
            return true;
        }
    }

    if (w.rfind("color:", 0) == 0) {
        int code;
        if (rt_parse256Color(w.substr(6), code)) {
            outAnsi = "\033[38;5;" + std::to_string(code) + "m";
            return true;
        }
    } else if (w.rfind("fg:", 0) == 0) {
        int code;
        if (rt_parse256Color(w.substr(3), code)) {
            outAnsi = "\033[38;5;" + std::to_string(code) + "m";
            return true;
        }
    } else if (w.rfind("c:", 0) == 0) {
        int code;
        if (rt_parse256Color(w.substr(2), code)) {
            outAnsi = "\033[38;5;" + std::to_string(code) + "m";
            return true;
        }
    } else if (w.rfind("bg:", 0) == 0) {
        std::string rest = w.substr(3);
        int code;
        if (rt_parse256Color(rest, code)) {
            outAnsi = "\033[48;5;" + std::to_string(code) + "m";
            return true;
        }
        static const std::unordered_map<std::string, std::string> BG_MAP = {
            {"laal", "\033[41m"}, {"red", "\033[41m"},
            {"hara", "\033[42m"}, {"green", "\033[42m"},
            {"peela", "\033[43m"}, {"yellow", "\033[43m"},
            {"neela", "\033[44m"}, {"blue", "\033[44m"},
            {"gulabi", "\033[45m"}, {"pink", "\033[45m"}, {"magenta", "\033[45m"},
            {"asmani", "\033[46m"}, {"cyan", "\033[46m"},
            {"safed", "\033[47m"}, {"white", "\033[47m"},
            {"kala", "\033[40m"}, {"black", "\033[40m"},
            {"gray", "\033[100m"}, {"grey", "\033[100m"}, {"dhundhla", "\033[100m"},
            {"orange", "\033[48;5;208m"}, {"santre", "\033[48;5;208m"},
            {"purple", "\033[48;5;129m"}, {"jamuni", "\033[48;5;129m"},
            {"bright_red", "\033[101m"}, {"bright_laal", "\033[101m"},
            {"bright_green", "\033[102m"}, {"bright_hara", "\033[102m"},
            {"bright_yellow", "\033[103m"}, {"bright_peela", "\033[103m"},
            {"bright_blue", "\033[104m"}, {"bright_neela", "\033[104m"},
            {"bright_magenta", "\033[105m"}, {"bright_pink", "\033[105m"},
            {"bright_cyan", "\033[106m"}, {"bright_asmani", "\033[106m"},
            {"bright_white", "\033[107m"}, {"bright_safed", "\033[107m"}
        };
        auto bit = BG_MAP.find(rest);
        if (bit != BG_MAP.end()) {
            outAnsi = bit->second;
            return true;
        }
    }
    return false;
}

inline std::string runtime_format_rich_text(const std::string &input) {
    std::string result;
    bool styled = false;
    size_t i = 0;
    while (i < input.size()) {
        if (input[i] == '[') {
            size_t closePos = input.find(']', i + 1);
            if (closePos != std::string::npos) {
                std::string tagContent = input.substr(i + 1, closePos - i - 1);
                std::string normalizedTag;
                bool inParens = false;
                for (char c : tagContent) {
                    if (c == '(') inParens = true;
                    else if (c == ')') inParens = false;
                    if (inParens && std::isspace(static_cast<unsigned char>(c))) continue;
                    normalizedTag += c;
                }
                std::vector<std::string> words;
                std::stringstream ss(normalizedTag);
                std::string word;
                while (ss >> word) {
                    for (char &c : word) c = std::tolower(static_cast<unsigned char>(c));
                    words.push_back(word);
                }

                if (words.size() == 1) {
                    std::string badge;
                    if (rt_isBadgeTag(words[0], badge)) {
                        result += badge;
                        i = closePos + 1;
                        continue;
                    }
                }

                bool allValid = !words.empty();
                std::string combinedAnsi;
                for (const auto &w : words) {
                    std::string wordAnsi;
                    if (!rt_resolveRichWord(w, wordAnsi, false)) {
                        allValid = false;
                        break;
                    }
                    combinedAnsi += wordAnsi;
                }

                if (allValid) {
                    result += combinedAnsi;
                    for (const auto &w : words) {
                        if (w != "/" && w != "reset" && w != "saaf") {
                            styled = true;
                        }
                    }
                    i = closePos + 1;
                    continue;
                }
            }
        }
        result += input[i++];
    }
    if (styled && (result.size() < 4 || result.substr(result.size() - 4) != "\033[0m")) {
        result += "\033[0m";
    }
    return result;
}

inline std::string runtime_resolve_style_ansi(const std::string &rawStyle) {
    std::string s = rawStyle;
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back()))) s.pop_back();
    if (s.empty()) return "";
    if (s.front() == '[' && s.back() == ']') {
        s = s.substr(1, s.size() - 2);
    }
    std::string normalized;
    bool inParens = false;
    for (char c : s) {
        if (c == '(') inParens = true;
        else if (c == ')') inParens = false;
        if (inParens && std::isspace(static_cast<unsigned char>(c))) continue;
        if (c == ',') { normalized += ' '; continue; }
        normalized += c;
    }
    std::stringstream ss(normalized);
    std::string word;
    std::string combined;
    while (ss >> word) {
        for (char &c : word) c = std::tolower(static_cast<unsigned char>(c));
        std::string ansi;
        if (rt_resolveRichWord(word, ansi, true)) {
            combined += ansi;
        }
    }
    return combined;
}

template <typename T>
inline std::string meme_to_string_fmt(const T &val) {
    if constexpr (std::is_same_v<std::decay_t<T>, bool>) {
        return val ? "true" : "false";
    } else if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        if (val.type == MemeValue::TYPE_BOOL) {
            return val.b_val ? "true" : "false";
        }
        return val.to_string();
    } else if constexpr (std::is_same_v<std::decay_t<T>, std::string>) {
        return val;
    } else if constexpr (std::is_same_v<std::decay_t<T>, const char *>) {
        return std::string(val ? val : "");
    } else if constexpr (std::is_pointer_v<std::decay_t<T>>) {
        if (!val) return "nalla";
        if constexpr (requires { val->to_string(); }) {
            return val->to_string();
        } else {
            std::ostringstream ss;
            ss << static_cast<const void*>(val);
            return ss.str();
        }
    } else if constexpr (std::is_same_v<std::decay_t<T>, uint8_t> || std::is_same_v<std::decay_t<T>, int8_t>) {
        return std::to_string(static_cast<int>(val));
    } else if constexpr (std::is_floating_point_v<std::decay_t<T>>) {
        return meme_format_float(static_cast<double>(val));
    } else {
        std::ostringstream ss;
        ss << val;
        return ss.str();
    }
}

template <typename T>
inline std::string meme_to_string_print(const T &val) {
    if constexpr (std::is_same_v<std::decay_t<T>, bool>) {
        return val ? "han" : "nhi";
    } else if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        if (val.type == MemeValue::TYPE_BYTES) return val.repr();
        return val.to_string();
    } else if constexpr (std::is_same_v<std::decay_t<T>, std::string>) {
        return val;
    } else if constexpr (std::is_same_v<std::decay_t<T>, const char *>) {
        return std::string(val ? val : "");
    } else if constexpr (std::is_pointer_v<std::decay_t<T>>) {
        if (!val) return "nalla";
        if constexpr (requires { val->to_string(); }) {
            return val->to_string();
        } else {
            std::ostringstream ss;
            ss << static_cast<const void*>(val);
            return ss.str();
        }
    } else if constexpr (std::is_same_v<std::decay_t<T>, uint8_t> || std::is_same_v<std::decay_t<T>, int8_t>) {
        return std::to_string(static_cast<int>(val));
    } else if constexpr (std::is_floating_point_v<std::decay_t<T>>) {
        return meme_format_float(static_cast<double>(val));
    } else {
        std::ostringstream ss;
        ss << val;
        return ss.str();
    }
}

template <typename... Args>
void print_dikha(const Args&... args) {
    bool first = true;
    auto print_one = [&](const auto &val) {
        if (!first) std::cout << " ";
        first = false;
        std::cout << runtime_format_rich_text(meme_to_string_print(val));
    };
    (print_one(args), ...);
    std::cout << "\n";
}

template <typename E, typename S, typename St, typename... Args>
void print_dikha_opts(const E &endVal, const S &sepVal, const St &styleVal, const Args&... args) {
    std::string endStr = meme_to_string_print(endVal);
    std::string sepStr = meme_to_string_print(sepVal);
    std::string styleStr = meme_to_string_print(styleVal);
    std::string stylePrefix = runtime_resolve_style_ansi(styleStr);
    std::string styleReset = stylePrefix.empty() ? "" : "\033[0m";

    if (!stylePrefix.empty()) {
        std::cout << stylePrefix;
    }
    bool first = true;
    auto print_one = [&](const auto &val) {
        if (!first) std::cout << sepStr;
        first = false;
        std::cout << runtime_format_rich_text(meme_to_string_print(val));
    };
    (print_one(args), ...);
    if (!styleReset.empty()) {
        std::cout << styleReset;
    }
    std::cout << endStr;
}

// ==========================================
// 13. Byte Buffer & Bitwise Primitives
// ==========================================

struct MemeBytesConstructor {
    MemeValue operator()() const {
        return MemeValue(std::vector<uint8_t>{});
    }
    template <typename T, std::enable_if_t<std::is_integral_v<std::decay_t<T>> && !std::is_same_v<std::decay_t<T>, bool>, int> = 0>
    MemeValue operator()(T size) const {
        int64_t sz = static_cast<int64_t>(size);
        if (sz < 0) sz = 0;
        return MemeValue(std::vector<uint8_t>(static_cast<size_t>(sz), 0));
    }
    MemeValue operator()(const std::vector<MemeValue> &list) const {
        std::vector<uint8_t> data;
        data.reserve(list.size());
        for (const auto &elem : list) {
            data.push_back(static_cast<uint8_t>(elem.as_int() & 0xFF));
        }
        return MemeValue(std::move(data));
    }
    MemeValue operator()(const std::vector<uint8_t> &data) const {
        return MemeValue(data);
    }
    MemeValue operator()(std::vector<uint8_t> &&data) const {
        return MemeValue(std::move(data));
    }
    MemeValue operator()(const std::string &str) const {
        std::vector<uint8_t> data(str.begin(), str.end());
        return MemeValue(std::move(data));
    }
    MemeValue operator()(const MemeValue &val) const {
        if (val.type == MemeValue::TYPE_BYTES) {
            if (!val.bytes_val) return MemeValue(std::vector<uint8_t>{});
            return MemeValue(*val.bytes_val);
        }
        if (val.type == MemeValue::TYPE_INT) {
            return (*this)(val.i_val);
        }
        if (val.type == MemeValue::TYPE_LIST) {
            if (!val.list_data) return MemeValue(std::vector<uint8_t>{});
            return (*this)(*val.list_data);
        }
        if (val.type == MemeValue::TYPE_STRING) {
            return (*this)(val.s_val);
        }
        return MemeValue(std::vector<uint8_t>{});
    }

    static MemeValue from_hex(const std::string &hexStr) {
        return MemeValue::from_hex(hexStr);
    }
    static MemeValue from_hex(const MemeValue &hexVal) {
        return MemeValue::from_hex(hexVal);
    }
    static MemeValue hex_se(const std::string &hexStr) { return from_hex(hexStr); }
    static MemeValue hex_se(const MemeValue &hexVal) { return from_hex(hexVal); }

    const MemeBytesConstructor *operator->() const { return this; }
};

inline MemeBytesConstructor bytes;
inline MemeBytesConstructor kaccha_data;
inline MemeBytesConstructor bytearray;

template <typename T>
inline int64_t meme_builtin_bit_int(const T &val) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        return val.as_int();
    } else {
        return static_cast<int64_t>(val);
    }
}

template <typename A, typename B>
inline MemeValue band(const A &a, const B &b) { return MemeValue(meme_builtin_bit_int(a) & meme_builtin_bit_int(b)); }
template <typename A, typename B>
inline MemeValue bor(const A &a, const B &b) { return MemeValue(meme_builtin_bit_int(a) | meme_builtin_bit_int(b)); }
template <typename A, typename B>
inline MemeValue bxor(const A &a, const B &b) { return MemeValue(meme_builtin_bit_int(a) ^ meme_builtin_bit_int(b)); }
template <typename A>
inline MemeValue bnot(const A &a) { return MemeValue(~meme_builtin_bit_int(a)); }
template <typename A, typename B>
inline MemeValue bshl(const A &a, const B &b) {
    int64_t n = meme_builtin_bit_int(b);
    if (n < 0 || n >= 64) return MemeValue(static_cast<int64_t>(0));
    return MemeValue(static_cast<int64_t>(static_cast<uint64_t>(meme_builtin_bit_int(a)) << n));
}
template <typename A, typename B>
inline MemeValue bshr(const A &a, const B &b) {
    int64_t va = meme_builtin_bit_int(a);
    int64_t n = meme_builtin_bit_int(b);
    if (n < 0 || n >= 64) return MemeValue(static_cast<int64_t>(va < 0 ? -1 : 0));
    return MemeValue(va >> n);
}

inline MemeValue from_hex(const std::string &s) { return MemeValue::from_hex(s); }
inline MemeValue from_hex(const MemeValue &s) { return MemeValue::from_hex(s); }

template <typename T>
inline std::string kya_hai(const T &val) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        switch (val.type) {
        case MemeValue::TYPE_NALLA: return "nalla";
        case MemeValue::TYPE_INT: return "int";
        case MemeValue::TYPE_FLOAT: return "float";
        case MemeValue::TYPE_BOOL: return "bool";
        case MemeValue::TYPE_STRING: return "string";
        case MemeValue::TYPE_LIST: return "list";
        case MemeValue::TYPE_MAP: return "map";
        case MemeValue::TYPE_BYTES: return "bytes";
        case MemeValue::TYPE_OPTION: return "option";
        case MemeValue::TYPE_RESULT: return "result";
        case MemeValue::TYPE_POINTER: return "pointer";
        case MemeValue::TYPE_OBJECT: return "object";
        }
        return "nalla";
    } else if constexpr (std::is_same_v<std::decay_t<T>, uint8_t>) {
        return "byte";
    } else if constexpr (std::is_same_v<std::decay_t<T>, int32_t>) {
        return "int32";
    } else if constexpr (std::is_same_v<std::decay_t<T>, int64_t> || std::is_same_v<std::decay_t<T>, long long>) {
        return "int";
    } else if constexpr (std::is_same_v<std::decay_t<T>, float>) {
        return "float32";
    } else if constexpr (std::is_same_v<std::decay_t<T>, double>) {
        return "float";
    } else if constexpr (std::is_same_v<std::decay_t<T>, char>) {
        return "char";
    } else if constexpr (std::is_same_v<std::decay_t<T>, bool>) {
        return "bool";
    } else if constexpr (std::is_same_v<std::decay_t<T>, std::string>) {
        return "string";
    } else {
        return "object";
    }
}
inline std::string aukaat(const MemeValue &v) { return kya_hai(v); }
inline std::string pata_laga(const MemeValue &v) { return kya_hai(v); }

template <typename T>
inline std::string string(const T &val) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        return val.to_string();
    } else if constexpr (std::is_arithmetic_v<std::decay_t<T>>) {
        return std::to_string(val);
    } else {
        std::ostringstream ss;
        ss << val;
        return ss.str();
    }
}
inline std::string bol(const MemeValue &v) { return string(v); }
inline std::string shabd(const MemeValue &v) { return string(v); }

template <typename T, typename U>
inline bool assert_eq(const T &a, const U &b, const std::string &msg = "Assertion error") {
    MemeValue va(a);
    MemeValue vb(b);
    if (!(va == vb)) {
        throw std::runtime_error(msg + ": Expected '" + vb.to_string() + "' but got '" + va.to_string() + "'");
    }
    return true;
}

template <typename T, typename U>
inline bool assert_ne(const T &a, const U &b, const std::string &msg = "Assertion error") {
    MemeValue va(a);
    MemeValue vb(b);
    if (va == vb) {
        throw std::runtime_error(msg + ": Values should not be equal: '" + va.to_string() + "'");
    }
    return true;
}

template <typename T>
inline bool assert(const T &cond, const std::string &msg = "Assertion failed!") {
    MemeValue vc(cond);
    if (!vc.is_truthy()) {
        throw std::runtime_error(msg);
    }
    return true;
}

inline MemeValue meme_fn(std::function<MemeValue(const std::vector<MemeValue> &)> f) {
    return MemeValue(std::move(f));
}

struct MemeListPiece {
    bool isSpread = false;
    MemeValue val;
};

inline MemeListPiece meme_list_item(const MemeValue &v) { return {false, v}; }
inline MemeListPiece meme_list_spread(const MemeValue &v) { return {true, v}; }

inline MemeValue meme_build_list(std::initializer_list<MemeListPiece> pieces) {
    auto out = std::make_shared<std::vector<MemeValue>>();
    for (const auto &p : pieces) {
        if (p.isSpread) {
            if (p.val.type == MemeValue::TYPE_LIST && p.val.list_data) {
                out->insert(out->end(), p.val.list_data->begin(), p.val.list_data->end());
            } else if (p.val.type == MemeValue::TYPE_STRING) {
                for (char c : p.val.s_val) out->push_back(MemeValue(std::string(1, c)));
            }
        } else {
            out->push_back(p.val);
        }
    }
    return MemeValue(out);
}

struct MemeMapPiece {
    bool isSpread = false;
    std::string key;
    MemeValue val;
};

inline MemeMapPiece meme_map_kv(const std::string &k, const MemeValue &v) { return {false, k, v}; }
inline MemeMapPiece meme_map_kv(const MemeValue &k, const MemeValue &v) { return {false, k.to_string(), v}; }
inline MemeMapPiece meme_map_spread(const MemeValue &v) { return {true, "", v}; }

inline MemeValue meme_build_map(std::initializer_list<MemeMapPiece> pieces) {
    auto mdata = std::make_shared<MemeMapData>();
    auto put = [&](const std::string &k, const MemeValue &v) {
        if (mdata->map_val.find(k) == mdata->map_val.end()) mdata->map_keys.push_back(k);
        mdata->map_val[k] = v;
    };
    for (const auto &p : pieces) {
        if (p.isSpread) {
            if (p.val.type == MemeValue::TYPE_MAP && p.val.map_data) {
                for (const auto &k : p.val.map_data->map_keys) {
                    auto it = p.val.map_data->map_val.find(k);
                    if (it != p.val.map_data->map_val.end()) put(k, it->second);
                }
            }
        } else {
            put(p.key, p.val);
        }
    }
    MemeValue res;
    res.type = MemeValue::TYPE_MAP;
    res.map_data = mdata;
    return res;
}

inline MemeValue meme_destructure_get(const MemeValue &listVal, size_t idx) {
    if (listVal.type == MemeValue::TYPE_LIST && listVal.list_data && idx < listVal.list_data->size()) {
        return (*listVal.list_data)[idx];
    }
    return MemeValue();
}

inline MemeValue meme_destructure_rest(const MemeValue &listVal, size_t startIdx) {
    auto out = std::make_shared<std::vector<MemeValue>>();
    if (listVal.type == MemeValue::TYPE_LIST && listVal.list_data && startIdx < listVal.list_data->size()) {
        out->insert(out->end(), listVal.list_data->begin() + static_cast<ptrdiff_t>(startIdx), listVal.list_data->end());
    }
    return MemeValue(out);
}

inline MemeValue meme_map_destruct_get(const MemeValue &mapVal, const std::string &key, const MemeValue &def = MemeValue()) {
    if (mapVal.type == MemeValue::TYPE_MAP && mapVal.map_data) {
        auto it = mapVal.map_data->map_val.find(key);
        if (it != mapVal.map_data->map_val.end()) return it->second;
    }
    return def;
}

inline MemeValue meme_call_method(MemeValue &obj, const std::string &method, std::vector<MemeValue> args) {
    // 1. Dynamic module / object map with callable entries
    if (obj.type == MemeValue::TYPE_MAP) {
        if (obj.map_data) {
            auto it = obj.map_data->map_val.find(method);
            if (it != obj.map_data->map_val.end() && it->second.is_callable()) {
                return it->second.call_args(args);
            }
        }
        if (method == "keys" || method == "chaabi") return obj.keys();
        if (method == "values" || method == "maal") return obj.values();
        if (method == "entries") {
            auto out = std::make_shared<std::vector<MemeValue>>();
            if (obj.map_data) {
                for (const auto &k : obj.map_data->map_keys) {
                    auto it = obj.map_data->map_val.find(k);
                    if (it != obj.map_data->map_val.end()) {
                        out->push_back(MemeValue(std::vector<MemeValue>{MemeValue(k), it->second}));
                    }
                }
            }
            return MemeValue(out);
        }
        if (method == "has" || method == "contains" || method == "hai_kya") {
            return MemeValue(args.empty() ? false : obj.has(args[0]));
        }
        if (method == "get" || method == "la") {
            return args.empty() ? MemeValue() : obj.get(args[0], args.size() > 1 ? args[1] : MemeValue());
        }
        if (method == "set" || method == "rakh") {
            if (args.size() >= 2) obj[args[0].to_string()] = args[1];
            return obj;
        }
        if (method == "remove" || method == "hata") {
            return MemeValue(args.empty() ? false : obj.remove(args[0]));
        }
        if (method == "clear" || method == "saaf_kar") {
            if (obj.map_data) { obj.map_data->map_val.clear(); obj.map_data->map_keys.clear(); }
            return MemeValue();
        }
        if (method == "size" || method == "lambai" || method == "length") {
            return MemeValue(static_cast<int64_t>(obj.size()));
        }
    }

    // 2. List / Array methods (JS/React parity + MEMElang parity)
    if (obj.type == MemeValue::TYPE_LIST) {
        obj.ensure_list();
        auto &vec = *obj.list_data;

        if (method == "map" || method == "badal_sab") {
            auto out = std::make_shared<std::vector<MemeValue>>();
            if (!args.empty() && args[0].is_callable()) {
                out->reserve(vec.size());
                for (size_t i = 0; i < vec.size(); ++i) {
                    out->push_back(args[0].call_args({vec[i], MemeValue(static_cast<int64_t>(i)), obj}));
                }
            }
            return MemeValue(out);
        }
        if (method == "filter" || method == "chhaan") {
            auto out = std::make_shared<std::vector<MemeValue>>();
            if (!args.empty() && args[0].is_callable()) {
                for (size_t i = 0; i < vec.size(); ++i) {
                    if (args[0].call_args({vec[i], MemeValue(static_cast<int64_t>(i)), obj}).is_truthy()) {
                        out->push_back(vec[i]);
                    }
                }
            }
            return MemeValue(out);
        }
        if (method == "reduce" || method == "jod_sab") {
            if (args.empty() || !args[0].is_callable()) return MemeValue();
            size_t start = 0;
            MemeValue acc;
            if (args.size() > 1) {
                acc = args[1];
            } else if (!vec.empty()) {
                acc = vec[0];
                start = 1;
            } else {
                return MemeValue();
            }
            for (size_t i = start; i < vec.size(); ++i) {
                acc = args[0].call_args({acc, vec[i], MemeValue(static_cast<int64_t>(i)), obj});
            }
            return acc;
        }
        if (method == "find" || method == "dhund_pehla") {
            if (!args.empty() && args[0].is_callable()) {
                for (size_t i = 0; i < vec.size(); ++i) {
                    if (args[0].call_args({vec[i], MemeValue(static_cast<int64_t>(i)), obj}).is_truthy()) return vec[i];
                }
            }
            return MemeValue();
        }
        if (method == "findIndex" || method == "find_index") {
            if (!args.empty() && args[0].is_callable()) {
                for (size_t i = 0; i < vec.size(); ++i) {
                    if (args[0].call_args({vec[i], MemeValue(static_cast<int64_t>(i)), obj}).is_truthy()) return MemeValue(static_cast<int64_t>(i));
                }
            }
            return MemeValue(static_cast<int64_t>(-1));
        }
        if (method == "some" || method == "koi_ek") {
            if (!args.empty() && args[0].is_callable()) {
                for (size_t i = 0; i < vec.size(); ++i) {
                    if (args[0].call_args({vec[i], MemeValue(static_cast<int64_t>(i)), obj}).is_truthy()) return MemeValue(true);
                }
            }
            return MemeValue(false);
        }
        if (method == "every" || method == "har_ek") {
            if (!args.empty() && args[0].is_callable()) {
                for (size_t i = 0; i < vec.size(); ++i) {
                    if (!args[0].call_args({vec[i], MemeValue(static_cast<int64_t>(i)), obj}).is_truthy()) return MemeValue(false);
                }
            }
            return MemeValue(true);
        }
        if (method == "forEach" || method == "for_each" || method == "sab_pe") {
            if (!args.empty() && args[0].is_callable()) {
                for (size_t i = 0; i < vec.size(); ++i) {
                    args[0].call_args({vec[i], MemeValue(static_cast<int64_t>(i)), obj});
                }
            }
            return MemeValue();
        }
        if (method == "includes" || method == "contains" || method == "has") {
            if (args.empty()) return MemeValue(false);
            for (const auto &v : vec) if (v == args[0]) return MemeValue(true);
            return MemeValue(false);
        }
        if (method == "indexOf" || method == "index_of") {
            if (args.empty()) return MemeValue(static_cast<int64_t>(-1));
            for (size_t i = 0; i < vec.size(); ++i) if (vec[i] == args[0]) return MemeValue(static_cast<int64_t>(i));
            return MemeValue(static_cast<int64_t>(-1));
        }
        if (method == "join" || method == "jod") {
            std::string sep = args.empty() ? "," : args[0].to_string();
            std::string out;
            for (size_t i = 0; i < vec.size(); ++i) {
                if (i > 0) out += sep;
                out += vec[i].to_string();
            }
            return MemeValue(out);
        }
        if (method == "slice" || method == "kaat") {
            int64_t s = args.empty() ? 0 : args[0].as_int();
            int64_t e = (args.size() > 1) ? args[1].as_int() : INT64_MIN;
            return obj.slice(s, e);
        }
        if (method == "concat" || method == "jod_list") {
            auto out = std::make_shared<std::vector<MemeValue>>(vec);
            for (const auto &a : args) {
                if (a.type == MemeValue::TYPE_LIST && a.list_data) {
                    out->insert(out->end(), a.list_data->begin(), a.list_data->end());
                } else {
                    out->push_back(a);
                }
            }
            return MemeValue(out);
        }
        if (method == "reverse" || method == "ulta") {
            auto out = std::make_shared<std::vector<MemeValue>>(vec.rbegin(), vec.rend());
            return MemeValue(out);
        }
        if (method == "sort" || method == "saja") {
            auto out = std::make_shared<std::vector<MemeValue>>(vec);
            if (!args.empty() && args[0].is_callable()) {
                std::sort(out->begin(), out->end(), [&](const MemeValue &a, const MemeValue &b) {
                    return args[0].call_args({a, b}).as_double() < 0.0;
                });
            } else {
                std::sort(out->begin(), out->end(), [](const MemeValue &a, const MemeValue &b) {
                    return a < b;
                });
            }
            return MemeValue(out);
        }
        if (method == "flatten") {
            auto out = std::make_shared<std::vector<MemeValue>>();
            for (const auto &el : vec) {
                if (el.type == MemeValue::TYPE_LIST && el.list_data) {
                    out->insert(out->end(), el.list_data->begin(), el.list_data->end());
                } else {
                    out->push_back(el);
                }
            }
            return MemeValue(out);
        }
        if (method == "flatMap" || method == "flat_map") {
            auto out = std::make_shared<std::vector<MemeValue>>();
            if (!args.empty() && args[0].is_callable()) {
                for (size_t i = 0; i < vec.size(); ++i) {
                    MemeValue res = args[0].call_args({vec[i], MemeValue(static_cast<int64_t>(i)), obj});
                    if (res.type == MemeValue::TYPE_LIST && res.list_data) {
                        out->insert(out->end(), res.list_data->begin(), res.list_data->end());
                    } else {
                        out->push_back(res);
                    }
                }
            }
            return MemeValue(out);
        }
        if (method == "unique") {
            auto out = std::make_shared<std::vector<MemeValue>>();
            for (const auto &v : vec) {
                if (std::find(out->begin(), out->end(), v) == out->end()) out->push_back(v);
            }
            return MemeValue(out);
        }
        if (method == "push" || method == "dhal" || method == "push_back") {
            for (const auto &a : args) vec.push_back(a);
            return MemeValue(static_cast<int64_t>(vec.size()));
        }
        if (method == "pop") {
            if (vec.empty()) return MemeValue();
            MemeValue v = vec.back();
            vec.pop_back();
            return v;
        }
        if (method == "shift") {
            if (vec.empty()) return MemeValue();
            MemeValue v = vec.front();
            vec.erase(vec.begin());
            return v;
        }
        if (method == "unshift") {
            vec.insert(vec.begin(), args.begin(), args.end());
            return MemeValue(static_cast<int64_t>(vec.size()));
        }
        if (method == "first" || method == "pehla") return vec.empty() ? MemeValue() : vec.front();
        if (method == "last" || method == "aakhiri") return vec.empty() ? MemeValue() : vec.back();
        if (method == "empty" || method == "is_empty") return MemeValue(vec.empty());
        if (method == "clear") { vec.clear(); return MemeValue(); }
        if (method == "length" || method == "lambai" || method == "size" || method == "count") {
            return MemeValue(static_cast<int64_t>(vec.size()));
        }
    }

    // 3. String methods when invoked on dynamic MemeValue
    if (obj.type == MemeValue::TYPE_STRING) {
        if (method == "split" || method == "tod") return obj.split(args.empty() ? "" : args[0].to_string());
        if (method == "trim" || method == "saaf") return obj.trim();
        if (method == "to_upper" || method == "toUpperCase" || method == "upper") return obj.to_upper();
        if (method == "to_lower" || method == "toLowerCase" || method == "lower") return obj.to_lower();
        if (method == "includes" || method == "contains") {
            return MemeValue(!args.empty() && obj.s_val.find(args[0].to_string()) != std::string::npos);
        }
        if (method == "indexOf" || method == "find") {
            size_t p = args.empty() ? std::string::npos : obj.s_val.find(args[0].to_string());
            return MemeValue(p == std::string::npos ? static_cast<int64_t>(-1) : static_cast<int64_t>(p));
        }
        if (method == "replace" || method == "badal") {
            return obj.replace(args.size() > 0 ? args[0].to_string() : "", args.size() > 1 ? args[1].to_string() : "");
        }
        if (method == "slice" || method == "kaat" || method == "substring") {
            int64_t s = args.empty() ? 0 : args[0].as_int();
            int64_t e = (args.size() > 1) ? args[1].as_int() : INT64_MIN;
            return obj.slice(s, e);
        }
        if (method == "starts_with" || method == "startsWith") {
            std::string p = args.empty() ? "" : args[0].to_string();
            return MemeValue(obj.s_val.rfind(p, 0) == 0);
        }
        if (method == "ends_with" || method == "endsWith") {
            std::string p = args.empty() ? "" : args[0].to_string();
            return MemeValue(obj.s_val.size() >= p.size() && obj.s_val.compare(obj.s_val.size() - p.size(), p.size(), p) == 0);
        }
        if (method == "length" || method == "lambai" || method == "size") {
            return MemeValue(static_cast<int64_t>(obj.s_val.size()));
        }
    }

    if (obj.type == MemeValue::TYPE_BYTES) {
        if (method == "length" || method == "size" || method == "lambai" || method == "lambaai" || method == "count") {
            return MemeValue(static_cast<int64_t>(obj.size()));
        }
        if (method == "to_string" || method == "string" || method == "decode" || method == "padh") {
            return MemeValue(obj.to_string());
        }
        if (method == "to_hex" || method == "hex") return obj.to_hex();
        if (method == "kaat" || method == "slice" || method == "substring") {
            int64_t s = args.empty() ? 0 : args[0].as_int();
            int64_t e = (args.size() > 1) ? args[1].as_int() : INT64_MIN;
            return obj.slice(s, e);
        }
        if (method == "jod" || method == "push" || method == "append") {
            if (!args.empty()) obj.push(args[0]);
            return obj;
        }
        if (method == "clear" || method == "saaf") {
            obj.clear();
            return MemeValue();
        }
        if (method == "hai_kya" || method == "has" || method == "contains") {
            return MemeValue(!args.empty() && obj.has(args[0]));
        }
        if (method == "read_u8" && !args.empty()) return MemeValue(obj.read_u8(args[0]));
        if (method == "write_u8" && args.size() >= 2) { obj.write_u8(args[0], args[1]); return MemeValue(); }
        if (method == "read_u16_be" && !args.empty()) return MemeValue(obj.read_u16_be(args[0]));
        if (method == "read_u16_le" && !args.empty()) return MemeValue(obj.read_u16_le(args[0]));
        if (method == "write_u16_be" && args.size() >= 2) { obj.write_u16_be(args[0], args[1]); return MemeValue(); }
        if (method == "write_u16_le" && args.size() >= 2) { obj.write_u16_le(args[0], args[1]); return MemeValue(); }
        if (method == "read_u32_be" && !args.empty()) return MemeValue(obj.read_u32_be(args[0]));
        if (method == "read_u32_le" && !args.empty()) return MemeValue(obj.read_u32_le(args[0]));
        if (method == "write_u32_be" && args.size() >= 2) { obj.write_u32_be(args[0], args[1]); return MemeValue(); }
        if (method == "write_u32_le" && args.size() >= 2) { obj.write_u32_le(args[0], args[1]); return MemeValue(); }
        if (method == "read_u64_be" && !args.empty()) return MemeValue(obj.read_u64_be(args[0]));
        if (method == "read_u64_le" && !args.empty()) return MemeValue(obj.read_u64_le(args[0]));
        if (method == "write_u64_be" && args.size() >= 2) { obj.write_u64_be(args[0], args[1]); return MemeValue(); }
        if (method == "write_u64_le" && args.size() >= 2) { obj.write_u64_le(args[0], args[1]); return MemeValue(); }
        if (method == "read_i32_be" && !args.empty()) return MemeValue(obj.read_i32_be(args[0]));
        if (method == "read_i32_le" && !args.empty()) return MemeValue(obj.read_i32_le(args[0]));
        if (method == "write_i32_be" && args.size() >= 2) { obj.write_i32_be(args[0], args[1]); return MemeValue(); }
        if (method == "write_i32_le" && args.size() >= 2) { obj.write_i32_le(args[0], args[1]); return MemeValue(); }
        if (method == "read_f64_be" && !args.empty()) return MemeValue(obj.read_f64_be(args[0]));
        if (method == "read_f64_le" && !args.empty()) return MemeValue(obj.read_f64_le(args[0]));
        if (method == "write_f64_be" && args.size() >= 2) { obj.write_f64_be(args[0], args[1]); return MemeValue(); }
        if (method == "write_f64_le" && args.size() >= 2) { obj.write_f64_le(args[0], args[1]); return MemeValue(); }
        if (method == "read_f32_le" && !args.empty()) return MemeValue(static_cast<double>(obj.read_f32_le(args[0])));
        if (method == "write_f32_le" && args.size() >= 2) { obj.write_f32_le(args[0], args[1]); return MemeValue(); }
        if (method == "push_u16_le" && !args.empty()) { obj.push_u16_le(args[0]); return obj; }
        if (method == "push_u32_le" && !args.empty()) { obj.push_u32_le(args[0]); return obj; }
        if (method == "push_f32_le" && !args.empty()) { obj.push_f32_le(args[0]); return obj; }
        if (method == "reserve" && !args.empty()) { obj.reserve(args[0]); return MemeValue(); }
        if (method == "fill" && !args.empty()) {
            if (args.size() >= 3) obj.fill(args[0], args[1], args[2]);
            else if (args.size() == 2) obj.fill(args[0], args[1]);
            else obj.fill(args[0]);
            return MemeValue();
        }
    }

    if (obj.type == MemeValue::TYPE_OBJECT && obj.th_val && method == "join") {
        return obj.join();
    }

    return MemeValue();
}

inline MemeValue meme_call_method(const MemeValue &obj, const std::string &method, std::vector<MemeValue> args) {
    MemeValue copy = obj;
    return meme_call_method(copy, method, std::move(args));
}

inline MemeValue meme_call_method(std::vector<MemeValue> &vec, const std::string &method, std::vector<MemeValue> args) {
    MemeValue tmp(std::make_shared<std::vector<MemeValue>>(vec));
    MemeValue res = meme_call_method(tmp, method, std::move(args));
    if (tmp.list_data) vec = *tmp.list_data;
    return res;
}

inline MemeValue meme_call_method(const std::vector<MemeValue> &vec, const std::string &method, std::vector<MemeValue> args) {
    MemeValue tmp(vec);
    return meme_call_method(tmp, method, std::move(args));
}

inline MemeValue meme_call_method(const std::string &str, const std::string &method, std::vector<MemeValue> args) {
    MemeValue tmp(str);
    return meme_call_method(tmp, method, std::move(args));
}

template <typename T, typename... Args>
inline auto meme_send_or_call(T &&obj, Args &&...args) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        return meme_call_method(obj, "send", std::vector<MemeValue>{MemeValue(args)...});
    } else if constexpr (requires { obj.send(args...); }) {
        return obj.send(std::forward<Args>(args)...);
    } else {
        return MemeValue();
    }
}

template <typename T, typename... Args>
inline auto meme_khol_or_call(T &&obj, Args &&...args) {
    if constexpr (std::is_same_v<std::decay_t<T>, MemeValue>) {
        return meme_call_method(obj, "khol", std::vector<MemeValue>{MemeValue(args)...});
    } else if constexpr (requires { obj.khol(args...); }) {
        return obj.khol(std::forward<Args>(args)...);
    } else {
        return MemeValue();
    }
}

// ==========================================
// 19. Unified Cross-Platform Native APIs (`native` / `app`)
// ==========================================

inline MemeValue meme_async_res_to_value(const MemeNative::AsyncResponse &r) {
    auto plist = std::make_shared<std::vector<MemeValue>>();
    for (const auto &p : r.paths) plist->push_back(MemeValue(p));
    std::string st = !r.permissionState.empty() ? r.permissionState : (r.accepted ? "granted" : (r.cancelled ? "denied" : ""));
    return make_map({
        {"ok", MemeValue(r.ok)},
        {"accepted", MemeValue(r.accepted)},
        {"cancelled", MemeValue(r.cancelled)},
        {"state", MemeValue(st)},
        {"canAskAgain", MemeValue(r.canAskAgain)},
        {"limited", MemeValue(r.limited)},
        {"restricted", MemeValue(r.restricted)},
        {"value", MemeValue(r.value)},
        {"path", MemeValue(r.path)},
        {"paths", MemeValue(plist)},
        {"lat", MemeValue(r.lat)},
        {"lon", MemeValue(r.lon)},
        {"accuracy", MemeValue(r.accuracy)},
        {"error", MemeValue(r.error)}
    });
}

inline MemeValue meme_permission_status_to_value(const MemePermissions::PermissionStatus &st) {
    return make_map({
        {"permission", MemeValue(st.permission)},
        {"state", MemeValue(st.state)},
        {"granted", MemeValue(st.granted)},
        {"canAskAgain", MemeValue(st.canAskAgain)},
        {"restricted", MemeValue(st.restricted)},
        {"limited", MemeValue(st.limited)},
        {"platform", MemeValue(st.platform)},
        {"reason", MemeValue(st.reason)},
        {"error", MemeValue(st.error)}
    });
}

struct MemePendingPromiseState {
    std::mutex mu;
    bool done = false;
    MemeValue result;
    std::vector<MemeValue> waiters;
};

inline void meme_attach_promise_methods(MemeValue &target, const std::shared_ptr<MemePendingPromiseState> &state) {
    target["__is_promise__"] = MemeValue(true);
    auto attachThen = meme_fn([state](const std::vector<MemeValue> &a) -> MemeValue {
        if (a.empty() || !a[0].is_callable()) return MemeValue();
        MemeValue fn = a[0];
        auto nextState = std::make_shared<MemePendingPromiseState>();
        bool immediate = false;
        MemeValue resolvedVal;
        {
            std::lock_guard<std::mutex> lock(state->mu);
            if (state->done) {
                immediate = true;
                resolvedVal = state->result;
            } else {
                state->waiters.push_back(meme_fn([fn, nextState](const std::vector<MemeValue> &wa) -> MemeValue {
                    MemeValue out = fn.call_args(wa);
                    std::vector<MemeValue> nextWaiters;
                    {
                        std::lock_guard<std::mutex> nlock(nextState->mu);
                        nextState->done = true;
                        nextState->result = out;
                        nextWaiters = std::move(nextState->waiters);
                        nextState->waiters.clear();
                    }
                    for (const auto &nw : nextWaiters) nw.call_args({out});
                    return out;
                }));
            }
        }
        if (immediate) {
            MemeValue out = fn.call_args({resolvedVal});
            nextState->done = true;
            nextState->result = out;
            MemeValue resMap = (out.type == MemeValue::TYPE_MAP) ? out : make_map({{"value", out}});
            meme_attach_promise_methods(resMap, nextState);
            return resMap;
        }
        MemeValue pending = make_map({});
        meme_attach_promise_methods(pending, nextState);
        return pending;
    });
    target["then"] = attachThen;
    target["phir"] = attachThen;
}

inline MemeValue build_platform_module() {
    auto parseSpecMatch = [](const MemeValue &v) -> bool {
        if (v.type == MemeValue::TYPE_LIST && v.list_data) {
            for (const auto &it : *v.list_data) {
                if (MemePlatform::matchPlatformSpec(it.to_string())) return true;
            }
            return false;
        }
        return MemePlatform::matchPlatformSpec(v.to_string());
    };
    return make_map({
        {"os", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::currentPlatform()); })},
        {"arch", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::currentArch()); })},
        {"is", meme_fn([parseSpecMatch](const std::vector<MemeValue> &a) {
            return MemeValue(a.empty() ? false : parseSpecMatch(a[0]));
        })},
        {"isIos", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::currentPlatform() == "ios"); })},
        {"isAndroid", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::currentPlatform() == "android"); })},
        {"isMac", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::currentPlatform() == "mac"); })},
        {"isWindows", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::currentPlatform() == "windows"); })},
        {"isLinux", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::currentPlatform() == "linux"); })},
        {"isWeb", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::isWeb()); })},
        {"isMobile", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::isMobile()); })},
        {"isDesktop", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::isDesktop()); })},
        {"isNative", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::isNative()); })},
        {"isApple", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::isApple()); })},
        {"isPosix", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemePlatform::isPosix()); })},
        {"select", meme_fn([](const std::vector<MemeValue> &a) -> MemeValue {
            if (a.empty() || a[0].type != MemeValue::TYPE_MAP) return MemeValue();
            for (const auto &k : MemePlatform::platformSelectPriority()) {
                if (a[0].has(k)) return a[0].get(k);
            }
            return MemeValue();
        })},
        {"info", meme_fn([](const std::vector<MemeValue> &) {
            return make_map({
                {"os", MemeValue(MemePlatform::currentPlatform())},
                {"arch", MemeValue(MemePlatform::currentArch())},
                {"isMobile", MemeValue(MemePlatform::isMobile())},
                {"isDesktop", MemeValue(MemePlatform::isDesktop())},
                {"isWeb", MemeValue(MemePlatform::isWeb())},
                {"isNative", MemeValue(MemePlatform::isNative())},
                {"isApple", MemeValue(MemePlatform::isApple())}
            });
        })}
    });
}

inline MemeValue build_permissions_module() {
    auto extractCb = [](const std::vector<MemeValue> &a) -> MemeValue {
        if (a.size() >= 2 && a.back().is_callable()) return a.back();
        return MemeValue();
    };
    return make_map({
        {"check", meme_fn([](const std::vector<MemeValue> &a) {
            std::string cap = a.empty() ? "" : a[0].to_string();
            return meme_permission_status_to_value(MemeNative::checkPermission(cap));
        })},
        {"status", meme_fn([](const std::vector<MemeValue> &a) {
            std::string cap = a.empty() ? "" : a[0].to_string();
            return meme_permission_status_to_value(MemeNative::checkPermission(cap));
        })},
        {"isSupported", meme_fn([](const std::vector<MemeValue> &a) {
            std::string cap = a.empty() ? "" : a[0].to_string();
            std::string plat = a.size() > 1 ? a[1].to_string() : "";
            return MemeValue(MemePermissions::isSupportedOnPlatform(cap, plat));
        })},
        {"declared", meme_fn([](const std::vector<MemeValue> &) {
            auto caps = MemePermissions::getDeclaredPermissions();
            auto list = std::make_shared<std::vector<MemeValue>>();
            for (const auto &c : caps) list->push_back(MemeValue(c));
            return MemeValue(list);
        })},
        {"openSettings", meme_fn([](const std::vector<MemeValue> &a) {
            std::string cap = a.empty() ? "" : a[0].to_string();
            return MemeValue(MemeNative::openAppSettings(cap));
        })},
        {"request", meme_fn([extractCb](const std::vector<MemeValue> &a) {
            std::string cap = a.empty() ? "" : a[0].to_string();
            MemeValue cb = extractCb(a);
            auto pstate = std::make_shared<MemePendingPromiseState>();
            MemeValue ret = meme_permission_status_to_value(MemeNative::checkPermission(cap));
            MemeNative::requestPermissionAsync(cap, [pstate, cb](const MemePermissions::PermissionStatus &st) {
                MemeValue mv = meme_permission_status_to_value(st);
                std::vector<MemeValue> waiters;
                {
                    std::lock_guard<std::mutex> lock(pstate->mu);
                    pstate->done = true;
                    pstate->result = mv;
                    waiters = std::move(pstate->waiters);
                    pstate->waiters.clear();
                }
                if (cb.is_callable()) cb.call_args({mv});
                for (const auto &w : waiters) w.call_args({mv});
            });
            {
                std::lock_guard<std::mutex> lock(pstate->mu);
                if (pstate->done) ret = pstate->result;
            }
            meme_attach_promise_methods(ret, pstate);
            return ret;
        })},
        {"requestMany", meme_fn([extractCb](const std::vector<MemeValue> &a) {
            std::vector<std::string> caps;
            if (!a.empty() && a[0].type == MemeValue::TYPE_LIST && a[0].list_data) {
                for (const auto &e : *a[0].list_data) caps.push_back(e.to_string());
            } else if (!a.empty() && !a[0].is_callable()) {
                caps.push_back(a[0].to_string());
            }
            MemeValue cb = extractCb(a);
            auto pstate = std::make_shared<MemePendingPromiseState>();
            if (caps.empty()) {
                MemeValue emptyRes = make_map({});
                pstate->done = true;
                pstate->result = emptyRes;
                if (cb.is_callable()) cb.call_args({emptyRes});
                meme_attach_promise_methods(emptyRes, pstate);
                return emptyRes;
            }
            struct BatchState {
                std::mutex mu;
                size_t remaining = 0;
                MemeValue results = make_map({});
            };
            auto batch = std::make_shared<BatchState>();
            batch->remaining = caps.size();
            for (const auto &rawC : caps) {
                std::string key = MemePermissions::normalizeCapability(rawC);
                MemeNative::requestPermissionAsync(rawC, [batch, pstate, cb, key](const MemePermissions::PermissionStatus &st) {
                    bool allDone = false;
                    MemeValue snapshot;
                    {
                        std::lock_guard<std::mutex> lock(batch->mu);
                        batch->results[key] = meme_permission_status_to_value(st);
                        if (batch->remaining > 0) batch->remaining--;
                        if (batch->remaining == 0) {
                            allDone = true;
                            snapshot = batch->results;
                        }
                    }
                    if (allDone) {
                        std::vector<MemeValue> waiters;
                        {
                            std::lock_guard<std::mutex> lock(pstate->mu);
                            pstate->done = true;
                            pstate->result = snapshot;
                            waiters = std::move(pstate->waiters);
                            pstate->waiters.clear();
                        }
                        if (cb.is_callable()) cb.call_args({snapshot});
                        for (const auto &w : waiters) w.call_args({snapshot});
                    }
                });
            }
            MemeValue ret = make_map({});
            {
                std::lock_guard<std::mutex> lock(pstate->mu);
                if (pstate->done) ret = pstate->result;
            }
            meme_attach_promise_methods(ret, pstate);
            return ret;
        })}
    });
}

inline MemeValue meme_device_info_to_value(const MemeNative::DeviceInfo &d) {
    return make_map({
        {"os", MemeValue(d.os)},
        {"arch", MemeValue(d.arch)},
        {"model", MemeValue(d.model)},
        {"osVersion", MemeValue(d.osVersion)},
        {"locale", MemeValue(d.locale)},
        {"timezone", MemeValue(d.timezone)},
        {"theme", MemeValue(d.theme)},
        {"isDark", MemeValue(d.isDark)},
        {"isMobile", MemeValue(d.isMobile)},
        {"isDesktop", MemeValue(d.isDesktop)},
        {"isWeb", MemeValue(d.isWeb)}
    });
}

inline MemeValue meme_battery_info_to_value(const MemeNative::BatteryInfo &b) {
    return make_map({
        {"level", MemeValue(b.level)},
        {"charging", MemeValue(b.charging)},
        {"state", MemeValue(b.state)},
        {"supported", MemeValue(b.supported)}
    });
}

inline MemeValue meme_network_info_to_value(const MemeNative::NetworkInfo &n) {
    return make_map({
        {"online", MemeValue(n.online)},
        {"type", MemeValue(n.type)}
    });
}

inline MemeValue build_native_module() {
    auto makeCb = [](const std::vector<MemeValue> &a, size_t idx) -> MemeNative::AsyncCallback {
        if (idx < a.size() && a[idx].is_callable()) {
            MemeValue cb = a[idx];
            return [cb](const MemeNative::AsyncResponse &r) {
                cb.call_args({meme_async_res_to_value(r)});
            };
        }
        return nullptr;
    };
    auto findLastCb = [](const std::vector<MemeValue> &a) -> MemeNative::AsyncCallback {
        if (!a.empty() && a.back().is_callable()) {
            MemeValue cb = a.back();
            return [cb](const MemeNative::AsyncResponse &r) {
                cb.call_args({meme_async_res_to_value(r)});
            };
        }
        return nullptr;
    };
    auto readOptTitle = [](const std::vector<MemeValue> &a, const std::string &defTitle) -> std::string {
        if (a.empty() || a[0].is_callable()) return defTitle;
        if (a[0].type == MemeValue::TYPE_MAP) return a[0].get("title", MemeValue(defTitle)).to_string();
        return a[0].to_string();
    };
    auto readOptDefName = [](const std::vector<MemeValue> &a) -> std::string {
        if (!a.empty() && a[0].type == MemeValue::TYPE_MAP) return a[0].get("defaultName", MemeValue("")).to_string();
        return "";
    };

    MemeValue clipboardMod = make_map({
        {"get", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::clipboardGet()); })},
        {"read", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::clipboardGet()); })},
        {"set", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(MemeNative::clipboardSet(a.empty() ? "" : a[0].to_string())); })},
        {"write", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(MemeNative::clipboardSet(a.empty() ? "" : a[0].to_string())); })},
        {"hasText", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::clipboardHasText()); })},
        {"clear", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::clipboardClear()); })}
    });

    MemeValue dialogMod = make_map({
        {"alert", meme_fn([makeCb](const std::vector<MemeValue> &a) {
            std::string title = a.size() > 0 ? a[0].to_string() : "Alert";
            std::string msg = a.size() > 1 ? a[1].to_string() : "";
            MemeNative::alertAsync(title, msg, makeCb(a, 2));
            return MemeValue(true);
        })},
        {"confirm", meme_fn([makeCb](const std::vector<MemeValue> &a) {
            std::string title = a.size() > 0 ? a[0].to_string() : "Confirm";
            std::string msg = a.size() > 1 ? a[1].to_string() : "";
            auto accepted = std::make_shared<bool>(true);
            auto cb = makeCb(a, 2);
            MemeNative::confirmAsync(title, msg, [cb, accepted](const MemeNative::AsyncResponse &r) {
                *accepted = r.accepted;
                if (cb) cb(r);
            });
            return MemeValue(*accepted);
        })},
        {"prompt", meme_fn([findLastCb](const std::vector<MemeValue> &a) {
            std::string title = a.size() > 0 ? a[0].to_string() : "Input";
            std::string msg = a.size() > 1 ? a[1].to_string() : "";
            std::string def = (a.size() > 2 && !a[2].is_callable()) ? a[2].to_string() : "";
            auto outVal = std::make_shared<std::string>(def);
            auto cb = findLastCb(a);
            MemeNative::promptAsync(title, msg, def, [cb, outVal](const MemeNative::AsyncResponse &r) {
                *outVal = r.value;
                if (cb) cb(r);
            });
            return MemeValue(*outVal);
        })},
        {"pickFile", meme_fn([findLastCb, readOptTitle, readOptDefName](const std::vector<MemeValue> &a) {
            auto syncRes = std::make_shared<MemeNative::AsyncResponse>();
            auto cb = findLastCb(a);
            MemeNative::fileDialogAsync("open", readOptTitle(a, "Open File"), readOptDefName(a), [cb, syncRes](const MemeNative::AsyncResponse &r) {
                *syncRes = r;
                if (cb) cb(r);
            });
            return meme_async_res_to_value(*syncRes);
        })},
        {"saveFile", meme_fn([findLastCb, readOptTitle, readOptDefName](const std::vector<MemeValue> &a) {
            auto syncRes = std::make_shared<MemeNative::AsyncResponse>();
            auto cb = findLastCb(a);
            MemeNative::fileDialogAsync("save", readOptTitle(a, "Save File"), readOptDefName(a), [cb, syncRes](const MemeNative::AsyncResponse &r) {
                *syncRes = r;
                if (cb) cb(r);
            });
            return meme_async_res_to_value(*syncRes);
        })},
        {"pickFolder", meme_fn([findLastCb, readOptTitle, readOptDefName](const std::vector<MemeValue> &a) {
            auto syncRes = std::make_shared<MemeNative::AsyncResponse>();
            auto cb = findLastCb(a);
            MemeNative::fileDialogAsync("folder", readOptTitle(a, "Select Folder"), readOptDefName(a), [cb, syncRes](const MemeNative::AsyncResponse &r) {
                *syncRes = r;
                if (cb) cb(r);
            });
            return meme_async_res_to_value(*syncRes);
        })}
    });

    MemeValue hapticsMod = make_map({
        {"impact", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(MemeNative::hapticImpact(a.empty() ? "medium" : a[0].to_string())); })},
        {"notify", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(MemeNative::hapticNotify(a.empty() ? "success" : a[0].to_string())); })},
        {"selection", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::hapticSelection()); })},
        {"vibrate", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(MemeNative::hapticVibrate(a.empty() ? 100 : static_cast<int>(a[0].as_int()))); })}
    });

    MemeValue notifyMod = make_map({
        {"requestPermission", meme_fn([findLastCb](const std::vector<MemeValue> &a) {
            auto ok = std::make_shared<bool>(true);
            auto cb = findLastCb(a);
            MemeNative::notifyRequestPermissionAsync([cb, ok](const MemeNative::AsyncResponse &r) { *ok = r.accepted; if (cb) cb(r); });
            return MemeValue(*ok);
        })},
        {"send", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(MemeNative::notifySend(a.size() > 0 ? a[0].to_string() : "Notification", a.size() > 1 ? a[1].to_string() : ""));
        })},
        {"badge", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(MemeNative::setBadgeCount(a.empty() ? 0 : static_cast<int>(a[0].as_int())));
        })}
    });

    auto shareFn = meme_fn([findLastCb](const std::vector<MemeValue> &a) {
        std::string text, title, url;
        if (!a.empty() && a[0].type == MemeValue::TYPE_MAP) {
            text = a[0].get("text", MemeValue("")).to_string();
            title = a[0].get("title", MemeValue("")).to_string();
            url = a[0].get("url", MemeValue("")).to_string();
        } else if (!a.empty() && !a[0].is_callable()) {
            text = a[0].to_string();
        }
        MemeNative::shareAsync(text, title, url, findLastCb(a));
        return MemeValue(true);
    });

    MemeValue launcherMod = make_map({
        {"openUrl", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(a.empty() ? false : MemeNative::openUrl(a[0].to_string())); })},
        {"canOpenUrl", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(a.empty() ? false : MemeNative::canOpenUrl(a[0].to_string())); })},
        {"share", shareFn}
    });

    MemeValue deviceMod = make_map({
        {"info", meme_fn([](const std::vector<MemeValue> &) { return meme_device_info_to_value(MemeNative::getDeviceInfo()); })},
        {"platform", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::getDeviceInfo().os); })},
        {"isMobile", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::getDeviceInfo().isMobile); })},
        {"isDesktop", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::getDeviceInfo().isDesktop); })},
        {"isWeb", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::getDeviceInfo().isWeb); })},
        {"locale", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::getDeviceInfo().locale); })},
        {"timezone", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::getDeviceInfo().timezone); })},
        {"theme", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::getDeviceInfo().theme); })},
        {"safeArea", meme_fn([](const std::vector<MemeValue> &) {
            auto s = MemeNative::getScreenInfo();
            return make_map({
                {"top", MemeValue(static_cast<double>(s.safeTop))},
                {"bottom", MemeValue(static_cast<double>(s.safeBottom))},
                {"left", MemeValue(static_cast<double>(s.safeLeft))},
                {"right", MemeValue(static_cast<double>(s.safeRight))}
            });
        })},
        {"screen", meme_fn([](const std::vector<MemeValue> &) {
            auto s = MemeNative::getScreenInfo();
            return make_map({
                {"width", MemeValue(static_cast<double>(s.width))},
                {"height", MemeValue(static_cast<double>(s.height))},
                {"scale", MemeValue(static_cast<double>(s.scale))},
                {"safeTop", MemeValue(static_cast<double>(s.safeTop))},
                {"safeBottom", MemeValue(static_cast<double>(s.safeBottom))},
                {"safeLeft", MemeValue(static_cast<double>(s.safeLeft))},
                {"safeRight", MemeValue(static_cast<double>(s.safeRight))}
            });
        })}
    });

    auto batteryFn = meme_fn([](const std::vector<MemeValue> &) { return meme_battery_info_to_value(MemeNative::getBatteryInfo()); });
    auto networkFn = meme_fn([](const std::vector<MemeValue> &) { return meme_network_info_to_value(MemeNative::getNetworkInfo()); });
    MemeValue powerMod = make_map({{"battery", batteryFn}, {"network", networkFn}});

    auto pathsFn = meme_fn([](const std::vector<MemeValue> &) {
        auto p = MemeNative::getAppPaths();
        return make_map({
            {"appData", MemeValue(p.appData)},
            {"cache", MemeValue(p.cache)},
            {"documents", MemeValue(p.documents)},
            {"temp", MemeValue(p.temp)}
        });
    });

    MemeValue storageMod = make_map({
        {"get", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(MemeNative::storageGet(a.size() > 0 ? a[0].to_string() : "", a.size() > 1 ? a[1].to_string() : ""));
        })},
        {"set", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(MemeNative::storageSet(a.size() > 0 ? a[0].to_string() : "", a.size() > 1 ? a[1].to_string() : ""));
        })},
        {"remove", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(a.empty() ? false : MemeNative::storageRemove(a[0].to_string()));
        })},
        {"keys", meme_fn([](const std::vector<MemeValue> &) {
            auto ks = MemeNative::storageKeys();
            auto out = std::make_shared<std::vector<MemeValue>>();
            for (const auto &k : ks) out->push_back(MemeValue(k));
            return MemeValue(out);
        })}
    });

    MemeValue keychainMod = make_map({
        {"get", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(MemeNative::keychainGet(a.size() > 0 ? a[0].to_string() : "default", a.size() > 1 ? a[1].to_string() : ""));
        })},
        {"set", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(MemeNative::keychainSet(a.size() > 0 ? a[0].to_string() : "default", a.size() > 1 ? a[1].to_string() : "", a.size() > 2 ? a[2].to_string() : ""));
        })},
        {"remove", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(MemeNative::keychainRemove(a.size() > 0 ? a[0].to_string() : "default", a.size() > 1 ? a[1].to_string() : ""));
        })}
    });

    MemeValue biometricsMod = make_map({
        {"isAvailable", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::biometricsAvailable()); })},
        {"authenticate", meme_fn([findLastCb](const std::vector<MemeValue> &a) {
            std::string reason = (!a.empty() && !a[0].is_callable()) ? a[0].to_string() : "Authenticate";
            MemeNative::biometricsAuthAsync(reason, findLastCb(a));
            return MemeValue(true);
        })}
    });

    MemeValue audioMod = make_map({
        {"beep", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(MemeNative::beep(a.size() > 0 ? a[0].as_double() : 440.0, a.size() > 1 ? static_cast<int>(a[1].as_int()) : 150));
        })},
        {"speak", meme_fn([](const std::vector<MemeValue> &a) {
            double rate = 1.0;
            if (a.size() > 1) {
                rate = (a[1].type == MemeValue::TYPE_MAP) ? a[1].get("rate", MemeValue(1.0)).as_double() : a[1].as_double();
            }
            return MemeValue(MemeNative::speak(a.empty() ? "" : a[0].to_string(), rate));
        })},
        {"stopSpeaking", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::stopSpeaking()); })},
        {"playSound", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(a.empty() ? false : MemeNative::playSound(a[0].to_string())); })},
        {"createPcm", meme_fn([](const std::vector<MemeValue> &a) -> MemeValue {
            if (a.size() < 2 || a[0].type != MemeValue::TYPE_BYTES || !a[0].bytes_val) {
                return MemeValue(static_cast<int64_t>(-1));
            }
            int sr = static_cast<int>(a[1].as_int());
            return MemeValue(static_cast<int64_t>(MemeNative::createPcm(*a[0].bytes_val, sr)));
        })},
        {"playPcm", meme_fn([](const std::vector<MemeValue> &a) -> MemeValue {
            if (a.empty()) return MemeValue(false);
            int sid = static_cast<int>(a[0].as_int());
            double vol = a.size() > 1 ? a[1].as_double() : 1.0;
            double pitch = a.size() > 2 ? a[2].as_double() : 1.0;
            return MemeValue(MemeNative::playPcm(sid, vol, pitch));
        })}
    });

    MemeValue locationMod = make_map({
        {"get", meme_fn([findLastCb](const std::vector<MemeValue> &a) {
            MemeNative::getLocationAsync(findLastCb(a));
            return MemeValue(true);
        })}
    });

    MemeValue cameraMod = make_map({
        {"pickPhoto", meme_fn([findLastCb, readOptTitle](const std::vector<MemeValue> &a) {
            MemeNative::fileDialogAsync("photo", readOptTitle(a, "Pick Photo"), "", findLastCb(a));
            return MemeValue(true);
        })},
        {"capture", meme_fn([findLastCb, readOptTitle](const std::vector<MemeValue> &a) {
            MemeNative::fileDialogAsync("camera", readOptTitle(a, "Capture Photo"), "", findLastCb(a));
            return MemeValue(true);
        })}
    });

    MemeValue sensorsMod = make_map({
        {"accelerometer", meme_fn([](const std::vector<MemeValue> &) {
            auto s = MemeNative::getSensorSnapshot();
            return make_map({{"x", MemeValue(s.accelX)}, {"y", MemeValue(s.accelY)}, {"z", MemeValue(s.accelZ)}, {"available", MemeValue(s.available)}});
        })},
        {"gyroscope", meme_fn([](const std::vector<MemeValue> &) {
            auto s = MemeNative::getSensorSnapshot();
            return make_map({{"x", MemeValue(s.gyroX)}, {"y", MemeValue(s.gyroY)}, {"z", MemeValue(s.gyroZ)}, {"available", MemeValue(s.available)}});
        })},
        {"poll", meme_fn([](const std::vector<MemeValue> &) {
            auto s = MemeNative::getSensorSnapshot();
            return make_map({
                {"accelX", MemeValue(s.accelX)}, {"accelY", MemeValue(s.accelY)}, {"accelZ", MemeValue(s.accelZ)},
                {"gyroX", MemeValue(s.gyroX)}, {"gyroY", MemeValue(s.gyroY)}, {"gyroZ", MemeValue(s.gyroZ)},
                {"available", MemeValue(s.available)}
            });
        })}
    });

    MemeValue windowMod = make_map({
        {"setTitle", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(MemeNative::setWindowTitle(a.empty() ? "" : a[0].to_string())); })},
        {"setSize", meme_fn([](const std::vector<MemeValue> &a) {
            return MemeValue(a.size() >= 2 ? MemeNative::setWindowSize(static_cast<int>(a[0].as_int()), static_cast<int>(a[1].as_int())) : false);
        })},
        {"setFullscreen", meme_fn([](const std::vector<MemeValue> &a) { return MemeValue(MemeNative::setFullscreen(a.empty() ? true : a[0].is_truthy())); })},
        {"minimize", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::minimizeWindow()); })},
        {"focus", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::focusWindow()); })},
        {"hideKeyboard", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::hideKeyboard()); })}
    });

    MemeValue appSubMod = make_map({
        {"syncStorage", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::syncStorage()); })}
    });

    auto readAssetsFn = meme_fn([](const std::vector<MemeValue> &a) -> MemeValue {
        std::vector<uint8_t> buf;
        if (!a.empty()) MemeNative::readAssetBytes(a[0].to_string(), buf);
        return MemeValue(std::move(buf));
    });
    MemeValue assetsMod = make_map({
        {"readBytes", readAssetsFn},
        {"read_bytes", readAssetsFn},
        {"exists", meme_fn([](const std::vector<MemeValue> &a) -> MemeValue {
            return MemeValue(a.empty() ? false : MemeNative::assetExists(a[0].to_string()));
        })}
    });

    return make_map({
        {"clipboard", clipboardMod},
        {"dialog", dialogMod},
        {"haptics", hapticsMod},
        {"notify", notifyMod},
        {"launcher", launcherMod},
        {"share", shareFn},
        {"device", deviceMod},
        {"power", powerMod},
        {"battery", batteryFn},
        {"network", networkFn},
        {"paths", pathsFn},
        {"storage", storageMod},
        {"keychain", keychainMod},
        {"biometrics", biometricsMod},
        {"biometric", biometricsMod},
        {"audio", audioMod},
        {"app", appSubMod},
        {"camera", cameraMod},
        {"location", locationMod},
        {"sensors", sensorsMod},
        {"window", windowMod},
        {"assets", assetsMod},
        {"platform", build_platform_module()},
        {"permissions", build_permissions_module()},
        {"perms", build_permissions_module()}
    });
}

inline MemeValue native = build_native_module();
inline MemeValue platform = meme_index(native, "platform");
inline MemeValue permissions = meme_index(native, "permissions");
inline MemeValue perms = permissions;

inline MemeValue build_app_module() {
    MemeValue alertFn = meme_index(meme_index(native, "dialog"), "alert");
    MemeValue confirmFn = meme_index(meme_index(native, "dialog"), "confirm");
    MemeValue promptFn = meme_index(meme_index(native, "dialog"), "prompt");
    MemeValue pickFileFn = meme_fn([](const std::vector<MemeValue> &a) {
        auto res = std::make_shared<MemeNative::AsyncResponse>();
        MemeNative::fileDialogAsync("open", a.empty() ? "Select File" : a[0].to_string(), "", [res](const MemeNative::AsyncResponse &r) { *res = r; });
        return MemeValue(res->path);
    });
    MemeValue openFn = meme_index(meme_index(native, "launcher"), "openUrl");
    return make_map({
        {"alert", alertFn},
        {"dikha_box", alertFn},
        {"puch_box", promptFn},
        {"input_box", promptFn},
        {"han_na_box", confirmFn},
        {"confirm_box", confirmFn},
        {"file_chuno", pickFileFn},
        {"pick_file", pickFileFn},
        {"save_file", meme_index(meme_index(native, "dialog"), "saveFile")},
        {"pick_folder", meme_index(meme_index(native, "dialog"), "pickFolder")},
        {"notify", meme_index(meme_index(native, "notify"), "send")},
        {"khol", openFn},
        {"open", openFn},
        {"syncStorage", meme_fn([](const std::vector<MemeValue> &) { return MemeValue(MemeNative::syncStorage()); })},
        {"open_url", openFn},
        {"openUrl", openFn},
        {"share", meme_index(native, "share")},
        {"haptic", meme_index(meme_index(native, "haptics"), "impact")},
        {"device_info", meme_index(meme_index(native, "device"), "info")},
        {"battery", meme_index(native, "battery")},
        {"network", meme_index(native, "network")},
        {"platform", platform},
        {"permissions", permissions},
        {"perms", permissions}
    });
}

inline MemeValue app = build_app_module();

#ifdef MEME_HAS_EVAL
extern "C" int meme_eval_sandbox(const char *source_code,
                                 const char *stdin_text,
                                 const char **out_stdout,
                                 const char **out_error,
                                 const char **out_gpu_json,
                                 double *out_duration_ms);
#endif

inline MemeValue build_meme_module() {
    auto evalFn = meme_fn([](const std::vector<MemeValue> &args) -> MemeValue {
        std::string src = args.empty() ? "" : args[0].to_string();
        std::string stdinStr = args.size() > 1 ? args[1].to_string() : "";
#ifdef MEME_HAS_EVAL
        const char *outStdout = "";
        const char *outErr = "";
        const char *outGpu = "[]";
        double ms = 0.0;
        int isErr = meme_eval_sandbox(src.c_str(), stdinStr.c_str(), &outStdout, &outErr, &outGpu, &ms);
        std::string gpuStr = outGpu ? outGpu : "[]";
        MemeValue gpuList = MemeValue(std::vector<MemeValue>{});
        try {
            MemeValue parsed = MemeRuntimeJson::Parser(gpuStr).parseValue();
            if (parsed.type == MemeValue::TYPE_LIST) gpuList = parsed;
        } catch (...) {}
        bool hasUi = (gpuList.type == MemeValue::TYPE_LIST && gpuList.list_data && !gpuList.list_data->empty());
        return make_map({
            {"output", MemeValue(std::string(outStdout ? outStdout : ""))},
            {"error", MemeValue(std::string(outErr ? outErr : ""))},
            {"isError", MemeValue(isErr != 0)},
            {"durationMs", MemeValue(ms)},
            {"gpuCommands", gpuList},
            {"gpuCommandsJson", MemeValue(gpuStr)},
            {"hasUi", MemeValue(hasUi)}
        });
#else
        (void)src; (void)stdinStr;
        return make_map({
            {"output", MemeValue(std::string("meme.eval() unavailable: compile with MEME_HAS_EVAL"))},
            {"error", MemeValue(std::string("MEME_HAS_EVAL not linked"))},
            {"isError", MemeValue(true)},
            {"durationMs", MemeValue(0.0)},
            {"gpuCommands", MemeValue(std::vector<MemeValue>{})},
            {"gpuCommandsJson", MemeValue(std::string("[]"))},
            {"hasUi", MemeValue(false)}
        });
#endif
    });
    auto versionFn = meme_fn([](const std::vector<MemeValue> &) -> MemeValue {
        return MemeValue(std::string("MEMElang v1.0 [Ye Bik Gayi Hai Gormint Edition]"));
    });
    return make_map({
        {"eval", evalFn},
        {"run", evalFn},
        {"exec", evalFn},
        {"chala", evalFn},
        {"version", versionFn}
    });
}

inline MemeValue meme = build_meme_module();

#ifdef MEME_HAS_JS_BRIDGE
#include "../bridge/JsEngineCore.h"

inline MemeValue meme_js_node_to_val(const MemeJs::JsNode &n, const std::shared_ptr<MemeJs::JsEngineSession> &sess, int depth = 0);

inline MemeJs::JsNode meme_val_to_js_node(const MemeValue &v, const std::shared_ptr<MemeJs::JsEngineSession> &sess = nullptr, int depth = 0) {
    if (depth >= 12) return MemeJs::JsNode::makeNull();
    switch (v.type) {
        case MemeValue::TYPE_NALLA: return MemeJs::JsNode::makeNull();
        case MemeValue::TYPE_BOOL: return MemeJs::JsNode::makeBool(v.b_val);
        case MemeValue::TYPE_INT: return MemeJs::JsNode::makeInt(v.i_val);
        case MemeValue::TYPE_FLOAT: return MemeJs::JsNode::makeDouble(v.f_val);
        case MemeValue::TYPE_STRING: return MemeJs::JsNode::makeString(v.s_val);
        case MemeValue::TYPE_LIST: {
            std::vector<MemeJs::JsNode> arr;
            if (v.list_data) {
                for (const auto &it : *v.list_data) arr.push_back(meme_val_to_js_node(it, sess, depth + 1));
            }
            return MemeJs::JsNode::makeArray(std::move(arr));
        }
        case MemeValue::TYPE_MAP: {
            std::vector<std::pair<std::string, MemeJs::JsNode>> obj;
            if (v.map_data) {
                for (const auto &k : v.map_data->map_keys) {
                    obj.emplace_back(k, meme_val_to_js_node(v.get(k), sess, depth + 1));
                }
            }
            return MemeJs::JsNode::makeObject(std::move(obj));
        }
        default:
            if (v.is_callable() && sess) {
                MemeValue fnCopy = v;
                return MemeJs::JsNode::makeHostFn([fnCopy, sess](const std::vector<MemeJs::JsNode> &args) -> MemeJs::JsNode {
                    std::vector<MemeValue> margs;
                    margs.reserve(args.size());
                    for (const auto &a : args) margs.push_back(meme_js_node_to_val(a, sess));
                    return meme_val_to_js_node(fnCopy.call_args(margs), sess);
                });
            }
            return MemeJs::JsNode::makeString(v.to_string());
    }
}

inline MemeValue meme_js_node_to_val(const MemeJs::JsNode &n, const std::shared_ptr<MemeJs::JsEngineSession> &sess, int depth) {
    if (depth >= 12) return MemeValue();
    switch (n.kind) {
        case MemeJs::JsNode::K_NULL: return MemeValue();
        case MemeJs::JsNode::K_BOOL: return MemeValue(n.bVal);
        case MemeJs::JsNode::K_INT: return MemeValue(static_cast<int64_t>(n.iVal));
        case MemeJs::JsNode::K_DOUBLE: return MemeValue(n.dVal);
        case MemeJs::JsNode::K_STRING: return MemeValue(n.sVal);
        case MemeJs::JsNode::K_ARRAY: {
            std::vector<MemeValue> l;
            for (const auto &el : n.arrVal) l.push_back(meme_js_node_to_val(el, sess, depth + 1));
            return MemeValue(std::move(l));
        }
        case MemeJs::JsNode::K_OBJECT: {
            MemeValue m = make_map({});
            for (const auto &kv : n.objVal) m[kv.first] = meme_js_node_to_val(kv.second, sess, depth + 1);
            return m;
        }
        case MemeJs::JsNode::K_FUNCTION: {
            uint64_t fnId = n.fnId;
            MemeValue fn = meme_fn([sess, fnId](const std::vector<MemeValue> &args) -> MemeValue {
                std::vector<MemeJs::JsNode> jsArgs;
                for (const auto &a : args) jsArgs.push_back(meme_val_to_js_node(a, sess));
                return meme_js_node_to_val(sess->callFunction(fnId, jsArgs), sess);
            });
            if (!n.objVal.empty()) {
                MemeValue m = make_map({});
                m["__call__"] = fn;
                m["default"] = fn;
                for (const auto &kv : n.objVal) m[kv.first] = meme_js_node_to_val(kv.second, sess, depth + 1);
                return m;
            }
            return fn;
        }
        case MemeJs::JsNode::K_HOST_FUNCTION:
            return MemeValue();
    }
    return MemeValue();
}

inline MemeValue meme_load_npm_module(const std::string &pkg, const std::string &callerDir = "") {
    auto sess = MemeJs::sharedSession();
    if (pkg == "js:eval" || pkg == "eval") {
        MemeValue m = make_map({});
        m["eval"] = meme_fn([sess](const std::vector<MemeValue> &a) -> MemeValue {
            return meme_js_node_to_val(sess->evalScript(a.empty() ? "" : a[0].to_string(), "<js:eval>"), sess);
        });
        m["__jsEngine"] = MemeValue(std::string(MemeJs::JsEngineSession::engineName()));
        return m;
    }
    MemeJs::JsNode node = sess->loadPackage(pkg, callerDir);
    MemeValue conv = meme_js_node_to_val(node, sess);
    MemeValue mod = make_map({});
    std::string aliasSym = MemeJs::deriveModuleSymbolAlias(pkg);
    if (conv.type == MemeValue::TYPE_MAP && conv.map_data) {
        mod = conv;
        if (!mod.has("default") && mod.has(aliasSym)) mod["default"] = mod.get(aliasSym);
    } else if (conv.is_callable()) {
        mod["__call__"] = conv;
        mod["default"] = conv;
        if (!aliasSym.empty()) mod[aliasSym] = conv;
    } else {
        mod["default"] = conv;
    }
    mod["__jsEngine"] = MemeValue(std::string(MemeJs::JsEngineSession::engineName()));
    mod["eval"] = meme_fn([sess](const std::vector<MemeValue> &a) -> MemeValue {
        return meme_js_node_to_val(sess->evalScript(a.empty() ? "" : a[0].to_string(), "<js:eval>"), sess);
    });
    return mod;
}
#endif

#endif // MEME_RUNTIME_H
