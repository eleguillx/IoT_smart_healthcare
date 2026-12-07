#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct ssl_st SSL;
typedef struct ssl_ctx_st SSL_CTX;
typedef struct ssl_method_st SSL_METHOD;
typedef struct ossl_lib_ctx_st OSSL_LIB_CTX;
typedef void (*SSL_CTX_keylog_cb_func)(const SSL *ssl, const char *line);

static void *get_libssl(void) {
    static void *lib = NULL;
    if (!lib) lib = dlopen("libssl.so.3", RTLD_LAZY | RTLD_GLOBAL);
    return lib;
}

static void keylog_cb(const SSL *ssl, const char *line) {
    (void)ssl;
    const char *path = getenv("SSLKEYLOGFILE");
    if (!path) return;
    FILE *fp = fopen(path, "a");
    if (fp) { fputs(line, fp); fputc('\n', fp); fclose(fp); }
}

static void attach_keylog(SSL_CTX *ctx) {
    void *lib = get_libssl();
    if (!ctx || !lib) return;
    void (*set_cb)(SSL_CTX *, SSL_CTX_keylog_cb_func) =
        dlsym(lib, "SSL_CTX_set_keylog_callback");
    if (set_cb) set_cb(ctx, keylog_cb);
}

SSL_CTX *SSL_CTX_new(const SSL_METHOD *meth) {
    void *lib = get_libssl();
    if (!lib) return NULL;
    SSL_CTX *(*real_new)(const SSL_METHOD *) = dlsym(lib, "SSL_CTX_new");
    if (!real_new) return NULL;
    SSL_CTX *ctx = real_new(meth);
    attach_keylog(ctx);
    return ctx;
}

SSL_CTX *SSL_CTX_new_ex(OSSL_LIB_CTX *libctx, const char *propq, const SSL_METHOD *meth) {
    void *lib = get_libssl();
    if (!lib) return NULL;
    SSL_CTX *(*real_new_ex)(OSSL_LIB_CTX *, const char *, const SSL_METHOD *) =
        dlsym(lib, "SSL_CTX_new_ex");
    if (!real_new_ex) return NULL;
    SSL_CTX *ctx = real_new_ex(libctx, propq, meth);
    attach_keylog(ctx);
    return ctx;
}
