package dev.aurora.aurora_phone

import android.content.Intent
import android.os.Build
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        // "keepalive": start / stop the foreground service that keeps the Aurora connection up in the background.
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "aurora/keepalive").setMethodCallHandler { call, result ->
            val intent = Intent(this, KeepAliveService::class.java)
                .putExtra("location", call.argument<Boolean>("location") == true)
            when (call.method) {
                "start" -> {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) startForegroundService(intent) else startService(intent)
                    result.success(true)
                }
                "stop" -> {
                    stopService(intent)
                    result.success(true)
                }
                else -> result.notImplemented()
            }
        }
    }
}
