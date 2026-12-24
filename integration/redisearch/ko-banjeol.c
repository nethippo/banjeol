/*
 * Copyright (c) 2006-Present, Redis Ltd.
 * All rights reserved.
 *
 * Licensed under your choice of the Redis Source Available License 2.0
 * (RSALv2); or (b) the Server Side Public License v1 (SSPLv1); or (c) the
 * GNU Affero General Public License v3 (AGPLv3).
 */
#include "ko-banjeol.h"
#include <dlfcn.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <time.h>
#include <string.h>
#include "query.h"
#include "spec.h"
#include "query_internal.h"
#include "query_node.h"
#include "query_error_ffi.h"
#include "rmalloc.h"
#include "util/arr/arr.h"

typedef enum { KO_DISABLED, KO_LAZY, KO_EAGER } KoreanMode;

static const char* modeNames[] = {"disabled", "lazy", "eager"};
static const int modeValues[] = {KO_DISABLED, KO_LAZY, KO_EAGER};
static KoreanMode mode;
static RedisModuleString *libraryPath, *dictionaryPath;
static pthread_mutex_t loadLock = PTHREAD_MUTEX_INITIALIZER;
static atomic_uint failures;
static atomic_ullong suppressed, skipped, invalidInputs, limitErrors;
// Only touched under loadLock (or during shutdown).
typedef struct {
  dev_t device;
  ino_t inode;
  off_t size;
  time_t seconds;
  long nanos;
} FileVersion;
static FileVersion failedLibrary, failedDictionary;
static uint64_t retryAfter;

static FileVersion fileVersion(const char* path) {
  struct stat st;
  if (stat(path, &st)) return (FileVersion){0};
#ifdef __APPLE__
  struct timespec mt = st.st_mtimespec;
#else
  struct timespec mt = st.st_mtim;
#endif
  return (FileVersion){st.st_dev, st.st_ino, st.st_size, mt.tv_sec, mt.tv_nsec};
}

static bool sameVersion(FileVersion a, FileVersion b) {
  return a.device == b.device && a.inode == b.inode && a.size == b.size &&
         a.seconds == b.seconds && a.nanos == b.nanos;
}

static uint64_t monotonicMs(void) {
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC, &now)) return 0;
  return (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}
static atomic_uint successfulLoads;
static void* libraryHandle;
static const KoApi* api;
typedef int (*KoScan)(const KoDictionary*, const char*, size_t, size_t*, int, KoTerm*);
static KoScan normalize;
static int (*resolve)(const KoDictionary*, const char*, size_t, KoTerm*);
static KoDictionary* dictionary;
static size_t entries, imageBytes;

static int setMode(const char* name, int value, void* priv, RedisModuleString** err) {
  mode = (KoreanMode)value;
  return REDISMODULE_OK;
}

static int getMode(const char* name, void* priv) {
  return mode;
}

static int setPath(const char* name, RedisModuleString* value, void* priv,
                   RedisModuleString** err) {
  RedisModuleString** slot = priv;
  size_t len;
  const char* path = RedisModule_StringPtrLen(value, &len);
  if (memchr(path, '\0', len)) {
    *err = RedisModule_CreateStringPrintf(NULL, "%s contains a NUL byte", name);
    return REDISMODULE_ERR;
  }
  RedisModuleString* copy = RedisModule_CreateString(NULL, path, len);
  if (*slot) RedisModule_FreeString(NULL, *slot);
  *slot = copy;
  return REDISMODULE_OK;
}

static RedisModuleString* getPath(const char* name, void* priv) {
  return *(RedisModuleString**)priv;
}

int Korean_RegisterConfig(RedisModuleCtx* ctx) {
  const unsigned flags = REDISMODULE_CONFIG_IMMUTABLE | REDISMODULE_CONFIG_UNPREFIXED;
  const char* lib = getenv("RS_KO_LIBRARY");
  const char* file = getenv("RS_KO_DICTIONARY");
  if (RedisModule_RegisterStringConfig(ctx, "search-ko-library", lib ? lib : "", flags, getPath,
                                       setPath, NULL, &libraryPath) != REDISMODULE_OK ||
      RedisModule_RegisterStringConfig(ctx, "search-ko-dictionary", file ? file : "", flags,
                                       getPath, setPath, NULL, &dictionaryPath) != REDISMODULE_OK) {
    return REDISMODULE_ERR;
  }
  return RedisModule_RegisterEnumConfig(ctx, "search-ko-load-mode", KO_LAZY, flags, modeNames,
                                        modeValues, 3, getMode, setMode, NULL, NULL);
}

static const char* pathValue(RedisModuleString* value) {
  return value ? RedisModule_StringPtrLen(value, NULL) : "";
}

bool Korean_Ready(void) {
  return atomic_load_explicit(&successfulLoads, memory_order_acquire) != 0;
}

static int loadAnalyzer(void) {
  void* handle = dlopen(pathValue(libraryPath), RTLD_NOW | RTLD_LOCAL);
  if (!handle) return REDISMODULE_ERR;
  KoGetApi getApi = (KoGetApi)(uintptr_t)dlsym(handle, "ko_get_api_v1");
  const KoApi* table = getApi ? getApi() : NULL;
  // The dictionary fingerprint alone cannot identify tokenizer semantics.
  // A shorter ABI-v1 table predates the versioned tokenizer and requires reindexing.
  if (!table || table->version != KO_ABI || table->size < sizeof(KoApi) ||
      table->tokenizer_version != KO_TOKENIZER_VERSION || !table->normalize || !table->resolve ||
      !table->stats || !table->open ||
      !table->close || !table->next || !table->fingerprint || !table->span) {
    dlclose(handle);
    return REDISMODULE_ERR;
  }
  KoDictionary* d = table->open(pathValue(dictionaryPath));
  if (!d) {
    dlclose(handle);
    return REDISMODULE_ERR;
  }
  table->stats(d, &entries, &imageBytes);
  normalize = table->normalize;
  resolve = table->resolve;
  libraryHandle = handle;
  api = table;
  dictionary = d;
  atomic_fetch_add_explicit(&successfulLoads, 1, memory_order_release);
  return REDISMODULE_OK;
}

// Only startup, validated index creation and snapshot restoration may load code.
// Keep the query and document paths free of locks, file I/O and retries.
int Korean_EnsureLoaded(void) {
  if (mode == KO_DISABLED) return REDISMODULE_ERR;
  if (Korean_Ready()) return REDISMODULE_OK;
  pthread_mutex_lock(&loadLock);
  int result = REDISMODULE_OK;
  if (!Korean_Ready()) {
    FileVersion lib = fileVersion(pathValue(libraryPath));
    FileVersion dict = fileVersion(pathValue(dictionaryPath));
    uint64_t now = monotonicMs();
    if (now && now < retryAfter && sameVersion(lib, failedLibrary) &&
        sameVersion(dict, failedDictionary)) {
      atomic_fetch_add(&suppressed, 1);
      result = REDISMODULE_ERR;
    } else if ((result = loadAnalyzer()) != REDISMODULE_OK) {
      failedLibrary = lib;
      failedDictionary = dict;
      retryAfter = monotonicMs() + 1000;
      atomic_fetch_add(&failures, 1);
    }
  }
  pthread_mutex_unlock(&loadLock);
  return result;
}

int Korean_Init(void) {
  const char* lib = pathValue(libraryPath);
  const char* file = pathValue(dictionaryPath);
  if (mode == KO_LAZY && !*lib && !*file) mode = KO_DISABLED;
  if (mode == KO_DISABLED) return REDISMODULE_OK;
  if (*lib != '/' || *file != '/') return REDISMODULE_ERR;
  return mode == KO_EAGER ? Korean_EnsureLoaded() : REDISMODULE_OK;
}

unsigned Korean_Profile(void) {
  return api->fingerprint(dictionary);
}

void Korean_AddInfo(RedisModuleInfoCtx* ctx) {
  const unsigned loads = atomic_load_explicit(&successfulLoads, memory_order_acquire);
  const bool loaded = loads != 0;
  if (RedisModule_InfoAddSection(ctx, "ko") != REDISMODULE_OK) return;
  RedisModule_InfoAddFieldCString(ctx, "ko_load_mode", modeNames[mode]);
  RedisModule_InfoAddFieldLongLong(ctx, "ko_loaded", loaded);
  RedisModule_InfoAddFieldLongLong(ctx, "ko_abi_version", loaded ? api->version : 0);
  RedisModule_InfoAddFieldULongLong(ctx, "ko_dictionary_entries", loaded ? entries : 0);
  RedisModule_InfoAddFieldULongLong(ctx, "ko_dictionary_bytes", loaded ? imageBytes : 0);
  RedisModule_InfoAddFieldULongLong(ctx, "ko_dictionary_fingerprint",
                                    loaded ? Korean_Profile() : 0);
  RedisModule_InfoAddFieldULongLong(ctx, "ko_tokenizer_version", loaded ? KO_TOKENIZER_VERSION : 0);
  RedisModule_InfoAddFieldULongLong(ctx, "ko_load_suppressed", atomic_load(&suppressed));
  RedisModule_InfoAddFieldULongLong(ctx, "ko_skipped_tokens", atomic_load(&skipped));
  RedisModule_InfoAddFieldULongLong(ctx, "ko_invalid_inputs", atomic_load(&invalidInputs));
  RedisModule_InfoAddFieldULongLong(ctx, "ko_limit_errors", atomic_load(&limitErrors));
  RedisModule_InfoAddFieldULongLong(ctx, "ko_load_count", loads);
  RedisModule_InfoAddFieldULongLong(ctx, "ko_load_failures", atomic_load(&failures));
}

// Called only at module unload, after readers have stopped.
void Korean_Shutdown(void) {
  if (dictionary) api->close(dictionary);
  if (libraryHandle) dlclose(libraryHandle);
  if (libraryPath) RedisModule_FreeString(NULL, libraryPath);
  if (dictionaryPath) RedisModule_FreeString(NULL, dictionaryPath);
  libraryHandle = NULL;
  dictionary = NULL;
  api = NULL;
  normalize = NULL;
  resolve = NULL;
  libraryPath = dictionaryPath = NULL;
  entries = imageBytes = 0;
  mode = KO_DISABLED;
  atomic_store(&successfulLoads, 0);
  atomic_store(&failures, 0);
  atomic_store(&suppressed, 0);
  atomic_store(&skipped, 0);
  atomic_store(&invalidInputs, 0);
  atomic_store(&limitErrors, 0);
  retryAfter = 0;
}

static bool validTerm(const KoTerm* term) {
  return term->length && term->length <= KO_TERM_MAX && term->lemma_len <= KO_KEY_MAX &&
         term->pair_len <= KO_KEY_MAX && (!term->lemma_len || term->lemma) &&
         (!term->pair_len || (term->pair && term->lemma_len));
}

int Korean_Next(const char* input, size_t bytes, size_t* cursor, int literal, bool lookup,
                KoTerm* term) {
  if (!Korean_Ready()) return KO_INVALID;
  size_t before = *cursor;
  int rc;
  if (literal && lookup && resolve && before == 0) {
    // Only expansion uses literal+lookup. Preparation already normalized the atom.
    rc = resolve(dictionary, input, bytes, term);
    if (rc == KO_TERM) *cursor = term->end;
  } else {
    KoScan scan = lookup ? api->next : normalize;
    rc = scan(dictionary, input, bytes, cursor, literal, term);
  }
  if (rc != KO_TERM) return rc == KO_END && *cursor != bytes ? KO_INVALID : rc;
  if (term->start < before || term->start >= term->end || term->end != *cursor || *cursor > bytes ||
      !validTerm(term)) {
    return KO_INVALID;
  }
  return KO_TERM;
}

int Korean_DocumentNext(const char* input, size_t bytes, size_t* cursor, bool lookup, KoTerm* term) {
  size_t before = *cursor;
  int rc = Korean_Next(input, bytes, cursor, 0, lookup, term);
  if (rc == KO_LIMIT && *cursor != before) {
    if (*cursor > bytes || *cursor < before || term->start < before || term->start >= *cursor)
      return KO_INVALID;
    atomic_fetch_add_explicit(&skipped, 1, memory_order_relaxed);
  }
  return rc;
}

int Korean_Resolve(KoTerm* term) {
  // resolve() may reset start/end. Preserve raw offsets for decomposed and joined text.
  size_t start = term->start, end = term->end;
  int rc = resolve(dictionary, term->surface, term->length, term);
  term->start = start;
  term->end = end;
  return rc == KO_TERM && validTerm(term) ? KO_TERM : KO_INVALID;
}

void Korean_RecordError(int rc) {
  if (rc == KO_LIMIT) atomic_fetch_add_explicit(&limitErrors, 1, memory_order_relaxed);
  else atomic_fetch_add_explicit(&invalidInputs, 1, memory_order_relaxed);
}

size_t Korean_Span(const char* input, size_t bytes) {
  size_t n = Korean_Ready() ? api->span(input, bytes) : 0;
  return n <= bytes ? n : 0;
}

/* Work only on parsed text atoms, after parameter binding. Tag values, ranges and
 * wildcards retain their own grammar. A Unicode separator can split an atom. */
static int prepareNode(QueryAST* ast, QueryNode** slot, QueryError* status) {
  QueryNode* node = *slot;
  if (!node || node->type == QN_TAG) return REDISMODULE_OK;
  if (node->type != QN_TOKEN) {
    size_t count = QueryNode_NumChildren(node);
    if (!count) return REDISMODULE_OK;
    // Visit first, then compact. On error the AST still owns all remaining children.
    for (size_t i = 0; i < count; ++i) {
      if (prepareNode(ast, &node->children[i], status) != REDISMODULE_OK) return REDISMODULE_ERR;
    }
    size_t kept = 0;
    for (size_t i = 0; i < count; ++i) {
      if (node->children[i]) node->children[kept++] = node->children[i];
    }
    if (kept != count) {
      array_set_len(node->children, kept);
      if (kept == 1 && node->type == QN_UNION) {
        // The union evaluator requires two or more children. Promote the only
        // branch, retaining the parent field scope and query weight.
        QueryNode* child = node->children[0];
        child->opts.fieldMask &= node->opts.fieldMask;
        child->opts.weight *= node->opts.weight;
        child->opts.explicitWeight |= node->opts.explicitWeight;
        child->opts.flags |= node->opts.flags;
        array_set_len(node->children, 0);
        QueryNode_Free(node);
        *slot = child;
      } else if (!kept) {
        if (node->type != QN_PHRASE && node->type != QN_UNION &&
            node->type != QN_NOT && node->type != QN_OPTIONAL) {
          QueryError_SetError(status, QUERY_ERROR_CODE_INVAL, "Empty Korean filter");
          return REDISMODULE_ERR;
        }
        QueryNode_Free(node);
        *slot = NULL;
      }
    }
    return REDISMODULE_OK;
  }
  if (!node->tn.len) return REDISMODULE_OK;
  if (memchr(node->tn.str, 0x1e, node->tn.len)) {
    QueryError_SetError(status, QUERY_ERROR_CODE_INVAL, "Reserved Korean token delimiter");
    return REDISMODULE_ERR;
  }
  KoTerm t;
  size_t pos = 0;
  int rc = Korean_Next(node->tn.str, node->tn.len, &pos, 1, false, &t);
  if (rc == KO_END) {
    QueryNode_Free(node);
    *slot = NULL;
    if (ast->numTokens) --ast->numTokens;
    return REDISMODULE_OK;
  }
  if (rc != KO_TERM) {
    QueryError_SetError(status, QUERY_ERROR_CODE_INVAL, "Invalid or oversized Korean query term");
    return REDISMODULE_ERR;
  }
  // The AST already owns single-token spellings. Preserve the allocation on an exact match.
  if (pos == node->tn.len && t.length == node->tn.len &&
      !memcmp(t.surface, node->tn.str, t.length)) {
    return REDISMODULE_OK;
  }
  char* first = rm_strndup(t.surface, t.length);
  size_t firstLen = t.length;
  rc = pos == node->tn.len ? KO_END
                           : Korean_Next(node->tn.str, node->tn.len, &pos, 1, false, &t);
  if (rc == KO_END) {
    rm_free(node->tn.str);
    node->tn.str = first;
    node->tn.len = firstLen;
    return REDISMODULE_OK;
  }
  QueryNode* group = NewPhraseNode(0);
  group->opts = node->opts;
  node->opts.distField = NULL;
  node->opts.weight = 1;
  node->opts.explicitWeight = false;
  char* raw = node->tn.str;
  size_t rawLen = node->tn.len;
  node->tn.str = first;
  node->tn.len = firstLen;
  QueryNode_AddChild(group, node);
  *slot = group;
  while (rc == KO_TERM && QueryNode_NumChildren(group) < 64) {
    QueryNode* next = NewTokenNodeExpanded(ast, rm_strndup(t.surface, t.length), t.length, 0);
    next->tn.expanded = 0;
    next->opts.fieldMask = node->opts.fieldMask;
    next->opts.flags = node->opts.flags;
    QueryNode_AddChild(group, next);
    rc = Korean_Next(raw, rawLen, &pos, 1, false, &t);
  }
  rm_free(raw);
  if (rc == KO_END) return REDISMODULE_OK;
  QueryError_SetError(status, QUERY_ERROR_CODE_INVAL, "Invalid or oversized Korean query term");
  return REDISMODULE_ERR;
}

int Korean_Prepare(QueryAST* ast, QueryError* status) {
  if (!ast->root) return REDISMODULE_OK;
  int rc = prepareNode(ast, &ast->root, status);
  // A separator-only expression, including a negated one, must never match all.
  if (rc == REDISMODULE_OK && !ast->root) ast->root = NewQueryNode(QN_NULL);
  return rc;
}

static void alternative(RSQueryExpanderCtx* ctx, t_fieldMask fields, bool inflected,
                        const char* word, size_t n, double factor) {
  size_t prefix = inflected ? KO_PREFIX_LEN : 0;
  char* key = rm_malloc(n + prefix + 1);
  if (prefix) memcpy(key, KO_INFLECTED, prefix);
  memcpy(key + prefix, word, n);
  key[n + prefix] = 0;
  ctx->ExpandToken(ctx, key, n + prefix, 0);
  QueryNode* parent = *ctx->currentNode;
  QueryNode* child = parent->children[QueryNode_NumChildren(parent) - 1];
  child->opts.fieldMask = fields;
  child->opts.weight = parent->children[0]->opts.weight * factor;
}

int Korean_Expand(RSQueryExpanderCtx* ctx, RSToken* token, KoreanFieldMasks* masks) {
  KoTerm t;
  size_t cursor = 0;
  if (Korean_Next(token->str, token->len, &cursor, 1, true, &t) != KO_TERM || cursor != token->len) {
    QueryError_SetError(ctx->status, QUERY_ERROR_CODE_INVAL, "Korean term analysis failed");
    return REDISMODULE_ERR;
  }
  if (!t.lemma_len) return REDISMODULE_OK;
  QueryNode* current = *ctx->currentNode;
  // A synonym expansion may already have wrapped the original atom in a union.
  QueryNode* literal = current->type == QN_UNION ? current->children[0] : current;
  t_fieldMask requested = literal->opts.fieldMask;
  // Schema access stays under the query's read lock. Never share masks across FT.ALTER.
  if (!masks->ready) {
    const IndexSpec* spec = ctx->handle->spec;
    for (size_t i = 0; i < spec->numFields; ++i) {
      const FieldSpec* fs = &spec->fields[i];
      if (!FieldSpec_IsIndexableText(fs)) continue;
      if (FieldSpec_IsNoStem(fs)) {
        masks->exact |= FIELD_BIT(fs);
      } else {
        masks->expanded |= FIELD_BIT(fs);
      }
    }
    masks->ready = true;
  }
  t_fieldMask fields = masks->expanded & requested;
  t_fieldMask exact = masks->exact & requested;
  if (!fields) return REDISMODULE_OK;
  bool changed = t.length != t.lemma_len || memcmp(t.surface, t.lemma, t.length);
  if (changed && !exact) {
    // The private posting already includes this spelling at the same position.
    // Reuse the atom so BM25 only counts the occurrence once.
    size_t n = KO_PREFIX_LEN + t.lemma_len;
    char* key = rm_malloc(n + 1);
    memcpy(key, KO_INFLECTED, KO_PREFIX_LEN);
    memcpy(key + KO_PREFIX_LEN, t.lemma, t.lemma_len);
    key[n] = 0;
    rm_free(literal->tn.str);
    literal->tn.str = key;
    literal->tn.len = n;
    literal->tn.expanded = 1;
  } else {
    alternative(ctx, fields, true, t.lemma, t.lemma_len, 1);
    // Retain literal hits in NOSTEM fields only. The parent union keeps the
    // original mask, so a mixed field query can still match either group.
    if (changed) literal->opts.fieldMask = exact;
  }
  if (changed) alternative(ctx, fields, false, t.lemma, t.lemma_len, 1);
  if (t.pair_len) {
    alternative(ctx, fields, false, t.pair, t.pair_len, 0.5);
    alternative(ctx, fields, true, t.pair, t.pair_len, 0.5);
  }
  return REDISMODULE_OK;
}
