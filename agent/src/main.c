#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <linux/if_link.h>
#include <linux/rtnetlink.h>
#include <linux/if.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#define BUF_SIZE 65536
#define JSON_SIZE 4096
static volatile sig_atomic_t running = 1;
static char socket_path[sizeof(((struct sockaddr_un *)0)->sun_path)] = "/tmp/netsentinel.sock";
static char device_id[96] = "lab-r1";
static char pid_path[256] = "/tmp/netsentinel-agent.pid";
static unsigned int interval_seconds = 5;
static uint32_t sequence_id = 1;

static void stop_agent(int sig) { (void)sig; running = 0; }

static void stamp(char *out, size_t cap) {
    struct timespec now; struct tm utc;
    if (clock_gettime(CLOCK_REALTIME, &now) != 0 || gmtime_r(&now.tv_sec, &utc) == NULL) {
        (void)snprintf(out, cap, "1970-01-01T00:00:00.000Z"); return;
    }
    char base[32]; (void)strftime(base, sizeof(base), "%Y-%m-%dT%H:%M:%S", &utc);
    (void)snprintf(out, cap, "%s.%03ldZ", base, now.tv_nsec / 1000000L);
}

static void escape(const char *in, char *out, size_t cap) {
    size_t used = 0;
    if (cap == 0U) return;
    for (const unsigned char *p = (const unsigned char *)in; *p; ++p) {
        char tmp[7]; const char *src = (const char *)p; size_t n = 1U;
        if (*p == '"' || *p == '\\') { tmp[0] = '\\'; tmp[1] = (char)*p; tmp[2] = '\0'; src = tmp; n = 2U; }
        else if (*p < 0x20U) { (void)snprintf(tmp, sizeof(tmp), "\\u%04x", (unsigned int)*p); src = tmp; n = 6U; }
        if (used + n + 1U > cap) break;
        memcpy(out + used, src, n); used += n;
    }
    out[used] = '\0';
}

static int send_all(int fd, const char *data, size_t n) {
    size_t at = 0U;
    while (at < n) {
        ssize_t wrote = send(fd, data + at, n - at, MSG_NOSIGNAL);
        if (wrote < 0) { if (errno == EINTR) continue; return -1; }
        if (wrote == 0) return -1;
        at += (size_t)wrote;
    }
    return 0;
}

static int publish(const char *json) {
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    struct sockaddr_un addr; memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX; (void)snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", socket_path);
    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        int saved = errno; (void)close(fd); errno = saved; return -1;
    }
    int rc = send_all(fd, json, strlen(json));
    if (rc == 0) rc = send_all(fd, "\n", 1U);
    int saved = errno; (void)close(fd); errno = saved; return rc;
}

static const char *state_name(unsigned char state, unsigned int flags) {
    if (state == IF_OPER_UP || (flags & IFF_RUNNING) != 0U) return "UP";
    if (state == IF_OPER_DOWN || state == IF_OPER_LOWERLAYERDOWN || state == IF_OPER_NOTPRESENT) return "DOWN";
    return "UNKNOWN";
}

static void emit_link(const struct ifinfomsg *ifi, const char *name, unsigned int mtu,
                      unsigned char oper, bool deleted) {
    char dev[192], ifn[64], timebuf[40], json[JSON_SIZE];
    escape(device_id, dev, sizeof(dev)); escape(name, ifn, sizeof(ifn)); stamp(timebuf, sizeof(timebuf));
    int n = snprintf(json, sizeof(json),
        "{\"schema_version\":\"1.0\",\"message_type\":\"link_event\",\"device_id\":\"%s\","
        "\"source\":\"linux_rtnetlink\",\"interface_name\":\"%s\",\"ifindex\":%d,\"mtu\":%u,"
        "\"previous_oper_state\":\"UNKNOWN\",\"current_oper_state\":\"%s\","
        "\"observed_at\":\"%s\",\"collected_at\":\"%s\"}",
        dev, ifn, ifi->ifi_index, mtu, deleted ? "DOWN" : state_name(oper, ifi->ifi_flags), timebuf, timebuf);
    if (n > 0 && (size_t)n < sizeof(json) && publish(json) != 0)
        (void)fprintf(stderr, "telemetry socket unavailable: %s\n", strerror(errno));
}

static void emit_sample(const struct ifinfomsg *ifi, const char *name, unsigned int mtu,
                        unsigned char oper, const struct rtnl_link_stats64 *s, bool has_stats) {
    char dev[192], ifn[64], timebuf[40], json[JSON_SIZE];
    escape(device_id, dev, sizeof(dev)); escape(name, ifn, sizeof(ifn)); stamp(timebuf, sizeof(timebuf));
    const char *admin = (ifi->ifi_flags & IFF_UP) ? "UP" : "DOWN";
    const char *state = state_name(oper, ifi->ifi_flags);
    int n;
    if (has_stats) {
        n = snprintf(json, sizeof(json),
          "{\"schema_version\":\"1.0\",\"message_type\":\"interface_sample\",\"device_id\":\"%s\",\"source\":\"linux_rtnetlink\","
          "\"interface\":{\"name\":\"%s\",\"ifindex\":%d,\"admin_state\":\"%s\",\"oper_state\":\"%s\",\"mtu\":%u},"
          "\"observed_at\":\"%s\",\"collected_at\":\"%s\",\"counter_source\":\"rtnl_link_stats64\",\"counters\":{"
          "\"rx_bytes\":%llu,\"tx_bytes\":%llu,\"rx_packets\":%llu,\"tx_packets\":%llu,\"rx_errors\":%llu,\"tx_errors\":%llu,\"rx_dropped\":%llu,\"tx_dropped\":%llu}}",
          dev, ifn, ifi->ifi_index, admin, state, mtu, timebuf, timebuf,
          (unsigned long long)s->rx_bytes, (unsigned long long)s->tx_bytes,
          (unsigned long long)s->rx_packets, (unsigned long long)s->tx_packets,
          (unsigned long long)s->rx_errors, (unsigned long long)s->tx_errors,
          (unsigned long long)s->rx_dropped, (unsigned long long)s->tx_dropped);
    } else {
        n = snprintf(json, sizeof(json),
          "{\"schema_version\":\"1.0\",\"message_type\":\"interface_sample\",\"device_id\":\"%s\",\"source\":\"linux_rtnetlink\","
          "\"interface\":{\"name\":\"%s\",\"ifindex\":%d,\"admin_state\":\"%s\",\"oper_state\":\"%s\",\"mtu\":%u},"
          "\"observed_at\":\"%s\",\"collected_at\":\"%s\",\"counter_source\":\"unavailable\",\"counters\":{"
          "\"rx_bytes\":null,\"tx_bytes\":null,\"rx_packets\":null,\"tx_packets\":null,\"rx_errors\":null,\"tx_errors\":null,\"rx_dropped\":null,\"tx_dropped\":null}}",
          dev, ifn, ifi->ifi_index, admin, state, mtu, timebuf, timebuf);
    }
    if (n > 0 && (size_t)n < sizeof(json) && publish(json) != 0)
        (void)fprintf(stderr, "telemetry socket unavailable: %s\n", strerror(errno));
}

static void parse_link(const struct nlmsghdr *h, bool event) {
    if (h->nlmsg_len < NLMSG_LENGTH(sizeof(struct ifinfomsg))) return;
    const struct ifinfomsg *ifi = (const struct ifinfomsg *)NLMSG_DATA(h);
    const struct rtattr *a = IFLA_RTA(ifi); unsigned int left = (unsigned int)IFLA_PAYLOAD(h);
    char name[IFNAMSIZ + 1U] = "unknown"; unsigned int mtu = 0U;
    unsigned char oper = IF_OPER_UNKNOWN; struct rtnl_link_stats64 stats;
    memset(&stats, 0, sizeof(stats)); bool has_stats = false;
    for (; RTA_OK(a, left); a = RTA_NEXT(a, left)) {
        size_t len = (size_t)RTA_PAYLOAD(a);
        switch (a->rta_type) {
        case IFLA_IFNAME:
            if (len > 0U) { size_t copy = len < IFNAMSIZ ? len : IFNAMSIZ; memcpy(name, RTA_DATA(a), copy); name[copy] = '\0'; }
            break;
        case IFLA_MTU: if (len >= sizeof(mtu)) memcpy(&mtu, RTA_DATA(a), sizeof(mtu)); break;
        case IFLA_OPERSTATE: if (len >= sizeof(oper)) memcpy(&oper, RTA_DATA(a), sizeof(oper)); break;
        case IFLA_STATS64:
            if (len >= sizeof(stats)) { memcpy(&stats, RTA_DATA(a), sizeof(stats)); has_stats = true; }
            break;
        case IFLA_STATS:
            if (!has_stats && len >= sizeof(struct rtnl_link_stats)) {
                struct rtnl_link_stats old; memcpy(&old, RTA_DATA(a), sizeof(old));
                stats.rx_bytes=old.rx_bytes; stats.tx_bytes=old.tx_bytes; stats.rx_packets=old.rx_packets;
                stats.tx_packets=old.tx_packets; stats.rx_errors=old.rx_errors; stats.tx_errors=old.tx_errors;
                stats.rx_dropped=old.rx_dropped; stats.tx_dropped=old.tx_dropped; has_stats=true;
            }
            break;
        default: break;
        }
    }
    if (event) emit_link(ifi, name, mtu, oper, h->nlmsg_type == RTM_DELLINK);
    else emit_sample(ifi, name, mtu, oper, &stats, has_stats);
}

static int snapshot(int fd) {
    struct { struct nlmsghdr h; struct ifinfomsg i; } req;
    memset(&req, 0, sizeof(req)); req.h.nlmsg_len = NLMSG_LENGTH(sizeof(struct ifinfomsg));
    req.h.nlmsg_type = RTM_GETLINK; req.h.nlmsg_flags = NLM_F_REQUEST | NLM_F_DUMP;
    req.h.nlmsg_seq = sequence_id++; req.i.ifi_family = AF_UNSPEC;
    struct sockaddr_nl kernel; memset(&kernel, 0, sizeof(kernel)); kernel.nl_family = AF_NETLINK;
    if (sendto(fd, &req, req.h.nlmsg_len, 0, (struct sockaddr *)&kernel, sizeof(kernel)) < 0) return -1;
    char buf[BUF_SIZE]; bool done = false;
    while (running && !done) {
        struct pollfd p = {.fd=fd,.events=POLLIN,.revents=0}; int ready=poll(&p,1,5000);
        if (ready < 0) { if (errno == EINTR) continue; return -1; }
        if (ready == 0) { errno=ETIMEDOUT; return -1; }
        ssize_t got=recv(fd,buf,sizeof(buf),0); if (got < 0) { if (errno==EINTR) continue; return -1; }
        unsigned int left=(unsigned int)got;
        for (struct nlmsghdr *h=(struct nlmsghdr *)buf; NLMSG_OK(h,left); h=NLMSG_NEXT(h,left)) {
            if (h->nlmsg_seq == req.h.nlmsg_seq) {
                if (h->nlmsg_type == NLMSG_DONE) { done=true; break; }
                if (h->nlmsg_type == NLMSG_ERROR) {
                    const struct nlmsgerr *e=(const struct nlmsgerr *)NLMSG_DATA(h);
                    if (h->nlmsg_len >= NLMSG_LENGTH(sizeof(*e)) && e->error != 0) { errno=-e->error; return -1; }
                } else if (h->nlmsg_type == RTM_NEWLINK) parse_link(h,false);
            } else if (h->nlmsg_seq == 0U && (h->nlmsg_type == RTM_NEWLINK || h->nlmsg_type == RTM_DELLINK)) parse_link(h,true);
        }
    }
    return 0;
}

static int open_netlink(void) {
    int fd=socket(AF_NETLINK,SOCK_RAW|SOCK_CLOEXEC,NETLINK_ROUTE); if (fd<0) return -1;
    struct sockaddr_nl local; memset(&local,0,sizeof(local)); local.nl_family=AF_NETLINK; local.nl_groups=RTMGRP_LINK;
    if (bind(fd,(struct sockaddr *)&local,sizeof(local)) != 0) { int saved=errno; close(fd); errno=saved; return -1; }
    return fd;
}

static int arguments(int argc,char **argv) {
    for (int i=1;i<argc;++i) {
        if (strcmp(argv[i],"--socket")==0 && i+1<argc) {
            const char *v=argv[++i]; if (strlen(v)>=sizeof(socket_path)) return -1; snprintf(socket_path,sizeof(socket_path),"%s",v);
        } else if (strcmp(argv[i],"--device-id")==0 && i+1<argc) {
            const char *v=argv[++i]; if (strlen(v)>=sizeof(device_id)) return -1; snprintf(device_id,sizeof(device_id),"%s",v);
        } else if (strcmp(argv[i],"--pid-file")==0 && i+1<argc) {
            const char *v=argv[++i]; if (strlen(v)>=sizeof(pid_path)) return -1; snprintf(pid_path,sizeof(pid_path),"%s",v);
        } else if (strcmp(argv[i],"--interval")==0 && i+1<argc) {
            char *end=NULL; unsigned long v=strtoul(argv[++i],&end,10);
            if (end==argv[i] || *end!='\0' || v==0UL || v>3600UL) return -1;
            interval_seconds=(unsigned int)v;
        } else return -1;
    }
    return 0;
}

int main(int argc,char **argv) {
    if (arguments(argc,argv)!=0) { fprintf(stderr,"Usage: %s [--socket PATH] [--device-id ID] [--interval SEC] [--pid-file PATH]\n",argv[0]); return EXIT_FAILURE; }
    (void)signal(SIGINT,stop_agent); (void)signal(SIGTERM,stop_agent);
    FILE *pid=fopen(pid_path,"w"); if (pid) { fprintf(pid,"%ld\n",(long)getpid()); fclose(pid); }
    int fd=open_netlink();
    if (fd<0) { fprintf(stderr,"NETLINK_ROUTE error: %s\n",strerror(errno)); unlink(pid_path); return EXIT_FAILURE; }
    fprintf(stderr,"NetSentinel collector started for %s\n",device_id);
    while (running) {
        if (snapshot(fd)!=0 && running) fprintf(stderr,"snapshot error: %s\n",strerror(errno));
        struct pollfd p={.fd=fd,.events=POLLIN,.revents=0}; int ready=poll(&p,1,(int)(interval_seconds*1000U));
        if (ready>0 && (p.revents&POLLIN)) {
            char buf[BUF_SIZE]; ssize_t got=recv(fd,buf,sizeof(buf),0);
            if (got>0) { unsigned int left=(unsigned int)got; for (struct nlmsghdr *h=(struct nlmsghdr *)buf;NLMSG_OK(h,left);h=NLMSG_NEXT(h,left))
                if (h->nlmsg_seq==0U && (h->nlmsg_type==RTM_NEWLINK || h->nlmsg_type==RTM_DELLINK)) parse_link(h,true); }
        } else if (ready<0 && errno!=EINTR) { fprintf(stderr,"netlink poll error: %s\n",strerror(errno)); break; }
    }
    close(fd); unlink(pid_path); fprintf(stderr,"NetSentinel collector stopped\n"); return EXIT_SUCCESS;
}
