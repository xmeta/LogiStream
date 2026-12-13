// Synthetic only: no sockets, external input, or proof tools.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/statvfs.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed: %s\n", #x); exit(1); } } while (0)

static void exact(const char *path, const char *expected) {
    char b[128];
    FILE *f = fopen(path, "r");
    CHECK(f && fgets(b, sizeof b, f) && !strcmp(b, expected));
    CHECK(fgetc(f) == EOF && !ferror(f) && !fclose(f));
}

static void network(void) {
    char line[1024], name[64];
    FILE *f = fopen("/proc/net/dev", "r");
    CHECK(f && fgets(line, sizeof line, f) && fgets(line, sizeof line, f));
    CHECK(fgets(line, sizeof line, f) && sscanf(line, " %63[^:]", name) == 1);
    CHECK(!strcmp(name, "lo") && !fgets(line, sizeof line, f) && feof(f));
    CHECK(!fclose(f));
    f = fopen("/proc/net/route", "r");
    CHECK(f && fgets(line, sizeof line, f));
    CHECK(!fgets(line, sizeof line, f) && feof(f) && !fclose(f));
    // IPv6 may be disabled; reject-only ::/0 sentinels are not usable routes.
    f = fopen("/proc/net/ipv6_route", "r");
    if (!f) { CHECK(errno == ENOENT); return; }
    while (fgets(line, sizeof line, f)) {
        unsigned prefix, flags;
        CHECK(sscanf(line, "%*s %x %*s %*s %*s %*s %*s %*s %x %63s",
                     &prefix, &flags, name) == 3);
        CHECK(!strcmp(name, "lo") && (prefix || (flags & 0x200u)));
    }
    CHECK(feof(f) && !fclose(f));
}

static void process(void) {
    CHECK(getuid() == 65534 && geteuid() == 65534 && getgid() == 65534);
    const char *keys[] = {"CapInh:", "CapPrm:", "CapEff:", "CapBnd:", "CapAmb:", "NoNewPrivs:"};
    unsigned seen = 0;
    char line[1024];
    FILE *f = fopen("/proc/self/status", "r");
    CHECK(f);
    while (fgets(line, sizeof line, f)) {
        for (unsigned i = 0; i < 6; ++i) {
            size_t n = strlen(keys[i]);
            if (strncmp(line, keys[i], n)) continue;
            unsigned long long v;
            CHECK(sscanf(line + n, "%llx", &v) == 1 && v == (i == 5));
            seen |= 1u << i;
        }
    }
    CHECK(seen == 63 && feof(f) && !fclose(f));
}

static void limit(int id, rlim_t target) {
    struct rlimit l;
    CHECK(!getrlimit(id, &l) && l.rlim_cur == target && l.rlim_max == target);
}

int main(int argc, char **argv) {
    CHECK(alarm(5) == 0 && alarm(5) > 0);
    process();
    network();
    struct statvfs fs;
    CHECK(!statvfs("/", &fs) && (fs.f_flag & ST_RDONLY));
    CHECK(!statvfs("/tmp", &fs) && !(fs.f_flag & ST_RDONLY));
    CHECK(fs.f_blocks * fs.f_frsize == 1048576 && (fs.f_flag & ST_NOSUID));
    CHECK(!statvfs("/dev/shm", &fs) && fs.f_blocks * fs.f_frsize == 1048576);
    exact("/sys/fs/cgroup/cpu.max", "100000 100000\n");
    exact("/sys/fs/cgroup/memory.max", "536870912\n");
    exact("/sys/fs/cgroup/pids.max", "32\n");
    limit(RLIMIT_CPU, 5);
    limit(RLIMIT_FSIZE, 1024);
    CHECK(signal(SIGXFSZ, SIG_IGN) != SIG_ERR);
    int fd = open("/tmp/check", O_WRONLY | O_CREAT | O_EXCL, 0600);
    char block[1024] = {0};
    CHECK(fd >= 0 && write(fd, block, sizeof block) == 1024);
    CHECK(write(fd, block, 1) == -1 && errno == EFBIG && !close(fd));
    puts("verified: lo-only no-egress-route readonly-root private-tmp uid65534 no-caps nnp cgroup2 cpu1 memory512MiB pids32 cpu5s alarm5s file1024");
    CHECK(fflush(stdout) == 0);
    if (argc == 2 && !strcmp(argv[1], "wait")) {
        CHECK(alarm(30) > 0);
        for (;;) pause();  // inert; host deadline must terminate this container
    }
    CHECK(argc == 1);
    return 0;
}
