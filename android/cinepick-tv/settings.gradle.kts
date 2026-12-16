// CinePick TV — единственный модуль, поэтому проект плоский: этот файл
// лежит рядом с AndroidManifest.xml, а не в app/.
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "cinepick-tv"
