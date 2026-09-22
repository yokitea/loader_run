CXX = clang++
CXXFLAGS = -O3 -Wall -std=c++11 -I../../../RED/R3DSDK/R3DSDKv9_2_1/Include

# macOS build (M1 scope): links the mac64 static SDK + Apple frameworks
LDFLAGS = ../../../RED/R3DSDK/R3DSDKv9_2_1/Lib/mac64/libR3DSDK-libcpp.a \
          -framework Foundation \
          -framework CoreServices \
          -framework Metal \
          -lc++

TARGET = red_transcoder

all: $(TARGET)

$(TARGET): red_transcoder.cpp
	$(CXX) $(CXXFLAGS) -o $(TARGET) red_transcoder.cpp $(LDFLAGS)

# Linux build: static linux64 libR3DSDK.a. On Linux the runtime libs
# (REDR3D-x64.so, REDDecoder-x64.so, REDOpenCL-x64.so, REDCuda-x64.so) are
# taken from RED/R3DSDK/R3DSDKv9_2_1/Redistributable/linux/ and deployed next to
# the binary (see FIXPLAN §L2 + implementation_plan_flatpak_rocky9.md §12).
linux: red_transcoder.cpp
	g++ -O3 -Wall -std=c++11 -I../../../RED/R3DSDK/R3DSDKv9_2_1/Include \
		-o red_transcoder_linux red_transcoder.cpp \
		../../../RED/R3DSDK/R3DSDKv9_2_1/Lib/linux64/libR3DSDK.a \
		-ldl -lpthread -lrt

clean:
	rm -f $(TARGET) red_transcoder_linux
