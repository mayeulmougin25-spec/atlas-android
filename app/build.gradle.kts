plugins {
    id("com.android.application")
    kotlin("android")
}

android {
    namespace = "com.atlas.assistant"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.atlas.assistant"
        minSdk = 26
        targetSdk = 35
        versionCode = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionName = "1.0." + (System.getenv("GITHUB_RUN_NUMBER") ?: "0")
        // Seulement les processeurs des téléphones (pas ceux des émulateurs PC) : APK plus léger
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }
    }

    // Clé de signature fixe : permet d'installer les mises à jour par-dessus
    // l'ancienne version sans tout désinstaller.
    signingConfigs {
        create("atlas") {
            storeFile = file("atlas.keystore")
            storePassword = "atlas-perso"
            keyAlias = "atlas"
            keyPassword = "atlas-perso"
        }
    }
    buildTypes {
        getByName("release") {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("atlas")
        }
        getByName("debug") {
            signingConfig = signingConfigs.getByName("atlas")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }

    packaging {
        resources {
            excludes += setOf(
                "META-INF/DEPENDENCIES", "META-INF/LICENSE*", "META-INF/NOTICE*",
                "META-INF/INDEX.LIST", "META-INF/versions/9/OSGI-INF/MANIFEST.MF",
                "META-INF/*.version",
            )
        }
    }
}

dependencies {
    implementation(project(":core"))
    // Montre Garmin : échange de messages avec l'appli Atlas de la montre (via Garmin Connect)
    implementation("com.garmin.connectiq:ciq-companion-app-sdk:2.4.0@aar")
    // Mot d'activation « Atlas », reconnu sur le téléphone sans internet
    implementation("com.alphacephei:vosk-android:0.3.47")
    implementation("net.java.dev.jna:jna:5.13.0@aar")
}
