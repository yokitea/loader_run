UNAME_S := $(shell uname -s)
UNAME_M := $(shell uname -m)

ifeq ($(UNAME_S),Darwin)
    CXX ?= clang++

    # Auto-detect Homebrew prefix: Apple Silicon -> /opt/homebrew, Intel -> /usr/local
    HOMEBREW_PREFIX := $(shell brew --prefix 2>/dev/null || echo $(if $(filter arm64,$(UNAME_M)),/opt/homebrew,/usr/local))
    FFMPEG_PREFIX_X86 := $(shell brew --prefix ffmpeg 2>/dev/null)
    ifeq ($(FFMPEG_PREFIX_X86),)
        FFMPEG_PREFIX_X86 := /usr/local/opt/ffmpeg
    endif
    # When brew is arm64 (Apple Silicon host), brew --prefix ffmpeg points at arm64.
    # For the x86_64 slice we still need an x86_64 ffmpeg; prefer Intel Homebrew path.
    ifneq ($(UNAME_M),x86_64)
        ifneq ($(wildcard /usr/local/opt/ffmpeg/include/libavformat/avformat.h),)
            FFMPEG_PREFIX_X86 := /usr/local/opt/ffmpeg
        endif
    endif

    # arm64 ffmpeg: vendored bottle deps (works on Intel builders) OR Apple Silicon Homebrew
    FFMPEG_PREFIX_ARM := deps/ffmpeg-arm64
    ifneq ($(wildcard /opt/homebrew/opt/ffmpeg/include/libavformat/avformat.h),)
        ifeq ($(UNAME_M),arm64)
            FFMPEG_PREFIX_ARM := /opt/homebrew/opt/ffmpeg
        endif
    endif
    ifeq ($(wildcard $(FFMPEG_PREFIX_ARM)/include/libavformat/avformat.h),)
        # fall back to brew path when vendored deps not present
        FFMPEG_PREFIX_ARM := $(HOMEBREW_PREFIX)/opt/ffmpeg
    endif

    # H5: real rebuild deps — FFmpeg headers/libs + per-arch IXWebSocket static lib.
    # Without these, brew upgrades / ARCHS switches leave stale thin slices.
    FFMPEG_DEP_X86 := $(wildcard $(FFMPEG_PREFIX_X86)/include/libavformat/avformat.h) \
                      $(wildcard $(FFMPEG_PREFIX_X86)/lib/libavformat*.dylib)
    FFMPEG_DEP_ARM := $(wildcard $(FFMPEG_PREFIX_ARM)/include/libavformat/avformat.h) \
                      $(wildcard $(FFMPEG_PREFIX_ARM)/lib/libavformat*.dylib)

    ARCHS ?= x86_64 arm64
    MIN_MACOS ?= 14.0
    SRC = decklink_output_engine.cpp metal_color_grader.mm include/DeckLinkAPIDispatch.cpp
    FRAMEWORKS = -framework CoreFoundation -framework OpenGL -framework Metal \
                 -framework VideoToolbox -framework CoreMedia -framework CoreVideo \
                 -framework Foundation -framework IOSurface
    COMMON_CFLAGS = -std=c++17 -O3 -ffast-math -Wall -Wextra -DENABLE_METAL=1 \
                    -Wno-deprecated-declarations -mmacosx-version-min=$(MIN_MACOS)
    COMMON_LIBS = -lavformat -lavcodec -lavutil -lswscale $(FRAMEWORKS) -lpthread -lz
else
    CXX ?= g++
    AVFORMAT_SO := $(firstword $(wildcard /usr/lib64/libavformat.so.62 /usr/lib64/libavformat.so.6* /usr/lib64/libavformat.so /usr/lib/x86_64-linux-gnu/libavformat.so*))
    AVCODEC_SO := $(firstword $(wildcard /usr/lib64/libavcodec.so.62 /usr/lib64/libavcodec.so.6* /usr/lib64/libavcodec.so /usr/lib/x86_64-linux-gnu/libavcodec.so*))
    SWSCALE_SO := $(firstword $(wildcard /usr/lib64/libswscale.so.9 /usr/lib64/libswscale.so.9* /usr/lib64/libswscale.so /usr/lib/x86_64-linux-gnu/libswscale.so*))
    AVUTIL_SO := $(firstword $(wildcard /usr/lib64/libavutil.so.60 /usr/lib64/libavutil.so.6* /usr/lib64/libavutil.so /usr/lib/x86_64-linux-gnu/libavutil.so*))
    FFMPEG_LIBS := $(AVFORMAT_SO) $(AVCODEC_SO) $(SWSCALE_SO) $(AVUTIL_SO)
    ifeq ($(strip $(FFMPEG_LIBS)),)
        FFMPEG_LIBS := -lavformat -lavcodec -lswscale -lavutil
    endif
    CXXFLAGS = -std=c++17 -O3 -ffast-math -flto -Wall -Wextra -I. -Iinclude_linux -Ilibs/IXWebSocket -Iffmpeg_win/include
    LDFLAGS = -flto libs/libixwebsocket_linux.a $(FFMPEG_LIBS) -lpthread -ldl -no-pie
    SRC = decklink_output_engine_linux.cpp include_linux/DeckLinkAPIDispatch.cpp
endif

TARGET = decklink_output_engine

ifeq ($(UNAME_S),Darwin)
# ─── macOS: per-arch thin binaries + lipo universal ───────────────────────

# Force default goal before per-arch rules are eval'd (first rule would otherwise win).
.DEFAULT_GOAL := all

# H5: thin-slice link rule. FFmpeg + IXWebSocket are real deps; arch check via
# check_ffmpeg_slice.sh (avoids nested eval/call shell-$ escaping).
define MAC_LINK_RULE
build-$(1)/$(TARGET): $(SRC) libs/libixwebsocket-$(1).a $(if $(filter x86_64,$(1)),$(FFMPEG_DEP_X86),$(FFMPEG_DEP_ARM))
	@bash check_ffmpeg_slice.sh $(1) "$(if $(filter x86_64,$(1)),$(FFMPEG_PREFIX_X86),$(FFMPEG_PREFIX_ARM))"
	@mkdir -p build-$(1)
	$(CXX) $(COMMON_CFLAGS) -arch $(1) \
	    -Iinclude -Ilibs/IXWebSocket -I$(if $(filter x86_64,$(1)),$(FFMPEG_PREFIX_X86),$(FFMPEG_PREFIX_ARM))/include \
	    $(SRC) \
	    -L$(if $(filter x86_64,$(1)),$(FFMPEG_PREFIX_X86),$(FFMPEG_PREFIX_ARM))/lib \
	    $(COMMON_LIBS) \
	    libs/libixwebsocket-$(1).a \
	    -o build-$(1)/$(TARGET)
endef

$(foreach arch,$(ARCHS),$(eval $(call MAC_LINK_RULE,$(arch))))

$(TARGET): $(foreach arch,$(ARCHS),build-$(arch)/$(TARGET))
ifneq ($(words $(ARCHS)),1)
	lipo -create $(foreach arch,$(ARCHS),build-$(arch)/$(TARGET)) -output $(TARGET)
	@echo "Universal binary:"
	@lipo -info $(TARGET)
else
	cp build-$(firstword $(ARCHS))/$(TARGET) $(TARGET)
endif

# H3: only stamp triple names for arches actually present in this build.
# A single-arch make must NOT write -universal- or the opposite-arch triple
# (Tauri externalBin / get_engine_candidates pick by triple name).
install: $(TARGET)
	@mkdir -p ../../src-tauri/bin
	@mkdir -p ../../target/debug
	@mkdir -p ../../target/release
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)
ifneq ($(filter x86_64,$(ARCHS)),)
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)-x86_64-apple-darwin
else
	rm -f ../../src-tauri/bin/$(TARGET)-x86_64-apple-darwin
endif
ifneq ($(filter arm64,$(ARCHS)),)
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)-aarch64-apple-darwin
else
	rm -f ../../src-tauri/bin/$(TARGET)-aarch64-apple-darwin
endif
ifneq ($(words $(ARCHS)),1)
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)-universal-apple-darwin
else
	rm -f ../../src-tauri/bin/$(TARGET)-universal-apple-darwin
endif
	cp $(TARGET) ../../target/debug/$(TARGET) 2>/dev/null || true
	cp $(TARGET) ../../target/release/$(TARGET) 2>/dev/null || true
	@echo "Installed engine to src-tauri/bin (ARCHS=$(ARCHS))"

all: $(TARGET) install

clean:
	rm -rf $(TARGET) build-x86_64 build-arm64

.PHONY: all clean install

else
# ─── Linux ────────────────────────────────────────────────────────────────

# Linux install writes only the triple names below. The bare
# src-tauri/bin/decklink_output_engine is the macOS universal (x86_64+arm64)
# Mach-O consumed by tauri.macos.conf.json; a Linux build must not clobber it.
all: $(TARGET)
	@mkdir -p ../../src-tauri/bin
	@mkdir -p ../../target/debug
	@mkdir -p ../../target/release
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)_linux
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)-x86_64-unknown-linux-gnu
	cp $(TARGET) ../../target/debug/$(TARGET) 2>/dev/null || true
	cp $(TARGET) ../../target/release/$(TARGET) 2>/dev/null || true

$(TARGET): $(SRC)
	$(CXX) $(CXXFLAGS) $(SRC) $(LDFLAGS) -o $(TARGET)

clean:
	rm -f $(TARGET)

.PHONY: all clean

endif
