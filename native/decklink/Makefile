UNAME_S := $(shell uname -s)

ifeq ($(UNAME_S),Darwin)
    CXX ?= clang++
    CXXFLAGS = -std=c++17 -O3 -ffast-math -flto -Wall -Wextra -Iinclude -Ilibs/IXWebSocket -I/usr/local/opt/ffmpeg/include -DENABLE_METAL=1
    LDFLAGS = -flto -L/usr/local/opt/ffmpeg/lib -lavformat -lavcodec -lavutil -lswscale -framework CoreFoundation -framework OpenGL -framework Metal -framework VideoToolbox -framework CoreMedia -framework CoreVideo -framework Foundation -framework IOSurface -lpthread -lz libs/libixwebsocket.a
    SRC = decklink_output_engine.cpp metal_color_grader.mm include/DeckLinkAPIDispatch.cpp
else
    CXX ?= g++
    CXXFLAGS = -std=c++17 -O3 -ffast-math -flto -Wall -Wextra -I. -Iinclude_linux -Ilibs/IXWebSocket
    LDFLAGS = -flto libs/libixwebsocket_linux.a -lpthread -ldl
    SRC = decklink_output_engine_linux.cpp include_linux/DeckLinkAPIDispatch.cpp
endif

TARGET = decklink_output_engine

all: $(TARGET)
	@mkdir -p ../../src-tauri/bin
	@mkdir -p ../../target/debug
	@mkdir -p ../../target/release
ifeq ($(UNAME_S),Darwin)
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)-x86_64-apple-darwin
	cp $(TARGET) ../../target/debug/$(TARGET) 2>/dev/null || true
	cp $(TARGET) ../../target/release/$(TARGET) 2>/dev/null || true
else
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)_linux
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)-x86_64-unknown-linux-gnu
	cp $(TARGET) ../../src-tauri/bin/$(TARGET)
	cp $(TARGET) ../../target/debug/$(TARGET) 2>/dev/null || true
	cp $(TARGET) ../../target/release/$(TARGET) 2>/dev/null || true
endif

$(TARGET): $(SRC)
	$(CXX) $(CXXFLAGS) $(SRC) $(LDFLAGS) -o $(TARGET)

clean:
	rm -f $(TARGET)

.PHONY: all clean
