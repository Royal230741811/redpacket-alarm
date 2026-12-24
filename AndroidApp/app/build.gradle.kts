plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.redpacket.alarm"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.redpacket.alarm"
        minSdk = 26
        targetSdk = 34
        versionCode = 2
        versionName = "1.1"

        // Vosk 原生库只提供 arm 架构：显式限定 ABI（x86 模拟器无法跑语音链路，其余功能正常）
        ndk {
            abiFilters.addAll(listOf("arm64-v8a", "armeabi-v7a"))
        }
    }

    buildTypes {
        release {
            // 保持不混淆、保留日志，方便用户自查（本 App 无敏感逻辑）。
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.recyclerview:recyclerview:1.3.2")

    // 离线语音识别（v1.1 直播语音提醒）：Vosk 中文小模型 + JNA
    implementation("com.alphacephei:vosk-android:0.3.75@aar")
    implementation("net.java.dev.jna:jna:5.18.1@aar")

    testImplementation("junit:junit:4.13.2")
}
