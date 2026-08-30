CXX ?= clang++
CXXFLAGS = -std=c++14 -O3 -ffast-math -flto -Wall -Wextra -Iinclude
LDFLAGS = -flto -framework CoreFoundation -framework OpenGL

SRC = decklink_output_engine.cpp include/DeckLinkAPIDispatch.cpp
TARGET = decklink_output_engine

all: $(TARGET)

$(TARGET): $(SRC)
	$(CXX) $(CXXFLAGS) $(SRC) $(LDFLAGS) -o $(TARGET)

clean:
	rm -f $(TARGET)

.PHONY: all clean
