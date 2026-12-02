/* make wrapper for Verilator hierarchical Verilation on Windows.
 *
 * Verilator writes V<hier>_hier.mk with Windows absolute paths in variable
 * values.  Recipes are executed by POSIX sh, which consumes backslashes as
 * escapes, so `-C C:\Users\...` reaches make as `C:Users...`.  This wrapper
 * rewrites drive-letter paths in the -f makefile to forward slashes, points
 * the hierarchical child command at verilator_bin.exe (the portable Perl
 * launcher cannot find its install root here), and then execs mingw32-make.
 * argv[0] stays "make" so recursive $(MAKE) calls route back through this
 * wrapper.
 *
 * Build: gcc -O2 -o make.exe makewrap.c
 * This file is build tooling; it is not part of the RTL or the simulation ABI.
 */
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <process.h>
#include <windows.h>

static char *dup_fwd(const char *s) {
    char *a = _strdup(s);
    for (char *p = a; *p; p++) if (*p == '\\') *p = '/';
    return a;
}

static int sanitize(const char *src, const char *dst) {
    FILE *in = fopen(src, "rb");
    if (!in) return 0;
    fseek(in, 0, SEEK_END);
    long len = ftell(in);
    fseek(in, 0, SEEK_SET);
    char *buf = malloc((size_t)len + 64);
    if (!buf) { fclose(in); return 0; }
    size_t got = fread(buf, 1, (size_t)len, in);
    fclose(in);
    buf[got] = 0;

    size_t i = 0;
    while (i < got) {
        int token_start = (i == 0) || isspace((unsigned char)buf[i-1]) ||
                          strchr("(=\"'`", buf[i-1]) != NULL;
        if (token_start && isalpha((unsigned char)buf[i]) && i + 2 < got &&
            buf[i+1] == ':' && (buf[i+2] == '\\' || buf[i+2] == '/')) {
            size_t j = i;
            while (j < got && !isspace((unsigned char)buf[j]) &&
                   buf[j] != '"' && buf[j] != '\'' && buf[j] != ')') {
                if (buf[j] == '\\') buf[j] = '/';
                j++;
            }
            /* The Perl launcher cannot locate its install root in this
             * portable tree; call verilator_bin.exe directly instead. */
            static const char kPerl[] = "/bin/verilator";
            if (j - i >= sizeof(kPerl) - 1 &&
                memcmp(buf + j - (sizeof(kPerl) - 1), kPerl,
                       sizeof(kPerl) - 1) == 0) {
                static const char kBin[] = "_bin.exe";
                memmove(buf + j + sizeof(kBin) - 1, buf + j, got - j + 1);
                memcpy(buf + j, kBin, sizeof(kBin) - 1);
                j += sizeof(kBin) - 1;
                got += sizeof(kBin) - 1;
            }
            i = j;
        } else {
            i++;
        }
    }
    FILE *out = fopen(dst, "wb");
    if (!out) { free(buf); return 0; }
    fwrite(buf, 1, got, out);
    fclose(out);
    free(buf);
    return 1;
}

/* Sanitize generated *__hierMkArgs.f argument files in place.  Their paths
 * are read by verilator_bin's -f parser, which also treats backslash as an
 * escape. */
static void sanitize_args_files(const char *dir) {
    char pattern[4096];
    snprintf(pattern, sizeof(pattern), "%s/*.f", dir);
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
            char path[4200];
            snprintf(path, sizeof(path), "%s/%s", dir, fd.cFileName);
            char tmp[4300];
            snprintf(tmp, sizeof(tmp), "%s.tmp", path);
            if (sanitize(path, tmp)) {
                remove(path);
                rename(tmp, path);
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

int main(int argc, char **argv) {
    const char *exe = "C:/mingw64/bin/mingw32-make.exe";
    char **out = calloc((size_t)argc + 2, sizeof(char *));
    char *dir = NULL;
    char *mk = NULL;
    int n = 0;
    out[n++] = "make";
    for (int i = 1; i < argc; i++) {
        char *a = dup_fwd(argv[i]);
        if (i > 1 && strcmp(argv[i-1], "-C") == 0) dir = _strdup(a);
        if (i > 1 && strcmp(argv[i-1], "-f") == 0) mk = _strdup(a);
        out[n++] = a;
    }
    out[n] = NULL;

    if (dir) sanitize_args_files(dir);

    if (mk) {
        char full[4096];
        int absolute = (strchr(mk, ':') != NULL) || mk[0] == '/';
        if (absolute || !dir)
            snprintf(full, sizeof(full), "%s", mk);
        else
            snprintf(full, sizeof(full), "%s/%s", dir, mk);
        char win[4200];
        snprintf(win, sizeof(win), "%s.win.mk", full);
        if (sanitize(full, win)) {
            char rel[4200];
            const char *passed = win;
            if (!absolute && dir) {
                snprintf(rel, sizeof(rel), "%s.win.mk", mk);
                passed = rel;
            }
            for (int i = 2; i < argc; i++)
                if (strcmp(argv[i-1], "-f") == 0) { out[i] = _strdup(passed); break; }
        }
    }

    intptr_t rc = _spawnv(_P_WAIT, exe, (const char *const *)out);
    return rc < 0 ? 127 : (int)rc;
}
