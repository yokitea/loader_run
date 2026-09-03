#include "DeckLinkAPI.h"
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>

typedef IDeckLinkIterator* (*CreateIteratorFunc)(void);
typedef IDeckLinkAPIInformation* (*CreateAPIInformationFunc)(void);
typedef IDeckLinkDiscovery* (*CreateDeckLinkDiscoveryInstanceFunc)(void);

static pthread_once_t gDeckLinkOnceControl = PTHREAD_ONCE_INIT;
static void* gDeckLinkLib = NULL;
static CreateIteratorFunc gCreateIteratorFunc = NULL;
static CreateAPIInformationFunc gCreateAPIInformationFunc = NULL;
static CreateDeckLinkDiscoveryInstanceFunc gCreateDeckLinkDiscoveryFunc = NULL;

static void InitDeckLinkAPI(void)
{
    gDeckLinkLib = dlopen("libDeckLinkAPI.so", RTLD_NOW | RTLD_GLOBAL);
    if (!gDeckLinkLib) {
        gDeckLinkLib = dlopen("/usr/lib64/libDeckLinkAPI.so", RTLD_NOW | RTLD_GLOBAL);
    }
    if (!gDeckLinkLib) {
        gDeckLinkLib = dlopen("/usr/lib/libDeckLinkAPI.so", RTLD_NOW | RTLD_GLOBAL);
    }
    if (gDeckLinkLib) {
        gCreateIteratorFunc = (CreateIteratorFunc)dlsym(gDeckLinkLib, "CreateDeckLinkIteratorInstance_0004");
        if (!gCreateIteratorFunc)
            gCreateIteratorFunc = (CreateIteratorFunc)dlsym(gDeckLinkLib, "CreateDeckLinkIteratorInstance_0003");
        if (!gCreateIteratorFunc)
            gCreateIteratorFunc = (CreateIteratorFunc)dlsym(gDeckLinkLib, "CreateDeckLinkIteratorInstance_0002");
        if (!gCreateIteratorFunc)
            gCreateIteratorFunc = (CreateIteratorFunc)dlsym(gDeckLinkLib, "CreateDeckLinkIteratorInstance");

        gCreateAPIInformationFunc = (CreateAPIInformationFunc)dlsym(gDeckLinkLib, "CreateDeckLinkAPIInformationInstance_0001");
        gCreateDeckLinkDiscoveryFunc = (CreateDeckLinkDiscoveryInstanceFunc)dlsym(gDeckLinkLib, "CreateDeckLinkDiscoveryInstance_0003");
    }
}

bool IsDeckLinkAPIPresent(void)
{
    pthread_once(&gDeckLinkOnceControl, InitDeckLinkAPI);
    return (gDeckLinkLib != NULL);
}

IDeckLinkIterator* CreateDeckLinkIteratorInstance(void)
{
    pthread_once(&gDeckLinkOnceControl, InitDeckLinkAPI);
    if (!gCreateIteratorFunc) return NULL;
    return gCreateIteratorFunc();
}

IDeckLinkAPIInformation* CreateDeckLinkAPIInformationInstance(void)
{
    pthread_once(&gDeckLinkOnceControl, InitDeckLinkAPI);
    if (!gCreateAPIInformationFunc) return NULL;
    return gCreateAPIInformationFunc();
}

IDeckLinkDiscovery* CreateDeckLinkDiscoveryInstance(void)
{
    pthread_once(&gDeckLinkOnceControl, InitDeckLinkAPI);
    if (!gCreateDeckLinkDiscoveryFunc) return NULL;
    return gCreateDeckLinkDiscoveryFunc();
}
