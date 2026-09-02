CXX ?= clang++
CXXFLAGS = -std=c++17 -O3 -ffast-math -flto -Wall -Wextra -Iinclude -I/usr/local/opt/ffmpeg/include
LDFLAGS = -flto -L/usr/local/opt/ffmpeg/lib -lavformat -lavcodec -lavutil -lswscale -framework CoreFoundation -framework OpenGL -lpthread

SRC = decklink_output_engine.cpp include/DeckLinkAPIDispatch.cpp
TARGET = decklink_output_engine

all: $(TARGET)

$(TARGET): $(SRC)
	$(CXX) $(CXXFLAGS) $(SRC) $(LDFLAGS) -o $(TARGET)

clean:
	rm -f $(TARGET)

.PHONY: all clean

