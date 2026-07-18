CXX = clang++
CXXFLAGS = -O3 -std=c++11 -F./sdk -I./sdk/Include
LDFLAGS = -F./sdk -framework BlackmagicRawAPI -framework CoreFoundation -Wl,-rpath,@executable_path/sdk

TARGET = braw_transcoder
SRCS = braw_transcoder.cpp sdk/Include/BlackmagicRawAPIDispatch.cpp

all: $(TARGET)

$(TARGET): $(SRCS)
	$(CXX) $(CXXFLAGS) -o $(TARGET) $(SRCS) $(LDFLAGS)

clean:
	rm -f $(TARGET)
