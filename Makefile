CC ?= cc
CFLAGS ?= -Os
FLAGS = -std=c11 -Wall -Wextra -Wpedantic -Werror -fvisibility=hidden -Iinclude -fPIC
ifeq ($(shell uname),Darwin)
LIB = build/libbanjeol.1.dylib
LINK = -dynamiclib -Wl,-install_name,@rpath/libbanjeol.1.dylib
else
LIB = build/libbanjeol.so.1
LINK = -shared -Wl,-soname,libbanjeol.so.1 -Wl,-z,relro,-z,now
endif
FORMAT ?= shared
FORMATS = koa1 utf8 u16 suffix shared
# Keep custom and bundled dictionary builds distinct, even after switching profiles.
PROFILE ?= $(if $(wildcard data/lexicon.tsv),local,bundled)
ifeq ($(PROFILE),local)
LEXICON = data/lexicon.tsv
GUARDS = data/guards.txt
else ifeq ($(PROFILE),bundled)
LEXICON = data/seed.tsv
GUARDS = data/seed-guards.txt
else
$(error PROFILE must be bundled or local)
endif
.PHONY: all check sanitize FORCE

all: $(LIB) build/ko.bin
build:
	mkdir -p $@
build/ko-$(PROFILE)-%.bin: tools/compile_dict.py tools/koa2.py $(LEXICON) $(GUARDS) data/rules.txt data/pairs.txt | build
	python3 -B $< $@ --source $(LEXICON) --guards $(GUARDS) --format $*
build/ko.bin: build/ko-$(PROFILE)-$(FORMAT).bin FORCE
	@cmp -s $< $@ || cp $< $@
.PHONY: layouts legacy compare
layouts: $(foreach f,$(FORMATS),build/ko-$(PROFILE)-$(f).bin)
legacy: build/ko-$(PROFILE)-koa1.bin
compare: $(LIB) layouts
	python3 -B tests/koa2.py $(LIB) $(foreach f,$(FORMATS),build/ko-$(PROFILE)-$(f).bin)
$(LIB): src/ko.c src/compact.h include/ko_api.h | build
	$(CC) $(CFLAGS) $(FLAGS) $(LINK) $< -o $@
check: all
	python3 -B tests/contract.py $(LIB) build/ko.bin
sanitize: build/ko.bin
	$(CC) $(FLAGS) -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer src/ko.c tests/stress.c -o build/stress
	build/stress build/ko.bin

.PHONY: callbench
callbench: all
	$(CC) $(CFLAGS) $(FLAGS) tests/callbench.c src/ko.c -o build/linked
	$(CC) $(CFLAGS) $(FLAGS) -DDYNAMIC tests/callbench.c -ldl -o build/dynamic
	@for r in 1 2 3 4 5; do printf 'linked '; build/linked build/ko.bin || exit 1; printf 'dlopen '; build/dynamic build/ko.bin $(LIB) || exit 1; done

.PHONY: memory
memory: layouts
	$(CC) $(CFLAGS) $(FLAGS) src/ko.c tests/memory.c \
		-Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free -o build/memory
	@for file in $(foreach f,$(FORMATS),build/ko-$(PROFILE)-$(f).bin); do build/memory "$$file" || exit 1; done

# Redis installations always start from the bundled KOA2 image unless explicitly
# requested otherwise. The standalone targets may have left a different ko.bin.
REDIS_PROFILE ?= bundled
REDIS_PREFIX ?= $(CURDIR)/build/redis-koa2
REDIS_ARCH := $(if $(filter x86_64 amd64,$(shell uname -m)),amd64,arm64)
KO_ARTIFACTS ?= $(CURDIR)/build/linux-$(REDIS_ARCH)
.PHONY: redis-check redis-install
redis-check: $(LIB)
	python3 -B tools/redis_install.py --profile "$(REDIS_PROFILE)" --check
redis-install: $(LIB)
	python3 -B tools/redis_install.py --profile "$(REDIS_PROFILE)" \
	    --module "$(KO_ARTIFACTS)/direct.so" --prefix "$(REDIS_PREFIX)"
