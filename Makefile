CC ?= cc
AR ?= ar
CFLAGS ?= -O2 -ffp-contract=off
PREFIX ?= /usr/local
BUILD_DIR ?= build/c_runtime

runtime_sources := $(wildcard c_runtime/*.c)
runtime_headers := $(wildcard c_runtime/*.h)
objects := $(patsubst c_runtime/%.c,$(BUILD_DIR)/%.o,$(runtime_sources))
archive := $(BUILD_DIR)/libcontrol_model.a

.PHONY: all install
all: $(archive)

$(BUILD_DIR)/%.o: c_runtime/%.c $(runtime_headers)
	mkdir -p "$(@D)"
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -c "$<" -o "$@"

$(archive): $(objects)
	$(AR) rcs "$@" $(objects)

install: $(archive)
	install -d "$(DESTDIR)$(PREFIX)/lib" "$(DESTDIR)$(PREFIX)/include/c_runtime" \
		"$(DESTDIR)$(PREFIX)/lib/pkgconfig"
	install -m 644 "$(archive)" "$(DESTDIR)$(PREFIX)/lib/"
	install -m 644 $(runtime_headers) "$(DESTDIR)$(PREFIX)/include/c_runtime/"
	install -m 644 c_runtime/control-model.pc "$(DESTDIR)$(PREFIX)/lib/pkgconfig/"
