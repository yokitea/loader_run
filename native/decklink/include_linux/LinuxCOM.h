#ifndef LINUX_COM_H
#define LINUX_COM_H

#include <stdint.h>
#include <stddef.h>
#include <string.h>

typedef int32_t HRESULT;
typedef uint32_t ULONG;

#define S_OK ((HRESULT)0x00000000L)
#define S_FALSE ((HRESULT)0x00000001L)
#define E_UNEXPECTED ((HRESULT)0x8000FFFFL)
#define E_NOTIMPL ((HRESULT)0x80004001L)
#define E_OUTOFMEMORY ((HRESULT)0x8007000EL)
#define E_INVALIDARG ((HRESULT)0x80070057L)
#define E_NOINTERFACE ((HRESULT)0x80004002L)
#define E_POINTER ((HRESULT)0x80004003L)
#define E_FAIL ((HRESULT)0x80004005L)
#define E_ACCESSDENIED ((HRESULT)0x80070005L)

typedef struct BMD_REFIID {
    uint8_t byte[16];
} BMD_REFIID;

#define REFIID BMD_REFIID

class IUnknown {
public:
    virtual HRESULT QueryInterface(REFIID iid, void** ppv) = 0;
    virtual ULONG AddRef(void) = 0;
    virtual ULONG Release(void) = 0;
protected:
    ~IUnknown() {}
};

#endif
