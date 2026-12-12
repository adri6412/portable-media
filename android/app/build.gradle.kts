plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "app.pocketcinema"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.pocketcinema"
        minSdk = 24
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"
    }

    buildTypes {
        release { isMinifyEnabled = false }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }

    // La UI è QUELLA del server web: app.html + static/{app.js,style.css}
    // vengono prese direttamente da mediad/web (nessuna copia da tenere allineata).
    sourceSets["main"].assets.srcDirs("src/main/assets", "../../mediad/web")
}
