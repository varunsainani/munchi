import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// The key that signs the app for other people lives outside the project. Without it, only the test build can be made.
val signing = Properties().apply {
    val file = file(System.getenv("MUNCHI_SIGNING") ?: "${System.getProperty("user.home")}/.config/munchi/android-signing/signing.properties")
    if (file.exists()) file.inputStream().use(::load)
}

android {
    namespace = "pk.munchi.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "pk.munchi.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 2
        versionName = "0.2.0"
    }

    signingConfigs {
        if (signing.isNotEmpty()) create("munchi") {
            storeFile = file(signing.getProperty("store"))
            storePassword = signing.getProperty("password")
            keyAlias = "munchi"
            keyPassword = signing.getProperty("password")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("munchi")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("com.squareup.okhttp3:okhttp:4.10.0")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    testImplementation("junit:junit:4.13.2")
}
