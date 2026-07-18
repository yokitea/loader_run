CXX = clang++
CXXFLAGS = -O3 -Wall -std=c++11 -I../../../RED/R3DSDK/R3DSDKv9_2_1/Include
LDFLAGS = ../../../RED/R3DSDK/R3DSDKv9_2_1/Lib/mac64/libR3DSDK-libcpp.a \
          -framework Foundation \
          -framework CoreServices \
          -framework Metal \
          -lc++

TARGET = red_transcoder

all: $(TARGET)

$(TARGET): red_transcoder.cpp
	$(CXX) $(CXXFLAGS) -o $(TARGET) red_transcoder.cpp $(LDFLAGS)

clean:
	rm -f $(TARGET)
