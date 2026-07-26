#pragma once

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

enum LogLevel { LOG_DEBUG = 0, LOG_INFO = 1, LOG_WARN = 2, LOG_ERROR = 3 };

inline LogLevel g_log_level = LOG_DEBUG;

inline void init_log_level() {
    const char* env = std::getenv("LOG_LEVEL");
    if (!env) { g_log_level = LOG_DEBUG; return; }
    if (strcasecmp(env, "INFO") == 0) g_log_level = LOG_INFO;
    else if (strcasecmp(env, "WARN") == 0 || strcasecmp(env, "WARNING") == 0) g_log_level = LOG_WARN;
    else if (strcasecmp(env, "ERROR") == 0) g_log_level = LOG_ERROR;
    else g_log_level = LOG_DEBUG;
}

#define DS_LOG(level, tag, fmt, ...) do { \
    if (level >= g_log_level) { \
        const char* lvl_str = (level == LOG_DEBUG) ? "DEBUG" : \
                              (level == LOG_INFO)  ? "INFO"  : \
                              (level == LOG_WARN)  ? "WARN"  : "ERROR"; \
        struct timespec ts; clock_gettime(CLOCK_REALTIME, &ts); \
        struct tm tm; localtime_r(&ts.tv_sec, &tm); \
        fprintf(stderr, "[%04d-%02d-%02d %02d:%02d:%02d.%03ld] [%s] [%s] " fmt "\n", \
                tm.tm_year+1900, tm.tm_mon+1, tm.tm_mday, \
                tm.tm_hour, tm.tm_min, tm.tm_sec, ts.tv_nsec/1000000, \
                lvl_str, tag, ##__VA_ARGS__); \
    } \
} while(0)

#define LOG_D(tag, fmt, ...) DS_LOG(LOG_DEBUG, tag, fmt, ##__VA_ARGS__)
#define LOG_I(tag, fmt, ...) DS_LOG(LOG_INFO,  tag, fmt, ##__VA_ARGS__)
#define LOG_W(tag, fmt, ...) DS_LOG(LOG_WARN,  tag, fmt, ##__VA_ARGS__)
#define LOG_E(tag, fmt, ...) DS_LOG(LOG_ERROR, tag, fmt, ##__VA_ARGS__)
