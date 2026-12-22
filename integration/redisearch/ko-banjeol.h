#ifndef KO_BANJEOL_H__
#define KO_BANJEOL_H__
#include "ko_api.h"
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
int Korean_Next(const char* input, size_t bytes, size_t* cursor, int literal, KoTerm* term);
size_t Korean_Span(const char* input, size_t bytes);
int Korean_Prepare(struct QueryAST* ast, struct QueryError* status);
int Korean_Expand(struct RSQueryExpanderCtx* ctx, struct RSToken* token);

/* The raw tokenizer excludes '+'. Only inflected spellings need a private posting. */
#define KO_INFLECTED "+\x1e"
#define KO_PREFIX_LEN 2
#endif
