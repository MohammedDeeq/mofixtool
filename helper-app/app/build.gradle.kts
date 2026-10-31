plugins {
    id("com.android.application")
}

android {
    namespace = "so.mofix.helper"
    compileSdk = 36
    buildToolsVersion = "36.0.0"

    defaultConfig {
        applicationId = "so.mofix.helper"
        minSdk = 24
        targetSdk = 35
        versionCode = 2          // must be >= MIN_VERSION_CODE in diagnostics/helper.py
        versionName = "0.2.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

// No dependencies on purpose: plain Activity + Views + Camera2/Sensor/Audio
// framework APIs, so the APK is tiny and builds offline.
