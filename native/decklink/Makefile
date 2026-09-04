UNAME_S := $(shell uname -s)

ifeq ($(UNAME_S),Darwin)
    CXX ?= clang++
    CXXFLAGS = -std=c++17 -O3 -ffast-math -flto -Wall -Wextra -Iinclude -Ilibs/IXWebSocket -I/usr/local/opt/ffmpeg/include -DENABLE_METAL=1
    LDFLAGS = -flto -L/usr/local/opt/ffmpeg/lib -lavformat -lavcodec -lavutil -lswscale -framework CoreFoundation -framework OpenGL -framework Metal -framework VideoToolbox -framework CoreMedia -framework CoreVideo -framework Foundation -lpthread -lz libs/libixwebsocket.a
    SRC = decklink_output_engine.cpp metal_color_grader.mm include/DeckLinkAPIDispatch.cpp
else
    CXX ?= g++
    FFMPEG_CFLAGS := $(shell pkg-config --cflags libavformat libavcodec libswscale libavutil 2>/dev/null || echo "-I/usr/include/ffmpeg")
    FFMPEG_LIBS := $(shell pkg-config --libs libavformat libavcodec libswscale libavutil 2>/dev/null || echo "-lavformat -lavcodec -lavutil -lswscale")
    CXXFLAGS = -std=c++17 -O3 -ffast-math -flto -Wall -Wextra -I. -Iinclude_linux $(FFMPEG_CFLAGS)
    LDFLAGS = -flto $(FFMPEG_LIBS) -lpthread -ldl
    SRC = decklink_output_engine_linux.cpp include_linux/DeckLinkAPIDispatch.cpp
endif

TARGET = decklink_output_engine

all: $(TARGET)

$(TARGET): $(SRC)
	$(CXX) $(CXXFLAGS) $(SRC) $(LDFLAGS) -o $(TARGET)

clean:
	rm -f $(TARGET)

.PHONY: all clean
