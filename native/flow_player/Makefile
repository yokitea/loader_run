# Makefile — Native Flow Player Engine
# Builds flow_player_engine binary using LibAV (FFmpeg linked library)

CXX      = clang++
CXXFLAGS = -std=c++17 -O3 -Wall -Wextra -Wno-unused-parameter
TARGET   = flow_player_engine

# LibAV via Homebrew (brew install ffmpeg)
FFMPEG_PREFIX = $(shell brew --prefix ffmpeg 2>/dev/null || echo /usr/local)
INCLUDES = -I$(FFMPEG_PREFIX)/include
LIBS     = -L$(FFMPEG_PREFIX)/lib \
           -lavformat -lavcodec -lavutil -lswscale -lswresample \
           -framework VideoToolbox \
           -framework CoreMedia \
           -framework CoreFoundation \
           -framework CoreVideo \
           -framework AudioToolbox

SRCS = flow_player_engine.cpp
DEPS = flow_color_engine.h

all: $(TARGET)
	@echo "✅ flow_player_engine built successfully"

$(TARGET): $(SRCS) $(DEPS)
	$(CXX) $(CXXFLAGS) $(INCLUDES) -o $@ $(SRCS) $(LIBS)

clean:
	rm -f $(TARGET)

.PHONY: all clean
