package com.atlas.assistant

import android.app.Application

class AtlasApp : Application() {
    override fun onCreate() {
        super.onCreate()
        CrashLog.install(this)
        AtlasSession.init(this)
    }
}
