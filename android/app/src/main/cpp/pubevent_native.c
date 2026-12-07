#include <jni.h>

JNIEXPORT jstring JNICALL
Java_com_pubevent_app_MainActivity_getNativeArch(JNIEnv *env, jclass clazz) {
    (void)clazz;
#if defined(__aarch64__)
    return (*env)->NewStringUTF(env, "arm64-v8a (64-bit)");
#elif defined(__x86_64__)
    return (*env)->NewStringUTF(env, "x86_64 (64-bit)");
#else
    return (*env)->NewStringUTF(env, "64-bit");
#endif
}
