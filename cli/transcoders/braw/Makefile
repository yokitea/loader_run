CXX = clang++
CXXFLAGS = -O3 -std=c++11 -F./sdk -I./sdk/Include
LDFLAGS = -F./sdk -framework BlackmagicRawAPI -framework CoreFoundation -Wl,-rpath,@executable_path/sdk

TARGET = braw_transcoder
SRCS = braw_transcoder.cpp sdk/Include/BlackmagicRawAPIDispatch.cpp

all: $(TARGET)

$(TARGET): $(SRCS)
	$(CXX) $(CXXFLAGS) -o $(TARGET) $(SRCS) $(LDFLAGS)

# Linux build against the Blackmagic RAW Linux SDK. Point LINUX_SDK_INC at the SDK
# extracted from blackmagic-raw-<ver>.x86_64.rpm (usr/lib64/blackmagic/BlackmagicRAWSDK/Linux/Include)
# or an already-installed SDK. Runtime libs (libBlackmagicRawAPI.so, libDecoder*.so,
# libInstructionSetServices*.so, libc++*) are deployed next to the binary; the binary
# discovers them via /proc/self/exe + LD_LIBRARY_PATH (see FIXPLAN §L2 / plan §12).
LINUX_SDK_INC ?= /usr/lib64/blackmagic/BlackmagicRAWSDK/Linux/Include

linux:
	g++ -O3 -std=c++11 -pthread -I$(LINUX_SDK_INC) \
		-o braw_transcoder_linux braw_transcoder.cpp $(LINUX_SDK_INC)/BlackmagicRawAPIDispatch.cpp -ldl

clean:
	rm -f $(TARGET) braw_transcoder_linux
