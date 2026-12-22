plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
val abi = (findProperty("abi") as String?) ?: "arm64-v8a"
android {
    namespace = "tw.pigman.subs"
    compileSdk = 36
    ndkVersion = "28.2.13676358"
    defaultConfig {
        applicationId = "tw.pigman.subs"
        minSdk = 29
        targetSdk = 35
        versionCode = ((findProperty("apkBuild") as String?) ?: "1").toInt()
        versionName = "1.$versionCode"
        ndk { abiFilters += abi }
        externalNativeBuild { cmake {
            arguments += listOf("-DCMAKE_BUILD_TYPE=Release", "-DANDROID_STL=c++_shared", "-DLLAMA_DIR=${rootDir}/llama.cpp")
        } }
    }
    externalNativeBuild { cmake { path("src/main/cpp/CMakeLists.txt"); version = "3.31.6" } }
    signingConfigs { create("own") {
        storeFile = file((findProperty("ks") as String?) ?: "none"); storePassword = "live-subtitles"
        keyAlias = "subs"; keyPassword = "live-subtitles"
    } }
    buildTypes { release { isMinifyEnabled = false; if (hasProperty("ks")) signingConfig = signingConfigs["own"] } }
    buildFeatures { buildConfig = true }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    packaging { jniLibs { pickFirsts += "**/libc++_shared.so" } }
    lint { checkReleaseBuilds = false; abortOnError = false }
}
kotlin { compilerOptions { jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17 } }
dependencies { implementation(files("libs/sherpa-onnx.aar")) }
