#ifndef KO_BANJEOL_H__
#define KO_BANJEOL_H__
#include "ko_api.h"
#include "rqe_core.h"
#include <stdbool.h>
struct QueryAST;
struct QueryError;
struct RSQueryExpanderCtx;
struct RSToken;
struct RSQueryNode;

struct RedisModuleCtx;
struct RedisModuleInfoCtx;
int Korean_RegisterConfig(struct RedisModuleCtx* ctx);
void Korean_AddInfo(struct RedisModuleInfoCtx* ctx);
int Korean_EnsureLoaded(void);
void Korean_Shutdown(void);
int Korean_Init(void);
bool Korean_Ready(void);
unsigned Korean_Profile(void);
// lookup=false requests normalization only.
int Korean_Next(const char* input, size_t bytes, size_t* cursor, int literal, bool lookup,
                KoTerm* term);
// Document-only scanner. KO_LIMIT with an advanced cursor marks one skipped position.
int Korean_DocumentNext(const char* input, size_t bytes, size_t* cursor, bool lookup, KoTerm* term);
int Korean_Resolve(KoTerm* term);
void Korean_RecordError(int rc);
size_t Korean_Span(const char* input, size_t bytes);
int Korean_Prepare(struct QueryAST* ast, struct QueryError* status);
// Zero-initialized for one query expansion, before applying each token's requested mask.
typedef struct {
  t_fieldMask expanded, exact;
  bool ready;
} KoreanFieldMasks;
int Korean_Expand(struct RSQueryExpanderCtx* ctx, struct RSToken* token, KoreanFieldMasks* masks);

/* The raw tokenizer excludes '+'. Only inflected spellings need a private posting. */
#define KO_INFLECTED "+\x1e"
#define KO_PREFIX_LEN 2
#endif
