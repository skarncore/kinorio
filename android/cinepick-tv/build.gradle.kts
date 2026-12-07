// Сборка APK CinePick TV (D-071).
//
// Gradle нужен из-за Media3: это AAR из Maven с транзитивными зависимостями,
// вручную их тянуть в javac/d8 слишком хрупко. Сам Gradle в репозитории не
// лежит — build.sh скачивает дистрибутив в .tooling/ (пин версии + SHA-256).
plugins {
    id("com.android.application") version "8.7.3"
}

// Старый build/ занят артефактами ручной сборки и лежит в git, поэтому
// вывод Gradle уводим в out/, чтобы ничего не перетирать.
layout.buildDirectory.set(file("out"))

android {
    namespace = "com.cinepick.tv"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.cinepick.tv"
        minSdk = 23
        targetSdk = 35
        // versionName/versionCode считает build.sh: PATCH + число коммитов.
        versionCode = (project.findProperty("appVersionCode") as String? ?: "1").toInt()
        versionName = project.findProperty("appVersionName") as String? ?: "0.0.0"
    }

    // Раскладка источников остаётся прежней: src/, res/ и манифест в корне.
    // Тесты — в srcTest/, чтобы не попадать в src/ основного модуля.
    sourceSets.getByName("main") {
        manifest.srcFile("AndroidManifest.xml")
        java.srcDirs("src")
        res.srcDirs("res")
    }

    sourceSets.getByName("test") {
        java.srcDirs("srcTest")
    }

    signingConfigs {
        // Тот же debug.keystore, что и раньше: другая подпись сломала бы
        // обновление поверх уже установленного APK.
        create("cinepickDebug") {
            storeFile = file("debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }

    buildTypes {
        getByName("debug") {
            signingConfig = signingConfigs.getByName("cinepickDebug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }

    lint {
        // Lint не должен валить сборку на этапе внедрения плеера.
        abortOnError = false
    }
}

dependencies {
    implementation("androidx.media3:media3-exoplayer:1.9.4")
    implementation("androidx.media3:media3-exoplayer-hls:1.9.4")
    implementation("androidx.media3:media3-exoplayer-dash:1.9.4")

    testImplementation("junit:junit:4.13.2")
}
